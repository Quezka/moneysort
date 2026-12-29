import math
import unittest

try:
    import cv2
    import numpy as np
    from moneysort.measure import CROP_PX, crop_jpeg, measure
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


if __name__ == "__main__":
    unittest.main()
