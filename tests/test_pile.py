"""The coins on top of a pile (crops of real pictures of one pile: coins and table only)."""
import math
import os
import unittest

try:
    import cv2
    import numpy as np
    from moneysort import vision
    from moneysort.job import CoinJob, MIN_R_PX
    from moneysort.measure import measure
except ImportError:
    cv2 = None

PICTURES = os.path.join(os.path.dirname(__file__), "pictures")

# hand-measured (x, y, r) of the coins with nothing on them
ON_TOP = {"pile-fan": [(93.5, 33, 30), (107, 94, 24.5), (84, 138, 24.5), (20, 115.5, 26)],
          "pile-stack": [(64.5, 60, 24.5), (68, 113, 29.5)],
          "pile-one-metal": [(47, 79, 24.5)]}


def picture(name):
    return cv2.imread(os.path.join(PICTURES, name + ".jpg"))


def job(img):
    """A job that sees only this picture."""
    j = CoinJob.__new__(CoinJob)
    j.cam = type("Cam", (), {"frame": lambda self: (img, 615.0)})()
    return j


def seen(img):
    """The coins as the job gets them from a picture."""
    found, _ = vision.detect_coins(img, lambda x, y: 0.0, None, require_depth=False, min_r=MIN_R_PX, square=False)
    return job(img)._whole(found)


def near(c, coin, tol=5.0):
    return math.hypot(c["px"] - coin[0], c["py"] - coin[1]) <= tol and abs(c["r"] - coin[2]) <= tol


@unittest.skipIf(cv2 is None, "OpenCV not installed")
class PileTest(unittest.TestCase):
    def test_every_coin_on_top_is_found(self):
        for name, coins in ON_TOP.items():
            found = seen(picture(name))
            for coin in coins:
                with self.subTest(name, coin=coin):
                    self.assertTrue(any(near(c, coin) for c in found), found)

    def test_the_coins_on_top_come_first(self):
        """By how much of the rim is seen: a coin lying under others has less of it."""
        for name, coins in ON_TOP.items():
            with self.subTest(name):
                first = sorted(seen(picture(name)), key=lambda c: -c["seen"])[:len(coins)]
                self.assertTrue(all(any(near(c, coin) for coin in coins) for c in first), first)

    def test_a_coin_partly_under_another_is_left_for_later(self):
        img = np.full((480, 640, 3), (150, 150, 150), np.uint8)
        for x, col in ((300, (60, 180, 215)), (340, (200, 200, 195))):          # the second lies on the first
            cv2.circle(img, (x, 240), 44, (40, 40, 40), -1, cv2.LINE_AA)
            cv2.circle(img, (x, 240), 42, col, -1, cv2.LINE_AA)
        found = vision.find(cv2.GaussianBlur(img, (0, 0), 0.8), 18, 60)
        self.assertEqual(len(found), 1, found)
        self.assertLess(math.hypot(found[0][0] - 340, found[0][1] - 240), 3, found)

    def test_one_coin_is_still_measured(self):
        """Alone, the circle the job takes is that of measure(), as before."""
        img = picture("shadow-lamp")
        (c,), m = seen(img), measure(img, 81, 80, 48)
        self.assertLess(math.hypot(c["px"] - m.px, c["py"] - m.py), 1.0)
        self.assertLess(abs(c["r"] - m.diameter_px / 2), 1.0)

    def test_the_best_seen_coin_of_one_height_goes_first(self):
        j = job(None)
        j._optics = lambda: ((320, 240), 615.0)
        coins = [{"px": x, "py": 240, "r": 25, "depth_ok": True, "depth_m": d, "seen": s}
                 for x, d, s in ((320, 0.250, 0.65), (400, 0.252, 1.0), (100, 0.290, 1.0))]
        self.assertEqual(j._choose(coins, [])["px"], 400)


if __name__ == "__main__":
    unittest.main()
