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

from moneysort.domain import kinematics
from moneysort.domain.coins import CoinId
from moneysort.domain.kinematics import JointAngles, Point
from moneysort.hardware.camera import Camera

TABLE_Z = -10.0
CAM_OUT, CAM_SIDE, CAM_UP = 51.0, 3.0, 47.0     # lens from nozzle tip, mm (docs/CAMERA_MOUNT.md; 3 = mounting error)
FX, W, H = 615.0, 640, 480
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

    def jog(self, rates=None, cart=None, ttl=None, arm_frame=False):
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


class SimCamera(Camera):
    def __init__(self, arm, coins):
        super().__init__()
        self._run = False
        self.ok, self.error, self.desc = True, None, "simulated"
        self.arm, self.coins = arm, coins
        self._depth_scale = 0.001
        self._table = np.random.default_rng(7).integers(60, 190, (SY // 12, SX // 12), np.uint8)
        g = cv2.resize(self._table, (SX, SY), interpolation=cv2.INTER_CUBIC)
        self._table = cv2.addWeighted(cv2.merge([g, g, g]), 0.25, np.full((SY, SX, 3), (75, 95, 115), np.uint8), 0.75, 0)

    def wait_new(self, n, timeout, giveup=lambda: False):
        return True                                       # drawn when asked for: always new

    @staticmethod
    def _deproject(intr, x, y, d):
        return [(x - intr.ppx) / intr.fx * d, (y - intr.ppy) / intr.fy * d, d]

    def _render(self):
        table, top = self._table.copy(), np.full((SY, SX), TABLE_Z, np.float32)
        for c in sorted(self.coins, key=lambda c: c.z):
            o = (round((c.x - X0) * S * 16), round((c.y - Y0) * S * 16))
            col = COINS[c.key][1]
            circ = lambda img, r, v, t=-1: cv2.circle(img, o, round(r * S * 16), v, t, cv2.LINE_AA, 4)  # noqa: E731
            circ(table, c.r, tuple(v * .8 for v in col))
            circ(table, c.r - 0.7, col)
            circ(table, c.r * .72, tuple(v * .8 for v in col), 2)
            cv2.circle(top, (o[0] // 16, o[1] // 16), round(c.r * S), c.z, -1)
        tip, yaw = self.arm.tip(), math.radians(self.arm.ang.z)
        cs, sn = math.cos(yaw), math.sin(yaw)
        cx, cy = tip.x + CAM_OUT * cs - CAM_SIDE * sn, tip.y + CAM_OUT * sn + CAM_SIDE * cs
        lens = tip.z + CAM_UP
        k = FX / max(lens - (TABLE_Z + 2), 20)
        # table px -> picture px. Outward is up in the picture, sideways (left of the arm) is left.
        a = np.array([[k * sn / S, -k * cs / S], [-k * cs / S, -k * sn / S]])
        m = np.column_stack([a, np.array([W / 2, H / 2]) - a @ np.array([(cx - X0) * S, (cy - Y0) * S])])
        img = cv2.warpAffine(table, m, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        z = cv2.warpAffine(top, m, (W, H), flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_REPLICATE)
        with self._lock:
            self._color, self._depth = img, (lens - z).clip(0, 65535).astype(np.uint16)
            self._intr = SimpleNamespace(fx=FX, fy=FX, ppx=W / 2, ppy=H / 2)

    def jpeg(self):
        self._render()
        return super().jpeg()

    def frame(self):
        self._render()
        return super().frame()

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
            self.held = max(near, key=lambda c: c.z)
            self.coins.remove(self.held)

    def release(self):
        self.gripping = False
        if self.held:
            self.dropped.append((self.held.key, self.arm.tip()))
            self.held = None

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
        if self.fail:
            raise self.fail.pop(0)
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), 1)
        h = img.shape[0]
        col = np.median(img[round(h * .09):round(h * .15), h // 2 - 15:h // 2 + 15].reshape(-1, 3), axis=0)
        self.asked.append(diameter_mm)
        key = min(COINS, key=lambda k: abs(COINS[k][0] - diameter_mm) * 40 + np.abs(np.array(COINS[k][1]) - col).sum())
        if self.only is not None and key not in self.only:
            return None
        from decimal import Decimal
        cur, amount = key.split(":")
        return CoinId(cur, Decimal(amount), "", 0.95)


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
