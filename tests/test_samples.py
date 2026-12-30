"""moneysort/samples.py with drawn coins: no camera, no photos of the user needed."""
import json
import os
import tempfile
import unittest

try:
    import cv2
    import numpy as np

    from moneysort import samples
except ImportError:
    cv2 = None

SIZE = 320
R = 130                         # radius of a drawn coin in its close-up, px
YELLOW, SILVER, COPPER = (70, 170, 190), (165, 165, 165), (60, 100, 180)


def coin(seed, angle=0.0, face=SILVER, ring=None):
    """A coin with its own random relief, turned by `angle`, on a light table."""
    rng = np.random.default_rng(seed)
    img = np.full((SIZE, SIZE, 3), 215, np.uint8)
    mid = (SIZE // 2, SIZE // 2)
    cv2.circle(img, mid, R, ring or face, -1, cv2.LINE_AA)
    cv2.circle(img, mid, int(R * 0.7), face, -1, cv2.LINE_AA)
    relief = np.zeros((SIZE, SIZE), np.float32)
    for _ in range(28):
        a, b = rng.uniform(0, 2 * np.pi, 2)
        p, q = ((int(SIZE / 2 + R * 0.8 * np.sqrt(rng.uniform()) * np.cos(t)),
                 int(SIZE / 2 + R * 0.8 * np.sqrt(rng.uniform()) * np.sin(t))) for t in (a, b))
        cv2.line(relief, p, q, float(rng.choice((-45, 45))), int(rng.integers(3, 8)), cv2.LINE_AA)
    disc = np.zeros((SIZE, SIZE), np.uint8)
    cv2.circle(disc, mid, R - 8, 1, -1)
    img = np.clip(img + (relief * disc)[..., None], 0, 255).astype(np.uint8)
    turn = cv2.getRotationMatrix2D((SIZE / 2, SIZE / 2), angle, 1)
    img = cv2.warpAffine(img, turn, (SIZE, SIZE), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    img = cv2.GaussianBlur(img, (0, 0), 1.2)
    noise = np.random.default_rng(seed * 1000 + int(angle)).normal(0, 3, img.shape)
    return np.clip(img + noise, 0, 255).astype(np.uint8)


@unittest.skipIf(cv2 is None, "needs OpenCV and numpy")
class SamplesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = os.path.join(tmp.name, "samples")

    def two_coins(self):
        s = samples.Samples(self.folder)
        s.add(coin(1), "PLN", "1", mm=23.0, side="value")
        s.add(coin(2), "RUB", "2.00", mm=23.0)
        return s

    def test_finds_the_circle(self):
        x, y, r = samples.find_coin(coin(1, face=YELLOW, ring=SILVER))
        self.assertAlmostEqual(x, SIZE / 2, delta=4)
        self.assertAlmostEqual(y, SIZE / 2, delta=4)
        self.assertAlmostEqual(r, R, delta=5)       # the outer circle, not the inner disc

    def test_turned_coin_is_known(self):
        s = self.two_coins()
        for angle in (0, 37, 90, 163, 251, 322):
            with self.subTest(angle=angle):
                m = s.match(coin(1, angle), mm=23.2)
                self.assertIsNotNone(m)
                self.assertEqual(m.label, samples.Label("PLN", "1", True))
                self.assertGreater(m.margin, samples.MIN_MARGIN)
        self.assertEqual(s.match(coin(2, 111)).label, ("RUB", "2", True))

    def test_unknown_coin_is_nothing(self):
        s = self.two_coins()
        for seed in range(10, 20):
            self.assertIsNone(s.match(coin(seed, seed * 17)), seed)

    def test_one_label_only_still_says_nothing_to_another_coin(self):
        s = samples.Samples(self.folder)
        s.add(coin(1), "PLN", "1")
        self.assertIsNotNone(s.match(coin(1, 45)))
        self.assertIsNone(s.match(coin(7)))

    def test_same_picture_under_two_labels_is_nothing(self):
        s = samples.Samples(self.folder)
        s.add(coin(1), "PLN", "1")
        s.add(coin(1), "PLN", "2")
        self.assertIsNone(s.match(coin(1, 20)))

    def test_nothing_enrolled_or_no_coin(self):
        s = samples.Samples(self.folder)
        self.assertIsNone(s.match(coin(1)))
        s.add(coin(1), "PLN", "1")
        self.assertIsNone(s.match(np.full((SIZE, SIZE, 3), 200, np.uint8)))

    def test_diameter_rejects(self):
        s = self.two_coins()
        self.assertIsNone(s.match(coin(1, 30), mm=17.0))
        self.assertIsNotNone(s.match(coin(1, 30), mm=None))

    def test_two_metals_reject(self):
        s = samples.Samples(self.folder)
        s.add(coin(1, face=YELLOW, ring=SILVER), "PLN", "5")
        self.assertIsNotNone(s.match(coin(1, 80, face=YELLOW, ring=SILVER)))
        self.assertIsNone(s.match(coin(1, 80)))                                 # one metal
        self.assertIsNone(s.match(coin(1, 80, face=SILVER, ring=YELLOW)))       # the other way round

    def test_margin_counts_labels_that_were_rejected(self):
        s = samples.Samples(self.folder)
        s.add(coin(1), "PLN", "1", mm=23.0)
        s.add(coin(1), "RUB", "25", mm=27.0)        # looks the same, other size: the size alone must not decide
        self.assertEqual([x.label.currency for _, x in s.ranking(coin(1, 10), mm=23.0)], ["PLN"])
        self.assertIsNone(s.match(coin(1, 10), mm=23.0))

    def test_saved_and_read_again(self):
        first = self.two_coins().match(coin(1, 57))
        names = sorted(os.listdir(self.folder))
        self.assertEqual([os.path.splitext(n)[1] for n in names], [".jpg", ".json"] * 2)
        again = samples.Samples(self.folder)
        self.assertEqual((len(again), again.broken), (2, []))
        self.assertEqual({(x.label, x.side, x.mm) for x in again.samples},
                         {(("PLN", "1", True), "value", 23.0), (("RUB", "2", True), "", 23.0)})
        self.assertAlmostEqual(again.match(coin(1, 57)).score, first.score, places=5)

    def test_withdrawn_coin_keeps_its_mark(self):
        samples.Samples(self.folder).add(coin(3), "ITL", "500", in_use=False)
        self.assertFalse(samples.Samples(self.folder).match(coin(3, 100)).label.in_use)

    def test_broken_files_do_not_stop_the_rest(self):
        self.two_coins()
        good = {"currency": "EUR", "value": "1", "in_use": True, "circle": [160, 160, 130]}
        bad = {"a-notjson": "{", "b-nopicture": json.dumps(good),
               "c-value": json.dumps(dict(good, value="x")), "d-circle": json.dumps(dict(good, circle=[1])),
               "e-truncated": json.dumps(good)}
        for name, text in bad.items():
            with open(os.path.join(self.folder, name + ".json"), "w") as f:
                f.write(text)
            if name != "b-nopicture":
                with open(os.path.join(self.folder, name + ".jpg"), "wb") as f:
                    f.write(cv2.imencode(".jpg", coin(4))[1].tobytes() if name != "e-truncated" else b"\xff\xd8no")
        with open(os.path.join(self.folder, "f-half.json.tmp"), "w") as f:
            f.write("{")
        s = samples.Samples(self.folder)
        self.assertEqual(len(s), 2)
        self.assertEqual(sorted(n for n, _ in s.broken), sorted(n + ".json" for n in bad))
        self.assertIsNotNone(s.match(coin(1, 12)))

    def test_add_refuses_nonsense_and_writes_nothing(self):
        s = samples.Samples(self.folder)
        for args in ((coin(1), "", "1"), (coin(1), "EUR", "0"), (coin(1), "EUR", "NaN"),
                     (np.full((SIZE, SIZE, 3), 200, np.uint8), "EUR", "1")):
            with self.assertRaises(ValueError):
                s.add(*args)
        self.assertEqual(os.listdir(self.folder), [])

    def test_remove(self):
        s = self.two_coins()
        self.assertTrue(s.remove(s.samples[0].name))
        self.assertFalse(s.remove("no such"))
        self.assertIsNone(s.match(coin(1, 5)))
        self.assertEqual(len(samples.Samples(self.folder)), 1)

    def test_large_close_up_is_stored_smaller(self):
        s = samples.Samples(self.folder)
        big = cv2.resize(coin(1), (900, 900))
        s.add(big, "PLN", "1")
        stored = cv2.imread(os.path.join(self.folder, s.samples[0].name + ".jpg"))
        self.assertEqual(stored.shape[0], samples.STORE_PX)
        self.assertIsNotNone(s.match(coin(1, 70)))


@unittest.skipIf(cv2 is None, "needs OpenCV and numpy")
class CandidatesTest(unittest.TestCase):
    def test_metals_seen(self):
        self.assertEqual(samples.metal_seen(coin(1, face=YELLOW, ring=SILVER)), "bimetal, yellow centre")
        self.assertEqual(samples.metal_seen(coin(1, face=SILVER, ring=YELLOW)), "bimetal, silver centre")
        self.assertEqual(samples.metal_seen(coin(1, face=COPPER)), "copper")
        self.assertEqual(samples.metal_seen(coin(1)), "silver")

    def test_size_and_metals(self):
        def found(*args, **kw):
            return [(c.currency, c.value) for c in samples.candidates(*args, **kw)]

        two = found(23.2, "bimetal, yellow centre")
        self.assertIn(("PLN", "5"), two)
        self.assertNotIn(("PLN", "1"), two)         # 23 mm but one metal
        self.assertIn(("PLN", "1"), found(23.2, "silver"))
        self.assertIn(("EUR", "0.01"), found(16.4, "copper"))
        self.assertNotIn(("EUR", "0.01"), found(16.4, "silver"))
        self.assertEqual(found(23.2, "bimetal", currencies=("PLN",)), [("PLN", "5"), ("PLN", "2")])    # 24 and 21.5 mm
        self.assertIn(("EUR", "0.2"), found(22.3, "silver"))        # spelled as in Label; yellow passes as "silver"
        self.assertEqual(found(60.0), [])

    def test_nearest_first(self):
        gaps = [abs(23.2 - c.mm) for c in samples.candidates(23.2)]
        self.assertEqual(gaps, sorted(gaps))


if __name__ == "__main__":
    unittest.main()
