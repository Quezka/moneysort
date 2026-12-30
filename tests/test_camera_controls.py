"""Manual camera settings: the logic against a fake sensor, then the camera thread, the machine and the page."""
import os
import tempfile
import threading
import time
import unittest
from datetime import date
from types import SimpleNamespace
from unittest import mock

import numpy as np

try:
    from moneysort import camera_settings, sim
    from moneysort import machine as mod
    from moneysort.events import read
    from moneysort.hardware import camera
    from moneysort.hardware.controls import Controls
    from moneysort.settings import Settings
    from moneysort.tally import Tally
    from test_camera_still import FakeRS, RoiSensor
except ImportError:
    camera = None

try:
    import test_screen
    if test_screen.QGuiApplication is None:
        test_screen = None
except ImportError:
    test_screen = None


class Sensor:
    """A colour sensor that notes every write; `refuse`: names it does not take."""

    def __init__(self, missing=()):
        self.real = sim.SimSensor() if camera else None
        self.missing, self.refuse, self.writes = set(missing), set(), []

    def supports(self, name):
        return name not in self.missing and self.real.supports(name)

    def range(self, name):
        return self.real.range(name)

    def get(self, name):
        return self.real.get(name)

    def set(self, name, value):
        if name in self.refuse:
            raise RuntimeError("hwmon command failed")
        self.writes.append((name, value))
        self.real.set(name, value)


@unittest.skipIf(camera is None, "OpenCV not installed")
class ControlsTest(unittest.TestCase):
    def make(self, saved=None, **kw):
        self.s, self.c = Sensor(**kw), Controls()
        self.c.load(saved or {})
        self.c.apply(self.s)
        return self.c

    def go(self):
        self.s.writes.clear()
        self.c.apply(self.s)
        return self.s.writes

    def test_the_list_is_what_the_sensor_reports(self):
        c = self.make(missing=("gamma", "power_line_frequency"))
        got = c.snapshot()
        self.assertNotIn("gamma", got["ranges"])
        self.assertEqual(got["ranges"]["gain"], [0, 128, 1, 64])
        self.assertEqual(self.s.writes, [])                     # nothing chosen: nothing written
        c.set("gamma", 200)
        self.assertEqual(self.go(), [])

    def test_nothing_of_an_automatic_mode_is_written(self):
        c = self.make({"exposure": 500, "gain": 10, "white_balance": 3000, "sharpness": 70})
        self.assertEqual(self.s.writes, [("sharpness", 70)])
        for name in ("exposure", "gain", "white_balance"):
            c.set(name, 100)
            c.step(name, 1)
        self.assertEqual(self.go(), [])

    def picture(self, light=None, warm=None):
        """What a real camera would show: a curve, not a straight line; the automatic modes give `auto`."""
        v = self.s.real.values
        if v["enable_auto_exposure"]:
            light = self.auto[0]
        else:
            light = v["exposure"] * v["gain"] / 64
        kelvin = self.auto[1] if v["enable_auto_white_balance"] else v["white_balance"]
        g = 255 * min(1.0, light / 3000) ** 0.45
        red = 1 + self.warm * (kelvin - 4600) / 5000
        return np.full((480, 640, 3), (g * 0.7 / red, g, min(255, g * 0.7 * red)), np.float32).astype(np.uint8)

    def pictures(self, n):
        for _ in range(n):
            self.c.look(self.s, self.picture())

    def test_manual_finds_the_picture_the_camera_had(self):
        for light, kelvin, warm in ((700, 5600, 1), (40, 3200, -1), (156, 4600, 1), (2500, 6400, 1)):
            with self.subTest(light=light, kelvin=kelvin, warm=warm):
                self.auto, self.warm = (light, kelvin), warm
                c = self.make()
                self.pictures(3)
                before = self.picture().mean(axis=(0, 1))
                c.copy_auto()
                self.go()
                self.assertTrue(c.matching)
                self.assertFalse(c.idle())                      # not saved before it is over
                self.pictures(130)
                self.assertTrue(c.idle())
                self.assertFalse(c.guessed)
                self.assertEqual({k: v for k, v in c.manual.items() if k.startswith("auto")},
                                 {"auto_exposure": False, "auto_white_balance": False})
                after = self.picture().mean(axis=(0, 1))
                self.assertLess(max(abs(np.log(after / before))), 0.06)
                if light == 700:                                # more gain before a very long exposure
                    self.assertGreater(c.manual["gain"], 64)

    def test_one_mode_made_manual_leaves_the_other_alone(self):
        self.auto, self.warm = (600, 5600), 1
        c = self.make()
        self.pictures(1)
        c.set("auto_exposure", False)
        self.go()
        self.pictures(70)
        self.assertEqual((c.idle(), c.manual_exposure, c.manual_white_balance), (True, True, False))
        dark = c.manual["exposure"]
        c.set("auto_exposure", True)
        self.go()
        self.auto = (40, 5600)                                  # a lamp was switched on: the old values are of no use
        self.pictures(3)
        before = self.picture().mean()
        c.set("auto_exposure", False)
        self.go()
        self.pictures(130)
        self.assertEqual((c.idle(), c.guessed), (True, False))
        self.assertLess(c.manual["exposure"], dark / 2)
        self.assertLess(abs(np.log(self.picture().mean() / before)), 0.06)

    def test_a_search_ends_when_the_picture_does_not_follow_or_the_operator_chooses(self):
        self.auto, self.warm = (600, 5600), 1
        c = self.make()
        self.pictures(1)
        dark = np.zeros((480, 640, 3), np.uint8)
        c.copy_auto()
        self.go()
        for _ in range(130):
            c.look(self.s, dark)                                # a hand over the lens
        self.assertEqual((c.idle(), c.guessed), (True, True))
        c = self.make()
        self.pictures(1)
        c.copy_auto()
        self.go()
        c.set("exposure", 77)
        self.go()
        self.assertTrue(c.idle())
        self.pictures(40)
        self.assertEqual(c.exposure(), 77)
        c = self.make()                                         # no picture yet
        c.copy_auto()
        self.go()
        self.assertEqual((c.idle(), c.guessed), (True, True))

    def test_quick_changes_merge_and_the_last_wins(self):
        c = self.make({"auto_exposure": False, "exposure": 156, "gain": 64})
        c.step("exposure", 1)
        c.step("exposure", 1)
        c.set("gain", 5)
        c.set("gain", 9)
        self.assertEqual(c.snapshot()["values"]["exposure"], 172)     # shown before it is written
        self.assertEqual(self.go(), [("exposure", 172), ("gain", 9)])
        c.set("contrast", 999)
        c.set("exposure", -4)
        self.assertEqual(self.go(), [("exposure", 1), ("contrast", 100)])   # within the sensor's range

    def test_steps_can_cross_the_whole_exposure(self):
        c = self.make({"auto_exposure": False, "exposure": 1, "gain": 64})
        for _ in range(70):
            c.step("exposure", 1, fast=True)
        self.assertEqual(c.snapshot()["values"]["exposure"], 10000)
        c.step("white_balance", 1)                              # automatic: no step
        self.assertNotIn("white_balance", c._pending)

    def test_a_refused_value_keeps_the_earlier_one(self):
        c = self.make({"contrast": 40})
        self.s.refuse = {"contrast"}
        c.set("contrast", 90)
        c.set("sharpness", 60)
        self.go()
        self.assertEqual((c.manual, c.refused, c.problem), ({"contrast": 40, "sharpness": 60}, (1, "contrast"), "contrast"))
        self.assertEqual(c.snapshot()["values"]["contrast"], 40)
        self.s.refuse = set()
        c.set("contrast", 41)
        self.go()
        self.assertEqual(c.problem, "")

    def test_a_refused_mode_changes_nothing_else(self):
        c = self.make()
        self.s.refuse = {"enable_auto_exposure"}
        c.set("auto_exposure", False)
        self.assertEqual(self.go(), [])
        self.assertEqual((c.manual, c.manual_exposure), ({}, False))

    def test_defaults(self):
        c = self.make({"auto_exposure": False, "exposure": 900, "gain": 3, "brightness": 20})
        c.reset()
        writes = dict(self.go())
        self.assertEqual((writes["brightness"], writes["enable_auto_exposure"], writes["enable_auto_white_balance"]), (0, 1, 1))
        self.assertNotIn("exposure", writes)
        self.assertEqual(c.manual, {})

    def test_saved_rubbish_is_ignored(self):
        c = self.make({"exposure": "long", "gain": float("nan"), "auto_exposure": 0, "nonsense": 3, "contrast": True})
        self.assertEqual(c.manual, {})
        self.assertEqual(self.make(["not", "a", "table"]).manual, {})


class ColourRS(FakeRS if camera else object):
    """FakeRS with a colour sensor that has the options; each write is noted with its thread and the running mode."""
    option = SimpleNamespace(**{n: n for n in sim.SimSensor.RANGES}) if camera else None
    frame_metadata_value = SimpleNamespace(actual_exposure="exposure", gain_level="gain", white_balance="white")

    def __init__(self, **kw):
        super().__init__(**kw)
        self.sensor, self.writes, self.roi = Sensor(), [], RoiSensor()

    def supports(self, option):
        return self.sensor.supports(option)

    def get_option_range(self, option):
        return SimpleNamespace(**dict(zip(("min", "max", "step", "default"), self.sensor.range(option))))

    def get_option(self, option):
        return self.sensor.get(option)

    def set_option(self, option, value):
        self.writes.append((option, value, threading.current_thread(), self.active and self.active.mode))
        self.sensor.set(option, value)


@unittest.skipIf(camera is None, "OpenCV not installed")
class CameraThreadTest(unittest.TestCase):
    def make(self, saved=None, load=True, **kw):
        self.rs = ColourRS(**kw)
        for p in (mock.patch.object(camera, "rs", self.rs, create=True), mock.patch.object(camera, "_LIBS", True),
                  mock.patch.object(camera, "WARMUP_FRAMES", 3)):
            p.start()
            self.addCleanup(p.stop)
        self.cam = camera.Camera()
        self.addCleanup(self.shut)
        if load:
            self.cam.controls.load(saved or {})
        self.until(lambda: self.cam.count > 2 and not self.cam.controls.due())
        return self.cam

    def shut(self):
        self.cam.close()
        self.until(lambda: self.rs.active is None)

    def until(self, what, timeout=8):
        end = time.monotonic() + timeout
        while not what():
            self.assertLess(time.monotonic(), end, self.cam.error)
            time.sleep(0.005)

    MANUAL = {"auto_exposure": False, "exposure": 800, "gain": 17, "auto_white_balance": False, "white_balance": 3500,
              "sharpness": 80}

    def state(self):
        v = self.rs.sensor.real.values
        return {k: v[k if not k.startswith("auto") else "enable_" + k] for k in self.MANUAL}

    def test_without_settings_only_the_automatic_modes_are_written_as_before(self):
        for load in (False, True):                              # the old program; the new one with nothing chosen
            cam = self.make(load=load)
            cam.still(320, 240, 40)
            self.assertEqual({(o, v) for o, v, *_ in self.rs.writes},
                             {("enable_auto_exposure", 1), ("enable_auto_white_balance", 1)})
            self.assertTrue(self.rs.roi.sets)                   # still exposed for the coin
            self.assertFalse(cam.manual_white_balance)

    def test_saved_settings_hold_in_the_stream_in_the_still_and_after_a_reconnect(self):
        cam = self.make(self.MANUAL)
        self.until(lambda: self.state() == self.MANUAL)
        self.rs.writes.clear()
        self.assertIsNotNone(cam.still(320, 240, 40))
        for name, value in (("exposure", 800), ("gain", 17), ("white_balance", 3500), ("enable_auto_exposure", 0),
                            ("enable_auto_white_balance", 0)):
            self.assertEqual([v for o, v, _t, m in self.rs.writes if o == name and m == (1280, 720, 6)][-1], value, name)
        self.assertEqual(self.rs.roi.sets, [])                  # no metering on the coin
        self.rs.sensor = Sensor()                               # plugged in again: a camera that knows nothing
        self.rs.unplugged = True
        self.until(lambda: not cam.ok)
        self.rs.unplugged = False
        self.until(lambda: cam.ok and self.state() == self.MANUAL)
        self.assertNotIn(threading.current_thread(), {t for _o, _v, t, _m in self.rs.writes})

    def test_changes_reach_the_running_stream_and_a_refusal_does_not_break_it(self):
        cam = self.make()
        self.rs.sensor.refuse = {"gamma"}
        cam.controls.set("gamma", 400)
        cam.controls.set("auto_exposure", False)
        cam.controls.set("exposure", 50)
        self.until(lambda: cam.controls.idle())
        n, streams = cam.count, len(self.rs.started)
        self.until(lambda: cam.count > n + 3)
        self.assertEqual((cam.ok, streams, self.rs.sensor.get("exposure"), cam.controls.refused), (True, 1, 50, (1, "gamma")))
        self.assertNotIn(threading.current_thread(), {t for _o, _v, t, _m in self.rs.writes})

    def test_a_still_prefers_a_rate_slow_enough_for_the_exposure(self):
        modes = [(1920, 1080, 30), (1920, 1080, 6), (640, 480, 30)]
        cam = self.make({"auto_exposure": False, "exposure": 1000, "gain": 1}, usb="3.2", modes=modes)
        cam.still(320, 240, 40)
        self.assertIn(((1920, 1080, 6), False), self.rs.started)
        self.assertNotIn(((1920, 1080, 30), False), self.rs.started)

    def test_a_long_exposure_shortens_the_settling(self):
        cam = self.make({"auto_exposure": False, "exposure": 10000, "gain": 1})
        with mock.patch.object(camera, "WARMUP_FRAMES", 30):
            self.assertEqual(cam._warmup(), 8)
            cam.controls.set("exposure", 100)
            self.until(lambda: cam.controls.idle())
            self.assertEqual(cam._warmup(), 30)


@unittest.skipIf(camera is None, "OpenCV not installed")
class MachineCameraTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        p = mock.patch.object(camera_settings, "QUIET_S", 0)
        p.start()
        self.addCleanup(p.stop)

    def make(self):
        rig = sim.rig()
        m = mod.Machine(rig, Settings(os.path.join(self.dir, "s")), Tally(os.path.join(self.dir, "t")), sim.SimRecogniser())
        self.addCleanup(m.close)
        rig.camera.frame()
        return m

    def do(self, m, **change):
        m.do({"do": "camera", **change})

    def settle(self, m):
        m.rig.camera.frame()                    # the pretend camera writes before a picture
        m.sensor.tick()

    def log(self, m):
        m.events.flush()
        return [r for r in read(os.path.join(self.dir, "events"), date.today().isoformat())[0]][::-1]

    def codes(self, m):
        return [r["code"] for r in self.log(m) if r["code"].startswith(("sensor", "setting", "refused"))]

    def test_one_line_per_finished_change_and_it_is_kept_over_a_restart(self):
        m = self.make()
        m.arm.disable()                                         # the motors do not matter
        with mock.patch.object(camera_settings, "QUIET_S", 60):
            for _ in range(5):
                self.do(m, what="step", name="contrast", way=1)
                self.settle(m)
            self.assertEqual((self.codes(m), m.set["camera"]), ([], {}))
        self.settle(m)
        self.settle(m)
        rows = [r for r in self.log(m) if r["code"] == "sensor_set"]
        self.assertEqual([(r["v"]["name"], r["v"]["old"], r["v"]["new"]) for r in rows], [("cam_contrast", 50, 55)])
        self.assertEqual(self.codes(m), ["sensor_set"])
        self.do(m, what="set", name="auto_exposure", value=False)
        self.settle(m)
        self.assertEqual(len([c for c in self.codes(m) if c == "sensor_set"]), 2)     # exposure and gain came with it
        with mock.patch.object(camera_settings, "QUIET_S", 60):
            for value in (True, False):                         # there and back before it is finished: nothing new
                self.do(m, what="set", name="auto_exposure", value=value)
                self.settle(m)
        self.settle(m)
        self.assertEqual(len([c for c in self.codes(m) if c == "sensor_set"]), 2)
        m.close()
        again = self.make()
        self.assertEqual(again.rig.camera.sensor.values["contrast"], 55)
        self.assertEqual(again.rig.camera.sensor.values["enable_auto_exposure"], 0)

    def test_copy_and_defaults(self):
        m = self.make()
        self.do(m, what="copy")
        self.settle(m)
        self.assertEqual(m.set["camera"]["exposure"], 156)
        row = [r for r in self.log(m) if r["code"] == "sensor_copied"]
        self.assertEqual(row[0]["v"], {"ms": 15.6, "gain": 64, "kelvin": 4600})
        self.do(m, what="reset")
        self.settle(m)
        self.assertEqual((m.set["camera"], m.rig.camera.sensor.values["enable_auto_exposure"]), ({}, 1))
        self.assertEqual(self.codes(m), ["sensor_copied", "sensor_reset"])

    def test_not_while_counting(self):
        m = self.make()
        with mock.patch.object(type(m.job), "running", new=True):
            self.do(m, what="set", name="contrast", value=80)
        self.settle(m)
        self.assertIn("busy", m.state()["notice"]["text"])
        self.assertEqual((m.set["camera"], m.rig.camera.sensor.values["contrast"]), ({}, 50))

    def test_a_refusal_is_said_and_not_saved(self):
        m = self.make()
        sensor = m.rig.camera.sensor
        with mock.patch.object(sensor, "set", side_effect=RuntimeError("no")):
            self.do(m, what="set", name="contrast", value=80)
            self.settle(m)
        self.assertEqual(m.set["camera"], {})
        self.assertEqual(m.state()["notice"], {"n": 1, "text": "the camera does not accept this value: Contrast", "bad": True})
        self.assertEqual(m.state()["sensor"]["problem"], "contrast")
        self.assertEqual(self.codes(m), ["sensor_refused"])

    def test_without_a_camera(self):
        m = self.make()
        m.rig.camera.ok, m.rig.camera.error = False, "gone"
        self.do(m, what="copy")
        self.assertIn("camera not ready", m.state()["notice"]["text"])

    def test_manual_colours_are_not_corrected_and_the_picture_reacts(self):
        m = self.make()
        dark = m.rig.camera.frame()[0].mean()
        with mock.patch("moneysort.job.balance", wraps=__import__("moneysort.job").job.balance) as balance:
            for manual, times in ((False, 1), (True, 0)):
                if manual:
                    self.do(m, what="set", name="auto_white_balance", value=False)
                    self.settle(m)
                balance.reset_mock()
                m.do({"do": "photo_coin"})
                m._task.join(20)
                self.assertEqual(balance.call_count, times)
                self.assertIsNone(m.trial.result["not_sharp"])
        self.do(m, what="set", name="auto_exposure", value=False)
        self.do(m, what="set", name="exposure", value=40)
        self.assertLess(m.rig.camera.frame()[0].mean(), dark / 2)


@unittest.skipIf(test_screen is None or camera is None, "PySide6 not installed: the camera page is not tested")
class PageTest(test_screen.ScreenTest if test_screen else unittest.TestCase):
    def open(self, size=(1280, 800)):
        self.make(size)
        self.real.rig.camera.frame()
        self.update(sensor=self.real.state()["sensor"])
        self.ui.open("camera")
        self.spin()

    def now(self):
        self.real.rig.camera.frame()
        self.update(sensor=self.real.state()["sensor"])

    def forward(self):
        for do, args in self.link.sent:
            self.real.do({"do": do, **args})
        self.link.sent.clear()
        self.now()

    def test_keys_change_the_camera(self):
        self.open()
        self.assertEqual(self.shown("setting-exposure"), "Automatico")
        self.assertFalse(self.find("more-exposure").property("on"))
        self.assertFalse(self.find("more-gain").property("on"))
        self.tap(self.find("manual-exposure"))
        self.assertEqual(self.link.sent, [("camera", {"what": "set", "name": "auto_exposure", "value": False})])
        self.forward()
        self.assertEqual(self.shown("setting-exposure"), "15,6 ms")
        self.tap(self.find("more-exposure"))
        self.assertEqual(self.link.sent, [("camera", {"what": "step", "name": "exposure", "way": 1, "fast": False})])
        self.forward()
        self.assertEqual(self.shown("setting-exposure"), "16,4 ms")
        self.tap(self.find("copyAuto"))
        self.assertEqual(self.link.sent, [("camera", {"what": "copy"})])

    def test_holding_repeats_and_stops(self):
        self.open()
        b = self.find("less-contrast")
        self.press(b)
        self.spin(0.9)
        self.release(b)
        n = len(self.link.sent)
        self.assertGreaterEqual(n, 3)
        self.spin(0.3)
        self.assertEqual(len(self.link.sent), n)

    def test_defaults_ask_first(self):
        self.open()
        for answer, sent in (("no", []), ("yes", [("camera", {"what": "reset"})])):
            self.link.sent.clear()
            self.tap(self.find("cameraDefaults"))
            self.assertEqual(self.link.sent, [])
            self.tap(self.find(answer))
            self.assertEqual(self.link.sent, sent)

    def test_the_second_page_and_only_what_the_camera_has(self):
        self.open()
        self.assertIsNone(self.find("setting-brightness"))
        self.tap(self.find("cameraPage-1"))
        self.spin()
        self.assertEqual(self.shown("setting-brightness"), "0")
        self.tap(self.find("power_line_frequency-1"))
        self.assertEqual(self.link.sent, [("camera", {"what": "set", "name": "power_line_frequency", "value": 1})])
        sensor = self.real.state()["sensor"]
        del sensor["ranges"]["gamma"]
        self.update(sensor=sensor)
        self.assertIsNone(self.find("setting-gamma"))

    def test_locked_while_working_and_free_with_motors_off(self):
        self.open()
        self.update(estopped=True, homed=False)
        self.assertTrue(self.find("more-contrast").property("on"))
        self.update(**test_screen.WORK)
        for name in ("more-contrast", "manual-exposure", "copyAuto", "cameraDefaults"):
            self.assertFalse(self.find(name).property("on"), name)
        self.assertEqual(self.shown("note"), "Bloccato mentre la macchina lavora")

    def test_everything_fits(self):
        for size in test_screen.SIZES:
            for lang in ("it", "en"):
                self.open(size)
                self.real.rig.camera.controls.copy_auto()
                self.real.rig.camera.controls.set("exposure", 10000)
                self.now()
                sensor = self.real.state()["sensor"]
                for problem in ("", "auto_white_balance", "backlight_compensation"):
                    self.update(language=lang, sensor={**sensor, "problem": problem, "matching": not problem})
                    for page in (0, 1):
                        self.tap(self.find(f"cameraPage-{page}"))
                        self.spin()
                        with self.subTest(size=size, lang=lang, page=page, problem=problem):
                            self.check(*((22, 60) if size[0] == 1280 else (14, 36)), False)
                            boxes = [self.box(i) for i in self.items() if i.objectName() == "cameraNote"]
                            self.assertTrue(all(b[3] <= self.box(self.find("stop"))[1] for b in boxes))


if test_screen:     # the tests of the screen are run by test_screen.py: here only those of the camera page
    for name in [n for n in dir(test_screen.ScreenTest) if n.startswith("test_") and n not in vars(PageTest)]:
        setattr(PageTest, name, None)

if __name__ == "__main__":
    unittest.main()
