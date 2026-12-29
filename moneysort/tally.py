"""The count, kept in an append-only file so that a power cut loses nothing.

One JSON object per line: {"t": time, "ev": "coin", "key": "EUR:0.2", "bin": 1}, "reject" or "reset".
At start the file is replayed; a line cut short by a power loss is ignored.
"""
import json
import os
import threading
import time
from decimal import Decimal

from moneysort.domain.coins import format_amount, label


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
        self._counts, self._bins, self.rejected = {}, {}, 0

    def _apply(self, ev):
        kind = ev["ev"]
        if kind == "coin":
            key = ev["key"]
            Decimal(key.split(":")[1])              # validate before counting
            self._counts[key] = self._counts.get(key, 0) + 1
            self._bins[key] = ev.get("bin")
        elif kind == "reject":
            self.rejected += 1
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

    def add(self, key, bin_no=None):
        self._write({"ev": "coin", "key": key, "bin": bin_no})

    def reject(self):
        self._write({"ev": "reject"})

    def reset(self):
        self._write({"ev": "reset"})

    def rows(self):
        with self._lock:
            return [{"key": k, "label": label(k), "count": n, "bin": self._bins.get(k)}
                    for k, n in sorted(self._counts.items(), key=lambda kv: (kv[0].split(":")[0],
                                                                         -Decimal(kv[0].split(":")[1])))]

    def totals(self):
        """{currency: exact total as text}; currencies are never added together."""
        out = {}
        with self._lock:
            for k, n in self._counts.items():
                cur, amount = k.split(":")
                out[cur] = out.get(cur, Decimal(0)) + Decimal(amount) * n
        return {c: format_amount(v) for c, v in sorted(out.items())}
