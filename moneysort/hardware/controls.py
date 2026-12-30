"""Manual settings of the colour camera: what is wanted, and writing it to the sensor.

No pyrealsense2 here (sim.py uses the same code). The sensor is any object with supports(name), range(name) ->
(min, max, step, default), get(name) and set(name, value); the names are those of rs.option. Any thread may ask for
a change or read `snapshot()`; only the thread that owns the camera calls `apply()`.

`manual` holds only what the operator has chosen. An empty one writes nothing to the sensor.
Exposure is in units of 100 microseconds, as the colour sensor counts it.
"""
import logging
import math
import threading

log = logging.getLogger("moneysort.camera")

NAMES = ("exposure", "gain", "white_balance", "sharpness", "contrast", "brightness", "saturation", "gamma",
         "backlight_compensation", "power_line_frequency")
FLAGS = {"auto_exposure": ("enable_auto_exposure", ("exposure", "gain")),
         "auto_white_balance": ("enable_auto_white_balance", ("white_balance",))}
GROUP = {n: flag for flag, (_, names) in FLAGS.items() for n in names}      # value -> the automatic mode that owns it


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class Controls:
    active = False                  # False until load(): armd never calls it, and nothing is read or written

    def __init__(self, auto_white_balance=True):
        self._lock = threading.Lock()
        self.auto_default = {"auto_exposure": True, "auto_white_balance": bool(auto_white_balance)}
        self.manual = {}            # accepted by the sensor (or loaded, waiting for it)
        self.ranges = {}            # name -> (min, max, step, default), as the sensor reports them
        self.refused = (0, "")      # (how many so far, the last setting the sensor refused)
        self.problem = ""           # the setting whose refusal still stands
        self.guessed = False        # the last copy had to do without the values the pictures report
        self._read, self._seen = {}, {}
        self._pending, self._doing = {}, {}
        self._reset = self._copy = self._all = self._working = False

    # --- asked from any thread ----------------------------------------------
    def load(self, saved):
        ok = {k: v for k, v in (saved.items() if isinstance(saved, dict) else ())
              if (k in NAMES and number(v)) or (k in FLAGS and isinstance(v, bool))}
        with self._lock:
            self.manual, self.active, self._all = ok, True, True

    def set(self, name, value):
        """The last one wins."""
        with self._lock:
            self._pending[name] = value

    def reset(self):
        with self._lock:
            self._pending, self._copy, self._reset = {}, False, True

    def copy_auto(self):
        with self._lock:
            for flag, (_, names) in FLAGS.items():
                for n in (flag, *names):
                    self._pending.pop(n, None)
            self._copy = True

    def step(self, name, way, fast=False):
        """One press of minus or plus, counted from the latest value asked for."""
        with self._lock:
            r = self.ranges.get(name)
            if r is None or not self._allowed(name):
                return
            low, high, unit, default = r
            now = self._latest(name, default)
            unit = unit or 1
            if name == "exposure":          # from 0.1 ms to a second: the steps follow the value
                d = max(unit, unit * round(now * (0.2 if fast else 0.05) / unit))
            else:
                d = unit * max(1, round((high - low) / 100 / unit)) * (5 if fast else 1)
            self._pending[name] = self._snap(name, now + (d if way > 0 else -d))

    def _latest(self, name, default=None):
        for d in (self._pending, self._doing, self.manual):
            if name in d:
                return d[name]
        return self._read.get(name, default)

    def _auto(self, flag):
        return bool(self._latest(flag, self.auto_default[flag]))

    def _allowed(self, name):
        return name not in GROUP or not self._auto(GROUP[name])

    def idle(self):
        """Nothing asked for is still waiting for the camera."""
        with self._lock:
            return not (self._pending or self._reset or self._copy or self._working)

    def due(self):
        with self._lock:
            return self.active and bool(self._all or self._pending or self._reset or self._copy)

    @property
    def manual_exposure(self):
        return self.manual.get("auto_exposure") is False

    @property
    def manual_white_balance(self):
        return self.manual.get("auto_white_balance") is False

    def exposure(self):
        """The manual exposure in 100 µs, or None in automatic mode."""
        return self.manual.get("exposure") if self.manual_exposure else None

    def snapshot(self):
        """What the page shows. `auto`: only the modes the sensor has."""
        with self._lock:
            auto = {f: self._auto(f) for f, (option, _) in FLAGS.items() if option in self.ranges}
            values = {}
            for n, r in self.ranges.items():
                if n not in NAMES:
                    continue
                if self._allowed(n):
                    values[n] = self._latest(n, r[3])
                elif n in self._seen:       # automatic: what the camera is doing now, if the pictures say
                    values[n] = self._seen[n]
            return {"ranges": {n: list(r) for n, r in self.ranges.items() if n in NAMES}, "auto": auto,
                    "values": values, "problem": self.problem}

    # --- only in the camera's thread ----------------------------------------
    def seen(self, values):
        """What the latest picture says about how it was taken."""
        self._seen = {k: v for k, v in values.items() if v is not None}

    def apply(self, sensor, restart=False):
        """Write what is waiting. `restart`: a new stream, so write everything chosen again."""
        with self._lock:
            everything = restart or self._all
            reset, copy = self._reset, self._copy
            self._doing, self._pending = self._pending, {}
            self._reset = self._copy = self._all = False
            self._working = True
        try:
            if everything or not self.ranges:
                self._ranges(sensor)
            if everything:
                self._again(sensor)
            if reset:
                self._defaults(sensor)
            if copy:
                self._take_over(sensor)
            for flag in FLAGS:
                if flag in self._doing:
                    self._mode(sensor, flag, self._doing[flag])
            for name in NAMES:
                if name in self._doing:
                    self._value(sensor, name, self._doing[name])
        finally:
            with self._lock:
                self._doing, self._working = {}, False

    def _ranges(self, sensor):
        ranges, read = {}, {}
        for n in (*(o for o, _ in FLAGS.values()), *NAMES):
            try:
                if sensor.supports(n):
                    ranges[n] = tuple(float(x) for x in sensor.range(n))
                    read[n] = float(sensor.get(n))
            except Exception as e:
                log.info("camera setting %s not readable: %s", n, e)
        with self._lock:
            self.ranges, self._read = ranges, read

    def _snap(self, name, v):
        low, high, step, _ = self.ranges[name]
        v = min(high, max(low, float(v)))
        if step:
            v = min(high, low + round((v - low) / step) * step)
        return round(v, 3)

    def _write(self, sensor, name, value):
        """True if the sensor took it. A refusal is noted and never reaches the stream."""
        option = FLAGS[name][0] if name in FLAGS else name
        if option not in self.ranges:
            return False
        try:
            sensor.set(option, float(value))
        except Exception as e:
            log.warning("camera refused %s = %s: %s", name, value, e)
            self.refused, self.problem = (self.refused[0] + 1, name), name
            return False
        self._read[option] = float(value)
        if self.problem == name:
            self.problem = ""
        return True

    def _keep(self, name, value):
        with self._lock:
            self.manual = {**self.manual, name: value}

    def _again(self, sensor):
        for flag in FLAGS:
            if flag in self.manual:
                self._write(sensor, flag, self.manual[flag])
        for name in NAMES:
            if name in self.manual and name in self.ranges and (name not in GROUP or not self.manual.get(GROUP[name], True)):
                v = self._snap(name, self.manual[name])
                self._keep(name, v)
                self._write(sensor, name, v)

    def _defaults(self, sensor):
        self.problem = ""
        with self._lock:
            self.manual = {}
        for name in NAMES:
            if name in self.ranges and (name not in GROUP or not self.auto_default[GROUP[name]]):
                self._write(sensor, name, self.ranges[name][3])
        for flag in FLAGS:
            self._write(sensor, flag, self.auto_default[flag])

    def _take_over(self, sensor):
        """The values of the automatic modes become the manual ones."""
        self.guessed = False
        for flag, (_, names) in FLAGS.items():
            if not self.manual.get(flag, self.auto_default[flag]):
                continue
            now = {}
            for n in names:             # read before the mode is switched off
                if n not in self.ranges:
                    continue
                if n in self._seen:
                    now[n] = self._seen[n]
                    continue
                self.guessed = True
                try:
                    now[n] = sensor.get(n)
                except Exception as e:
                    log.warning("camera setting %s not readable: %s", n, e)
            if self._write(sensor, flag, False):
                self._keep(flag, False)
                for n, v in now.items():
                    v = self._snap(n, v)
                    if self._write(sensor, n, v):
                        self._keep(n, v)

    def _mode(self, sensor, flag, auto):
        auto = bool(auto)
        names = [n for n in FLAGS[flag][1] if n in self.ranges]
        start = {}
        for n in names if not auto else ():
            v = self._doing.get(n, self.manual.get(n, self._seen.get(n)))
            if v is None:
                try:
                    v = sensor.get(n)
                except Exception:
                    v = self.ranges[n][3]
            start[n] = self._snap(n, v)
        if not self._write(sensor, flag, auto):
            return
        self._keep(flag, auto)
        for n, v in start.items():                  # manual from the first picture on: all values are ours
            self._doing.pop(n, None)
            if self._write(sensor, n, v):
                self._keep(n, v)

    def _value(self, sensor, name, value):
        if name not in self.ranges or not number(value):
            return
        if name in GROUP and self.manual.get(GROUP[name], self.auto_default[GROUP[name]]):
            return                                  # never written while the camera chooses it itself
        v = self._snap(name, value)
        if self._write(sensor, name, v):
            self._keep(name, v)
