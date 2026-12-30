"""The counting job: look, choose the top coin of the pile, photograph it, pick it, ask what it is, drop it, count it.

Runs in its own thread and talks to a `rig` (arm, camera, gripper: real or sim.py). Positions relative to the
arm are (outward, sideways): along the arm, and to its left. The camera turns with the base, so the picture
moves the same way for the same outward/sideways step wherever the arm points.

    Stopped = somebody pressed STOP: end at once, let go of the coin, count nothing.
    Trouble = a person is needed: pause, keep holding the coin, carry on when they press Resume.

Every coin goes to one place; those not recognised too, unless a place of their own was taught. The camera is the
only sensor, and it cannot see the nozzle. So the pick is judged by the coin's place afterwards:
  - a coin still there, or lying close by: noticed, tried again;
  - two coins lifted together: suspected if the pile sank by about two or three coins (`double_mm`), so not for two thin
    ones or over a deeper hole. A small hole looks the same, so it is put back and tried once more, then counted as one;
  - a coin lost on the way to the drop place: not noticed. It takes a vacuum sensor, or scales under the box.
"""
import json
import logging
import math
import os
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

import cv2
import numpy as np

from moneysort import vision
from moneysort.domain import centering, eye, kinematics
from moneysort.domain.coins import Verdict, judge
from moneysort.domain.kinematics import JointAngles, Point
from moneysort.events import Silent
from moneysort.measure import Measured, balance, crop_jpeg, locate, measure
from moneysort.recognise import Offline, Refused

log = logging.getLogger("moneysort.job")

PROBE_MM = 20.0
MOUNT_MM = [51.0, 0.0]       # lens from nozzle as designed (docs/CAMERA_MOUNT.md), until calibration measures it
CENTRED_PX = 12
MIN_RESPONSE = 0.15          # below this the measured picture shift is not trusted
GATE_PX = 45                 # a coin further than this from where it should be is another coin
FOLLOW_TRIES = 4             # pictures looked at before a coin followed during a move counts as lost
SAME_SIZE = (0.75, 1.33)     # the coin followed, seen again, over the size it should have
DEPTH_AGREES = 0.03          # m: a distance read this far from the one the move predicts is not believed
NEAR_M = 0.2                 # vision.py takes no depth nearer than this
MIN_R_PX = 12                # a 16 mm coin seen from the starting height is only ~14 px in radius
NEAR_R_PX = (36, 130)        # coins nearer than the depth can measure
MIN_MM, MAX_MM = 13.0, 42.0  # sizes a coin can have
MAX_FAILS = 3
RETRIES = 3
LOOK_GAP = 230.0             # lens this far above the top of the pile when looking: the depth is blind below ~200
LOOK_HIGHEST = 290.0         # nozzle height to look from when the pile's height is not known
VIEW_MM = 200.0              # a coin let go nearer than this to the middle of the view could be counted again
SAME = 0.01                  # two pictures of a coin's place differ less than this if nothing changed there
SEEN_ABOUT = 0.1             # rims seen this much less than the best one's are as good
SAME_LEVEL_MM = 15.0         # coins this much below the top one may go first; the camera still clears the pile


class Stopped(Exception):
    pass


class Trouble(Exception):
    pass


class Skip(Exception):
    """This coin cannot be done now; try again or another one."""


class Doubt(Skip):
    """Maybe two coins came up together: they were put back."""


class NotSharp(NamedTuple):
    """Why the high-resolution picture was not used."""
    why: str
    picture: object = None       # the picture (BGR), None if there was none
    expected: tuple | None = None        # (px, py, r) where the coin should have been in it
    found: tuple | None = None           # the most likely thing seen in it


class Shot(NamedTuple):
    coin: dict
    jpeg: bytes                  # the close-up for the recogniser
    mm: float | None             # diameter; None without a valid distance
    picture: object              # the whole picture the close-up was cut from (BGR)
    seen: Measured               # the coin in it
    refused: NotSharp | None     # why this is not the high-resolution picture; None = it is
    colours: list | None = None  # what its blue, green and red were multiplied by, to undo a wrong white balance


class CoinJob:
    library = None                                # the user's own samples (library.py), given by the machine

    def __init__(self, rig, settings, tally, recogniser, photos=None, events=None):
        self.rig, self.arm, self.cam, self.grip = rig, rig.arm, rig.camera, rig.gripper
        self.set, self.tally, self.recogniser = settings, tally, recogniser
        self.photos = photos                      # directory for the close-ups, or None
        self.events = events or Silent()
        self._n = self._done = 0                  # coins tried and coins finished in this count, for the log
        self.phase, self.message = "idle", ""     # shown on the screen
        self.current = None                       # label of the coin in hand
        self.target = None                        # (px, py, r) of the chosen coin while the arm stands still
        self.waiting = False                      # paused, by the user or by Trouble
        self._stop, self._go = threading.Event(), threading.Event()
        self._go.set()
        self._thread = None
        self._holding = False
        self._turn = None                         # how the camera is rotated in its mount, learned on the first coin
        self._unmeasured = []                     # round things of the last look without a usable distance
        self._doubted = False                     # the last pick was put back by Doubt: accept the next one
        self._top = None                          # height of the highest coin seen last, None = not known
        self._pool = ThreadPoolExecutor(4, thread_name_prefix="ask")
        self._twins = ThreadPoolExecutor(8, thread_name_prefix="question")     # two for each of the 4: nobody waits for a place

    # --- control (called from other threads) --------------------------------
    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, mode="count"):
        """With a pump every coin is moved to the drop place; without, the coins in view are only counted."""
        if self.running:
            raise RuntimeError("already running")
        if mode != "count":
            raise ValueError(mode)
        st = self.arm.status()
        if st["estopped"]:
            raise RuntimeError("the motors are off: enable them first")
        if not {"x", "y"} <= set(st["homed"]):
            raise RuntimeError("home the arm first")
        if not self.cam.ok:
            raise RuntimeError(f"camera not ready: {self.cam.error}")
        if self.grip:
            if self.set["tool_offset_mm"] is None or self.set["touch_margin_mm"] is None:
                raise RuntimeError("calibrate the nozzle first")
            if self.set["drop_mm"] is None:
                raise RuntimeError("teach the drop place first")
        self._stop.clear()
        self._go.set()
        self.waiting, self.message = False, ""
        self._thread = threading.Thread(target=self._run, daemon=True, name="job")
        self._thread.start()

    def pause(self):
        """Finish the coin in hand, then wait."""
        if self.running:
            self._go.clear()

    def resume(self):
        self._go.set()

    def stop(self):
        """End the job. Cutting the motors is the caller's: arm.disable()."""
        self._stop.set()
        self._go.set()

    def join(self, timeout=None):
        if self._thread:
            self._thread.join(timeout)

    # --- nozzle calibration (service page; the job must not be running) -----
    def observe(self):
        """Step 1: see the one coin on the table from the looking place. Returns what `learn_touch` needs."""
        self._stop.clear()
        look = Point(self.set["look_mm"][0], 0.0, self.set["look_mm"][1])
        self._move(look)
        for again in (True, False):
            coins = self._look()
            if len(coins) != 1:
                raise Trouble(f"put exactly one coin under the camera (I see {len(coins)})")
            if again:
                try:
                    self._learn(coins[0])
                except Skip as e:
                    raise Trouble(str(e)) from None
                self._move(look)
        mid, fx = self._optics()
        c, tip = coins[0], self._tip()
        self.target = (c["px"], c["py"], c["r"])
        return {"px": (c["px"], c["py"]), "tip": tip, "depth": c["depth_m"] * 1000, "mid": mid, "fx": fx}

    def learn_touch(self, seen):
        """Step 2: the nozzle now touches the middle of that coin."""
        t, tip = self._tip(), seen["tip"]
        off = eye.learn_offset(seen["px"], (tip.x, tip.y), (t.x, t.y), seen["mid"], seen["fx"], seen["depth"], self._turn)
        margin = t.z - tip.z + seen["depth"]
        if math.hypot(off[0] - MOUNT_MM[0], off[1] - MOUNT_MM[1]) > 40 or not 0 < margin < 120:
            raise Trouble("that cannot be right: the nozzle must touch the same coin the camera saw")
        self.set["tool_offset_mm"], self.set["touch_margin_mm"] = [round(v, 2) for v in off], round(margin, 2)

    # --- one look closer (the page Test a coin; the job must not be running) -
    def approach(self):
        """Above the coin nearest the middle and down to the photo distance, exactly as when counting, and stay there.
        It needs no calibrated nozzle: heights come from the camera, and the nozzle ends far above the coin."""
        self._stop.clear()
        try:
            coin = self._middle_coin()
            if not coin["depth_ok"]:
                raise Trouble("I cannot measure how far the coin is: raise the arm")
            if self._turn is None:
                coin = self._learn(self._make_room(coin))
            self._descend(self._centre(coin))
        finally:
            self.target = None

    def _make_room(self, coin):
        """Just homed, the arm stands too high to go in or out: straight down until it can, the coin staying in view."""
        tip = self._tip()
        r = math.hypot(tip.x, tip.y)
        for down in range(0, max(1, int(coin["depth_m"] * 1000 - self.set["photo_mm"])), 10):
            z = tip.z - down
            if all(kinematics.reachable(Point(tip.x * k, tip.y * k, z)) for k in (1, 1 + PROBE_MM / r)) or \
                    all(kinematics.reachable(Point(tip.x * k, tip.y * k, z)) for k in (1, 1 - PROBE_MM / r)):
                return self._go_and_find(coin, Point(tip.x, tip.y, z)) if down else coin
        return coin                                    # _learn says that there is no room

    # --- run ----------------------------------------------------------------
    def _run(self):
        self._n = self._done = 0
        t0 = time.monotonic()
        self.events.clear("job_error", acked=True)
        self.events.add("job_start")
        try:
            self._high = self._high_pose()
            self._look_pose = Point(self.set["look_mm"][0], 0.0, self.set["look_mm"][1])
            self.message = (self._move_all if self.grip else self._count)() or "done"
            self.events.add("job_done", coins=self._done, seconds=round(time.monotonic() - t0), message=self.message)
        except Stopped:
            self.message = "stopped"
            self.events.add("job_stopped", coins=self._done)
        except Exception as e:
            log.exception("job failed")
            self.message = f"error: {e}"
            self.events.alarm("job_error", latched=True, why=str(e) or type(e).__name__)
        finally:
            self._let_go()
            self.phase, self.current, self.target, self.waiting = "idle", None, None, False

    def _check(self):
        if self._stop.is_set() or self.arm.status()["estopped"]:
            raise Stopped

    def _gate(self):
        """Between coins: wait here while paused."""
        self._check()
        if not self._go.is_set():
            self._wait("paused")

    def _wait(self, message):
        self.message, self.waiting = message, True
        if message == "paused":
            self.events.add("job_paused")
        while not self._go.wait(0.1):
            self._check()
        self.waiting, self.message = False, ""
        self.events.add("job_resumed")
        self._top = None                           # they may have added coins meanwhile
        self._check()

    def _trouble(self, message):
        log.warning("needs a person: %s", message)
        self._go.clear()
        self.events.alarm("needs_help", why=message)
        try:
            self._wait(message)
        finally:
            self.events.clear("needs_help", acked=True)

    def _sleep(self, s):
        if self._stop.wait(s):
            raise Stopped

    # --- moving -------------------------------------------------------------
    def _tip(self):
        return kinematics.forward(JointAngles(**{k: self.arm.status()["joints"][k] for k in "xyz"}))

    def _move(self, p, settle=True):
        self._check()
        self.target = None
        for attempt in (0, 1):
            try:
                self.arm.move_to(p, self.set["pps"])
                break
            except RuntimeError as e:
                self._check()
                if "TX queue" not in str(e) or attempt:
                    raise
                self._sleep(5.0)                   # the controller frees the queue by itself
        self._check()                              # a stopped move returns normally: never go on from it
        if settle:
            self._sleep(self.set["settle_s"])
            self._new_picture(2)                   # the first may have been taken, or be half exposed, during the move

    def _new_picture(self, n=1):
        if not self.cam.wait_new(n, 5.0, self._stop.is_set):
            self._check()
            raise Trouble("no picture from the camera")

    def _high_pose(self):
        """Where the arm turns: as high as it can be with 45 mm of room every way, pointing forward."""
        p = kinematics.forward(JointAngles(0.0, 0.0, 0.0))
        best = None
        for dz in range(0, 151, 10):
            for dr in range(-150, 101, 10):
                q = Point(p.x + dr, 0.0, p.z - dz)
                if all(kinematics.reachable(Point(q.x + a, b, q.z)) for a, b in ((45, 0), (-45, 0), (0, 45), (0, -45))):
                    d = dr * dr + dz * dz
                    if best is None or d < best[0]:
                        best = (d, q)
        return best[1]

    # --- seeing -------------------------------------------------------------
    def _look(self, tries=3):
        """Coins in view with a depth; looks again if there are none, since a single picture can miss them."""
        for i in range(tries):
            found, _ = self.cam.detect(require_depth=False, min_r=MIN_R_PX)
            self._unmeasured = [c for c in found if not c["depth_ok"]]
            coins = self._whole([c for c in found if c["depth_ok"]])
            if coins:
                return coins
            if i + 1 < tries:
                self._sleep(0.3)
        return []

    def _middle_coin(self):
        """The coin nearest the middle of the view, also one too near for the depth (depth_ok False, depth_m 0)."""
        for i in range(RETRIES):
            self._new_picture(2)                   # the coin may have been laid there a moment ago
            mid = self._optics()[0]
            coin = centering.nearest(self._whole(self.cam.detect(require_depth=False, min_r=MIN_R_PX)[0]), mid)
            if coin is None or not coin["depth_ok"]:                     # maybe near, so large: what was found can be
                low, high = NEAR_R_PX                                    # only its inner disc or its numeral
                near = self._whole(self.cam.detect(require_depth=False, min_r=low, max_r=high)[0])
                big = centering.nearest([c for c in near if not c["depth_ok"]], mid)
                if big and (coin is None or math.hypot(big["px"] - coin["px"], big["py"] - coin["py"]) < big["r"]
                            and big["r"] > coin["r"]):
                    coin = big
            if coin:
                return coin
            if i + 1 < RETRIES:
                self._sleep(0.3)
        raise Trouble("I see no coin: put one in the middle of the picture")

    def _pose_at(self, z):
        """Straight ahead at this height, as near to the usual looking distance as the arm can be there."""
        x = self._look_pose.x
        return next((q for q in (Point(x + d, 0.0, z) for d in range(0, 101, 5)) if kinematics.reachable(q)), None)

    def _find(self):
        """Coins in view, from a height that suits the pile: it shrinks while we work. An unknown pile, or one that
        seems to be gone or too near, is looked at from as high as possible."""
        margin, low = self.set["touch_margin_mm"], self._look_pose.z
        highest = self._pose_at(LOOK_HIGHEST) or self._look_pose
        pose = highest
        if self._top is not None:
            pose = self._pose_at(min(LOOK_HIGHEST, max(low, self._top + LOOK_GAP - margin))) or highest
        while True:
            self._move(pose)
            coins = self._look()
            near = any(0 < c["depth_raw"] < NEAR_M for c in self._unmeasured)
            if pose == highest or (coins and not near):
                break
            pose = highest
        self._top = pose.z + margin - min(c["depth_m"] for c in coins) * 1000 if coins else None
        return coins

    def sees(self, p):
        """Whether a coin let go at `p` could end up in the pile, or in view of the camera."""
        return math.dist((p.x, p.y), (self.set["look_mm"][0] + self._off[0], 0.0)) < VIEW_MM

    def _whole(self, coins):
        """The detector may circle only a coin's inner disc or its numeral: refit each to the outer edge,
        keep what is coin-sized, and merge the ones that turn out to be the same coin."""
        f = self.cam.frame()
        if f is None:
            return []
        out = []
        for c in coins:
            m = measure(f[0], c["px"], c["py"], c["r"])
            piled = any(o is not c and math.hypot(o["px"] - c["px"], o["py"] - c["py"]) < o["r"] + c["r"] + 2 for o in coins)
            outer = m and m.diameter_px / 2 > 1.15 * c["r"] and math.hypot(m.px - c["px"], m.py - c["py"]) < 0.15 * c["r"]
            if piled and not outer:          # against other coins measure() takes their edges: the search's circle is better
                px, py, r = c["px"], c["py"], c["r"]
            elif m is None:
                continue
            else:
                px, py, r = m.px, m.py, m.diameter_px / 2
            if c["depth_ok"] and not MIN_MM <= 2 * r * c["depth_m"] * 1000 / f[1] <= MAX_MM:
                continue
            c = {**c, "px": px, "py": py, "r": r}
            twin = next((o for o in out if math.hypot(o["px"] - c["px"], o["py"] - c["py"]) < c["r"] * 0.4), None)
            if twin is None:
                out.append(c)
            elif c["r"] > twin["r"]:
                out[out.index(twin)] = c
        return out

    def _optics(self):
        """(picture centre, focal length px)"""
        f = self.cam.frame()
        if f is None:
            raise Trouble("no picture from the camera")
        return (f[0].shape[1] / 2, f[0].shape[0] / 2), f[1]

    @property
    def _off(self):
        return self.set["tool_offset_mm"] or MOUNT_MM

    def _place(self, coin):
        """Where the coin lies: (x, y) in the base frame, from where it is in the picture now."""
        mid, fx = self._optics()
        tip = self._tip()
        return eye.to_table((coin["px"], coin["py"]), (tip.x, tip.y), mid, fx, coin["depth_m"] * 1000, self._off,
                            self._turn or 0.0)

    def _go_and_find(self, coin, target):
        """Move, then find the same coin again where the geometry says it must be."""
        others, xy, before = self._others(coin), self._place(coin), self._tip()
        places = [self._place({**o, "depth_m": coin["depth_m"]}) for o in others]
        self._move(target)
        now = self._tip()
        mid, fx = self._optics()
        depth = coin["depth_m"] * 1000 + now.z - before.z

        def seen_from_here(p):
            return eye.to_pixel(p, (now.x, now.y), mid, fx, depth, self._off, self._turn or 0.0)

        found = self._refind(seen_from_here(xy), coin["r"] * coin["depth_m"] * 1000 / depth, depth / 1000,
                             [seen_from_here(p) for p in places])
        self.target = (found["px"], found["py"], found["r"])
        return found

    def _in_view(self, low, high):
        """Every coin in the whole picture with a radius about between the two, with or without a distance."""
        found, _ = self.cam.detect(require_depth=False, min_r=max(5, int(low)), max_r=int(high) + 1, square=False)
        return self._whole([c for c in found if not c.get("held")])     # held: where it was before, not where it is

    def _others(self, coin):
        """The coins beside this one, so that none of them is taken for it after the move."""
        r = coin["r"]
        return [c for c in self._in_view(min(MIN_R_PX, r), max(45, r * 1.5))
                if math.hypot(c["px"] - coin["px"], c["py"] - coin["py"]) > r]

    def _refind(self, expected, r, depth, others):
        """The coin that should now be at `expected` with radius `r` px, `depth` m from the lens; else Skip.

        Several pictures are looked at, as the stream is slow and late; after the first also for a coin of which less
        of the rim shows. A coin nearer to where a neighbour should be is never taken. Nothing moves meanwhile.
        """
        gate = min(GATE_PX, max(16.0, 1.2 * r))

        def off(c):
            return math.hypot(c["px"] - expected[0], c["py"] - expected[1])

        def ours(c):
            return off(c) <= gate and SAME_SIZE[0] <= c["r"] / r <= SAME_SIZE[1] and all(
                off(c) < math.hypot(c["px"] - o[0], c["py"] - o[1]) for o in others)

        nearest = None
        for attempt in range(FOLLOW_TRIES):
            if attempt:
                self._new_picture()
            self._check()
            seen = self._in_view(r * SAME_SIZE[0], r * SAME_SIZE[1])
            found = [c for c in seen if ours(c)]
            if not found and attempt:
                found = [c for c in self._faint(expected, r) if ours(c)]
            nearest = min(seen + ([nearest] if nearest else []), key=off, default=None)
            if found:
                c = min(found, key=off)
                if not (c.get("depth_ok") and abs(c["depth_m"] - depth) <= DEPTH_AGREES):
                    c = {**c, "depth_ok": True, "depth_m": depth}       # near or in glare the sensor reads nothing
                return c
        log.warning("lost the coin: expected at (%.0f, %.0f) r %.0f, %.0f mm, accepted up to %.0f px off; %s; %d "
                    "neighbour(s); %d pictures", *expected, r, depth * 1000, gate,
                    "nearest thing seen at (%.0f, %.0f) r %.0f, %.0f px off" %
                    (nearest["px"], nearest["py"], nearest["r"], off(nearest)) if nearest else "nothing round seen",
                    len(others), FOLLOW_TRIES)
        raise Skip("lost sight of the coin")

    def _faint(self, expected, r):
        """Circles near the expected place with less proof asked than of a coin seen for the first time."""
        f = self.cam.frame()
        near = f and vision.find_near(f[0], expected[0], expected[1], r)
        return [{"px": x, "py": y, "r": rad, "depth_ok": False, "depth_m": 0.0} for x, y, rad, *_ in near or []]

    def _learn(self, coin):
        """One move straight in or out shows how the camera is turned in its mount; done once."""
        tip = self._tip()
        r = math.hypot(tip.x, tip.y)
        for out in (PROBE_MM, -PROBE_MM):
            q = Point(tip.x * (r + out) / r, tip.y * (r + out) / r, tip.z)
            if kinematics.reachable(q):
                break
        else:
            raise Skip("no room to move")
        others = self._others(coin)
        self.cam.mark_ref()
        self._move(q)
        s = self.cam.shift()
        _mid, fx = self._optics()
        should = abs(out) * fx / (coin["depth_m"] * 1000)
        k = math.hypot(s["dx"], s["dy"]) / should if s else 0   # what lies lower than the coin, as under a pile, moves less
        if not s or s["response"] < MIN_RESPONSE or not 0.5 < k < 1.25:
            raise Skip("the picture did not follow the arm")
        self._turn = eye.turn_from_shift((s["dx"], s["dy"]), out)
        def moved(c):
            return c["px"] + s["dx"] / k, c["py"] + s["dy"] / k

        return self._refind(moved(coin), coin["r"], coin["depth_m"], [moved(o) for o in others])

    def _centre(self, coin):
        """Bring the lens above the coin, as near as the arm's reach allows at this height."""
        for _ in range(3):
            mid, _fx = self._optics()
            if math.hypot(*centering.error_px(coin, mid)) <= CENTRED_PX:
                break
            tip = self._tip()
            r, a = eye.nozzle_for_view(self._place(coin), self._off)
            now = math.hypot(tip.x, tip.y)
            steps = (r + (now - r) * k / 10 for k in range(11))
            q = next((q for q in (Point(d * math.cos(a), d * math.sin(a), tip.z) for d in steps)
                      if kinematics.reachable(q)), None)
            if q is None or math.dist((q.x, q.y), (tip.x, tip.y)) < 2:
                break
            coin = self._go_and_find(coin, q)
        return coin

    def _photograph(self, coin):
        """Go down to the close-up distance and measure. Returns (coin, jpeg, diameter mm)."""
        s = self._shoot(self._descend(coin))
        return s.coin, s.jpeg, s.mm

    def _descend(self, coin):
        """Down to the close-up distance, or as near to it as the arm can. Returns the coin as seen from there."""
        tip = self._tip()
        down = coin["depth_m"] * 1000 - self.set["photo_mm"]
        if down > 5:
            for keep in (1.0, 0.7, 0.4):
                q = Point(tip.x, tip.y, tip.z - down * keep)
                if kinematics.reachable(q):
                    coin = self._centre(self._go_and_find(coin, q))
                    break
        return coin

    def _shoot(self, coin):
        """Measure and photograph the coin from where the camera is. Moves nothing."""
        shots = []
        for _ in range(3):
            f = self.cam.frame()
            m = f and measure(f[0], coin["px"], coin["py"], coin["r"])
            if m:
                shots.append((m, f))
            self._new_picture()
        if not shots:
            raise Skip("no clear edge around the coin")
        shots.sort(key=lambda s: s[0].spread)
        m, (img, fx) = shots[0]
        mm = statistics.median(s[0].diameter_px for s in shots) * coin["depth_m"] * 1000 / fx or None
        coin = {**coin, "px": m.px, "py": m.py, "r": m.diameter_px / 2}
        colours, refused = None, self._sharp(coin, img, m)
        if not isinstance(refused, NotSharp):
            (img, m, colours), refused = refused, None
        return Shot(coin, crop_jpeg(img, m), mm, img, m, refused, colours)

    def _sharp(self, coin, before, was):
        """(high-resolution picture, the coin measured in it, colour factors), or NotSharp. `was` = the coin in the normal picture `before`."""
        s = self.cam.still(coin["px"], coin["py"], coin["r"], self._stop.is_set)
        self._check()
        if s is None:
            return NotSharp("no large picture")
        raw, *at = s
        if getattr(self.cam, "manual_white_balance", False):     # the operator's colours stay as they are
            img, colours = raw, None
        else:
            img, colours = balance(raw, *at, before, was)
        found = locate(img, *at, before, was)
        if found.coin:
            return img, found.coin, colours
        near = found.nearest and (found.nearest.px, found.nearest.py, found.nearest.diameter_px / 2)
        log.warning("sharp picture not used, %s: %dx%d, expected (%.0f, %.0f) r %.0f, found %s", found.why, img.shape[1],
                    img.shape[0], *at, "(%.0f, %.0f) r %.0f" % near if near else "nothing")
        return NotSharp(found.why, raw, tuple(at), near)

    # --- asking -------------------------------------------------------------
    def _ask(self, jpeg, mm, n=0):
        """The user's own samples first; else ask the same twice at once -> Verdict. One answer alone is never enough:
        a question that failed is asked again."""
        t0 = time.monotonic()
        known = self.library and self.library.recognise(jpeg, mm)
        if known is None and not self.set["ask_online"]:
            known = Verdict(None, (), "not among the samples", local=True)
        if known:
            self._answered(known, n, mm, time.monotonic() - t0)
            return known
        answers, todo, cents = [None, None], [0, 1], 0
        for i in range(RETRIES):
            t0, errors = time.monotonic(), []
            for k, asked in [(k, self._twins.submit(self._question_once, jpeg, mm)) for k in todo]:
                answers[k], cost, error = asked.result()
                cents += cost or 0
                if error:
                    errors.append((k, error))
            if not errors:
                verdict = judge(answers, mm, cents or None)
                self._answered(verdict, n, mm, time.monotonic() - t0)
                return verdict
            todo = [k for k, _ in errors]
            error = next((e for _, e in errors if isinstance(e, Refused)), errors[0][1])
            self.events.add("recognise_failed", coin=n, attempt=i + 1, why=str(error))
            if isinstance(error, Refused) or i + 1 == RETRIES or self._stop.wait(self.set["settle_s"] * 4 * (i + 1)):
                raise error

    def _question_once(self, jpeg, mm):
        """(answer, its cost, what went wrong)"""
        who = error = None
        try:
            who = self.recogniser.identify(jpeg, mm)
        except (Offline, Refused) as e:
            error = e
        return who, getattr(getattr(self.recogniser, "last", None), "cents", None), error      # `last` belongs to this thread

    def _answered(self, verdict, n, mm, seconds):
        who = verdict.who
        if verdict.local and (who or verdict.token):
            v = {"coin": n, "score": round(verdict.score * 100), "seconds": round(seconds, 1)}
            if who:
                self.events.add("recognised_local", currency=who.currency, value=format(who.amount, "f"), **v)
            else:
                self.events.add("token_seen", what=verdict.token, **v)
            return
        what = {"coin": n, "seconds": round(seconds, 1), "cents": verdict.cents, "mm": mm and round(mm, 1)}
        if not who:
            what.update(why=verdict.why, answers=[a.label if a else "?" for a in verdict.answers])
        else:
            what.update(currency=who.currency, value=format(who.amount, "f"), confidence=round(who.confidence * 100),
                        in_use=who.in_use)
        self.events.add("recognised" if who else "unrecognised", **what)

    def _answer(self, future, jpeg, mm, n=0):
        """Wait for the answer. Without one the machine pauses, still holding the coin: it never guesses."""
        while True:
            try:
                while not future.done():
                    self._sleep(0.05)
                who = future.result().who
                return who, self._save(jpeg, mm, who)
            except (Offline, Refused) as e:
                self._trouble(str(e))
                future = self._pool.submit(self._ask, jpeg, mm, n)

    def _save(self, jpeg, mm, who):
        """Keep the close-up and the answer. Returns the photo's name, None if it was not kept."""
        if not self.photos:
            return None
        try:
            os.makedirs(self.photos, exist_ok=True)
            name = f"{time.time():.2f}.jpg"
            with open(os.path.join(self.photos, name), "wb") as f:
                f.write(jpeg)
            with open(os.path.join(self.photos, "answers.jsonl"), "a") as f:
                f.write(json.dumps({"photo": name, "mm": round(mm, 2), "key": who and who.key,
                                    "confidence": who and who.confidence}) + "\n")
            return name
        except OSError as e:                      # a full disk must not stop the counting
            log.warning("coin photo not saved: %s", e)
            return None

    def _record(self, who, photo):
        if who:
            self.tally.add(who.key)
        else:
            self.tally.add_unknown(photo)
        self._done += 1

    # --- holding ------------------------------------------------------------
    def _take(self):
        self.grip.grip()
        self._holding = True
        threading.Thread(target=self._keep, daemon=True, name="grip").start()

    def _keep(self):
        """The gripper lets go by itself if this thread dies."""
        while self._holding:
            self.grip.keepalive()
            time.sleep(0.02 if not self.set["settle_s"] else 0.3)

    def _let_go(self):
        self._holding = False
        if self.grip:
            self.grip.release()

    def _still_there(self, before, coin):
        """Whether the coin is still in its place after the pick, or was only pushed aside."""
        f = self.cam.frame()
        if f is None:
            return True
        r = max(8, int(coin["r"]))
        x, y = int(coin["px"]), int(coin["py"])
        x0, y0 = max(0, x - r), max(0, y - r)
        xa, ya = max(0, x0 - 2 * r), max(0, y0 - 2 * r)
        was, now = (cv2.GaussianBlur(p[ya:y + 3 * r, xa:x + 3 * r], (0, 0), 1.5) for p in (before, f[0]))
        patch = was[y0 - ya:y + r - ya, x0 - xa:x + r - xa]
        was, now = (cv2.matchTemplate(p, patch, cv2.TM_SQDIFF_NORMED) for p in (was, now))
        yy, xx = np.indices(now.shape)
        # the arm does not come back to the very same pixel; elsewhere, what looked like this coin before is another one
        here = np.hypot(xx - (x0 - xa), yy - (y0 - ya)) <= 8
        return bool(((now < SAME) & (here | (was > 2 * SAME))).any())

    def _depth_at(self, coin):
        """Distance of the coin's place now, or None: the middle of three pictures, since one is off by millimetres."""
        seen = []
        for _ in range(3):
            seen.append(self.cam.depth_mm(coin["px"], coin["py"], coin["r"]))
            self._new_picture()
        seen = [d for d in seen if d is not None]
        return statistics.median(seen) if seen else None

    # --- moving the pile ----------------------------------------------------
    def _move_all(self):
        """One coin after the other until none is left. Returns the last message, None if there is nothing to say."""
        fails, missed, self._top, self._doubted = 0, [], None, False
        while True:
            self._gate()
            self.phase, self.current = "looking", None
            coins = self._find()
            if not coins:
                left = self._unmeasured and "done, but I still see something I cannot measure: check the table"
                return left or None
            coin = self._choose(coins, missed)
            place = self._place(coin)
            try:
                self._one(coin)
                fails, missed, self._doubted = 0, [], False
            except Doubt as e:
                self._doubted = True
                self.events.add("coin_doubt", coin=self._n, why=str(e))
                log.info("coin put back: %s", e)
            except Skip as e:
                self._let_go()
                fails += 1
                missed.append(place)
                self.events.add("coin_lost", coin=self._n, why=str(e))
                log.info("coin not done (%d in a row): %s", fails, e)
                if fails >= MAX_FAILS:
                    fails, missed = 0, []
                    self._trouble(f"cannot pick this coin: {e}")
            except Trouble as e:
                self._let_go()
                self._trouble(str(e))

    def _choose(self, coins, missed):
        """The top coin, of those at about one height one whose rim is seen best (nothing lies on it); one that was
        just missed waits while others are about as high."""
        top = min(c["depth_m"] for c in coins)
        others = [c for c in coins if c["depth_m"] * 1000 <= top * 1000 + SAME_LEVEL_MM
                  and all(math.dist(self._place(c), m) > 10 for m in missed)]
        others = others or coins
        best = max(c.get("seen", 1.0) for c in others)
        return centering.pick_target([c for c in others if c.get("seen", 1.0) >= best - SEEN_ABOUT], self._optics()[0])

    def _saw(self, coin):
        self._n += 1
        x, y = self._place(coin)
        self.events.add("coin_seen", coin=self._n, x=round(x), y=round(y))

    def _one(self, coin):
        self._saw(coin)
        self.phase = "centring"
        if self._turn is None:
            coin = self._learn(coin)
        coin = self._centre(coin)
        self.phase = "photo"
        coin, jpeg, mm = self._photograph(coin)
        future = self._pool.submit(self._ask, jpeg, mm, self._n)   # the arm works while the model thinks
        self._new_picture(2)                                   # the stream restarted for the sharp picture: `frame` must
        frame = self.cam.frame()                               # have the same exposure as the one taken after the pick
        if frame is None:
            raise Skip("no picture from the camera")
        depth = self._depth_at(coin)
        above = self._tip()

        self.phase = "picking"
        top = above.z + self.set["touch_margin_mm"] - coin["depth_m"] * 1000
        place = Point(*self._place(coin), top - self.set["press_mm"])
        if not kinematics.reachable(place):
            raise Skip("the coin is out of reach: move it 30 to 33 cm from the base")
        over = next((q for q in (Point(place.x, place.y, z) for z in range(int(above.z), int(place.z), -10))
                     if kinematics.reachable(q)), place)
        self._move(over, settle=False)
        self._take()
        self._move(place)
        self._sleep(self.set["grip_s"])
        self._move(over, settle=False)
        self._move(above)
        if self._still_there(frame[0], coin):
            self._put_back(place, over)
            raise Skip("the coin was not picked up")
        now, limit = self._depth_at(coin), self.set["double_mm"]
        if limit and depth and now and limit < now - depth < 3 * limit and not self._doubted:      # deeper = a hole
            self._put_back(place, over)
            raise Doubt(f"the pile sank {now - depth:.1f} mm, maybe two coins came up together")

        self.events.add("coin_picked", coin=self._n)
        self.phase = "identifying"
        who, photo = self._answer(future, jpeg, mm, self._n)
        self.current = who.label if who else "?"
        self.phase = "dropping"
        spot = Point(*(not who and self.set["reject_mm"] or self.set["drop_mm"]))
        yaw = math.atan2(spot.y, spot.x)
        high = Point(self._high.x * math.cos(yaw), self._high.x * math.sin(yaw), self._high.z)
        self._move(self._high, settle=False)                   # up first: never sweep over the pile low
        self._move(high, settle=False)
        self._move(spot, settle=False)
        self._check()
        self._let_go()
        self.events.add("coin_down", coin=self._n, what=who.label if who else "not recognised")
        self._record(who, photo)
        self._sleep(self.set["settle_s"])                      # let it fall
        self._move(high, settle=False)
        self._move(self._high, settle=False)

    def _put_back(self, place, over):
        """Let go low over the pile: from higher up a coin would roll away."""
        self._move(over, settle=False)
        self._move(Point(place.x, place.y, min(place.z + 10, over.z)), settle=False)
        self._let_go()
        self._sleep(self.set["settle_s"])
        self._move(over, settle=False)

    # --- counting without a pump --------------------------------------------
    def _count(self):
        """Recognise every coin in view without touching any. For coins laid out side by side."""
        self._move(self._look_pose)
        self.phase = "looking"
        coins = self._look()
        if not coins:
            return
        if self._turn is None:
            coins = [self._learn(coins[0])] and self._back_and_look()
        asked, missed = [], 0
        for c in coins:
            self._gate()
            self.phase = "photo"
            self._saw(c)
            try:
                _, jpeg, mm = self._photograph(self._centre(c))
                asked.append((self._pool.submit(self._ask, jpeg, mm, self._n), jpeg, mm, self._n))
            except Skip as e:
                log.info("coin not photographed: %s", e)
                missed += 1
                self.events.add("coin_lost", coin=self._n, why=str(e))
            self._move(self._look_pose)
        self.phase = "identifying"
        answers = [self._answer(*a) for a in asked]            # all of them before counting any
        for (*_, n), (who, photo) in zip(asked, answers):
            self._record(who, photo)
            self.events.add("coin_counted", coin=n, what=who.label if who else "not recognised")
        for _ in range(missed):
            self.tally.add_unknown()

    def _back_and_look(self):
        self._move(self._look_pose)
        return self._look()
