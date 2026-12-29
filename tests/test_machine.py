"""The machine process on the simulated rig, driven by commands as the screen would."""
import multiprocessing as mp
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

try:
    from moneysort import machine as mod
    from moneysort import sim
    from moneysort.domain import kinematics
    from moneysort.domain.kinematics import Point
    from moneysort.settings import Settings
    from moneysort.tally import Tally
except ImportError:
    sim = None


# The real arm controller and camera class on pretend pins, in a process of its own (it replaces lgpio).
REAL = """
import os, sys, tempfile
from unittest import mock
g = mock.MagicMock(TX_PWM=0, SET_PULL_UP=32)
g.gpiochip_open.return_value = 1
g.gpio_read.return_value = 0
g.tx_busy.return_value = 0
g.tx_room.return_value = 60000
g.tx_pulse.return_value = 1
sys.modules["lgpio"] = g
from moneysort import machine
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

    def test_nonsense_is_refused_and_does_no_harm(self):
        self.make()
        for cmd in ({"do": "fly"}, {"do": None}, {}, [], {"do": "start", "mode": "x"}, {"do": "jog", "out": "far"},
                    {"do": "go_bin", "bin": 9}, {"do": "save_bin", "bin": "1"}):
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

    def test_teaching_a_bin(self):
        self.make()
        self.do("go_bin", bin=3)
        self.until(lambda: not self.m.busy)
        self.do("jog", out=1)
        t = self.rig.arm.tip()
        self.do("save_bin", bin=3)
        self.assertEqual(self.s["bins"]["3"], [round(t.x, 1), round(t.y, 1), round(t.z, 1)])

    def test_bins_keep_their_kind_after_a_restart(self):
        self.make(("USD:0.25", "EUR:2"))
        self.do("start")
        self.until(lambda: not self.m.busy)
        before = self.m.state()["bins"]
        again = mod.Machine(sim.rig(()), self.s, Tally(self.m.tally.path), sim.SimRecogniser())
        self.assertEqual(again.state()["bins"], before)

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
