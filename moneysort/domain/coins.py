"""What a coin is, in any currency -- pure, no I/O.

The recogniser answers in JSON; `parse_answer` is the only way from that text to a CoinId, and it is
strict: anything malformed or unknown is None. `judge` then decides whether to believe two such answers: if not, the
coin counts as not recognised, never a guess.
"""
import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import NamedTuple

from moneysort.domain import circulation

MIN_CONFIDENCE = 0.8
MAX_AMOUNT = Decimal(100000)
OLD = ":old"                 # ends the key of a coin that is no longer money


@dataclass(frozen=True)
class CoinId:
    currency: str        # ISO 4217, e.g. "EUR"
    amount: Decimal      # face value in the main unit: 20 euro cents = 0.20
    country: str = ""    # as printed on the coin; informative only
    confidence: float = 1.0
    in_use: bool = True  # False = withdrawn: it has a face value, but cannot be exchanged

    @property
    def key(self):
        """Same key = counted together. The country is left out: every 1 euro coin is a 1 euro coin."""
        return f"{self.currency}:{format(self.amount.normalize(), 'f')}{'' if self.in_use else OLD}"

    @property
    def label(self):
        return label(self.key)


class Verdict(NamedTuple):
    who: CoinId | None           # the coin, None = not recognised
    answers: tuple               # what the recogniser said, before any doubt; None = it does not know
    why: str | None = None       # the rule that refused them
    cents: float | None = None   # what the questions cost, US cents


def judge(answers, mm=None, cents=None):
    """Believe the answers only if all are sure and the same, and there is such a coin, of the measured diameter (mm)."""
    answers = tuple(answers)
    first, why = answers[0], None
    if len({a and a.key for a in answers}) > 1 and None not in answers:
        why = "the two answers differ"
    elif None in answers or min(a.confidence for a in answers) < MIN_CONFIDENCE:
        why = "the answers are not sure"
    elif first.in_use:                          # what was withdrawn is not in the table
        if circulation.exists(first.currency, first.amount) is False:
            why = "no coin in circulation has this value"
        elif mm and not circulation.fits(first.currency, first.amount, mm):
            why = "the diameter does not fit this coin"
    if why:
        return Verdict(None, answers, why, cents)
    return Verdict(min(answers, key=lambda a: a.confidence), answers, None, cents)


def split_key(key):
    """-> (currency, amount, in use)"""
    currency, amount = key.removesuffix(OLD).split(":")
    return currency, Decimal(amount), not key.endswith(OLD)


def label(key):
    currency, amount, in_use = split_key(key)
    return f"{currency} {format_amount(amount)}{'' if in_use else ' (out of use)'}"


def format_amount(amount):
    """Whole amounts without decimals, others with at least two: 5, 0.20, 0.005."""
    d = Decimal(amount).normalize()
    if d == d.to_integral_value():
        return format(d, "f").split(".")[0]
    return format(d if -d.as_tuple().exponent >= 2 else d.quantize(Decimal("0.01")), "f")


def parse_answer(text, min_confidence=MIN_CONFIDENCE):
    """The recogniser's JSON -> CoinId, or None for unknown / unsure / malformed."""
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict) or d.get("known") is not True:
        return None
    currency, conf = d.get("currency"), d.get("confidence")
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        return None
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not min_confidence <= conf <= 1:
        return None
    amount = d.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, (str, int, float)):
        return None
    try:
        amount = Decimal(str(amount))
    except InvalidOperation:
        return None
    if not amount.is_finite() or not 0 < amount <= MAX_AMOUNT:
        return None
    if not isinstance(d.get("in_use"), bool):
        return None
    country = d.get("country")
    return CoinId(currency, amount, country[:40] if isinstance(country, str) else "", float(conf), d["in_use"])
