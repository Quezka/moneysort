"""The machine process on the simulated rig, driven by commands as the screen would."""
import multiprocessing as mp
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from datetime import date

try:
    from moneysort import machine as mod
    from moneysort import sim
    from moneysort.domain import kinematics
    from moneysort.domain.kinematics import Point
    from moneysort.events import read
    from moneysort.recognise import Offline
    from moneysort.settings import Settings
    from moneysort.tally import Tally
except ImportError:
    sim = None


# The real arm controller and camera class on pretend pins, in a process of its own (it replaces lgpio).
REAL = """
import os, sys, tempfile, time
from datetime import date
from unittest import mock
g = mock.MagicMock(TX_PWM=0, SET_PULL_UP=32)
g.gpiochip_open.return_value = 1
g.gpio_read.return_value = 0
g.tx_busy.return_value = 0
g.tx_room.return_value = 60000
g.tx_pulse.return_value = 1
sys.modules["lgpio"] = g
from moneysort import machine
from moneysort.events import read
from moneysort.settings import Settings
from moneysort.sim import SimRecogniser
from moneysort.tally import Tally
d = tempfile.mkdtemp()
s = Settings(d + "/s")
m = machine.Machine(machine.real_rig(s), s, Tally(d + "/t"), SimRecogniser())
st = m.state()
assert not st["homed"] and not st["pump"] and not g.tx_pulse.called, st
def do(name, **kw):
    m.do({"do": name, **kw})
    return m.state()
assert "first" in do("go_look")["notice"]["text"]
st = do("stop")
assert st["estopped"], st
st = do("enable")
assert not st["estopped"] and not st["notice"]["bad"], st
st = do("jog", base=1)
assert not st["notice"]["bad"], st["notice"]
do("stop")
do("enable")
m.arm.arm._limits["z"] = (0, 0)
t0 = time.monotonic()
while time.monotonic() - t0 < 1.0:
    do("jog", base=1)
    time.sleep(0.05)
time.sleep(0.8)
m.state()
m.events.flush()
codes = [r["code"] for r in read(d + "/events", date.today().isoformat())[0]][::-1]
assert set(codes[-3:-1]) == {"hand_start", "travel_limit"} and codes[-1] == "hand_end", codes     # two threads: either first
print("fine", flush=True)
os._exit(0)
"""


@unittest.skipIf(sim is None, "OpenCV not installed")
class MachineTest(unittest.TestCase):
    def make(self, keys=("EUR:2",), calibrated=True, **kw):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.s = Settings(os.path.join(d.name, "s.json"))
        self.s["settle_s"], self.s["grip_s"] = 0.0, 0.03
        if calibrated:
            self.s["tool_offset_mm"], self.s["touch_margin_mm"] = [sim.CAM_OUT, sim.CAM_SIDE], sim.CAM_UP
        self.s["drop_mm"] = list(sim.DROP)
        self.rig = sim.rig(keys, **kw)
        self.asked = []
        self.m = mod.Machine(self.rig, self.s, Tally(os.path.join(d.name, "t.jsonl")), sim.SimRecogniser(),
                             system=self.asked.append)
        self.addCleanup(self.m.close)
        return self.m

    def until(self, what, timeout=20):
        t0 = time.monotonic()
        while not what():
            self.assertLess(time.monotonic() - t0, timeout, self.m.state()["notice"])
            time.sleep(0.01)

    def do(self, name, **kw):
        self.m.do({"do": name, **kw})
        return self.m.state()["notice"]

    def test_nothing_moves_by_itself(self):
        self.make(homed=False)
        time.sleep(0.2)
        self.assertEqual((self.rig.arm.moves, self.m.state()["running"]), ([], False))

    def test_the_real_controller_fits(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(mod.__file__)))
        r = subprocess.run([sys.executable, "-c", REAL], cwd=root, capture_output=True, text=True, timeout=40)
        self.assertIn("fine", r.stdout, r.stderr[-1500:])

    def test_stop_during_a_job(self):
        self.make(speed=0.3)
        self.do("start")
        self.until(lambda: self.rig.arm.moving)
        t0 = time.monotonic()
        self.do("stop", anything="ignored")
        self.assertTrue(self.rig.arm.estopped)
        self.assertLess(time.monotonic() - t0, 0.1)
        self.until(lambda: not self.m.busy)
        s = self.m.state()
        self.assertEqual((s["estopped"], s["homed"], s["rows"]), (True, False, []))
        self.do("start")
        self.assertFalse(self.m.busy)

    def test_stop_during_homing_is_not_reported_as_home(self):
        self.make(homed=False, speed=0.5)
        self.do("home")
        self.until(lambda: self.rig.arm.moving)
        self.do("stop")
        self.until(lambda: not self.m.busy)
        self.assertEqual(self.m.state()["notice"]["text"], "stopped: motors off")

    def test_commands_are_refused_while_busy(self):
        self.make(speed=0.3)
        self.do("start")
        for name in ("home", "jog", "new_count", "enable", "calibrate_look"):
            self.assertIn("busy", self.do(name, **({"out": 1} if name == "jog" else {}))["text"], name)

    def test_moving_by_hand(self):
        self.make()
        arm = self.rig.arm
        arm.jog, arm.nudge = unittest.mock.Mock(), unittest.mock.Mock()
        self.do("jog", out=1)                                   # nothing said: the fine speed
        self.do("jog", speed="fast", up=-1)
        self.do("jog", speed="fine", base=1)
        self.do("jog", speed="fast", elbow=5)
        call = unittest.mock.call
        self.assertEqual(arm.jog.mock_calls, [
            call(cart=[12, 0, 0], arm_frame=True, ramp_s=0.2), call(cart=[0, 0, -50], arm_frame=True, ramp_s=0.3),
            call(rates={"z": 2, "y": 0, "x": 0}, ramp_s=0.2), call(rates={"z": 0, "y": 0, "x": 5}, ramp_s=0.3)])
        self.do("nudge", side=-1)
        self.do("nudge", shoulder=1)
        self.assertEqual(arm.nudge.mock_calls, [call(cart=[0, -1, 0], arm_frame=True), call(rates={"z": 0, "y": 0.2, "x": 0})])
        arm.jog.reset_mock()
        arm.nudging = True                                      # a tap is still being done: not an error, just not yet
        n = self.m.state()["notice"]["n"]
        self.do("jog", out=1)
        self.assertEqual((arm.jog.called, self.m.state()["notice"]["n"]), (False, n))
        self.do("jog")                                          # the finger is off
        arm.jog.assert_called_once_with()
        self.do("stop")
        arm.jog.reset_mock()
        self.do("jog")                                          # after STOP it says nothing and does nothing
        self.assertEqual((arm.jog.called, self.m.state()["notice"]["text"]), (False, "stopped: motors off"))

    def test_nonsense_is_refused_and_does_no_harm(self):
        self.make()
        for cmd in ({"do": "fly"}, {"do": None}, {}, [], {"do": "start", "mode": "x"}, {"do": "jog", "out": "far"}, {"do": "jog", "out": 1, "speed": "warp"},
                    {"do": "nudge", "sideways": 1},
                    {"do": "start", "mode": "sort"}, {"do": "save_rate", "currency": "EUR", "value": "1"},
                    {"do": "save_rate", "currency": "USD", "value": "0"}, {"do": "rates_download", "on": "yes"}):
            n = self.m.state()["notice"]["n"]
            self.m.do(cmd)
            s = self.m.state()["notice"]
            self.assertEqual((s["n"], s["bad"]), (n + 1, True), cmd)
        self.assertFalse(self.m.busy)

    def test_nozzle_calibration_from_scratch(self):
        self.make(("EUR:2",), calibrated=False)
        self.assertIn("calibrate", self.do("start")["text"])
        self.assertIn("first", self.do("calibrate_touch")["text"])
        self.do("calibrate_look")
        self.until(lambda: not self.m.busy)
        self.assertTrue(self.m.state()["coin_seen"], self.m.state()["notice"])
        c = self.rig.coins[0]
        self.rig.arm.ang = kinematics.inverse(Point(c.x, c.y, c.z))         # the person jogs the nozzle onto it
        self.assertEqual(self.do("calibrate_touch")["text"], "calibration saved")
        self.assertAlmostEqual(self.s["tool_offset_mm"][0], sim.CAM_OUT, delta=1.5)
        self.assertAlmostEqual(self.s["tool_offset_mm"][1], sim.CAM_SIDE, delta=1.5)
        self.assertAlmostEqual(self.s["touch_margin_mm"], sim.CAM_UP, delta=1.5)
        self.do("start")
        self.until(lambda: not self.m.busy)
        self.assertEqual(self.m.state()["totals"], {"EUR": "2"})

    def test_calibration_touching_the_wrong_place_is_not_saved(self):
        self.make(calibrated=False)
        self.do("calibrate_look")
        self.until(lambda: not self.m.busy)
        self.rig.arm.ang = kinematics.inverse(Point(300, 110, 60))
        self.assertTrue(self.do("calibrate_touch")["bad"])
        self.assertIsNone(self.s["tool_offset_mm"])

    def test_calibration_needs_exactly_one_coin(self):
        self.make(("EUR:2", "RUB:5"), calibrated=False)
        self.do("calibrate_look")
        self.until(lambda: not self.m.busy)
        self.assertIn("exactly one", self.m.state()["notice"]["text"])

    def test_teaching_the_drop_place(self):
        self.make()
        self.s["drop_mm"] = None
        self.assertFalse(self.m.state()["drop_taught"])
        self.assertIn("drop place", self.do("start")["text"])
        self.assertIn("drop place", self.do("go_drop")["text"])
        self.rig.arm.ang = kinematics.inverse(Point(300, 60, 60))
        self.assertIn("too near", self.do("save_drop")["text"])
        self.rig.arm.ang = kinematics.inverse(Point(200, 250, 120))
        self.assertFalse(self.do("save_drop")["bad"])
        self.assertEqual((self.s["drop_mm"], self.m.state()["drop_taught"]), ([200.0, 250.0, 120.0], True))
        self.rig.arm.ang = kinematics.inverse(Point(200, -250, 120))
        self.do("save_drop", reject=True)
        self.assertEqual((self.s["drop_mm"][1], self.s["reject_mm"][1]), (250.0, -250.0))
        self.do("go_drop")
        self.until(lambda: not self.m.busy)
        self.assertAlmostEqual(self.rig.arm.tip().y, 250, delta=1)

    def test_value_in_euro(self):
        self.make()
        self.m.tally.add("USD:0.25")
        self.m.tally.add("GBP:1:old")
        self.assertEqual(self.m.state()["euro"]["total"], None)
        self.assertFalse(self.do("save_rate", currency="USD", value="1,25")["bad"])
        today = date.today().isoformat()
        s = self.m.state()
        self.assertEqual(s["euro"], {"total": "0.20", "by_currency": {"USD": "0.20"}, "missing": ["GBP"],
                                     "date": today, "old": False})
        self.assertEqual((s["totals"], s["unknown"], len(s["rows"])), ({"GBP": "1", "USD": "0.25"}, 0, 2))

    def test_downloading_can_be_switched_off(self):
        self.make()
        self.assertTrue(self.m.state()["rates_download"])
        self.do("rates_download", on=False)
        self.assertFalse(Settings(self.s.path)["rates_download"])

    def test_counting_does_not_wait_for_a_download(self):
        self.make()
        asked, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)
        self.m.rates.download = lambda allowed: (asked.set(), go.wait(30))
        self.m.watch_rates()
        self.assertTrue(asked.wait(5))
        self.do("start")
        self.until(lambda: not self.m.busy)
        self.assertEqual(self.m.state()["totals"], {"EUR": "2"})

    # --- the event log ------------------------------------------------------
    def log(self, *only):
        self.assertTrue(self.m.events.flush())
        rows = read(self.m.events.folder, date.today().isoformat(), limit=10000)[0][::-1]
        return [r for r in rows if not only or r["code"] in only]

    def test_a_count_in_the_log(self):
        self.make(("EUR:2", "RUB:5"), speed=0.05)
        self.m.recogniser.only = {"EUR:2"}
        self.m.recogniser.fail = [Offline("recognition service busy")]
        self.rig.gripper.fail = 1
        self.do("start")
        while self.m.busy:
            self.m.state()
            time.sleep(0.01)
        self.m.state()
        rows = self.log()
        codes = [r["code"] for r in rows]
        self.assertEqual(codes[:4], ["program_start", "camera_on", "op_start", "job_start"][:4] if codes[1] == "camera_on" else
                         ["program_start", "op_start", "job_start", codes[3]])
        for code, n in (("coin_seen", 3), ("coin_lost", 1), ("coin_picked", 2), ("coin_down", 2), ("recognise_failed", 1),
                        ("job_done", 1), ("pump_on", 3), ("pump_off", 3)):
            self.assertEqual(codes.count(code), n, (code, codes))
        good = self.log("recognised")[-1]
        self.assertEqual([good["v"][k] for k in ("currency", "value", "confidence")], ["EUR", "2", 95])
        self.assertIn("seconds", good["v"])
        self.assertEqual({r["v"]["what"] for r in self.log("coin_down")}, {"EUR 2", "not recognised"})
        self.assertEqual(self.log("job_done")[0]["v"]["coins"], 2)

    def test_needing_help_is_an_alarm_until_somebody_comes(self):
        self.make()
        self.rig.gripper.fail = 3
        self.do("start")
        self.until(lambda: self.m.job.waiting)
        self.assertEqual([(a["code"], a["active"]) for a in self.m.state()["events"]["alarms"]], [("needs_help", True)])
        self.do("ack_alarms")
        self.assertEqual([(a["code"], a["acked"]) for a in self.m.state()["events"]["alarms"]], [("needs_help", True)])
        self.do("resume")
        self.until(lambda: not self.m.busy)
        self.assertEqual(self.m.state()["events"]["alarms"], [])
        self.assertEqual([r["alarm"] for r in self.log("needs_help")], ["raised", "acknowledged", "cleared"])

    def test_what_the_person_does_is_in_the_log(self):
        self.make(homed=False, speed=0.1)
        self.do("home")
        self.until(lambda: not self.m.busy)
        self.do("save_rate", currency="USD", value="1,25")
        self.do("save_rate", currency="USD", value="1.5")
        self.do("rates_download", on=False)
        self.do("rates_download", on=False)                     # no change, no event
        self.m.tally.add("EUR:2")
        self.do("new_count")
        self.rig.arm.ang = kinematics.inverse(Point(200, 250, 120))
        self.do("save_drop")
        for _ in range(5):
            self.do("calibrate_touch")
        self.do("stop")
        self.do("system", what="reboot")
        rows = self.log()
        self.assertEqual([r["code"] for r in rows if r["code"] != "camera_on"], [
            "program_start", "op_home", "homing_start", "homing_done", "rate_typed", "rate_typed", "setting", "op_new_count",
            "count_cleared", "op_save_drop", "setting", *["op_calibrate_touch", "refused"][:2],
            *["op_calibrate_touch"] * 4, "op_stop", "op_reboot"])
        self.assertEqual([(r["v"]["old"], r["v"]["new"]) for r in rows if r["code"] in ("rate_typed", "setting")],
                         [(None, "1.25"), ("1.25", "1.5"), (True, False), (list(sim.DROP), [200.0, 250.0, 120.0])])
        self.assertEqual(self.log("count_cleared")[0]["v"], {"coins": 1, "unknown": 0, "totals": {"EUR": "2"}})
        self.m.close()
        self.assertEqual(read(self.m.events.folder, date.today().isoformat(), limit=2)[0][1]["times"], 4)

    def test_homing_that_fails_or_is_stopped(self):
        self.make(homed=False, speed=0.3)
        home, self.rig.arm.home = self.rig.arm.home, unittest.mock.Mock(side_effect=RuntimeError("home switch Y does not read stably"))
        for _ in range(2):
            self.do("home")
            self.until(lambda: not self.m.busy)
        self.assertEqual([a["code"] for a in self.m.state()["events"]["alarms"]], ["homing_failed"])
        self.rig.arm.home = home
        self.do("home")
        self.until(lambda: self.rig.arm.moving)
        self.do("stop")
        self.until(lambda: not self.m.busy)
        self.assertEqual([r.get("alarm") for r in self.log("homing_failed")], ["raised", "cleared"] * 2)
        self.assertEqual(len(self.log("homing_stopped")), 1)

    def test_a_log_that_cannot_be_written_stops_nothing(self):
        self.make()
        self.m.events.flush()
        shutil.rmtree(self.m.events.folder)
        with open(self.m.events.folder, "w") as f:
            f.write("")
        self.do("start")
        self.until(lambda: not self.m.busy)
        self.assertEqual((self.m.state()["totals"], self.m.state()["events"]["ok"]), ({"EUR": "2"}, False))

    def test_the_key_never_gets_into_the_log(self):
        key = "sk-abcdef0123456789abcdef0123456789"
        self.make()
        self.m.recogniser.fail = [Offline(f"bad header Bearer {key}")]
        with unittest.mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": key}):
            self.do("start")
            self.until(lambda: not self.m.busy)
            self.do("save_rate", currency=key, value=key)
            self.do("fly", key=key)
        self.assertEqual(len(self.log("recognise_failed")), 1)
        for name in os.listdir(self.m.events.folder):
            with open(os.path.join(self.m.events.folder, name)) as f:
                raw = f.read()
            self.assertNotIn(key[3:], raw)
            self.assertNotIn("/9j/", raw)

    def test_losing_the_screen_ends_the_job(self):
        self.make(speed=0.1)
        here, there = mp.Pipe()
        th = threading.Thread(target=mod.serve, args=(there, self.m), daemon=True)
        th.start()
        here.send({"do": "start"})
        self.until(lambda: self.m.job.running)
        self.assertIn("state", here.recv())
        here.close()
        th.join(15)
        self.assertEqual((th.is_alive(), self.m.job.running), (False, False))

    def test_a_frozen_screen_pauses_the_job(self):
        self.make(("EUR:2", "RUB:5"), speed=0.1)
        old, mod.QUIET_S = mod.QUIET_S, 0.5
        self.addCleanup(setattr, mod, "QUIET_S", old)
        here, there = mp.Pipe()
        threading.Thread(target=mod.serve, args=(there, self.m), daemon=True).start()
        here.send({"do": "start"})
        self.until(lambda: self.m.job.waiting, 30)
        here.close()


if __name__ == "__main__":
    unittest.main()
