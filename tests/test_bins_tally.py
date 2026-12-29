import os
import tempfile
import unittest

from moneysort.domain.bins import REJECT, Bins
from moneysort.tally import Tally


class BinsTest(unittest.TestCase):
    def test_first_come_then_full(self):
        b = Bins(2)
        self.assertEqual([b.bin_for(k) for k in ("EUR:1", "USD:0.25", "EUR:1", "RUB:5")], [1, 2, 1, REJECT])

    def test_reserved_by_hand(self):
        b = Bins(3, {"1": "EUR:2"})
        self.assertEqual((b.bin_for("USD:0.25"), b.bin_for("EUR:2")), (2, 1))
        b.reserve(3, "EUR:2")
        self.assertEqual(b.bin_for("EUR:2"), 3)
        with self.assertRaises(ValueError):
            b.reserve(4, "EUR:1")


class TallyTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "data", "tally.jsonl")

    def tearDown(self):
        self.dir.cleanup()

    def test_totals_are_exact_and_per_currency(self):
        t = Tally(self.path)
        for _ in range(3):
            t.add("EUR:0.1", 1)
        t.add("USD:0.25", 2)
        t.reject()
        self.assertEqual(t.totals(), {"EUR": "0.30", "USD": "0.25"})
        self.assertEqual([(r["label"], r["count"], r["bin"]) for r in t.rows()], [("EUR 0.10", 3, 1), ("USD 0.25", 1, 2)])
        self.assertEqual(t.rejected, 1)

    def test_survives_a_restart_and_a_torn_line(self):
        Tally(self.path).add("EUR:2", 1)
        with open(self.path, "a") as f:
            f.write('{"ev": "coin", "ke')
        t = Tally(self.path)
        t.add("EUR:2", 1)
        self.assertEqual(Tally(self.path).totals(), {"EUR": "4"})

    def test_reset(self):
        t = Tally(self.path)
        t.add("EUR:2", 1)
        t.reset()
        self.assertEqual((t.rows(), Tally(self.path).rows()), ([], []))


if __name__ == "__main__":
    unittest.main()
