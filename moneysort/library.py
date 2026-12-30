"""The coins the user has taught the program (samples.py), for every thread that needs them, and the rules about them.

No hardware. Used by the count and the coin test (job.py asks here before DeepSeek), by the page Teach a coin
(teach.py) and by tools/import_samples.py. The samples are read once, aside; `coins` is the list for the screen and can
be read at any time without waiting.

A label is a coin (currency, value, still in use), also one that circulation.py does not have, or something that is not
a coin: currency "TOKEN", or "TOKEN (its name)". Such a token is never counted.
"""
import inspect
import logging
import re
import threading
from decimal import Decimal

import cv2
import numpy as np

from moneysort.domain import circulation
from moneysort.domain.coins import NOT_MEASURED, CoinId, Verdict, label as coin_label
from moneysort.measure import CROP_PX, crop_jpeg
from moneysort.samples import Label, Samples, _value, find_coin

log = logging.getLogger("moneysort.library")

# where the program's close-up (measure.crop_jpeg) has the coin it measured
CIRCLE = (CROP_PX / 2, CROP_PX / 2, CROP_PX / 2 / inspect.signature(crop_jpeg).parameters["margin"].default)
PER_SIDE = 6                    # photos of each side, the coin turned by a sixth between them
SIDES = ("1", "2")
TOKEN = "TOKEN"
CURRENCY = re.compile(r"[A-Z]{3}|TOKEN( \([^:()]{1,30}\))?")
MIN_SHARP = 5.0                 # measure.sharpness below this: blurred
CUT = 0.04                      # share of the radius that may lie outside the picture
SAME_TURN, SAME_SCORE = 16, 0.85        # turned less than this and this alike: the same photo once more


def label_of(currency, value, in_use=None):
    """The Label, or ValueError. `in_use` None: whether circulation.py has this coin."""
    currency = str(currency)
    if not CURRENCY.fullmatch(currency):
        raise ValueError("that is not a coin")
    try:
        value = _value(value)
    except (ValueError, ArithmeticError):
        raise ValueError("that is not a coin") from None
    if currency.startswith(TOKEN):
        in_use = False
    elif in_use is None:
        in_use = circulation.exists(currency, value) is True
    return Label(currency, value, bool(in_use))


def title(label):
    """"EUR 0.20", "ITL 500 (out of use)", "token 2", or the name a token was given."""
    if label.currency.startswith(TOKEN):
        name = label.currency[len(TOKEN) + 2:-1]
        return name or f"token {label.value}"
    return coin_label(f"{label.currency}:{label.value}{'' if label.in_use else ':old'}")


def picture(jpeg):
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("no readable picture")
    return img


def cut_off(shape, circle):
    """Whether a part of the coin lies outside a picture of this shape."""
    x, y, r = circle
    return min(x - r, y - r, shape[1] - x - r, shape[0] - y - r) < -CUT * r


class Library:
    def __init__(self, folder):
        self.folder = folder
        self.coins = None               # [{currency, value, in_use, title, sides: {side: photos}}], None = not read yet
        self._samples = None
        self._lock = threading.RLock()

    def warm(self):
        """Read the samples aside, so that nobody waits for them later."""
        threading.Thread(target=self.load, daemon=True, name="samples").start()

    def load(self):
        """-> the Samples, read the first time. OSError if the folder cannot be used."""
        with self._lock:
            if self._samples is None:
                samples = Samples(self.folder)
                for file, why in samples.broken:
                    log.warning("sample %s not read: %s", file, why)
                self._samples = samples
                self._list()
            return self._samples

    def _list(self):
        coins = {}
        for s in self._samples.samples:
            c = coins.setdefault(s.label, {"currency": s.label.currency, "value": s.label.value,
                                           "in_use": s.label.in_use, "title": title(s.label), "sides": {}})
            side = s.side or SIDES[0]
            c["sides"][side] = c["sides"].get(side, 0) + 1
        self.coins = [coins[k] for k in sorted(coins, key=lambda k: (k.currency, Decimal(k.value), k.in_use))]

    # --- recognising --------------------------------------------------------
    def match(self, jpeg, mm):
        """samples.Match for a close-up of the program, or None."""
        with self._lock:
            samples = self.load()
            return samples.match(picture(jpeg), mm, CIRCLE) if len(samples) else None

    def recognise(self, jpeg, mm):
        """The Verdict if a sample names the coin, else None. Never raises: then DeepSeek is asked as before."""
        try:
            found = self.match(jpeg, mm)
            if found is None:
                return None
            label, score = found.label, found.score
            if label.currency.startswith(TOKEN):
                return Verdict(None, (), "not a coin", local=True, score=score, token=title(label))
            who = CoinId(label.currency, Decimal(label.value), "", max(0.0, min(1.0, score)), label.in_use)
            if not mm:          # as with DeepSeek: without a diameter nothing is counted
                return Verdict(None, (), NOT_MEASURED, guess=who, local=True, score=score)
            return Verdict(who, (), local=True, score=score)
        except Exception:
            log.exception("samples not usable")
            return None

    # --- teaching -----------------------------------------------------------
    def add(self, jpeg, label, side, mm, circle=CIRCLE):
        """-> the name of the new sample."""
        with self._lock:
            sample = self.load().add(picture(jpeg), label.currency, label.value, label.in_use, side, mm, circle=circle)
            self._list()
            return sample.name

    def remove(self, name):
        with self._lock:
            done = self.load().remove(name)
            self._list()
            return done

    def forget(self, label):
        """Remove every photo of this coin -> how many."""
        with self._lock:
            names = [s.name for s in self.load().samples if s.label == label]
            for name in names:
                self._samples.remove(name)
            self._list()
            return len(names)

    def count(self, label, side):
        with self._lock:
            return sum(s.label == label and (s.side or SIDES[0]) == side for s in self.load().samples)

    def hardly_turned(self, jpeg, label, side, circle=CIRCLE):
        """Whether this is nearly a photo that is there already."""
        with self._lock:
            near = self.load().closest(picture(jpeg), circle, label, side)
        return any(score >= SAME_SCORE and abs(turn) <= SAME_TURN for score, turn in near)


def circle_in(jpeg):
    """The circle of the coin in a stored close-up of the program: CIRCLE if it is there, else where it is seen."""
    found = find_coin(picture(jpeg))
    if found is None:
        return None
    near = max(abs(a - b) for a, b in zip(found, CIRCLE)) <= 0.02 * CIRCLE[2]
    return CIRCLE if near else found
