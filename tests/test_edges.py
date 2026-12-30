"""The red edges of a coin's relief."""
import threading
import unittest
from unittest import mock

try:
    import cv2
    import numpy as np

    from moneysort import edges
except ImportError:
    cv2 = None


def coin(side=640, face=150, relief=190, table=200):
    img = np.full((side, side, 3), table, np.uint8)
    cv2.circle(img, (side // 2, side // 2), round(side * 0.43), (face,) * 3, -1)
    cv2.putText(img, "5", (round(side * 0.35), round(side * 0.65)), cv2.FONT_HERSHEY_SIMPLEX, side / 70, (relief,) * 3,
                max(1, side // 30))
    return img


def red(img):
    """Where the picture is clearly red."""
    b, g, r = (img[..., i].astype(int) for i in range(3))
    return (r > 180) & (r - g > 80) & (r - b > 80)


@unittest.skipIf(cv2 is None, "OpenCV not installed")
class EdgesTest(unittest.TestCase):
    def test_the_relief_is_red_and_the_rest_is_as_it_was(self):
        img = coin()
        before = img.copy()
        out = edges.red_edges(img)
        self.assertEqual((out.shape, out.dtype), ((640, 640, 3), np.uint8))
        np.testing.assert_array_equal(img, before)
        r = red(out)
        outline = cv2.Canny(img[200:440, 200:440], 10, 30) > 0             # the numeral
        self.assertGreater((cv2.dilate(r[200:440, 200:440].astype(np.uint8), np.ones((15, 15))) > 0)[outline].mean(), 0.8)
        self.assertTrue(0.02 < r.mean() < 0.25)
        np.testing.assert_array_equal(out[:20, :20], img[:20, :20])          # the table is never touched

    def test_a_dim_coin_still_shows_its_relief(self):
        self.assertGreater(red(edges.red_edges(coin(face=14, relief=30, table=20))).sum(), 1000)

    def test_small_flat_dark_and_odd_pictures(self):
        for side in (1, 2, 7, 40):
            self.assertEqual(edges.red_edges(coin(side) if side > 20 else np.zeros((side, side, 3), np.uint8)).shape, (side, side, 3))
        for grey in (0, 3, 128, 255):
            flat = np.full((300, 300, 3), grey, np.uint8)
            np.testing.assert_array_equal(edges.red_edges(flat), flat)
        noise = np.random.default_rng(1).integers(0, 3, (300, 300, 3)).astype(np.uint8)
        self.assertEqual(edges.red_edges(noise).shape, noise.shape)
        self.assertEqual(edges.red_edges(np.full((100, 80), 90, np.uint8)).shape, (100, 80, 3))
        with self.assertLogs("moneysort.edges", "WARNING"):
            self.assertEqual(edges.red_edges(np.zeros((0, 0, 3), np.uint8)).shape, (600, 600, 3))
        with self.assertLogs("moneysort.edges", "WARNING"):
            self.assertEqual(edges.red_edges(None).shape, (600, 600, 3))

    def test_from_jpeg_to_jpeg_drawn_once_for_both_questions(self):
        jpeg = cv2.imencode(".jpg", coin(320))[1].tobytes()
        edges._from_jpeg.cache_clear()
        with mock.patch.object(edges, "red_edges", wraps=edges.red_edges) as draw:
            got = []
            threads = [threading.Thread(target=lambda: got.append(edges.edges_jpeg(jpeg))) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(10)
        self.assertEqual((draw.call_count, got[0] == got[1]), (1, True))
        self.assertEqual(cv2.imdecode(np.frombuffer(got[0], np.uint8), 1).shape, (320, 320, 3))
        for junk in (b"", b"\xff\xd8jpeg", None):
            with self.subTest(junk=junk):
                self.assertIsNone(edges.edges_jpeg(junk))


if __name__ == "__main__":
    unittest.main()
