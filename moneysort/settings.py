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
    "bins": {},                     # "0".."8" -> [x, y, z]; the ones missing are placed in an arc
    "bin_kinds": {},                # "1".."8" -> coin key, for bins reserved by hand
    "pump_fitted": False,
    "language": "it",
}


class Settings:
    def __init__(self, path=os.path.join(DATA, "settings.json")):
        self.path = path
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
        v = self._v.get(k, d)
        return dict(v) if isinstance(v, dict) else v

    def __setitem__(self, k, v):
        if k not in DEFAULTS:
            raise KeyError(k)
        self._v[k] = v
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self._v, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
