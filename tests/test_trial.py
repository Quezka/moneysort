"""Test a coin, and the move closer to it, on the simulated machine."""
import json
import os
import tempfile
import threading
import time
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

try:
    import cv2
    import numpy as np

    from moneysort import machine as mod
    from moneysort import sim, trial
    from moneysort.domain import circulation, kinematics
    from moneysort.domain.coins import CoinId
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

    def test_without_a_distance_the_answer_is_shown_but_not_counted(self):
        self.make()
        self.lower(140)
        r = self.do("test_coin")["test"]["result"]
        self.assertEqual((r["known"], r["label"], r["guess"], r["why"]),
                         (False, None, r["answers"][0]["label"], "diameter not measured: raise the arm"))
        self.assertEqual((r["mm"], r["distance_mm"], [a["metal"] for a in r["answers"]]), (None, None, ["bimetal, yellow centre"] * 2))
        self.assertEqual(self.codes()[-2], "test_unrecognised")

    def test_only_the_photo(self):
        self.make()
        self.rec.identify = mock.Mock(side_effect=AssertionError("asked"))
        self.m.trial._ask = mock.Mock(side_effect=AssertionError("asked"))
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("sent")) as net:
            r = self.do("photo_coin")["test"]["result"]
            time.sleep(0.1)
        self.assertEqual((net.called, self.rec.identify.called, self.m.trial._ask.called), (False, False, False))
        self.assertEqual((r["asked"], r["answers"], r["known"], r["why"], r["error"], r["us_cents"]), (False, [], False, None, None, None))
        self.assertEqual((r["picture"], r["sharp"]), ([1280, 720], True))
        self.assertAlmostEqual(r["mm"], 25.75, delta=0.8)
        self.assertAlmostEqual(r["nozzle_mm"], self.rig.arm.tip().z, delta=0.1)
        self.assertGreater(r["sharpness"], 1)
        names = sorted(os.listdir(os.path.join(self.dir, "tests")))
        self.assertEqual([n[20:] for n in names], ["data.json", "edges.jpg", "full.jpg", "sent.jpg"])
        with open(os.path.join(self.dir, "tests", names[0])) as f:
            self.assertEqual({k: v for k, v in r.items() if k != "n"}, json.load(f))
        self.assertEqual([c for c in self.codes() if "test" in c or "photo" in c], ["op_photo_coin", "testing_start", "test_photo", "testing_done"])
        self.rig.arm.homed = set()                              # the height means nothing then
        self.assertIsNone(self.do("photo_coin")["test"]["result"]["nozzle_mm"])

    def test_too_near_for_the_depth(self):
        for lens in (190, 150, 110):
            with self.subTest(lens=lens):
                self.make()
                self.lower(lens)
                r = self.do("test_coin")["test"]["result"]
                self.assertEqual((r["mm"], r["distance_mm"], self.rec.asked), (None, None, [None, None]))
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
        for why, fail in (("no recognition key: save it in secrets/deepseek.key", 2), ("recognition service not reachable (URLError)", 6)):
            self.rec.fail = [(Refused if fail == 2 else Offline)(why) for _ in range(fail)]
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
        self.assertEqual([n[20:] for n in names], ["data.json", "edges.jpg", "full.jpg", "sent.jpg"] * 2)
        with open(os.path.join(folder, names[-1]), "rb") as f:
            self.assertEqual(f.read(), self.m.trial.photo[1])
        self.assertEqual(cv2.imread(os.path.join(folder, names[-2])).shape, (720, 1280, 3))
        with open(os.path.join(folder, names[-3]), "rb") as f:
            self.assertEqual(f.read(), self.m.trial.photo[2])
        self.assertEqual(cv2.imread(os.path.join(folder, names[-3])).shape, (640, 640, 3))
        with open(os.path.join(folder, names[-4])) as f:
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


class Says:
    """A recogniser that gives these answers, one after the other: a CoinId, None, or an error to raise."""

    def __init__(self, *answers):
        self.answers, self.last, self.lock = list(answers), threading.local(), threading.Lock()

    def identify(self, jpeg, mm=None):
        self.last.cents = 0.02
        with self.lock:
            a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def says(label, confidence=0.95, in_use=True, metal=None, read="ABC"):
    currency, amount = label.split()
    kind = circulation.COINS.get(currency, {}).get(amount, ((0, "S"),))[0][1][0]
    return CoinId(currency, Decimal(amount), "", confidence, in_use,
                  metal or {"C": "copper", "Y": "yellow", "S": "silver", "B": "bimetal"}[kind], read)


class TwiceTest(Base):
    def ask(self, *answers):
        self.make()
        self.rec = self.m.trial.recogniser = Says(*answers)
        return self.do("test_coin")["test"]["result"]

    def test_the_rules(self):
        for answers, why in (((says("EUR 5", 0.8),) * 2, "no coin in circulation has this value"),
                             ((says("EUR 0.02", 0.99),) * 2, "the diameter does not fit this coin"),      # it is 25.75 mm
                             ((says("EUR 2"), says("EUR 1")), "the two answers differ"),
                             ((says("GBP 2"), says("GBP 2", in_use=False)), "the two answers differ"),
                             ((says("EUR 2"), says("EUR 2", 0.5)), "the answers are not sure"),
                             ((says("EUR 2"), says("EUR 2", metal="silver")), "the metal does not fit this coin"),
                             ((says("EUR 2"), None), "the answers are not sure"), ((None, None), "the answers are not sure")):
            with self.subTest(why=why, answers=answers):
                r = self.ask(*answers)
                self.assertEqual((r["known"], r["label"], r["why"], r["error"]), (False, None, why, None))
                self.assertCountEqual([a and (a["label"], a["confidence"]) for a in r["answers"]],
                                      [a and (a.label, a.confidence) for a in answers])
                self.assertAlmostEqual(r["us_cents"], 0.04)
        r = self.ask(says("EUR 2", 0.95), says("EUR 2", 0.9))
        self.assertEqual((r["label"], r["confidence"], r["why"], len(r["answers"])), ("EUR 2", 0.9, None, 2))
        self.assertEqual(self.ask(*[says("GBP 1", in_use=False)] * 2)["label"], "GBP 1 (out of use)")

    def test_one_failed_question_is_asked_again(self):
        r = self.ask(says("EUR 2"), Offline("busy"), says("EUR 2"))
        self.assertEqual((r["label"], self.rec.answers), ("EUR 2", []))
        r = self.ask(says("EUR 2"), Offline("busy"), says("EUR 1"))
        self.assertEqual((r["known"], r["why"]), (False, "the two answers differ"))
        r = self.ask(says("EUR 2"), *[Offline("busy")] * 3)
        self.assertEqual((r["known"], r["error"], r["answers"]), (False, "busy", []))
        r = self.ask(says("EUR 2"), Refused("no credit"))
        self.assertEqual((r["known"], r["error"]), (False, "no credit"))

    def test_both_at_the_same_time_also_with_many_coins(self):
        self.make()
        together = threading.Barrier(8, timeout=5)              # broken unless 4 coins ask their 2 questions at once
        self.m.job.recogniser = SimpleNamespace(identify=lambda *a: together.wait() and None)
        asked = [self.m.job._pool.submit(self.m.job._ask, b"", None) for _ in range(4)]
        self.assertEqual([f.result(10).who for f in asked], [None] * 4)

    def test_the_count_uses_the_same_rules(self):
        self.make()
        self.m.job.recogniser = Says(says("EUR 5", 0.99), says("EUR 5", 0.99))
        self.do("start", wait=False)
        self.m.job.join(20)
        self.assertEqual((self.m.state()["rows"], self.m.state()["unknown"]), ([], 1))


class NotSharpTest(Base):
    def test_the_refused_picture_is_kept_with_its_figures(self):
        self.make()
        blank = np.full((720, 1280, 3), 90, np.uint8)
        self.rig.camera.still = lambda px, py, r, stop: (blank, 640, 360, 60)
        with self.assertLogs("moneysort.job", "WARNING") as log:
            r = self.do("test_coin")["test"]["result"]
        self.assertIn("expected (640, 360) r 60, found nothing", log.output[0])
        self.assertEqual((r["sharp"], r["not_sharp"], r["label"]), (False, "the edge is not clear", "EUR 2"))
        folder = os.path.join(self.dir, "tests")
        names = sorted(os.listdir(folder))
        self.assertEqual([n[20:] for n in names], ["data.json", "edges.jpg", "full.jpg", "rejected.jpg", "sent.jpg"])
        self.assertEqual(cv2.imread(os.path.join(folder, names[3])).shape, (720, 1280, 3))
        with open(os.path.join(folder, names[0])) as f:
            self.assertEqual(json.load(f)["rejected"], {"picture": [1280, 720], "expected": {"px": 640, "py": 360, "r": 60}, "found": None})
        with mock.patch.object(trial, "KEEP", 1):               # and goes with its test
            self.rig.camera.still = lambda *a: None
            r = self.do("test_coin")["test"]["result"]
        self.assertEqual((r["not_sharp"], r["rejected"]), ("no large picture", None))
        self.assertEqual([n[20:] for n in sorted(os.listdir(folder))], ["data.json", "edges.jpg", "full.jpg", "sent.jpg"])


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
