"""The count, kept in an append-only file so that a power cut loses nothing.

One JSON object per line: {"t": time, "ev": "coin", "key": "EUR:0.2"}, {"ev": "unknown", "photo": "..."} or "reset".
At start the file is replayed (in older files "unknown" is "reject"); a line cut short by a power loss is ignored.
"""
import json
import os
import threading
import time
from decimal import Decimal

from moneysort.domain.coins import format_amount, label, split_key


class Tally:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._clear()
        torn = False
        try:
            with open(path, "rb") as f:
                raw = f.read()
            torn = bool(raw) and not raw.endswith(b"\n")
            for line in raw.splitlines():
                try:
                    self._apply(json.loads(line))
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
        except FileNotFoundError:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        if torn:                                    # keep the next record off the torn line
            with open(path, "ab") as f:
                f.write(b"\n")

    def _clear(self):
        self._counts, self.unknown = {}, 0

    def _apply(self, ev):
        kind = ev["ev"]
        if kind == "coin":
            key = ev["key"]
            split_key(key)                          # validate before counting
            self._counts[key] = self._counts.get(key, 0) + 1
        elif kind in ("unknown", "reject"):
            self.unknown += 1
        elif kind == "reset":
            self._clear()

    def _write(self, ev):
        ev = {"t": round(time.time(), 1), **ev}
        with self._lock:
            with open(self.path, "a") as f:
                f.write(json.dumps(ev) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self._apply(ev)

    def add(self, key):
        self._write({"ev": "coin", "key": key})

    def add_unknown(self, photo=None):
        """A coin that was not recognised; `photo` is the name of its close-up in data/photos."""
        self._write({"ev": "unknown", "photo": photo})

    def reset(self):
        self._write({"ev": "reset"})

    def _kinds(self):
        """[(currency, amount, in use, key, count)]"""
        with self._lock:
            return [(*split_key(k), k, n) for k, n in self._counts.items()]

    def rows(self):
        kinds = sorted(self._kinds(), key=lambda k: (k[0], -k[1], not k[2]))
        return [{"label": label(key), "currency": cur, "amount": format_amount(amount), "count": n}
                for cur, amount, _in_use, key, n in kinds]

    def totals(self):
        """{currency: exact total of the face values as text}; currencies are never added together."""
        out = {}
        for cur, amount, _in_use, _key, n in self._kinds():
            out[cur] = out.get(cur, Decimal(0)) + amount * n
        return {c: format_amount(v) for c, v in sorted(out.items())}

    def exchangeable(self):
        """({currency: total of the coins in use}, currencies that also have coins no longer in use)"""
        amounts, no_value = {}, set()
        for cur, amount, in_use, _key, n in self._kinds():
            if in_use:
                amounts[cur] = amounts.get(cur, Decimal(0)) + amount * n
            else:
                no_value.add(cur)
        return amounts, no_value
