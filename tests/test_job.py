"""The whole cycle on the simulated machine."""
import os
import tempfile
import threading
import time
import unittest
from collections import Counter

try:
    from moneysort import sim
    from moneysort.domain.bins import Bins
    from moneysort.domain import kinematics
    from moneysort.job import SortJob, default_bin
    from moneysort.recognise import Offline, Refused
    from moneysort.settings import Settings
    from moneysort.tally import Tally
except ImportError:
    sim = None


@unittest.skipIf(sim is None, "OpenCV not installed")
class JobTest(unittest.TestCase):
    def make(self, keys, bins=8, only=None, **kw):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        s = Settings(os.path.join(d.name, "s.json"))
        s["settle_s"], s["grip_s"] = 0.0, 0.03
        s["tool_offset_mm"], s["touch_margin_mm"] = [sim.CAM_OUT, sim.CAM_SIDE], sim.CAM_UP
        self.rig = sim.rig(keys, **kw)
        self.tally = Tally(os.path.join(d.name, "t.jsonl"))
        self.rec = sim.SimRecogniser(only=only)
        self.job = SortJob(self.rig, s, self.tally, Bins(bins), self.rec, os.path.join(d.name, "photos"))
        self.addCleanup(self.finish)
        return self.job

    def finish(self):
        self.job.stop()
        self.job.join(10)

    def counts(self):
        return {r["key"]: r["count"] for r in self.tally.rows()}

    def until(self, what, timeout=20):
        t0 = time.monotonic()
        while not what():
            self.assertLess(time.monotonic() - t0, timeout, f"phase {self.job.phase}: {self.job.message}")
            time.sleep(0.01)

    def run_all(self, mode="sort"):
        self.job.start(mode)
        self.job.join(40)
        self.assertFalse(self.job.running)

    def test_sorts_and_counts_mixed_currencies(self):
        keys = ("EUR:2", "USD:0.25", "RUB:5", "USD:0.01", "EUR:2")
        self.make(keys)
        self.run_all()
        self.assertEqual((self.job.message, self.counts()), ("done", dict(Counter(keys))))
        self.assertEqual(self.rig.coins, [])
        where = {}
        for key, p in self.rig.gripper.dropped:             # one kind, one bin, and the bin the count says
            where.setdefault(key, set()).add((round(p.x), round(p.y)))
        bins = {r["key"]: default_bin(r["bin"]) for r in self.tally.rows()}
        self.assertEqual(where, {k: {(round(b.x), round(b.y))} for k, b in bins.items()})

    def test_stop_during_a_move_counts_nothing(self):
        self.make(("EUR:2",))

        def press_stop():
            if self.job.phase == "dropping":
                self.rig.arm.disable()
                self.job.stop()
        self.rig.arm.on_move = press_stop
        self.job.start()
        self.job.join(10)
        self.assertEqual((self.job.message, self.counts(), self.rig.gripper.gripping), ("stopped", {}, False))

    def test_offline_pauses_with_the_coin_in_hand_then_goes_on(self):
        self.make(("EUR:2",))
        self.rec.fail = [Offline("no network")] * 3
        self.job.start()
        self.until(lambda: self.job.waiting)
        self.assertEqual((self.job.message, self.rig.gripper.held.key, self.counts()), ("no network", "EUR:2", {}))
        self.job.resume()
        self.job.join(20)
        self.assertEqual(self.counts(), {"EUR:2": 1})

    def test_waits_for_new_pictures_after_a_move(self):
        from moneysort.hardware.camera import Camera
        cam = Camera.__new__(Camera)
        cam.count = 7
        self.assertFalse(cam.wait_new(2, 0.05))
        threading.Timer(0.05, lambda: setattr(cam, "count", 9)).start()
        self.assertTrue(cam.wait_new(2, 5))
        self.make(("EUR:2",))
        self.job.cam.wait_new = lambda *a: False           # a camera that has frozen: never act on its old picture
        self.job.start()
        self.until(lambda: self.job.waiting or not self.job.running)
        self.assertIn("no picture", self.job.message)
        self.assertEqual(self.tally.rows(), [])
        self.finish()

    def test_no_credit_pauses(self):
        self.make(("EUR:2",))
        self.rec.fail = [Refused("no credit")]
        self.job.start()
        self.until(lambda: self.job.waiting)
        self.assertEqual(self.job.message, "no credit")

    def test_a_slipped_coin_is_tried_again(self):
        self.make(("RUB:5",))
        self.rig.gripper.fail = 1
        self.run_all()
        self.assertEqual((self.counts(), len(self.rig.gripper.dropped)), ({"RUB:5": 1}, 1))

    def test_three_slips_pause(self):
        self.make(("RUB:5",))
        self.rig.gripper.fail = 3
        self.job.start()
        self.until(lambda: self.job.waiting)
        self.assertIn("not picked up", self.job.message)
        self.assertEqual(self.counts(), {})

    def test_unknown_coins_are_rejected_not_guessed(self):
        self.make(("EUR:2", "USD:0.01"), only={"EUR:2"})
        self.run_all()
        self.assertEqual((self.counts(), self.tally.rejected), ({"EUR:2": 1}, 1))
        p = {k: v for k, v in self.rig.gripper.dropped}["USD:0.01"]
        self.assertAlmostEqual(p.x, default_bin(0).x, delta=1)

    def test_kinds_beyond_the_bins_are_still_counted(self):
        keys = ("EUR:2", "USD:0.25", "USD:0.01")
        self.make(keys, bins=2)
        self.run_all()
        self.assertEqual(self.counts(), dict(Counter(keys)))
        self.assertEqual(sorted(r["bin"] for r in self.tally.rows()), [0, 1, 2])

    def test_pause_waits_between_coins(self):
        self.make(("EUR:2", "RUB:5"))
        self.job.start()
        self.job.pause()
        self.until(lambda: self.job.waiting)
        self.assertFalse(self.rig.gripper.gripping)
        self.job.resume()
        self.job.join(30)
        self.assertEqual(self.counts(), {"EUR:2": 1, "RUB:5": 1})

    def test_count_only_touches_nothing_and_needs_no_pump(self):
        keys = ("EUR:2", "USD:0.25", "USD:0.01")
        self.make(keys, gripper=False)
        with self.assertRaises(RuntimeError):
            self.job.start("sort")
        self.run_all("count")
        self.assertEqual((self.counts(), len(self.rig.coins)), (dict(Counter(keys)), 3))

    def test_will_not_start_when_not_ready(self):
        self.make(("EUR:2",), homed=False)
        with self.assertRaisesRegex(RuntimeError, "home"):
            self.job.start()
        self.rig.arm.disable()
        with self.assertRaisesRegex(RuntimeError, "motors"):
            self.job.start()

    def test_every_default_bin_can_be_reached(self):
        for b in range(9):
            self.assertTrue(kinematics.reachable(default_bin(b)), b)


if __name__ == "__main__":
    unittest.main()
