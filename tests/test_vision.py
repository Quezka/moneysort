"""Finding coins with a lamp on one side (crops of real pictures: coin and table only), and following one."""
import math
import os
import unittest

try:
    import cv2
    import numpy as np
    from moneysort import vision
    from moneysort.job import CoinJob, Skip
    from moneysort.measure import measure
except ImportError:
    cv2 = None

PICTURES = os.path.join(os.path.dirname(__file__), "pictures")


def picture(name):
    return cv2.imread(os.path.join(PICTURES, name + ".jpg"))


def table(*coins, w=640, h=480):
    """A plain table with coins (x, y, r, colour) on it, each with a few marks inside, as a coin has."""
    img = np.full((h, w, 3), (150, 150, 150), np.uint8)
    for x, y, r, col in coins:
        cv2.circle(img, (x, y), r, col, -1, cv2.LINE_AA)
        cv2.circle(img, (x, y), round(r * .7), tuple(c * .7 for c in col), 2, cv2.LINE_AA)
    return cv2.GaussianBlur(img, (0, 0), 0.8)


GOLD, SILVER = (60, 180, 215), (200, 200, 195)


@unittest.skipIf(cv2 is None, "OpenCV not installed")
class SideLightTest(unittest.TestCase):
    def circle(self, found, x, y, r, tol=3.0):
        self.assertLess(math.hypot(found[0] - x, found[1] - y), tol, found)
        self.assertLess(abs(found[2] - r), tol, found)

    def test_the_coin_and_not_its_shadow(self):
        for name, x, y, r in (("shadow-lamp", 80.9, 80.3, 47.7), ("shadow-long", 80.2, 80.6, 46.7),
                              ("shadow-thin", 80.9, 80.2, 53.8)):
            for dx, dy, k in ((0, 0, 1.0), (6, -8, 1.08), (-5, 6, 0.94)):       # as rough as Hough gives it
                with self.subTest(name, start=(dx, dy, k)):
                    m = measure(picture(name), x + dx, y + dy, r * k)
                    self.circle((m.px, m.py, m.diameter_px / 2), x, y, r)

    def test_the_search_finds_it_too(self):
        for name, x, y, r in (("shadow-lamp", 80.9, 80.3, 47.7), ("shadow-long", 80.2, 80.6, 46.7)):
            with self.subTest(name):
                found = vision.find(picture(name), 20, 70)
                self.assertEqual(len(found), 1, found)
                self.circle(found[0], x, y, r)

    def test_a_coin_burnt_out_by_the_lamp_is_not_guessed(self):
        """Its outer rim cannot be seen: the inner disc (67 px of 95) was photographed for the coin."""
        img = picture("washed-out")
        for start in (33, 47):
            m = measure(img, 80, 80, start)
            self.assertTrue(m is None or abs(m.diameter_px / 2 - 47) < 3, m)
        for c in vision.find(img, 24, 70):                  # 12 px in the picture the arm searches, half as large
            self.circle(c, 80, 80, 47)

    def test_a_lamp_beside_the_coin(self):
        found = vision.find(picture("glare-one-side"), 18, 80)
        self.assertEqual(len(found), 1, found)
        self.circle(found[0], 110, 90, 35.5)

    def test_touching_coins(self):
        img = table((300, 200, 40, GOLD), (380, 200, 40, SILVER))
        found = sorted(vision.find(img, 18, 60))
        self.assertEqual(len(found), 2, found)
        self.circle(found[0], 300, 200, 40)
        self.circle(found[1], 380, 200, 40)

    def test_holes_and_letters_are_no_coins(self):
        for name in ("table-word", "table-word-near", "table-holes"):
            with self.subTest(name):
                self.assertEqual(vision.find(picture(name), 12, 60), [])


class Stream:
    """A camera that shows the given pictures one after another, the last one for ever."""

    def __init__(self, *frames):
        self.frames, self.i = frames, 0

    def detect(self, require_depth=True, **p):
        return vision.detect_coins(self.frames[self.i], lambda x, y: 0.0, None, require_depth=require_depth, **p)[0], None

    def frame(self):
        return self.frames[self.i], 615.0

    def wait_new(self, n, timeout, giveup=lambda: False):
        self.i = min(self.i + n, len(self.frames) - 1)
        return True


@unittest.skipIf(cv2 is None, "OpenCV not installed")
class FollowTest(unittest.TestCase):
    OURS, BESIDE = (320, 240, 30, GOLD), (380, 240, 30, SILVER)

    def follow(self, *frames):
        rig = type("Rig", (), {"arm": None, "camera": Stream(*frames), "gripper": None})()
        job = CoinJob(rig, {}, None, None)
        job._check = lambda: None                                   # no arm to ask whether STOP was pressed
        return job._refind((322, 243), 30, 0.25, [(382, 243)])

    def test_found_where_expected_with_the_distance_of_the_move(self):
        c = self.follow(table(self.OURS, self.BESIDE))
        self.assertLess(math.hypot(c["px"] - 320, c["py"] - 240), 3)
        self.assertEqual((c["depth_ok"], c["depth_m"]), (True, 0.25))       # the sensor reads nothing

    def test_a_few_missed_pictures_are_borne(self):
        c = self.follow(table(), table(), table(self.OURS))
        self.assertLess(math.hypot(c["px"] - 320, c["py"] - 240), 3)

    def test_never_the_neighbour_and_it_says_what_it_saw(self):
        with self.assertLogs("moneysort.job", "WARNING") as logs, self.assertRaisesRegex(Skip, "lost sight"):
            self.follow(table(self.BESIDE))
        self.assertIn("expected at (322, 243)", logs.output[0])
        self.assertIn("(380, 240)", logs.output[0])


if __name__ == "__main__":
    unittest.main()
