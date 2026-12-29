import math
import unittest

from moneysort.domain import eye

MID, FX = (320, 240), 615.0


class EyeTest(unittest.TestCase):
    def near(self, a, b, delta=1e-6):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, delta=delta)

    def test_there_and_back(self):
        for turn in (0.0, 0.1, math.pi):
            for tip in ((300, 0), (250, 160), (-280, 90)):
                p = eye.to_pixel((310, 40), tip, MID, FX, 245, [51, 3], turn)
                self.near(eye.to_table(p, tip, MID, FX, 245, [51, 3], turn), (310, 40))

    def test_directions(self):
        self.near(eye.to_table((320, 140), (300, 0), MID, FX, 246, [51, 0]), (391, 0))          # top = further out
        self.assertGreater(eye.to_table((220, 240), (300, 0), MID, FX, 246, [51, 0])[1], 0)     # left = the arm's left

    def test_the_view_centre_lands_on_the_target(self):
        r, a = eye.nozzle_for_view((310, 60), [51, 3])
        self.near(eye.to_pixel((310, 60), (r * math.cos(a), r * math.sin(a)), MID, FX, 245, [51, 3]), MID)

    def test_learning_the_mount(self):
        for turn in (0.0, 0.12, -0.3, 3.0):
            a = eye.to_pixel((320, 20), (300, 0), MID, FX, 245, [51, 3], turn)
            b = eye.to_pixel((320, 20), (320, 0), MID, FX, 245, [51, 3], turn)
            self.assertAlmostEqual(eye.turn_from_shift((b[0] - a[0], b[1] - a[1]), 20), turn)
            self.assertAlmostEqual(eye.turn_from_shift((a[0] - b[0], a[1] - b[1]), -20), turn)
            self.near(eye.learn_offset(a, (300, 0), (320, 20), MID, FX, 245, turn), (51, 3))


if __name__ == "__main__":
    unittest.main()
