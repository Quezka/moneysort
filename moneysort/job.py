"""The sorting job: look, choose the top coin, photograph it, pick it, ask what it is, drop it, count it.

Runs in its own thread and talks to a `rig` (arm, camera, gripper: real or sim.py). Positions relative to the
arm are (outward, sideways): along the arm, and to its left. The camera turns with the base, so the picture
moves the same way for the same outward/sideways step wherever the arm points.

    Stopped = somebody pressed STOP: end at once, let go of the coin, count nothing.
    Trouble = a person is needed: pause, keep holding the coin, carry on when they press Resume.
"""
import json
import logging
import math
import os
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import cv2

from moneysort.domain import centering, eye, kinematics
from moneysort.domain.bins import REJECT
from moneysort.domain.kinematics import JointAngles, Point
from moneysort.measure import crop_jpeg, measure
from moneysort.recognise import Offline, Refused

log = logging.getLogger("moneysort.job")

PROBE_MM = 20.0
MOUNT_MM = [51.0, 0.0]       # lens from nozzle as designed (docs/CAMERA_MOUNT.md), until calibration measures it
CENTRED_PX = 12
MIN_RESPONSE = 0.15          # below this the measured picture shift is not trusted
GATE_PX = 45                 # a coin further than this from where it should be is another coin
MIN_R_PX = 12                # a 16 mm coin seen from the starting height is only ~14 px in radius
MIN_MM, MAX_MM = 13.0, 42.0  # sizes a coin can have
MAX_FAILS = 3
RETRIES = 3
BIN_RADIUS, BIN_Z = 370.0, 120.0
BIN_FIRST_DEG, BIN_STEP_DEG = 45.0, 15.0


class Stopped(Exception):
    pass


class Trouble(Exception):
    pass


class Skip(Exception):
    """This coin cannot be done now; try again or another one."""


def default_bin(b):
    """Bins stand in an arc to the arm's left, reject first."""
    a = math.radians(BIN_FIRST_DEG + BIN_STEP_DEG * b)
    return Point(BIN_RADIUS * math.cos(a), BIN_RADIUS * math.sin(a), BIN_Z)


class SortJob:
    def __init__(self, rig, settings, tally, bins, recogniser, photos=None):
        self.rig, self.arm, self.cam, self.grip = rig, rig.arm, rig.camera, rig.gripper
        self.set, self.tally, self.bins, self.recogniser = settings, tally, bins, recogniser
        self.photos = photos                      # directory for the close-ups, or None
        self.phase, self.message = "idle", ""     # shown on the screen
        self.current = None                       # label of the coin in hand
        self.target = None                        # (px, py, r) of the chosen coin while the arm stands still
        self.waiting = False                      # paused, by the user or by Trouble
        self._stop, self._go = threading.Event(), threading.Event()
        self._go.set()
        self._thread = None
        self._holding = False
        self._turn = None                         # how the camera is rotated in its mount, learned on the first coin
        self._pool = ThreadPoolExecutor(4, thread_name_prefix="ask")

    # --- control (called from other threads) --------------------------------
    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, mode="sort"):
        if self.running:
            raise RuntimeError("already running")
        if mode not in ("sort", "count"):
            raise ValueError(mode)
        st = self.arm.status()
        if st["estopped"]:
            raise RuntimeError("the motors are off: enable them first")
        if not {"x", "y"} <= set(st["homed"]):
            raise RuntimeError("home the arm first")
        if not self.cam.ok:
            raise RuntimeError(f"camera not ready: {self.cam.error}")
        if mode == "sort":
            if self.grip is None:
                raise RuntimeError("no pump fitted: use count only")
            if self.set["tool_offset_mm"] is None or self.set["touch_margin_mm"] is None:
                raise RuntimeError("calibrate the nozzle first")
        self._stop.clear()
        self._go.set()
        self.waiting, self.message = False, ""
        self._thread = threading.Thread(target=self._run, args=(mode,), daemon=True, name="job")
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

    # --- run ----------------------------------------------------------------
    def _run(self, mode):
        try:
            self._high = self._high_pose()
            self._look_pose = Point(self.set["look_mm"][0], 0.0, self.set["look_mm"][1])
            (self._sort if mode == "sort" else self._count)()
            self.message = "done"
        except Stopped:
            self.message = "stopped"
        except Exception as e:
            log.exception("job failed")
            self.message = f"error: {e}"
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
        while not self._go.wait(0.1):
            self._check()
        self.waiting, self.message = False, ""
        self._check()

    def _trouble(self, message):
        log.warning("needs a person: %s", message)
        self._go.clear()
        self._wait(message)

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
            coins, _ = self.cam.detect(require_depth=False, min_r=MIN_R_PX)
            coins = self._whole([c for c in coins if c.get("depth_ok")])
            if coins:
                return coins
            if i + 1 < tries:
                self._sleep(0.3)
        return []

    def _whole(self, coins):
        """The detector may circle only a coin's inner disc or its numeral: refit each to the outer edge,
        keep what is coin-sized, and merge the ones that turn out to be the same coin."""
        f = self.cam.frame()
        if f is None:
            return []
        out = []
        for c in coins:
            m = measure(f[0], c["px"], c["py"], c["r"])
            if m is None or not MIN_MM <= m.diameter_px * c["depth_m"] * 1000 / f[1] <= MAX_MM:
                continue
            c = {**c, "px": m.px, "py": m.py, "r": m.diameter_px / 2}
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
        xy, before = self._place(coin), self._tip()
        self._move(target)
        now = self._tip()
        mid, fx = self._optics()
        depth = coin["depth_m"] * 1000 + now.z - before.z
        expected = eye.to_pixel(xy, (now.x, now.y), mid, fx, depth, self._off, self._turn or 0.0)
        found = centering.track(self._look(), expected, GATE_PX)
        if found is None:
            raise Skip("lost sight of the coin")
        self.target = (found["px"], found["py"], found["r"])
        return found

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
        self.cam.mark_ref()
        self._move(q)
        s = self.cam.shift()
        _mid, fx = self._optics()
        should = abs(out) * fx / (coin["depth_m"] * 1000)
        if not s or s["response"] < MIN_RESPONSE or not 0.75 < math.hypot(s["dx"], s["dy"]) / should < 1.25:
            raise Skip("the picture did not follow the arm")
        self._turn = eye.turn_from_shift((s["dx"], s["dy"]), out)
        found = centering.track(self._look(), (coin["px"] + s["dx"], coin["py"] + s["dy"]), GATE_PX)
        if found is None:
            raise Skip("lost sight of the coin")
        return found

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
        tip = self._tip()
        down = coin["depth_m"] * 1000 - self.set["photo_mm"]
        if down > 5:
            for keep in (1.0, 0.7, 0.4):
                q = Point(tip.x, tip.y, tip.z - down * keep)
                if kinematics.reachable(q):
                    coin = self._centre(self._go_and_find(coin, q))
                    break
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
        mm = statistics.median(s[0].diameter_px for s in shots) * coin["depth_m"] * 1000 / fx
        return {**coin, "px": m.px, "py": m.py, "r": m.diameter_px / 2}, crop_jpeg(img, m), mm

    # --- asking -------------------------------------------------------------
    def _ask(self, jpeg, mm):
        for i in range(RETRIES):
            try:
                return self.recogniser.identify(jpeg, mm)
            except Offline:
                if i + 1 == RETRIES or self._stop.wait(self.set["settle_s"] * 4 * (i + 1)):
                    raise

    def _answer(self, future, jpeg, mm):
        """Wait for the answer. Without one the machine pauses, still holding the coin: it never guesses."""
        while True:
            try:
                while not future.done():
                    self._sleep(0.05)
                who = future.result()
                self._save(jpeg, mm, who)
                return who
            except (Offline, Refused) as e:
                self._trouble(str(e))
                future = self._pool.submit(self._ask, jpeg, mm)

    def _save(self, jpeg, mm, who):
        if not self.photos:
            return
        try:
            os.makedirs(self.photos, exist_ok=True)
            name = f"{time.time():.2f}.jpg"
            with open(os.path.join(self.photos, name), "wb") as f:
                f.write(jpeg)
            with open(os.path.join(self.photos, "answers.jsonl"), "a") as f:
                f.write(json.dumps({"photo": name, "mm": round(mm, 2), "key": who and who.key,
                                    "confidence": who and who.confidence}) + "\n")
        except OSError as e:                      # a full disk must not stop the sorting
            log.warning("coin photo not saved: %s", e)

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
        """Compare the coin's place before and after the pick. True if nothing changed there."""
        f = self.cam.frame()
        if f is None:
            return True
        r = max(8, int(coin["r"]))
        x, y = int(coin["px"]), int(coin["py"])
        y0, x0 = max(0, y - r), max(0, x - r)
        old = cv2.GaussianBlur(before[y0:y + r, x0:x + r], (0, 0), 1.5)
        pad = 6                                   # the arm does not come back to the very same pixel
        ya, xa = max(0, y0 - pad), max(0, x0 - pad)
        new = cv2.GaussianBlur(f[0][ya:y + r + pad, xa:x + r + pad], (0, 0), 1.5)
        return float(cv2.minMaxLoc(cv2.matchTemplate(new, old, cv2.TM_SQDIFF_NORMED))[0]) < 0.01

    # --- the two modes ------------------------------------------------------
    def _sort(self):
        fails = 0
        self._move(self._look_pose)
        while True:
            self._gate()
            self.phase, self.current = "looking", None
            coins = self._look()
            if not coins:
                return
            try:
                self._one(centering.pick_target(coins, self._optics()[0]))
                fails = 0
            except Skip as e:
                self._let_go()
                fails += 1
                log.info("coin not done (%d in a row): %s", fails, e)
                if fails >= MAX_FAILS:
                    fails = 0
                    self._trouble(f"cannot pick this coin: {e}")
            except Trouble as e:
                self._let_go()
                self._trouble(str(e))
            self._move(self._look_pose)

    def _one(self, coin):
        self.phase = "centring"
        if self._turn is None:
            coin = self._learn(coin)
        coin = self._centre(coin)
        self.phase = "photo"
        coin, jpeg, mm = self._photograph(coin)
        frame = self.cam.frame()
        if frame is None:
            raise Skip("no picture from the camera")
        above = self._tip()
        future = self._pool.submit(self._ask, jpeg, mm)        # the arm works while the model thinks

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
            raise Skip("the coin was not picked up")

        self.phase = "identifying"
        who = self._answer(future, jpeg, mm)
        self.current = who.label if who else "?"
        b = self.bins.bin_for(who.key) if who else REJECT
        self.phase = "dropping"
        spot = self._bin_spot(b)
        yaw = math.atan2(spot.y, spot.x)
        high = Point(self._high.x * math.cos(yaw), self._high.x * math.sin(yaw), self._high.z)
        self._move(self._high, settle=False)                   # up first: never sweep over the pile low
        self._move(high, settle=False)
        self._move(spot, settle=False)
        self._check()
        self._let_go()
        if who:
            self.tally.add(who.key, b)
        else:
            self.tally.reject()
        self._sleep(self.set["settle_s"])                      # let it fall
        self._move(high, settle=False)
        self._move(self._high, settle=False)

    def _bin_spot(self, b):
        p = self.set["bins"].get(str(b))
        return Point(*p) if p else default_bin(b)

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
            try:
                _, jpeg, mm = self._photograph(self._centre(c))
                asked.append((self._pool.submit(self._ask, jpeg, mm), jpeg, mm))
            except Skip as e:
                log.info("coin not photographed: %s", e)
                missed += 1
            self._move(self._look_pose)
        self.phase = "identifying"
        answers = [self._answer(*a) for a in asked]            # all of them before counting any
        for who in answers:
            if who:
                self.tally.add(who.key)
            else:
                self.tally.reject()
        for _ in range(missed):
            self.tally.reject()

    def _back_and_look(self):
        self._move(self._look_pose)
        return self._look()
