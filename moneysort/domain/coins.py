"""What a coin is, in any currency -- pure, no I/O.

The recogniser answers in JSON; `parse_answer` is the only way from that text to a CoinId, and it is
strict: anything malformed, unknown or unsure is None (the coin goes to the reject bin, never a guess).
"""
import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

MIN_CONFIDENCE = 0.8
MAX_AMOUNT = Decimal(100000)


@dataclass(frozen=True)
class CoinId:
    currency: str        # ISO 4217, e.g. "EUR"
    amount: Decimal      # face value in the main unit: 20 euro cents = 0.20
    country: str = ""    # as printed on the coin; informative only
    confidence: float = 1.0

    @property
    def key(self):
        """Same key = same bin. The country is left out: every 1 euro coin is a 1 euro coin."""
        return f"{self.currency}:{format(self.amount.normalize(), 'f')}"

    @property
    def label(self):
        return label(self.key)


def label(key):
    currency, amount = key.split(":")
    return f"{currency} {format_amount(amount)}"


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
    country = d.get("country")
    return CoinId(currency, amount, country[:40] if isinstance(country, str) else "", float(conf))
