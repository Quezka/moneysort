import json
import os
import tempfile
import unittest
from decimal import Decimal

from moneysort.settings import Settings
from moneysort.tally import Tally


class TallyTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "data", "tally.jsonl")

    def tearDown(self):
        self.dir.cleanup()

    def test_totals_are_exact_and_per_currency(self):
        t = Tally(self.path)
        for _ in range(3):
            t.add("EUR:0.1")
        t.add("USD:0.25")
        t.add_unknown("1.jpg")
        self.assertEqual(t.totals(), {"EUR": "0.30", "USD": "0.25"})
        self.assertEqual(t.rows(), [{"label": "EUR 0.10", "currency": "EUR", "amount": "0.10", "count": 3},
                                    {"label": "USD 0.25", "currency": "USD", "amount": "0.25", "count": 1}])
        self.assertEqual(Tally(self.path).unknown, 1)
        with open(self.path) as f:
            self.assertEqual(json.loads(f.readlines()[-1])["photo"], "1.jpg")

    def test_withdrawn_coins_are_apart(self):
        t = Tally(self.path)
        t.add("GBP:1")
        t.add("GBP:1:old")
        self.assertEqual([r["label"] for r in t.rows()], ["GBP 1", "GBP 1 (out of use)"])
        self.assertEqual((t.totals(), t.exchangeable()), ({"GBP": "2"}, ({"GBP": Decimal(1)}, {"GBP"})))

    def test_survives_a_restart_and_a_torn_line(self):
        Tally(self.path).add("EUR:2")
        with open(self.path, "a") as f:
            f.write('{"ev": "coin", "ke')
        t = Tally(self.path)
        t.add("EUR:2")
        self.assertEqual(Tally(self.path).totals(), {"EUR": "4"})

    def test_reset(self):
        t = Tally(self.path)
        t.add("EUR:2")
        t.reset()
        self.assertEqual((t.rows(), Tally(self.path).rows()), ([], []))

    def test_files_of_the_sorting_version_still_load(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as f:
            f.write('{"t": 1, "ev": "coin", "key": "EUR:0.2", "bin": 1}\n{"t": 2, "ev": "reject"}\n')
        t = Tally(self.path)
        self.assertEqual((t.totals(), t.unknown), ({"EUR": "0.20"}, 1))
        path = os.path.join(self.dir.name, "s.json")
        with open(path, "w") as f:
            json.dump({"pps": 5000, "bins": {"1": [1, 2, 3]}, "bin_kinds": {}}, f)
        s = Settings(path)
        s["language"] = "en"
        self.assertEqual((Settings(path)["pps"], Settings(path)["drop_mm"]), (5000, None))


if __name__ == "__main__":
    unittest.main()
