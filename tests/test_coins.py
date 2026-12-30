import json
import unittest

from moneysort.domain.coins import format_amount, label, parse_answer, split_key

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


if __name__ == "__main__":
    unittest.main()
