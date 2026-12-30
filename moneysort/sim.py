"""A pretend machine: same interface as the real arm, camera, pump and recogniser, no hardware.

The camera picture is drawn from where the arm is, so the real detection, centring and measuring code runs
on it. It checks the logic, not the mechanics: no slip, no vibration, no bad light.
"""
import math
import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace

import cv2
import numpy as np

from moneysort.domain import circulation, kinematics
from moneysort.domain.coins import CoinId
from moneysort.domain.kinematics import JointAngles, Point
from moneysort.hardware.camera import Camera, rescale

TABLE_Z = -10.0
CAM_OUT, CAM_SIDE, CAM_UP = 51.0, 3.0, 47.0     # lens from nozzle tip, mm (docs/CAMERA_MOUNT.md; 3 = mounting error)
FX, W, H = 615.0, 640, 480
STILL = (922.5, 1280, 720)      # focal length and size of the sharp picture, as on USB 2
DROP = (262.0, 262.0, 120.0)     # where the simulated machine lets the coins go
S, X0, Y0, SX, SY = 3.0, 150.0, -200.0, 1200, 1200     # table picture: px per mm, corner, size

COINS = {   # key: (diameter mm, BGR)
    "EUR:2": (25.75, (150, 190, 200)), "EUR:1": (23.25, (190, 200, 200)), "EUR:0.5": (24.25, (70, 180, 215)),
    "EUR:0.2": (22.25, (80, 185, 210)), "USD:0.25": (24.26, (185, 190, 190)), "USD:0.01": (19.05, (60, 100, 185)),
    "RUB:5": (25.0, (175, 180, 185)), "CNY:1": (25.0, (195, 200, 200)), "JPY:100": (22.6, (200, 205, 205)),
    "GBP:0.1": (24.5, (180, 190, 195)),
}


@dataclass
class SimCoin:
    key: str
    x: float
    y: float
    z: float = TABLE_Z + 2.0        # height of its top face

    @property
    def r(self):
        return COINS[self.key][0] / 2


class SimArm:
    """The part of app.controller.ArmController that the job and the service page use."""

    def __init__(self, homed=True, speed=0.0):
        self.ang = JointAngles(0.0, 0.0, 0.0)
        self.homed = {"x", "y"} if homed else set()
        self.estopped, self.moving = False, False
        self.speed = speed                    # seconds per move
        self.on_move = None                   # test hook, called in the middle of a move
        self.moves = []

    def tip(self):
        return kinematics.forward(self.ang)

    def _travel(self, target):
        if self.estopped:
            raise RuntimeError("e-stopped: re-enable before moving")
        self.moving = True
        a = self.ang
        n = max(1, round(self.speed / 0.05))
        try:
            for i in range(1, n + 1):
                if self.speed:
                    time.sleep(0.05)
                if self.on_move:
                    self.on_move()
                if self.estopped:             # as on the real arm: the move just returns
                    return
                f = i / n
                self.ang = JointAngles(*(getattr(a, k) + (getattr(target, k) - getattr(a, k)) * f for k in "xyz"))
        finally:
            self.moving = False

    def move_to(self, p, pps=None):
        if not {"x", "y"} <= self.homed:
            raise RuntimeError("home x & y before move_to")
        self._travel(kinematics.inverse(p))
        self.moves.append(p)

    def home(self, pps=None):
        self._travel(JointAngles(0.0, 0.0, 0.0))
        if not self.estopped:
            self.homed = {"x", "y"}

    def return_zero(self, pps=None):
        self._travel(JointAngles(0.0, 0.0, 0.0))

    nudging = False

    def nudge(self, rates=None, cart=None, arm_frame=False):
        self.jog({k: v * 10 for k, v in (rates or {}).items()}, cart and [v * 10 for v in cart])     # jog does a tenth

    def jog(self, rates=None, cart=None, ttl=None, arm_frame=False, ramp_s=None):
        if self.estopped:
            raise RuntimeError("e-stopped: re-enable before moving")
        if cart:                              # (outward, sideways, up) mm/s, a tenth of a second at a time
            t = self.tip()
            c, n = math.cos(math.radians(self.ang.z)), math.sin(math.radians(self.ang.z))
            o, d, u = (v * 0.1 for v in cart)
            q = Point(t.x + o * c - d * n, t.y + o * n + d * c, t.z + u)
            if kinematics.reachable(q):
                self.ang = kinematics.inverse(q)
            return
        a = {k: getattr(self.ang, k) + (rates or {}).get(k, 0) * 0.1 for k in "xyz"}
        self.ang = JointAngles(min(0, max(-90, a["x"])), min(80, max(0, a["y"])), a["z"])

    def zero(self):
        pass

    def disable(self):
        self.estopped = True
        self.homed = set()

    def enable(self):
        self.estopped = False

    def status(self):
        return {"joints": {k: getattr(self.ang, k) for k in "xyz"}, "moving": self.moving, "enabled": not self.estopped,
                "estopped": self.estopped, "home": {}, "homed": sorted(self.homed), "debug": {"last_error": None}}

    def close(self):
        pass


class SimSensor:
    """The colour sensor of a D435: its ranges, and it only remembers what is written."""
    RANGES = {"enable_auto_exposure": (0, 1, 1, 1), "enable_auto_white_balance": (0, 1, 1, 1),
              "exposure": (1, 10000, 1, 156), "gain": (0, 128, 1, 64), "white_balance": (2800, 6500, 10, 4600),
              "sharpness": (0, 100, 1, 50), "contrast": (0, 100, 1, 50), "brightness": (-64, 64, 1, 0),
              "saturation": (0, 100, 1, 64), "gamma": (100, 500, 1, 300), "backlight_compensation": (0, 1, 1, 0),
              "power_line_frequency": (0, 3, 1, 3)}
    AUTO = {"exposure": 156, "gain": 64, "white_balance": 4600}     # what the pretend automatic mode chooses

    def __init__(self):
        self.values = {n: r[3] for n, r in self.RANGES.items()}

    def supports(self, name):
        return name in self.RANGES

    def range(self, name):
        return self.RANGES[name]

    def get(self, name):
        return self.values[name]

    def set(self, name, value):
        self.values[name] = value

    def show(self, img):
        """The picture as these settings would take it."""
        v, a = self.values, self.AUTO
        light = 1.0 if v["enable_auto_exposure"] else v["exposure"] * max(v["gain"], 1) / (a["exposure"] * a["gain"])
        warm = 0.0 if v["enable_auto_white_balance"] else (v["white_balance"] - a["white_balance"]) / 8000
        if light == 1.0 and not warm and not v["brightness"]:
            return img
        scale = np.array([light * (1 - warm), light, light * (1 + warm)], np.float32)        # blue, green, red
        return (img * scale + v["brightness"]).clip(0, 255).astype(np.uint8)


class SimCamera(Camera):
    def __init__(self, arm, coins):
        super().__init__()
        self._run = False
        self.ok, self.error, self.desc = True, None, "simulated"
        self.arm, self.coins = arm, coins
        self.fps, self.sensor, self._tuning = 6, SimSensor(), threading.Lock()
        self._depth_scale = 0.001
        self._table = np.random.default_rng(7).integers(60, 190, (SY // 12, SX // 12), np.uint8)
        g = cv2.resize(self._table, (SX, SY), interpolation=cv2.INTER_CUBIC)
        self._table = cv2.addWeighted(cv2.merge([g, g, g]), 0.25, np.full((SY, SX, 3), (75, 95, 115), np.uint8), 0.75, 0)

    def wait_new(self, n, timeout, giveup=lambda: False):
        return True                                       # drawn when asked for: always new

    @staticmethod
    def _deproject(intr, x, y, d):
        return [(x - intr.ppx) / intr.fx * d, (y - intr.ppy) / intr.fy * d, d]

    @staticmethod
    def _optics(fx, w, h):
        return SimpleNamespace(fx=fx, fy=fx, ppx=w / 2, ppy=h / 2)

    def _draw(self, fx, w, h):
        """(picture, distance of every pixel in mm)"""
        tip, yaw = self.arm.tip(), math.radians(self.arm.ang.z)
        cs, sn = math.cos(yaw), math.sin(yaw)
        cx, cy = tip.x + CAM_OUT * cs - CAM_SIDE * sn, tip.y + CAM_OUT * sn + CAM_SIDE * cs
        lens = tip.z + CAM_UP
        # base frame -> picture, times the scale. Outward is up in the picture, sideways (left of the arm) is left.
        turn = np.array([[sn, -cs], [-cs, -sn]])
        a = turn * fx / max(lens - TABLE_Z, 20) / S
        m = np.column_stack([a, np.array([w / 2, h / 2]) - a @ np.array([(cx - X0) * S, (cy - Y0) * S])])
        img = cv2.warpAffine(self._table, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        z = np.full((h, w), TABLE_Z, np.float32)
        for c in sorted(self.coins, key=lambda c: c.z):
            k = fx / max(lens - c.z, 20)
            u, v = np.array([w / 2, h / 2]) + turn @ np.array([c.x - cx, c.y - cy]) * k
            o, col = (round(u * 16), round(v * 16)), COINS[c.key][1]
            circ = lambda r, v, t=-1: cv2.circle(img, o, round(r * k * 16), v, t, cv2.LINE_AA, 4)  # noqa: E731
            circ(c.r, tuple(v * .8 for v in col))
            circ(c.r - 0.7, col)
            circ(c.r * .72, tuple(v * .8 for v in col), 2)
            cv2.circle(z, (o[0] // 16, o[1] // 16), round(c.r * k), c.z, -1)
        self.tune()
        raw, img = img, self.sensor.show(img)
        with self._tuning:
            self.controls.look(self.sensor, img)
            while self.controls.matching:                 # many pictures of the real camera
                img = self.sensor.show(raw)
                self.controls.look(self.sensor, img)
        return img, (lens - z).clip(0, 65535).astype(np.uint16)

    def tune(self):
        """There is no camera thread here: what is waiting is written before a picture."""
        with self._tuning:
            if self.controls.due():
                self.controls.apply(self.sensor)

    def _render(self):
        img, depth = self._draw(FX, W, H)
        with self._lock:
            self._color, self._depth, self._intr = img, depth, self._optics(FX, W, H)

    def still(self, px, py, r, giveup=lambda: False):
        return (self._draw(*STILL)[0], *rescale(px, py, r, self._optics(FX, W, H), self._optics(*STILL)))

    def jpeg(self):
        self._render()
        return super().jpeg()

    def frame(self):
        self._render()
        return super().frame()

    def depth_mm(self, px, py, r):
        self._render()
        return super().depth_mm(px, py, r)

    def detect(self, **p):
        self._render()
        return super().detect(**p)

    def mark_ref(self):
        self._render()
        return super().mark_ref()

    def shift(self):
        self._render()
        return super().shift()


class SimGripper:
    def __init__(self, arm, coins):
        self.arm, self.coins = arm, coins
        self.held, self.gripping = None, False
        self.dropped = []                     # (key, Point) of every coin let go
        self.fail = 0                         # the next n picks slip
        self.nudge = 0                        # the next pick pushes the coin this many mm aside instead
        self.double = 0                       # the next n picks also lift the coin below
        self.extra = None

    def grip(self, ttl=2.0):
        self.gripping = True

    def keepalive(self):
        """Called while gripping; takes the coin once the nozzle touches it."""
        if not self.gripping or self.held:
            return
        t = self.arm.tip()
        near = [c for c in self.coins if math.hypot(c.x - t.x, c.y - t.y) < min(5.0, c.r) and t.z <= c.z + 0.5]
        if near:
            if self.fail:
                self.fail -= 1
                self.gripping = False
                return
            near.sort(key=lambda c: -c.z)
            if self.nudge:
                near[0].y += self.nudge
                self.nudge, self.gripping = 0, False
                return
            self.held = near[0]
            self.coins.remove(self.held)
            if self.double and len(near) > 1:
                self.double -= 1
                self.extra = near[1]
                self.coins.remove(self.extra)

    def release(self):
        self.gripping = False
        t = self.arm.tip()
        for c in filter(None, (self.extra, self.held)):
            if math.hypot(t.x - 320, t.y) < 170:                     # let go over the pile: it lies there again
                c.x, c.y = t.x, t.y + (0 if c is self.held else 30)   # a second coin falls beside it
                self.coins.append(c)
            else:
                self.dropped.append((c.key, t))
        self.held = self.extra = None

    def close(self):
        pass


class SimRecogniser:
    """Answers from the measured diameter and colour of the drawn coins."""

    def __init__(self, delay=0.0, only=None):
        self.delay, self.only = delay, only      # only = the kinds it knows; others are "unknown"
        self.fail = []                           # exceptions to raise first
        self.asked = []

    def identify(self, jpeg, diameter_mm=None):
        time.sleep(self.delay)
        try:
            error = self.fail.pop(0)             # two threads may ask at once
        except IndexError:
            pass
        else:
            raise error
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), 1)
        h = img.shape[0]
        col = np.median(img[round(h * .09):round(h * .15), h // 2 - 15:h // 2 + 15].reshape(-1, 3), axis=0)
        self.asked.append(diameter_mm)
        key = min(COINS, key=lambda k: abs(COINS[k][0] - (diameter_mm or COINS[k][0])) * 40 + np.abs(np.array(COINS[k][1]) - col).sum())
        if self.only is not None and key not in self.only:
            return None
        from decimal import Decimal
        cur, amount = key.split(":")
        kind = circulation.COINS[cur][next(v for v in circulation.COINS[cur] if Decimal(v) == Decimal(amount))][0][1][0]
        metal = {"C": "copper", "Y": "yellow", "S": "silver", "B": "bimetal, yellow centre"}[kind]
        return CoinId(cur, Decimal(amount), "", 0.95, metal=metal, read=amount)


def rig(keys=("EUR:2", "USD:0.25", "RUB:5"), speed=0.0, homed=True, gripper=True):
    """A simulated machine with one coin per key, spread where the arm can pick them."""
    spots = [(312, 0), (312, 32), (312, -32), (305, 64), (305, -64), (300, 95), (300, -95), (288, 124), (288, -124)]
    coins = []
    for i, k in enumerate(keys):
        ang = math.atan2(spots[i % 9][1], spots[i % 9][0])
        coins.append(SimCoin(k, 314 * math.cos(ang), 314 * math.sin(ang), TABLE_Z + 2.0 + 2.0 * (i // 9)))
    arm = SimArm(homed, speed)
    r = SimpleNamespace(arm=arm, coins=coins, camera=SimCamera(arm, coins),
                        gripper=SimGripper(arm, coins) if gripper else None, lock=threading.Lock())
    return r
