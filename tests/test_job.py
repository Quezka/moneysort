"""The whole cycle on the simulated machine."""
import json
import os
import tempfile
import threading
import time
import unittest
from collections import Counter
from decimal import Decimal

try:
    from moneysort import sim
    from moneysort.job import CoinJob
    from moneysort.recognise import Offline, Refused
    from moneysort.settings import Settings
    from moneysort.tally import Tally
except ImportError:
    sim = None


@unittest.skipIf(sim is None, "OpenCV not installed")
class JobTest(unittest.TestCase):
    def make(self, keys, only=None, **kw):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        s = Settings(os.path.join(d.name, "s.json"))
        s["settle_s"], s["grip_s"] = 0.0, 0.03
        s["tool_offset_mm"], s["touch_margin_mm"] = [sim.CAM_OUT, sim.CAM_SIDE], sim.CAM_UP
        s["drop_mm"], self.set = list(sim.DROP), s
        self.rig = sim.rig(keys, **kw)
        self.tally = Tally(os.path.join(d.name, "t.jsonl"))
        self.rec = sim.SimRecogniser(only=only)
        self.job = CoinJob(self.rig, s, self.tally, self.rec, os.path.join(d.name, "photos"))
        self.addCleanup(self.finish)
        return self.job

    def finish(self):
        self.job.stop()
        self.job.join(10)

    def counts(self):
        return {f"{r['currency']}:{Decimal(r['amount']).normalize():f}": r["count"] for r in self.tally.rows()}

    def until(self, what, timeout=20):
        t0 = time.monotonic()
        while not what():
            self.assertLess(time.monotonic() - t0, timeout, f"phase {self.job.phase}: {self.job.message}")
            time.sleep(0.01)

    def run_all(self):
        self.job.start()
        self.job.join(40)
        self.assertFalse(self.job.running)

    def test_moves_every_coin_to_one_place_and_counts_it(self):
        keys = ("EUR:2", "USD:0.25", "RUB:5", "USD:0.01", "EUR:2")
        self.make(keys)
        self.run_all()
        self.assertEqual((self.job.message, self.counts()), ("done", dict(Counter(keys))))
        self.assertEqual(self.rig.coins, [])
        self.assertEqual({(round(p.x), round(p.y)) for _, p in self.rig.gripper.dropped}, {(262, 262)})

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
        self.rec.fail = [Offline("no network")] * 6       # two questions, three times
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

    def test_unknown_coins_are_counted_apart_not_guessed(self):
        self.make(("EUR:2", "USD:0.01"), only={"EUR:2"})
        self.run_all()
        self.assertEqual((self.counts(), self.tally.unknown), ({"EUR:2": 1}, 1))
        self.assertEqual({round(p.x) for _, p in self.rig.gripper.dropped}, {262})      # with the others
        with open(self.tally.path) as f:
            photo = next(e["photo"] for e in map(json.loads, f) if e["ev"] == "unknown")
        self.assertTrue(os.path.getsize(os.path.join(self.dir, "photos", photo)))

    def test_unknown_coins_go_to_their_own_place_if_taught(self):
        self.make(("EUR:2", "USD:0.01"), only={"EUR:2"})
        self.set["reject_mm"] = [262.0, -262.0, 120.0]
        self.run_all()
        self.assertEqual({k: round(p.y) for k, p in self.rig.gripper.dropped}, {"EUR:2": 262, "USD:0.01": -262})

    def test_a_high_pile_is_worked_from_the_top_down(self):
        self.make(())
        keys = ("EUR:2", "USD:0.25", "RUB:5", "USD:0.01")
        tops = (0.0, 25.0, 50.0, 90.0)                         # the top one is out of the depth's range from the usual height
        self.rig.coins += [sim.SimCoin(k, 312, 34 * i - 50, z) for i, (k, z) in enumerate(zip(keys, tops))]
        self.run_all()
        self.assertEqual((self.job.message, self.counts()), ("done", dict(Counter(keys))))
        self.assertEqual([k for k, _ in self.rig.gripper.dropped], list(reversed(keys)))

    def test_equal_coins_on_top_of_each_other(self):
        self.make(())
        self.rig.coins += [sim.SimCoin("EUR:2", 312, y, z) for y, z in ((0, -8), (6, -6), (-5, -4))]
        self.run_all()
        self.assertEqual((self.job.message, self.counts()), ("done", {"EUR:2": 3}))

    def test_a_coin_pushed_aside_is_not_counted_twice(self):
        self.make(("RUB:5",))
        self.rig.gripper.nudge = 14
        self.run_all()
        self.assertEqual((self.job.message, self.counts(), len(self.rig.gripper.dropped)), ("done", {"RUB:5": 1}, 1))

    def test_two_coins_lifted_together_are_put_back_and_done_one_by_one(self):
        self.make(())
        self.rig.coins += [sim.SimCoin("EUR:2", 312, 0, -5.0), sim.SimCoin("RUB:5", 312, 0, -7.5)]
        self.rig.gripper.double = 1
        self.run_all()
        self.assertEqual((self.job.message, self.counts()), ("done", {"EUR:2": 1, "RUB:5": 1}))

    def test_a_hole_under_the_coin_only_costs_a_second_try(self):
        for height, asked in ((6.0, 4), (30.0, 2)):            # two questions a time; a deep one is no coin
            self.make(())
            self.rig.coins.append(sim.SimCoin("EUR:2", 312, 0, sim.TABLE_Z + height))
            self.run_all()
            self.assertEqual((self.job.message, self.counts(), len(self.rec.asked)), ("done", {"EUR:2": 1}, asked))

    def test_a_missed_coin_waits_while_another_is_as_high(self):
        self.make(("RUB:5", "EUR:2"))
        self.rig.gripper.fail = 1
        self.run_all()
        self.assertEqual([k for k, _ in self.rig.gripper.dropped], ["EUR:2", "RUB:5"])

    def test_something_without_a_distance_is_reported(self):
        self.make(())
        coin = {"px": 320, "py": 240, "r": 30, "depth_ok": False, "depth_m": 0.0, "depth_raw": 0.0}
        self.rig.camera.detect = lambda **p: ([coin], None)
        self.run_all()
        self.assertIn("cannot measure", self.job.message)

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
        self.set["drop_mm"] = None
        self.run_all()
        self.assertEqual((self.counts(), len(self.rig.coins)), (dict(Counter(keys)), 3))

    def test_will_not_start_without_a_drop_place(self):
        self.make(("EUR:2",))
        self.set["drop_mm"] = None
        with self.assertRaisesRegex(RuntimeError, "drop place"):
            self.job.start()

    def test_will_not_start_when_not_ready(self):
        self.make(("EUR:2",), homed=False)
        with self.assertRaisesRegex(RuntimeError, "home"):
            self.job.start()
        self.rig.arm.disable()
        with self.assertRaisesRegex(RuntimeError, "motors"):
            self.job.start()


if __name__ == "__main__":
    unittest.main()
