"""Teach a coin: photograph the one lying under the camera and keep the photo as a sample of what the operator says.

The photo is made as in "Photo only" (trial.py, job.py). It is given no arm, pump, tally or recogniser, so teaching
cannot move, count or send anything. A doubtful photo waits (`pending`) until the operator keeps or drops it.
"""
from types import SimpleNamespace

from moneysort import library as lib
from moneysort.job import CoinJob
from moneysort.measure import sharpness
from moneysort.trial import NoArm


class Teacher(CoinJob):
    def __init__(self, camera, settings, library, log_to):
        super().__init__(SimpleNamespace(arm=NoArm(), camera=camera, gripper=None), settings, None, None)
        self.library, self.log_to = library, log_to
        self.n, self.result, self.photo = 0, None, None         # photo: (number, close-up)
        self._pending = None                                    # (jpeg, label, side, mm) waiting for the operator
        self._added = []                                        # (name, label, side) of this run, for undo

    def state(self):
        return {"phase": self.phase, "result": self.result, "coins": self.library.coins,
                "undo": [[*label, side] for _, label, side in self._added[-40:]], "online": self.set["ask_online"]}

    def command(self, machine, what, currency=None, value=None, in_use=None, side=None, on=None):
        """One command of the page; `machine` refuses what cannot be done now."""
        if what == "online":
            if not isinstance(on, bool):
                raise ValueError("unknown command")
            self.set["ask_online"] = on
            return
        if what == "photo":
            label = lib.label_of(currency, value, in_use)
            if side not in lib.SIDES:
                raise ValueError("unknown command")
            machine._can_look()
            self._stop.clear()
            self.result = self._pending = None
            machine._background("teaching", lambda: self.run(label, side), moves=False)
            return
        machine._free()
        if what == "keep":
            if self._pending:               # a second tap finds nothing left to keep
                self._keep_pending()
                self.result = {**self.result, "kept": True, "waiting": False}
        elif what == "discard":
            self.result = self._pending = None
        elif what == "undo":
            self.undo(lib.label_of(currency, value, in_use), side)
        elif what == "forget":
            label = lib.label_of(currency, value, in_use)
            number = self.library.forget(label)
            self._added = [a for a in self._added if a[1] != label]
            self.result = self._pending = None
            if number:
                self.log_to.add("sample_removed", number=number, what=lib.title(label))
        else:
            raise ValueError("unknown command")

    def run(self, label, side):
        try:
            self.phase = "photo"
            shot = self._shoot(self._middle_coin())
        finally:
            self.phase = "idle"
        m = shot.seen
        no, doubts, other = [], [], None
        if lib.cut_off(shot.picture.shape, (m.px, m.py, m.diameter_px / 2)):
            no.append("the coin is cut off: put it in the middle")
        if not shot.mm:
            no.append("diameter not measured: raise the arm")
        if shot.refused is not None or sharpness(shot.picture, m) < lib.MIN_SHARP:
            doubts.append("the photo is not sharp")
        known = self.library.match(shot.jpeg, shot.mm)
        if known and known.label != label:
            other = lib.title(known.label)
        elif self.library.hardly_turned(shot.jpeg, label, side):
            doubts.append("the coin was hardly turned since an earlier photo")
        self._check()                               # STOP while looking: nothing is kept
        self._pending = None if no else (shot.jpeg, label, side, shot.mm)
        waiting = bool(self._pending and (doubts or other))
        if self._pending and not waiting:
            self._keep_pending()
        self.n += 1
        self.photo = self.n, shot.jpeg              # first: whoever sees the result finds its photo
        self.result = {"n": self.n, "label": list(label), "side": side, "why": no + doubts, "other": other,
                       "waiting": waiting, "kept": not no and not waiting}

    def _keep_pending(self):
        jpeg, label, side, mm = self._pending
        name = self.library.add(jpeg, label, side, mm)
        self._pending = None
        self._added.append((name, label, side))
        self.log_to.add("sample_learnt", what=lib.title(label), side=int(side), number=self.library.count(label, side))

    def undo(self, label, side):
        """Take away the last photo of this side that was made since the start."""
        for i in range(len(self._added) - 1, -1, -1):
            name, was, on = self._added[i]
            if (was, on) == (label, side):
                del self._added[i]
                if self.library.remove(name):
                    self.log_to.add("sample_removed", number=1, what=lib.title(label))
                self.result = self._pending = None
                return
        raise ValueError("there is no photo to undo")
