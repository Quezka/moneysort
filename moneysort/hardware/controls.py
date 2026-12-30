"""Manual settings of the colour camera: what is wanted, and writing it to the sensor.

No pyrealsense2 here (sim.py uses the same code). The sensor is any object with supports(name), range(name) ->
(min, max, step, default), get(name) and set(name, value); the names are those of rs.option. Any thread may ask for
a change or read `snapshot()`; only the thread that owns the camera calls `apply()`.

`manual` holds only what the operator has chosen. An empty one writes nothing to the sensor.
Exposure is in units of 100 microseconds, as the colour sensor counts it.

What the automatic modes choose cannot be read: the D435 reports its manual registers, with every picture too
(librealsense: ACTUAL_EXPOSURE of the colour sensor is md_rgb_control.manual_exp). So when a mode becomes manual, the
values are found from the pictures: changed until the picture is as bright, or as warm, as the automatic one was.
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


SETTLE = 4          # pictures until a new value shows
TRIES = 12          # values tried for one mode
NEAR = 0.03         # near enough: the difference of the logarithms (3 %)
LONG = 330          # 33 ms: beyond it more gain comes before a longer exposure


def look_of(img):
    """{mode: what it decides, as a logarithm}. Green is not touched by the white balance."""
    b, g, r = (float(v) + 1 for v in img[::8, ::8].reshape(-1, 3).mean(axis=0))
    return {"auto_exposure": math.log(g), "auto_white_balance": math.log(r / b)}


class _Match:
    """The search for the manual values of one mode. x is log(light) or kelvin, y is from look_of()."""

    def __init__(self, flag, goal, x, reach, probe, slope):
        self.flag, self.goal, self.x = flag, goal, x
        self.reach, self.probe, self.slope = reach, probe, slope    # the longest step, the first one, y per x
        self.skip, self.tries, self.seen, self.best = SETTLE, 0, None, None

    def next(self, y):
        """The next x to try, or None when it is over."""
        off = y - self.goal
        if self.best is None or abs(off) < abs(self.best[0]):
            self.best = (off, self.x)
        self.tries += 1
        if abs(off) <= NEAR or self.tries >= TRIES:
            return None
        if self.seen and abs(self.x - self.seen[0]) > 1e-9:
            slope = (y - self.seen[1]) / (self.x - self.seen[0])
            if abs(slope) * self.reach < NEAR:
                return None                         # the picture does not follow
            self.slope = slope
        self.seen = (self.x, y)
        step = -off / self.slope if self.slope else self.probe
        self.skip = SETTLE
        return self.x + max(-self.reach, min(self.reach, step))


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
        self.guessed = False        # the last search did not reach the automatic picture
        self._read, self._look = {}, {}     # _look: the last picture of each mode while it was automatic
        self._matches = []          # searches: the first one is running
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
            return not (self._pending or self._reset or self._copy or self._working or self._matches)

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
                if self._allowed(n):        # what an automatic mode chooses is not known
                    values[n] = self._latest(n, r[3])
            return {"ranges": {n: list(r) for n, r in self.ranges.items() if n in NAMES}, "auto": auto,
                    "values": values, "problem": self.problem, "matching": bool(self._matches)}

    # --- only in the camera's thread ----------------------------------------
    @property
    def matching(self):
        return bool(self._matches)

    def look(self, sensor, img):
        """Every picture of the normal stream: remember what the automatic modes make of it, or go on searching."""
        now = look_of(img)
        for flag in FLAGS:
            if self.manual.get(flag, self.auto_default[flag]):
                self._look[flag] = now[flag]
        if not self._matches:
            return
        m = self._matches[0]
        if m.skip > 0:
            m.skip -= 1
            return
        x = m.next(now[m.flag])
        if x is not None:
            before = self._values(m.flag, m.x)
            m.x = x
            if self._values(m.flag, x) != before and self._put(sensor, m):
                return
        if abs(m.best[0]) > NEAR:
            self.guessed = True
        m.x = m.best[1]
        self._put(sensor, m)
        with self._lock:
            self._matches = self._matches[1:]

    def _values(self, flag, x):
        """{setting: value} for the x of a search."""
        if flag == "auto_white_balance":
            return {"white_balance": self._snap("white_balance", x)}
        light = math.exp(x)                         # the exposure it takes at the default gain
        if "gain" not in self.ranges:
            return {"exposure": self._snap("exposure", light)}
        _, high, _, usual = self.ranges["gain"]
        gain = usual if light <= LONG else min(high, usual * light / LONG)
        return {"exposure": self._snap("exposure", light * usual / gain), "gain": self._snap("gain", gain)}

    def _put(self, sensor, m):
        ok = True
        for n, v in self._values(m.flag, m.x).items():
            if self.manual.get(n) != v:
                if self._write(sensor, n, v):
                    self._keep(n, v)
                else:
                    ok = False
        return ok

    def _search(self, sensor, flag):
        """The mode is manual now: find the values that give the picture it had."""
        name = FLAGS[flag][1][0]
        if name not in self.ranges:
            return
        if flag not in self._look:                  # no picture yet
            self.guessed = True
            return
        usual = self.ranges[name][3]
        m = (_Match(flag, self._look[flag], math.log(max(usual, 1)), 2.0, 0, 0.5) if flag == "auto_exposure" else
             _Match(flag, self._look[flag], usual, 1200, 400, 0))
        self._put(sensor, m)
        with self._lock:
            self._matches = [*(o for o in self._matches if o.flag != flag), m]

    def apply(self, sensor, restart=False):
        """Write what is waiting. `restart`: a new stream, so write everything chosen again."""
        with self._lock:
            everything = restart or self._all
            reset, copy = self._reset, self._copy
            self._doing, self._pending = self._pending, {}
            self._reset = self._copy = self._all = False
            self._working = True
            if reset or copy or any(n in NAMES for n in self._doing):
                self._matches = []                  # the picture changes for another reason: keep what was found
            self._matches = [m for m in self._matches if m.flag not in self._doing]
            for m in self._matches:
                m.skip = SETTLE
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
        """The automatic modes become manual, with the same picture."""
        self.guessed = False
        for flag in FLAGS:
            if self.manual.get(flag, self.auto_default[flag]) and self._write(sensor, flag, False):
                self._keep(flag, False)
                self._search(sensor, flag)

    def _mode(self, sensor, flag, auto):
        auto = bool(auto)
        was = self.manual.get(flag, self.auto_default[flag])
        if not self._write(sensor, flag, auto):
            return
        self._keep(flag, auto)
        if auto:
            return
        names = [n for n in FLAGS[flag][1] if n in self.ranges]
        chosen = any(n in self._doing for n in names)
        start = {n: self._doing.pop(n, self.manual.get(n)) for n in names}
        if was and not chosen:                      # what was chosen earlier belongs to another light
            self.guessed = False
            self._search(sensor, flag)              # begin with the picture as it is
            return
        for n, v in start.items():                  # manual from the first picture on: all values are ours
            v = self._snap(n, self.ranges[n][3] if v is None else v)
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
