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

    def test_not_an_answer(self):
        for text in ("", "    ", None, "sorry", "[]", "3", '{"known": true}', '{"known": true, "curr'):
            self.assertIsNone(parse_answer(text), text)

    def test_amounts_read_well(self):
        self.assertEqual([format_amount(a) for a in ("5", "0.2", "0.005", "10", "1.50")],
                         ["5", "0.20", "0.005", "10", "1.50"])
        self.assertEqual(label("RUB:10"), "RUB 10")


class JudgeTest(unittest.TestCase):
    def judge(self, label, mm=None, **kw):
        currency, amount = label.split()
        return judge([CoinId(currency, Decimal(amount), **kw)] * 2, mm)

    def test_a_coin_that_does_not_exist(self):
        for label in ("EUR 5", "EUR 10", "GBP 5", "USD 2", "PLN 10", "JPY 1000"):
            v = self.judge(label)
            self.assertEqual((v.who, v.why), (None, "no coin in circulation has this value"), label)
        self.assertEqual(self.judge("PLN 5").who.key, "PLN:5")

    def test_the_diameter(self):
        self.assertEqual(self.judge("EUR 0.02", 22.2).why, "the diameter does not fit this coin")       # it was EUR 0.20
        self.assertEqual(self.judge("PLN 2", 24.0).why, "the diameter does not fit this coin")          # it was PLN 5
        for label, mm in (("EUR 0.20", 22.2), ("EUR 0.20", 23.6), ("EUR 2", 24.0), ("RUB 10", 22), ("RUB 10", 27.5),
                          ("PLN 2", 27), ("CHF 5", 33.5), ("CNY 10", 27), ("EUR 0.02", None)):
            self.assertIsNotNone(self.judge(label, mm).who, (label, mm))

    def test_what_the_table_does_not_know(self):
        self.assertEqual(self.judge("MAD 5", 40).who.key, "MAD:5")
        self.assertEqual(self.judge("GBP 1", 22.5, in_use=False).who.key, "GBP:1:old")
        self.assertEqual(self.judge("FRF 5", 29, in_use=False).who.key, "FRF:5:old")

    def test_the_table(self):
        self.assertLessEqual(set("EUR RUB PLN USD GBP CHF CZK HUF RON SEK NOK DKK UAH TRY CAD AUD JPY CNY".split()), set(circulation.COINS))
        for currency, coins in circulation.COINS.items():
            for amount, sizes in coins.items():
                self.assertTrue(isinstance(sizes, tuple) and all(14 < d < 39 for d in sizes), (currency, amount))


if __name__ == "__main__":
    unittest.main()
