"""Test a coin, and the move closer to it, on the simulated machine."""
import json
import os
import tempfile
import time
import unittest
from datetime import date
from unittest import mock

try:
    import cv2
    import numpy as np

    from moneysort import machine as mod
    from moneysort import sim, trial
    from moneysort.domain import kinematics
    from moneysort.domain.kinematics import Point
    from moneysort.events import read
    from moneysort.measure import Measured, brightness
    from moneysort.recognise import Offline, Refused
    from moneysort.settings import Settings
    from moneysort.tally import Tally
except ImportError:
    sim = None

MOVES = ("move_to", "home", "return_zero", "jog", "zero", "enable", "disable", "_travel")


@unittest.skipIf(sim is None, "OpenCV not installed")
class Base(unittest.TestCase):
    def make(self, keys=("EUR:2",), calibrated=False, **kw):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        s = Settings(os.path.join(d.name, "s.json"))
        s["settle_s"] = 0.0
        if calibrated:
            s["tool_offset_mm"], s["touch_margin_mm"] = [sim.CAM_OUT, sim.CAM_SIDE], sim.CAM_UP
        self.rig = sim.rig(keys, gripper=False, **kw)
        self.rec = sim.SimRecogniser()
        self.m = mod.Machine(self.rig, s, Tally(os.path.join(d.name, "t.jsonl")), self.rec)
        self.addCleanup(self.m.close)

    def do(self, name, wait=True):
        self.m.do({"do": name})
        if wait and self.m._task:
            self.m._task.join(30)
        return self.m.state()

    def lens(self):
        """How far the lens is above the coin, mm."""
        return self.rig.arm.tip().z + sim.CAM_UP - self.rig.coins[0].z

    def lower(self, lens):
        p = Point(312 - sim.CAM_OUT, 0, lens - sim.CAM_UP + self.rig.coins[0].z)
        self.rig.arm.ang = kinematics.inverse(p)

    def codes(self):
        self.m.events.flush()
        return [r["code"] for r in read(os.path.join(self.dir, "events"), date.today().isoformat())[0] if r["code"] != "camera_on"][::-1]


class TrialTest(Base):
    def test_nothing_moves_and_nothing_is_counted(self):
        """Motors off, not homed, no pump. Whatever moves the arm is a trap, and the test has no arm in its hands."""
        self.make(homed=False)
        self.rig.arm.estopped = True
        before = self.rig.arm.ang
        with mock.patch.multiple(self.rig.arm, **{n: mock.Mock(side_effect=AssertionError(n)) for n in MOVES}):
            st = self.do("test_coin")
            self.assertEqual([n for n in MOVES if getattr(self.rig.arm, n).called], [])
        r = st["test"]["result"]
        self.assertEqual((r["label"], r["error"], r["picture"], r["light"]), ("EUR 2", None, [1280, 720], None))
        self.assertAlmostEqual(r["mm"], 25.75, delta=0.8)
        self.assertAlmostEqual(r["px"], 25.75 * 922.5 / r["distance_mm"], delta=3)
        self.assertEqual((self.rig.arm.ang, st["rows"], st["unknown"], st["estopped"]), (before, [], 0, True))
        self.assertEqual(self.codes()[-4:], ["op_test_coin", "testing_start", "test_recognised", "testing_done"])
        self.assertEqual([n for n in dir(self.m.trial.arm) if not n.startswith("__")], ["status"])
        self.assertIsNone(self.m.trial.grip)
        self.assertIsNone(self.m.trial.tally)

    def test_the_coin_nearest_the_middle(self):
        self.make(("EUR:2", "USD:0.01", "RUB:5"))
        self.rig.coins[1].x, self.rig.coins[1].y = 385, 0       # under the lens
        self.assertEqual(self.do("test_coin")["test"]["result"]["label"], "USD 0.01")

    def test_too_near_for_the_depth(self):
        for lens in (190, 150, 110):
            with self.subTest(lens=lens):
                self.make()
                self.lower(lens)
                r = self.do("test_coin")["test"]["result"]
                self.assertEqual((r["mm"], r["distance_mm"], self.rec.asked), (None, None, [None]))
                self.assertAlmostEqual(r["px"], 25.75 * 922.5 / lens, delta=8)      # the whole coin, not its inner disc

    def test_no_coin_and_no_camera(self):
        self.make(())
        st = self.do("test_coin")
        self.assertEqual((st["notice"]["text"], st["test"]["result"]), ("I see no coin: put one in the middle of the picture", None))
        self.assertEqual(self.codes()[-1], "testing_failed")
        self.rig.camera.ok, self.rig.camera.error = False, "no RealSense device"
        self.assertIn("camera not ready", self.do("test_coin")["notice"]["text"])

    def test_no_answer_still_shows_the_photo(self):
        self.make()
        for why, fail in (("no recognition key: save it in secrets/deepseek.key", 1), ("recognition service not reachable (URLError)", 3)):
            self.rec.fail = [(Refused if fail == 1 else Offline)(why) for _ in range(fail)]
            st = self.do("test_coin")
            r = st["test"]["result"]
            self.assertEqual((r["error"], r["known"], self.m.trial.photo[0]), (why, False, r["n"]))
            self.assertFalse(st["notice"]["bad"])
        self.assertEqual(self.codes().count("test_unanswered"), 2)

    def test_refused_while_working_and_stopped_by_stop(self):
        self.make(speed=0.4)
        self.m.do({"do": "home"})
        self.assertIn("busy", self.do("test_coin", wait=False)["notice"]["text"])
        self.m._task.join(10)
        self.rig.arm.moving = True
        self.assertIn("moving", self.do("test_coin", wait=False)["notice"]["text"])
        self.rig.arm.moving = False
        self.m.job.start()
        self.assertIn("busy", self.do("test_coin", wait=False)["notice"]["text"])
        self.m.job.stop()
        self.m.job.join(20)
        self.rec.delay = 3
        self.m.do({"do": "test_coin"})
        self.assertIn("busy", self.do("start", wait=False)["notice"]["text"])
        time.sleep(0.3)
        t0 = time.monotonic()
        st = self.do("stop")
        self.assertLess(time.monotonic() - t0, 1.5)
        self.assertEqual((st["task"], st["test"]["result"]), (None, None))
        self.assertIn("testing_stopped", self.codes())

    def test_kept_on_disk(self):
        self.make()
        self.rig.camera.still_info = {"exposure": 156, "gain": 64, "on_coin": True}
        with mock.patch.object(trial, "KEEP", 2):
            for _ in range(3):
                self.do("test_coin")
                time.sleep(0.002)
        folder = os.path.join(self.dir, "tests")
        names = sorted(os.listdir(folder))
        self.assertEqual([n[20:] for n in names], ["data.json", "full.jpg", "sent.jpg"] * 2)
        with open(os.path.join(folder, names[-1]), "rb") as f:
            self.assertEqual(f.read(), self.m.trial.photo[1])
        self.assertEqual(cv2.imread(os.path.join(folder, names[-2])).shape, (720, 1280, 3))
        with open(os.path.join(folder, names[-3])) as f:
            r = json.load(f)
        self.assertEqual((r["label"], r["exposure_100us"], r["gain"], r["exposed_for_coin"]), ("EUR 2", 156, 64, True))
        self.assertTrue(100 < r["brightness"] < 220)
        with open(self.m.trial.folder + "-file", "w"):
            self.m.trial.folder += "-file"                      # cannot be written: the answer still comes
        self.assertEqual(self.do("test_coin")["test"]["result"]["label"], "EUR 2")

    def test_too_dark_or_too_bright(self):
        self.make()
        still = self.rig.camera.still

        def painted(grey):
            def take(*a):
                img, px, py, r = still(*a)
                cv2.circle(img, (round(px), round(py)), round(r), (grey,) * 3, -1)
                return img, px, py, r
            return take
        for grey, light in ((25, "dark"), (70, None), (170, None), (253, "bright")):
            self.rig.camera.still = painted(grey)
            self.assertEqual(self.do("test_coin")["test"]["result"]["light"], light)
        img = np.full((100, 100, 3), 255, np.uint8)             # only the coin counts, not the paper round it
        cv2.circle(img, (50, 50), 20, (30, 30, 30), -1)
        self.assertEqual(brightness(img, Measured(50, 50, 40, 0, 1)), (30.0, 0.0))


class ApproachTest(Base):
    def test_goes_above_the_coin_and_no_lower_than_the_photo_distance(self):
        for calibrated in (False, True):
            with self.subTest(calibrated=calibrated):
                self.make(calibrated=calibrated)
                st = self.do("approach")
                self.assertEqual(st["notice"]["text"], "close to the coin: now press Test")
                self.assertAlmostEqual(self.lens(), self.m.set["photo_mm"], delta=5)
                self.assertGreater(min(p.z for p in self.rig.arm.moves) + sim.CAM_UP - self.rig.coins[0].z, 245)
                self.assertEqual((st["target"], st["rows"]), (None, []))
                n = len(self.rig.arm.moves)
                r = self.do("test_coin")["test"]["result"]
                self.assertEqual((r["label"], len(self.rig.arm.moves)), ("EUR 2", n))
                self.assertGreater(r["px"], 85)
                height = self.rig.arm.tip().z
                self.do("approach")                             # pressed again: no lower
                self.assertGreater(self.rig.arm.tip().z, height - 5)

    def test_already_nearer_than_the_photo_distance(self):
        self.make()
        self.lower(215)
        height = self.rig.arm.tip().z
        self.do("approach")
        self.assertAlmostEqual(self.rig.arm.tip().z, height, delta=0.5)

    def test_refused(self):
        self.make(homed=False)
        self.assertEqual(self.do("approach")["notice"]["text"], "home the arm first")
        self.rig.arm.estopped = True
        self.assertIn("motors are off", self.do("approach")["notice"]["text"])
        self.rig.arm.estopped, self.rig.arm.homed = False, {"x", "y"}
        self.m.job.start()
        self.assertIn("busy", self.do("approach", wait=False)["notice"]["text"])
        self.m.job.stop()
        self.m.job.join(20)
        self.rig.arm.moves.clear()
        self.lower(150)                                         # no distance: it must not go down blindly
        self.assertIn("I cannot measure", self.do("approach")["notice"]["text"])
        self.rig.coins.clear()
        self.assertIn("I see no coin", self.do("approach")["notice"]["text"])
        self.assertEqual(self.rig.arm.moves, [])

    def test_stop_on_the_way(self):
        for move in (1, 2, 3):                                  # while learning, centring and going down
            with self.subTest(move=move):
                self.make()
                at = []

                def stop():
                    if len(self.rig.arm.moves) == move - 1 and not at:
                        self.m.do({"do": "stop"})
                        at.append(self.rig.arm.ang)
                self.rig.arm.on_move = stop
                st = self.do("approach")
                self.assertTrue(at)
                self.assertEqual((self.rig.arm.ang, st["estopped"], st["task"]), (at[0], True, None))
                self.assertIn("approaching_stopped", self.codes())
                self.assertNotIn("approaching_done", self.codes())

    def test_the_coin_is_lost(self):
        self.make()
        self.rig.arm.on_move = lambda: self.rig.coins.clear() if len(self.rig.arm.moves) == 1 else None
        st = self.do("approach")
        self.assertEqual((st["notice"]["text"], st["notice"]["bad"]), ("lost sight of the coin", True))
        self.assertEqual(len(self.rig.arm.moves), 2)            # and nothing after it was lost
        self.assertIn("approaching_failed", self.codes())


if __name__ == "__main__":
    unittest.main()
