"""All settings of the machine in one file, data/settings.json. Only values that differ are saved."""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

DEFAULTS = {
    "pps": 6000,                    # speed of the moves; above 8000 the pulse queue has jammed
    "settle_s": 0.35,               # wait after a move, before looking
    "look_mm": [295.0, 190.0],      # nozzle [distance from the base, height] to look for coins: the lens is 51 mm
                                    # further out, so this puts the 29-34 cm pick zone well inside the picture
    "photo_mm": 250.0,              # camera to coin for the close-up (depth is blind below ~200)
    "grip_s": 0.5,                  # time for the vacuum to build
    "press_mm": 2.0,                # how far the sprung nozzle is pushed onto the coin
    "tool_offset_mm": None,         # [outward, sideways] from the camera to the nozzle; learned by calibration
    "touch_margin_mm": None,        # lens height above the nozzle tip; learned by calibration
    "drop_mm": None,                # nozzle [x, y, z] where the coins are let go; taught from the screen
    "reject_mm": None,              # the same for coins not recognised; None = with the others
    "double_mm": 4.0,               # the pile sank this much (up to 3 times) under one coin: maybe two (0 = no check)
    "rates_download": True,         # exchange rates from the ECB and the Bank of Italy, once a day
    "red_edges": True,              # send the recogniser a second picture: the relief edges drawn in red
    "ask_online": True,             # ask DeepSeek about a coin the user's own samples do not know
    "pump_fitted": False,
    "language": "it",
    "camera": {},                   # manual camera settings chosen on the screen; empty = all automatic
}


class Settings:
    def __init__(self, path=os.path.join(DATA, "settings.json")):
        self.path = path
        self.changed = None             # called with (key, old, new) after a change is saved
        self._v = {}
        try:
            with open(path) as f:
                d = json.load(f)
            self._v = {k: v for k, v in d.items() if k in DEFAULTS}
        except FileNotFoundError:
            pass
        # A damaged file raises: starting with forgotten calibration would send the nozzle to the wrong place.

    def __getitem__(self, k):
        d = DEFAULTS[k]
        return self._v.get(k, d)

    def __setitem__(self, k, v):
        if k not in DEFAULTS:
            raise KeyError(k)
        old = self[k]
        self._v[k] = v
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self._v, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        if self.changed and old != v:
            self.changed(k, old, v)
