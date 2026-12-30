import math
import os
import unittest

try:
    import cv2
    import numpy as np
    from moneysort.measure import CROP_PX, balance, crop_jpeg, locate, measure, sharpness
except ImportError:
    cv2 = None


RIM = 0.045     # 1 mm on a 23 mm coin, the error the recogniser is told to expect: the fit may settle on either
                # side of the raised rim, which is about that wide


def draw(size, coins, noise=4):
    """Coins drawn 8x too large, then shrunk: edges land between pixels, as in a photo."""
    k = 8
    img = np.full((size * k, size * k, 3), (90, 120, 150), np.uint8)
    for x, y, r, col in coins:
        c = (round(x * k + k / 2 - .5), round(y * k + k / 2 - .5))
        cv2.circle(img, c, round(r * k), tuple(int(v * .8) for v in col), -1)
        cv2.circle(img, c, round((r - 1.5) * k), col, -1)
        cv2.circle(img, c, round(r * .72 * k), tuple(int(v * .8) for v in col), round(k))
    img = cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA).astype(np.int16)
    img += np.random.default_rng(1).normal(0, noise, img.shape).astype(np.int16)
    return img.clip(0, 255).astype(np.uint8)


@unittest.skipIf(cv2 is None, "OpenCV not installed")
class MeasureTest(unittest.TestCase):
    def test_diameter_from_a_rough_circle(self):
        for r in (20.3, 27.0, 33.6):
            m = measure(draw(140, [(70.4, 68.7, r, (60, 200, 220))]), 72, 67, r * 1.06)
            self.assertAlmostEqual(m.diameter_px / (2 * r), 1, delta=RIM)
            self.assertLess(math.hypot(m.px - 70.4, m.py - 68.7), 0.5)

    def test_a_touching_neighbour_does_not_spoil_it(self):
        img = draw(160, [(70, 80, 28, (70, 190, 215)), (125, 80, 26, (180, 185, 190))])
        self.assertAlmostEqual(measure(img, 71, 80, 28).diameter_px / 56, 1, delta=RIM)

    def test_starting_from_the_inner_disc_of_a_two_colour_coin(self):
        m = measure(draw(140, [(70, 70, 30, (150, 190, 200))]), 70, 70, 30 * .72)
        self.assertAlmostEqual(m.diameter_px / 60, 1, delta=RIM)

    def test_no_coin(self):
        self.assertIsNone(measure(draw(140, []), 70, 70, 25))

    def test_close_up(self):
        img = draw(140, [(70, 70, 25, (60, 200, 220))])
        out = cv2.imdecode(np.frombuffer(crop_jpeg(img, measure(img, 70, 70, 25)), np.uint8), 1)
        self.assertEqual(out.shape, (CROP_PX, CROP_PX, 3))


GOLD, SILVER, COPPER = (60, 190, 215), (185, 190, 190), (60, 100, 185)


@unittest.skipIf(cv2 is None, "OpenCV not installed")
class LocateTest(unittest.TestCase):
    """The coin of a normal picture (400 px) found again in a sharp one, twice as large."""
    HOME = (200, 200, 50, GOLD)

    def find(self, after, before=(), blur=0.0, light=1.0):
        a = draw(400, [self.HOME, *before])
        b = cv2.resize(draw(400, after, noise=1), None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        if blur:
            b = cv2.GaussianBlur(b, (0, 0), blur)
        b = (b * light).clip(0, 255).astype(np.uint8)
        was = measure(a, 200, 200, 50)
        return locate(b, 400.5, 400.5, was.diameter_px, a, was)

    def at(self, found, x, y, r=50):
        self.assertIsNotNone(found.coin, found)
        self.assertLess(math.hypot(found.coin.px - 2 * x, found.coin.py - 2 * y), 6)
        self.assertAlmostEqual(found.coin.diameter_px / 4 / r, 1, delta=0.06)

    def test_out_of_focus_and_badly_exposed(self):
        """What the first real test ran into: measure() alone finds nothing here."""
        for blur, light in ((0, 1), (6, 1), (6, 0.4), (6, 1.35), (4, 0.25)):
            with self.subTest(blur=blur, light=light):
                self.at(self.find([self.HOME], blur=blur, light=light), 200, 200)
        b = cv2.GaussianBlur(cv2.resize(draw(400, [self.HOME], noise=1), None, fx=2, fy=2), (0, 0), 6)
        self.assertIsNone(measure((b * 0.4).astype(np.uint8), 400.5, 400.5, 100))

    def test_a_coin_that_moved_a_little(self):
        for dx, dy in ((12, 0), (-20, 15), (0, 35)):
            self.at(self.find([(200 + dx, 200 + dy, 50, GOLD)]), 200 + dx, 200 + dy)
        side = (305, 200, 50, GOLD)
        self.at(self.find([(175, 200, 50, GOLD), side], [side]), 175, 200)

    def test_a_neighbour_is_not_taken_for_the_coin(self):
        for x, col in ((302, GOLD), (302, SILVER), (260, GOLD)):       # beside it, and half under it
            side = (x, 200, 50, col)
            with self.subTest(x=x, col=col):
                self.at(self.find([side, self.HOME], [side]), 200, 200)
                self.assertIsNone(self.find([side], [side]).coin)       # the coin is gone, the neighbour is where it was
        near = (230, 200, 50, SILVER)
        self.assertEqual(self.find([near]).why, "another coin is there")       # another colour
        self.assertIsNone(self.find([(230, 200, 36, GOLD)]).coin)       # another size
        self.assertIsNone(self.find([(165, 170, 43, GOLD), (240, 235, 43, GOLD)]).coin)     # which of the two?

    def test_the_whole_picture_moved(self):
        side = (305, 200, 50, GOLD)                                     # 38 to the left: now the neighbour is 67 away
        self.at(self.find([(162, 200, 50, GOLD), (267, 200, 50, GOLD)], [side]), 162, 200)

    def test_nothing_there(self):
        found = self.find([])
        self.assertEqual((found.coin, found.why), (None, "the edge is not clear"))
        a = draw(400, [self.HOME])
        self.assertEqual(locate(a, 900, 900, 50, a, measure(a, 200, 200, 50)).why, "the coin is outside it")

    def test_the_real_coin_that_was_refused(self):
        """5 zloty with a lamp from the side: the shadow was measured with it, and the sharp picture came out greenish."""
        normal, still = (cv2.imread(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pictures", f"pln5-{n}.jpg"))
                         for n in ("normal", "still"))
        true = 145.6, 146.5, 56.5
        for start in ((138.6, 137.8, 57.2), (145, 146, 50), (140, 140, 62)):              # the first is what Hough found
            m = measure(normal, *start)
            self.assertLess(math.hypot(m.px - true[0], m.py - true[1]), 1.5, start)
            self.assertAlmostEqual(m.diameter_px / 2, true[2], delta=1)
        for expected in ((212.2, 208.2, 87.7), (219.6, 219.9, 84.7)):                      # as predicted then, and as now
            fixed, factors = balance(still, *expected, normal, m)
            self.assertTrue(factors[0] > 1.1 > 0.95 > factors[1], factors)
            for picture in (still, fixed):
                found = locate(picture, *expected, normal, m)
                self.assertIsNotNone(found.coin, found)
                self.assertLess(math.hypot(found.coin.px - 219.6, found.coin.py - 219.9), 2)

    def test_colours_and_sharpness(self):
        a = draw(400, [self.HOME])
        b = cv2.resize(a, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        was = measure(a, 200, 200, 50)
        green = (b * np.float32([0.85, 1.15, 1.0])).clip(0, 255).astype(np.uint8)
        fixed, _ = balance(green, 400.5, 400.5, was.diameter_px, a, was)
        self.assertLess(np.abs(fixed.reshape(-1, 3).mean(0) / b.reshape(-1, 3).mean(0) - fixed.mean() / b.mean()).max(), 0.02)
        burnt = np.full_like(b, 255)
        self.assertEqual(balance(burnt, 400.5, 400.5, 100, a, was)[1], None)
        plain = draw(400, [self.HOME], noise=0)
        cv2.putText(plain, "5", (185, 215), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (20, 60, 70), 3, cv2.LINE_AA)
        m = measure(plain, 200, 200, 50)
        s = [sharpness(cv2.GaussianBlur(plain, (0, 0), k) if k else plain, m) for k in (0, 1, 2, 4)]
        self.assertEqual(s, sorted(s, reverse=True))
        self.assertGreater(s[0], 3 * s[2])
        self.assertAlmostEqual(sharpness((plain * 0.6).astype(np.uint8), m) / s[0], 1, delta=0.1)         # darker is not blurred

    def test_a_shadow_on_one_side(self):
        img = np.full((300, 300, 3), 150, np.uint8)
        cv2.circle(img, (143, 142), 58, (55, 55, 55), -1, cv2.LINE_AA)
        cv2.circle(img, (150, 150), 57, (95, 100, 100), -1, cv2.LINE_AA)
        for start in (50, 57, 64):
            self.assertAlmostEqual(measure(cv2.GaussianBlur(img, (0, 0), 1.5), 148, 148, start).diameter_px / 114, 1, delta=0.03)

    def test_a_tiny_round_thing_is_measured_or_refused_but_never_an_error(self):
        for r in range(1, 14):
            img = np.full((120, 120, 3), 150, np.uint8)
            cv2.circle(img, (62, 62), r, (55, 55, 55), -1, cv2.LINE_AA)            # its shadow
            cv2.circle(img, (60, 60), r, (60, 90, 110), -1, cv2.LINE_AA)
            for start in (r * 0.7, r, r * 1.3):
                m = measure(img, 60, 60, start)
                self.assertTrue(m is None or m.diameter_px > 0)


if __name__ == "__main__":
    unittest.main()
