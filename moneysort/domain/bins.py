"""Which bin each kind of coin goes to -- pure. Bin 0 is the reject bin, 1..n hold coins.

Bins fill first come, first served; one can also be reserved by hand. When all are taken, further
kinds go to bin 0 (they are still counted: see tally.py).
"""
REJECT = 0


class Bins:
    def __init__(self, n=8, taken=None):
        self.n = n
        self._by_bin = {}
        for b, key in (taken or {}).items():
            self.reserve(int(b), key)

    def reserve(self, b, key):
        if not 1 <= b <= self.n:
            raise ValueError(f"bin {b} does not exist")
        self._by_bin = {k: v for k, v in self._by_bin.items() if v != key}
        self._by_bin[b] = key

    def bin_for(self, key):
        for b, k in self._by_bin.items():
            if k == key:
                return b
        for b in range(1, self.n + 1):
            if b not in self._by_bin:
                self._by_bin[b] = key
                return b
        return REJECT

    def clear(self):
        self._by_bin = {}

    def as_dict(self):
        return dict(sorted(self._by_bin.items()))
