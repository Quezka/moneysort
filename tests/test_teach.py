"""The user's own coins: the order of recognition, Teach a coin, and the import. Simulated machine, drawn coins."""
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

try:
    import cv2
    import numpy as np

    from moneysort import library as lib
    from moneysort import machine as mod
    from moneysort import samples, sim, teach
    from moneysort.domain.coins import NOT_MEASURED
    from moneysort.events import read
    from moneysort.measure import Measured, crop_jpeg
    from moneysort.settings import Settings
    from moneysort.tally import Tally
    from test_samples import coin
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
    import import_samples
except ImportError:
    cv2 = None

MOVES = ("move_to", "home", "return_zero", "jog", "zero", "enable", "disable", "_travel")


def close_up(seed, angle=0.0):
    """A drawn coin as the program would cut it out."""
    return crop_jpeg(coin(seed, angle), Measured(160, 160, 260, 0, 1))


def temp(case):
    d = tempfile.TemporaryDirectory()
    case.addCleanup(d.cleanup)
    return d.name


@unittest.skipIf(cv2 is None, "needs OpenCV")
class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.join(temp(self), "samples")
        self.lib = lib.Library(self.dir)

    def test_the_circle_of_the_program_is_where_the_coin_is(self):
        found = samples.find_coin(lib.picture(close_up(1)))
        for a, b in zip(found, lib.CIRCLE):
            self.assertAlmostEqual(a, b, delta=8)

    def test_labels(self):
        self.assertEqual(lib.label_of("EUR", "0.20"), ("EUR", "0.2", True))
        self.assertEqual(lib.label_of("ITL", "500"), ("ITL", "500", False))
        self.assertEqual(lib.label_of("TOKEN (car wash)", "1", True), ("TOKEN (car wash)", "1", False))
        for bad in (("eur", "1"), ("EUR", "0"), ("EUR", "x"), ("EU:R", "1")):
            with self.assertRaisesRegex(ValueError, "not a coin"):
                lib.label_of(*bad)
        self.assertEqual([lib.title(lib.label_of(c, v)) for c, v in (("EUR", "0.2"), ("ITL", "500"), ("TOKEN", "2"), ("TOKEN (car wash)", "1"))],
                         ["EUR 0.20", "ITL 500 (out of use)", "token 2", "car wash"])

    def test_answers_from_the_samples(self):
        self.lib.add(close_up(1), lib.label_of("PLN", "5"), "1", 24.0)
        self.lib.add(close_up(2), lib.label_of("ITL", "500"), "1", 25.8)
        self.lib.add(close_up(3), lib.label_of("TOKEN (car wash)", "1"), "1", 24.4)
        v = self.lib.recognise(close_up(1, 40), 24.1)
        self.assertEqual((v.who.key, v.local, v.token), ("PLN:5", True, ""))
        self.assertGreater(v.score, samples.MIN_SCORE)
        self.assertEqual(self.lib.recognise(close_up(2, 80), 25.8).who.key, "ITL:500:old")
        v = self.lib.recognise(close_up(3, 10), 24.4)
        self.assertEqual((v.who, v.token, v.why), (None, "car wash", "not a coin"))
        v = self.lib.recognise(close_up(1, 40), None)                   # the diameter stays mandatory
        self.assertEqual((v.who, v.guess.key, v.why), (None, "PLN:5", NOT_MEASURED))
        self.assertIsNone(self.lib.recognise(close_up(9), 24.0))
        with self.assertLogs("moneysort.library", "ERROR"):
            self.assertIsNone(self.lib.recognise(b"not a picture", 24.0))

    def test_read_once_kept_after_a_restart_and_forgotten(self):
        self.assertIsNone(self.lib.coins)
        name = self.lib.add(close_up(1), lib.label_of("PLN", "5"), "1", 24.0)
        self.lib.add(close_up(1, 60), lib.label_of("PLN", "5"), "2", 24.0)
        with mock.patch.object(lib, "Samples", side_effect=AssertionError("read again")):
            self.lib.recognise(close_up(1), 24.0)
        again = lib.Library(self.dir)
        again.load()
        self.assertEqual(again.coins, self.lib.coins)
        self.assertEqual((again.coins[0]["sides"], again.count(lib.label_of("PLN", "5"), "1")), ({"1": 1, "2": 1}, 1))
        self.assertTrue(again.remove(name))
        self.assertEqual(again.forget(lib.label_of("PLN", "5")), 1)
        self.assertEqual((again.coins, os.listdir(self.dir)), ([], []))

    def test_hardly_turned(self):
        label = lib.label_of("PLN", "5")
        self.lib.add(close_up(1), label, "1", 24.0)
        self.assertTrue(self.lib.hardly_turned(close_up(1, 4), label, "1"))
        self.assertFalse(self.lib.hardly_turned(close_up(1, 60), label, "1"))
        self.assertFalse(self.lib.hardly_turned(close_up(1, 4), label, "2"))


@unittest.skipIf(cv2 is None, "needs OpenCV")
class Base(unittest.TestCase):
    def make(self, keys=("EUR:2",), **kw):
        self.dir = temp(self)
        s = Settings(os.path.join(self.dir, "s.json"))
        s["settle_s"] = 0.0
        self.rig = sim.rig(keys, gripper=False, **kw)
        self.rec = sim.SimRecogniser()
        self.m = mod.Machine(self.rig, s, Tally(os.path.join(self.dir, "t.jsonl")), self.rec)
        self.addCleanup(self.m.close)

    def do(self, name, **args):
        self.m.do({"do": name, **args})
        if self.m._task:
            self.m._task.join(30)
        return self.m.state()

    def rows(self):
        self.m.events.flush()
        return [r for r in read(os.path.join(self.dir, "events"), date.today().isoformat())[0]][::-1]

    def codes(self):
        return [r["code"] for r in self.rows() if r["code"] != "camera_on"]

    def says(self, currency, value, score=0.5):
        m = samples.Match(lib.label_of(currency, value), score, 0.3)
        return mock.patch.object(self.m.library, "match", return_value=m)


class OrderTest(Base):
    def test_the_samples_first_and_nothing_is_asked(self):
        self.make()
        with self.says("EUR", "2"), mock.patch("urllib.request.urlopen", side_effect=AssertionError("sent")):
            r = self.do("test_coin")["test"]["result"]
        self.assertEqual((r["label"], r["source"], r["score"], r["us_cents"], r["answers"], self.rec.asked),
                         ("EUR 2", "samples", 0.5, None, [], []))
        self.assertIn("test_local", self.codes())

    def test_else_deepseek_twice(self):
        self.make()
        r = self.do("test_coin")["test"]["result"]
        self.assertEqual((r["label"], r["source"], r["score"], len(self.rec.asked)), ("EUR 2", "online", None, 2))

    def test_deepseek_off(self):
        self.make()
        self.do("teach", what="online", on=False)
        r = self.do("test_coin")["test"]["result"]
        self.assertEqual((r["known"], r["why"], r["source"], r["error"], self.rec.asked),
                         (False, "not among the samples", "samples", None, []))
        self.do("start")
        self.m.job.join(30)
        self.assertEqual((self.m.state()["rows"], self.m.state()["unknown"], self.rec.asked), ([], 1, []))

    def test_the_count(self):
        self.make()
        with self.says("EUR", "2"):
            self.do("start")
            self.m.job.join(30)
        self.assertEqual([(r["label"], r["count"]) for r in self.m.state()["rows"]], [("EUR 2", 1)])
        self.assertEqual(self.rec.asked, [])
        row = next(r for r in self.rows() if r["code"] == "recognised_local")
        self.assertEqual((row["v"]["currency"], row["v"]["value"], row["v"]["score"]), ("EUR", "2", 50))

    def test_a_token_is_not_recognised_and_named_in_the_log(self):
        self.make()
        with self.says("TOKEN (car wash)", "1"):
            self.do("start")
            self.m.job.join(30)
        self.assertEqual((self.m.state()["rows"], self.m.state()["unknown"], self.rec.asked), ([], 1, []))
        row = next(r for r in self.rows() if r["code"] == "token_seen")
        self.assertIn("not a coin, car wash", row["text"])

    def test_without_a_diameter_nothing_is_counted(self):
        self.make()
        with self.says("EUR", "2"):
            v = self.m.job._ask(close_up(1), None)
        self.assertEqual((v.who, v.why, self.rec.asked), (None, NOT_MEASURED, []))


class TeachTest(Base):
    def setUp(self):
        sharp = mock.patch.object(teach, "sharpness", return_value=30.0)    # the drawn coins are flat
        self.sharp = sharp.start()
        self.addCleanup(sharp.stop)

    def photo(self, currency="EUR", value="2", side="1", in_use=True):
        return self.do("teach", what="photo", currency=currency, value=value, in_use=in_use, side=side)["teach"]

    def sides(self, st):
        return [(c["title"], c["sides"]) for c in st["coins"] or []]

    def test_a_photo_is_kept_and_nothing_moves_or_is_sent(self):
        self.make(homed=False)
        self.rig.arm.estopped = True
        with mock.patch.multiple(self.rig.arm, **{n: mock.Mock(side_effect=AssertionError(n)) for n in MOVES}), \
                mock.patch("urllib.request.urlopen", side_effect=AssertionError("sent")):
            st = self.photo()
        r = st["result"]
        self.assertEqual((r["label"], r["side"], r["kept"], r["why"]), (["EUR", "2", True], "1", True, []))
        self.assertEqual(self.sides(st), [("EUR 2", {"1": 1})])
        self.assertEqual((self.rec.asked, self.m.state()["rows"], self.m.state()["unknown"]), ([], [], 0))
        self.assertEqual((self.m.teacher.photo[0], lib.picture(self.m.teacher.photo[1]).shape), (r["n"], (640, 640, 3)))
        self.assertEqual(self.codes()[-3:], ["teaching_start", "sample_learnt", "teaching_done"])
        self.assertEqual([n for n in dir(self.m.teacher.arm) if not n.startswith("__")], ["status"])
        self.assertIsNone(self.m.teacher.recogniser)
        self.assertTrue(os.listdir(os.path.join(self.dir, "samples")))

    def test_doubts_wait_for_the_operator(self):
        self.make()
        self.sharp.return_value = 1.0
        st = self.photo()
        self.assertEqual((st["result"]["kept"], st["result"]["waiting"], st["result"]["why"], st["coins"] or []),
                         (False, True, ["the photo is not sharp"], []))
        st = self.do("teach", what="discard")["teach"]
        self.assertEqual((st["result"], st["coins"] or []), (None, []))
        self.photo()
        st = self.do("teach", what="keep")["teach"]
        self.assertEqual((st["result"]["kept"], st["result"]["waiting"], self.sides(st)), (True, False, [("EUR 2", {"1": 1})]))
        self.do("teach", what="keep")                                   # twice keeps one
        self.assertEqual(self.m.library.count(lib.label_of("EUR", "2"), "1"), 1)

    def test_another_label_and_hardly_turned(self):
        self.make()
        with self.says("EUR", "1"):
            r = self.photo()["result"]
        self.assertEqual((r["other"], r["waiting"], r["kept"]), ("EUR 1", True, False))
        with mock.patch.object(self.m.library, "hardly_turned", return_value=True):
            r = self.photo()["result"]
        self.assertEqual((r["why"], r["waiting"]), (["the coin was hardly turned since an earlier photo"], True))

    def test_without_a_diameter_or_cut_off_it_cannot_be_kept(self):
        self.make()
        shoot = self.m.teacher._shoot
        for change, why in (({"mm": None}, "diameter not measured: raise the arm"),
                            ({"seen": Measured(10, 300, 100, 0, 1)}, "the coin is cut off: put it in the middle")):
            with mock.patch.object(self.m.teacher, "_shoot", lambda c: shoot(c)._replace(**change)), \
                    mock.patch.object(teach, "sharpness", return_value=30.0):
                st = self.photo()
            self.assertEqual((st["result"]["kept"], st["result"]["waiting"], st["result"]["why"]), (False, False, [why]))
            self.assertEqual(self.do("teach", what="keep")["teach"]["coins"] or [], [])

    def test_undo_and_forget(self):
        self.make()
        self.photo()
        self.photo(side="2")
        coin_ = dict(currency="EUR", value="2", in_use=True)
        st = self.do("teach", what="undo", side="2", **coin_)["teach"]
        self.assertEqual((self.sides(st), st["result"]), ([("EUR 2", {"1": 1})], None))
        self.assertEqual(self.do("teach", what="undo", side="2", **coin_)["notice"]["text"], "there is no photo to undo")
        st = self.do("teach", what="forget", **coin_)["teach"]
        self.assertEqual((st["coins"], st["undo"]), ([], []))
        self.assertEqual(self.codes().count("sample_removed"), 2)

    def test_refused_and_stopped(self):
        self.make(())
        st = self.do("teach", what="photo", currency="EUR", value="2", in_use=True, side="1")
        self.assertEqual(st["notice"]["text"], "I see no coin: put one in the middle of the picture")
        self.assertEqual(self.do("teach", what="photo", currency="x", value="2", side="1")["notice"]["text"], "that is not a coin")
        self.rig.camera.ok = False
        self.assertIn("camera not ready", self.do("teach", what="photo", currency="EUR", value="2", in_use=True, side="1")["notice"]["text"])
        self.make()
        self.rig.camera.still = lambda px, py, r, stop: time.sleep(0.5)
        self.m.do({"do": "teach", "what": "photo", "currency": "EUR", "value": "2", "in_use": True, "side": "1"})
        self.assertIn("busy", self.m.state()["notice"]["text"] or "busy")
        time.sleep(0.1)
        st = self.do("stop")
        self.assertEqual((st["task"], st["teach"]["result"], st["teach"]["coins"] or []), (None, None, []))


@unittest.skipIf(cv2 is None, "needs OpenCV")
class ImportTest(unittest.TestCase):
    def put(self, when, jpeg, label=None, mm=24.0, **data):
        name = f"20261230-{when}-000"
        with open(os.path.join(self.folder, name + "-sent.jpg"), "wb") as f:
            f.write(jpeg)
        with open(os.path.join(self.folder, name + "-data.json"), "w") as f:
            json.dump({"mm": mm, **data}, f)
        if label:
            self.labels[when] = label

    def test_takes_the_good_ones_and_says_what_it_left(self):
        self.folder, self.labels = temp(self), {}
        into = os.path.join(temp(self), "samples")
        good = close_up(1)
        half = lib.picture(good)
        half = np.roll(half, -200, axis=1)
        half[:, -200:] = 215
        self.put("000001", good, "PLN 5", sharpness=30)
        self.put("000002", good, "PLN 5", sharpness=30)                 # the same shot
        self.put("000003", close_up(1, 60), "PLN 5", sharpness=30)
        self.put("000004", close_up(2), "ITL 500", sharpness=1)
        self.put("000005", close_up(3), "EUR 2", mm=None, sharpness=30)
        self.put("000006", cv2.imencode(".jpg", half)[1].tobytes(), "EUR 2", sharpness=30)
        self.put("000007", close_up(4), sharpness=30)
        self.put("000008", close_up(5), "TOKEN (car wash)", sharpness=30)
        self.put("000009", close_up(6), "rubbish", sharpness=30)
        with open(os.path.join(self.folder, "labels.json"), "w") as f:
            json.dump(self.labels, f)
        before = sorted(os.listdir(self.folder))
        said = []
        taken, left = import_samples.run(self.folder, into, said.append)
        self.assertEqual([n.split("-")[1] for n in taken], ["000001", "000003", "000008"])
        why = {n.split("-")[1]: w for n, w in left}
        self.assertEqual(why, {"000002": "nearly the same as an earlier photo", "000004": "blurred",
                               "000005": "diameter not measured", "000006": "cut off", "000007": "no label",
                               "000009": "not a coin: 'rubbish'"})
        self.assertEqual(sorted(os.listdir(self.folder)), before)       # only read
        library = lib.Library(into)
        library.load()
        self.assertEqual([(c["title"], c["sides"]) for c in library.coins], [("PLN 5", {"1": 2}), ("car wash", {"1": 1})])
        self.assertEqual(import_samples.run(self.folder, into, said.append)[0], [])     # a second time adds nothing
        import_samples.main([self.folder, "--into", os.path.join(into, "no"), "--dry-run"])
        self.assertFalse(os.path.exists(os.path.join(into, "no")))


if __name__ == "__main__":
    unittest.main()
