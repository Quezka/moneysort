"""The machine's side of the camera page: commands, saving, and the event log. Only machine.py uses it.

A change is saved and logged once it is finished: after QUIET_S without another one, however often a key repeated.
"""
import logging
import time

from moneysort.hardware.controls import FLAGS, NAMES, number

log = logging.getLogger("moneysort.machine")

QUIET_S = 1.0


class CameraSettings:
    def __init__(self, camera, settings, events, tell):
        self.cam, self.set, self.events, self.tell = camera, settings, events, tell
        self.ctl = getattr(camera, "controls", None)
        self._dirty, self._copied, self._at, self._refused = False, False, 0.0, 0
        self._touched = set()           # the settings the operator has changed since the last save
        if self.ctl:
            self.ctl.load(settings["camera"])

    def command(self, what, name=None, value=None, way=0, fast=False):
        if not self.cam.ok:
            raise RuntimeError(f"camera not ready: {self.cam.error}")
        ctl = self.ctl
        if ctl is None or not ctl.snapshot()["ranges"]:
            raise RuntimeError("the camera does not offer these settings")
        if what == "reset":
            ctl.reset()
            self._dirty = self._copied = False
            self._touched.clear()
            self.set["camera"] = {}
            self.events.add("sensor_reset")
            return
        if what == "copy":
            ctl.copy_auto()
            self._copied = True
        elif what == "step" and name in NAMES:
            ctl.step(name, way, bool(fast))
        elif what == "set" and ((name in FLAGS and isinstance(value, bool)) or (name in NAMES and number(value))):
            ctl.set(name, value)
        else:
            raise RuntimeError("unknown command")
        self._touched.add(name)
        self._dirty, self._at = True, time.monotonic()

    def state(self):
        if self.ctl is None:
            return None
        return {**self.ctl.snapshot(), "fps": getattr(self.cam, "fps", None)}

    def tick(self):
        """Called again and again by the thread that runs the commands."""
        ctl = self.ctl
        if ctl is None:
            return
        try:
            n, name = ctl.refused
            if n != self._refused:
                self._refused = n
                self.events.add("sensor_refused", name="cam_" + name)
                self.tell(f"the camera does not accept this value: {LABELS[name]}", bad=True)
            if self._dirty and ctl.idle() and (self._copied or time.monotonic() - self._at >= QUIET_S):
                self.save()
        except Exception as e:                          # a full disk must not end the machine
            log.warning("camera settings not saved: %s", e)

    def save(self):
        """Keep what the camera has accepted, and note what changed."""
        if not self._dirty:
            return
        copied, self._dirty, self._copied = self._copied, False, False
        touched, self._touched = self._touched, set()
        old, new = self.set["camera"], dict(self.ctl.manual)
        old = old if isinstance(old, dict) else {}
        if old == new:
            return
        self.set["camera"] = new
        if copied:
            e = new.get("exposure")
            self.events.add("sensor_copied", ms=e and round(e / 10, 1), gain=new.get("gain"),
                            kelvin=new.get("white_balance"))
            if self.ctl.guessed:
                self.tell("the camera does not report its automatic values: check the picture", bad=True)
            return
        for name in (*FLAGS, *NAMES):
            if name not in touched or name not in new:  # what came with a switch to manual was not chosen
                continue
            before = old.get(name, self.ctl.auto_default[name] if name in FLAGS else self.ctl.ranges.get(name, [None] * 4)[3])
            if before != new[name]:
                self.events.add("sensor_set", name="cam_" + name, new=_said(name, new[name]), old=_said(name, before))


LABELS = {"auto_exposure": "Exposure mode", "auto_white_balance": "White balance mode", "exposure": "Exposure",
          "gain": "Gain", "white_balance": "White balance", "sharpness": "Sharpness", "contrast": "Contrast",
          "brightness": "Brightness", "saturation": "Saturation", "gamma": "Gamma",
          "backlight_compensation": "Backlight compensation", "power_line_frequency": "Mains frequency"}


def _said(name, v):
    """A value as the event log keeps it."""
    if v is None:
        return None
    if name in FLAGS:
        return "cam_auto" if v else "cam_manual"
    if name == "power_line_frequency":
        return {0: "cam_off", 1: "50 Hz", 2: "60 Hz", 3: "cam_auto"}.get(int(v), int(v))
    if name == "exposure":
        return round(v / 10, 1)
    return int(v) if v == int(v) else v
