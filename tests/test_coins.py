import json
import unittest

from decimal import Decimal

from moneysort.domain import circulation
from moneysort.domain.coins import CoinId, format_amount, judge, label, parse_answer, split_key

GOOD = {"known": True, "country": "Italy", "currency": "EUR", "amount": "0.20", "in_use": True, "confidence": 0.95}


class ParseAnswerTest(unittest.TestCase):
    def ask(self, **change):
        return parse_answer(json.dumps({**GOOD, **change}))

    def test_valid(self):
        c = self.ask()
        self.assertEqual((c.key, c.label), ("EUR:0.2", "EUR 0.20"))

    def test_same_value_written_differently_is_the_same_coin(self):
        self.assertEqual(self.ask(amount="0.2").key, self.ask(amount=0.2).key)
        self.assertEqual(self.ask(amount="100", currency="JPY").key, "JPY:100")
        self.assertEqual(self.ask(amount="1E+2", currency="JPY").key, "JPY:100")

    def test_not_accepted(self):
        for change in ({"known": False}, {"known": "true"}, {"confidence": 0.5}, {"confidence": 95},
                       {"confidence": True}, {"confidence": None}, {"currency": "euro"}, {"currency": None},
                       {"amount": "-1"}, {"amount": "0"}, {"amount": "NaN"}, {"amount": "Infinity"},
                       {"amount": "20 cents"}, {"amount": None}, {"amount": True}, {"amount": "1E+30"},
                       {"in_use": None}, {"in_use": "yes"}):
            self.assertIsNone(self.ask(**change), change)

    def test_a_withdrawn_coin_is_kept_apart(self):
        c = self.ask(currency="GBP", amount="1", in_use=False)
        self.assertEqual((c.key, c.label), ("GBP:1:old", "GBP 1 (out of use)"))
        self.assertEqual(split_key(c.key), ("GBP", 1, False))
        d = {k: v for k, v in GOOD.items() if k != "in_use"}
        self.assertIsNone(parse_answer(json.dumps(d)))

    def test_what_it_looks_like(self):
        c = self.ask(metal="Bimetallic, yellow center", read="  5 \n ZŁOTYCH ")
        self.assertEqual((c.metal, c.read), ("bimetal, yellow centre", "5 ZŁOTYCH"))
        self.assertEqual([self.ask(metal=m).metal for m in ("bimetal", "Copper", "gold", None, 3)], ["bimetal", "copper", "", "", ""])
        no = self.ask(known=False, metal="silver", read="x" * 200)
        self.assertEqual((bool(no), no.metal, len(no.read)), (False, "silver", 80))
        self.assertEqual(judge([no, no], 24).why, "the answers are not sure")

    def test_not_an_answer(self):
        for text in ("", "    ", None, "sorry", "[]", "3", '{"known": true}', '{"known": true, "curr'):
            self.assertIsNone(parse_answer(text), text)

    def test_amounts_read_well(self):
        self.assertEqual([format_amount(a) for a in ("5", "0.2", "0.005", "10", "1.50")],
                         ["5", "0.20", "0.005", "10", "1.50"])
        self.assertEqual(label("RUB:10"), "RUB 10")


class JudgeTest(unittest.TestCase):
    def judge(self, label, mm="right", metal="right", **kw):
        """Both answers the same; the size and metal are those of the table unless given."""
        currency, amount = label.split()
        size, kind = circulation.COINS.get(currency, {}).get(amount, ((25, "S"),))[0]
        metal = {"C": "copper", "Y": "yellow", "S": "silver", "B": "bimetal"}[kind[0]] if metal == "right" else metal
        return judge([CoinId(currency, Decimal(amount), metal=metal, **kw)] * 2, (size or 27) if mm == "right" else mm)

    def test_a_coin_that_does_not_exist(self):
        for label in ("EUR 5", "EUR 10", "GBP 5", "USD 2", "PLN 10", "JPY 1000"):
            v = self.judge(label)
            self.assertEqual((v.who, v.why), (None, "no coin in circulation has this value"), label)
        self.assertEqual(self.judge("PLN 5").who.key, "PLN:5")

    def test_the_diameter(self):
        self.assertEqual(self.judge("EUR 0.02", 22.2).why, "the diameter does not fit this coin")       # it was EUR 0.20
        self.assertEqual(self.judge("PLN 2", 24.0).why, "the diameter does not fit this coin")          # it was PLN 5
        for label, mm in (("EUR 0.20", 22.2), ("EUR 0.20", 23.6), ("EUR 2", 24.0), ("RUB 10", 22), ("RUB 10", 27.5),
                          ("PLN 2", 27), ("CHF 5", 33.5), ("CNY 10", 27)):
            metal = {("RUB 10", 27.5): "bimetal, silver centre", ("PLN 2", 27): "yellow"}.get((label, mm), "right")
            self.assertIsNotNone(self.judge(label, mm, metal).who, (label, mm))

    def test_the_metal(self):
        no = "the metal does not fit this coin"
        for label, mm, metal, why in (
                ("EUR 0.05", 21.2, "bimetal, yellow centre", no), ("PLN 5", 24, "silver", no), ("EUR 0.05", 21.2, "yellow", no),
                ("EUR 0.20", 22, "copper", no), ("RUB 10", 22, "bimetal", no), ("RUB 10", 27, "yellow", no), ("PLN 2", 27, "bimetal", no),
                ("RUB 10", 22, "silver", None), ("PLN 5", 24, "bimetal, silver centre", None), ("RUB 10", 22, "yellow", None),
                ("PLN 2", 21.5, "bimetal", None), ("JPY 500", 26.5, "silver", None), ("JPY 500", 26.5, "bimetal", None),
                ("EUR 0.05", None, "bimetal, yellow centre", no), ("EUR 2", 25.7, "", "the answers are not sure")):
            self.assertEqual(self.judge(label, mm, metal).why, why, (label, mm, metal))
        one, two = CoinId("EUR", Decimal("0.05"), metal="copper"), CoinId("EUR", Decimal("0.05"), metal="bimetal")
        self.assertEqual(judge([one, two], 21.2).why, no)               # one of the two is enough

    def test_nothing_is_counted_without_a_diameter(self):
        for label, kw in (("PLN 5", {}), ("MAD 5", {}), ("GBP 1", {"in_use": False})):
            v = self.judge(label, None, **kw)
            self.assertEqual((v.who, v.guess.label.split(" (")[0], v.why), (None, label, "diameter not measured: raise the arm"))
        self.assertIsNone(self.judge("EUR 5", None).guess)
        self.assertIsNone(self.judge("PLN 5").guess)

    def test_what_the_table_does_not_know(self):
        self.assertEqual(self.judge("MAD 5", 40).who.key, "MAD:5")
        self.assertEqual(self.judge("GBP 1", 22.5, in_use=False).who.key, "GBP:1:old")
        self.assertEqual(self.judge("FRF 5", 29, in_use=False).who.key, "FRF:5:old")

    def test_the_table(self):
        self.assertLessEqual(set("EUR RUB PLN USD GBP CHF CZK HUF RON SEK NOK DKK UAH TRY CAD AUD JPY CNY".split()), set(circulation.COINS))
        for currency, coins in circulation.COINS.items():
            for amount, sizes in coins.items():
                self.assertTrue(sizes, (currency, amount))
                for size, metal in sizes:
                    self.assertTrue((size is None or 14 < size < 39) and metal and set(metal) <= set("CYSB"), (currency, amount))


if __name__ == "__main__":
    unittest.main()
