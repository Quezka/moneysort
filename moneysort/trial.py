"""Test a coin: photograph the one lying under the camera and ask what it is, to see how good the photos are.

The same code as the count (job.py) finds, photographs and asks. It is given no arm, no pump and no tally, so nothing
here can move or count anything, and it works with the motors off. Each test is kept in data/tests/: the photo that was
sent, the same with its edges in red, the whole picture it was cut from, the figures, and the high-resolution picture if it could not be used.
"""
import json
import logging
import os
import re
import time
from types import SimpleNamespace

import cv2

from moneysort.edges import edges_jpeg
from moneysort.job import CoinJob
from moneysort.measure import brightness, sharpness
from moneysort.recognise import Offline, Refused

log = logging.getLogger("moneysort.trial")

DARK, BRIGHT, BURNT = 45, 220, 0.25     # mean brightness of the coin (0..255), share burnt out: beyond, details are lost
KEEP = 50                       # tests kept on disk
NAME = re.compile(r"(\d{8}-\d{6}-\d{3})-(?:sent\.jpg|edges\.jpg|full\.jpg|rejected\.jpg|data\.json)")


class NoArm:
    """Stands where the arm would be. It has nothing that moves: calling a move is an error."""

    @staticmethod
    def status():
        return {"estopped": False}


class Trial(CoinJob):
    def __init__(self, camera, settings, recogniser, folder, log_to, height=lambda: None):
        super().__init__(SimpleNamespace(arm=NoArm(), camera=camera, gripper=None), settings, None, recogniser)
        self.folder, self.log_to = folder, log_to       # `events` stays silent: these are not coins of a count
        self.height = height                            # -> height of the nozzle in mm, None if not known
        self.n, self.result = 0, None
        self.photo = None                               # (number of the test, the photo sent, the same with red edges or None)

    def ready(self):
        self._stop.clear()
        self.result = None

    def state(self):
        return {"phase": self.phase, "result": self.result}

    def run(self, ask=True):
        """`ask` False: only the photo and its figures; nothing is sent anywhere."""
        t0 = time.monotonic()
        try:
            self.phase = "photo"
            height = self.height()
            shot = self._shoot(self._middle_coin())
            verdict = error = None
            if ask:
                self.phase = "identifying"
                verdict, error = self._question(shot)
        finally:
            self.phase = "idle"
        light, burnt = brightness(shot.picture, shot.seen)
        how, no = self.cam.still_info or {}, shot.refused
        who, guess = verdict and verdict.who, verdict and verdict.guess
        h, w = shot.picture.shape[:2]
        r = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "seconds": round(time.monotonic() - t0, 1),
            "known": who is not None, "label": who and who.label, "currency": who and who.currency,
            "amount": who and format(who.amount, "f"), "country": who and who.country, "in_use": who and who.in_use,
            "confidence": who and round(who.confidence, 3), "error": error,
            "source": verdict and ("samples" if verdict.local else "online"), "score": verdict and verdict.score,
            "token": verdict.token if verdict else "",
            "asked": ask, "guess": guess and guess.label, "why": verdict and verdict.why, "answers": [self._plain(a) for a in verdict.answers] if verdict else [],
            "sharp": no is None, "not_sharp": no and no.why,
            "rejected": no and no.picture is not None and {
                "picture": [no.picture.shape[1], no.picture.shape[0]], "expected": self._circle(no.expected),
                "found": self._circle(no.found)} or None,
            "mm": shot.mm and round(shot.mm, 1), "distance_mm": round(shot.coin["depth_m"] * 1000) or None,
            "nozzle_mm": height and round(height, 1), "sharpness": round(sharpness(shot.picture, shot.seen), 1),
            "colours": shot.colours, "px": round(shot.seen.diameter_px), "picture": [w, h], "us_cents": verdict and verdict.cents,
            "brightness": round(light), "burnt": round(burnt, 2),
            "light": "dark" if light < DARK else "bright" if light > BRIGHT or burnt > BURNT else None,
            "exposure_100us": how.get("exposure"), "gain": how.get("gain"), "exposed_for_coin": how.get("on_coin", False),
        }
        red = edges_jpeg(shot.jpeg)                     # here, off the screen's process; already drawn if it was asked
        self._note(r)
        self._keep_files(shot, red, r)
        self.n += 1
        self.photo = self.n, shot.jpeg, red               # first: whoever sees the result finds its photo
        self.result = {**r, "n": self.n}

    def _question(self, shot):
        """(verdict, why there is none). Asked aside, so that STOP need not wait for the internet."""
        future = self._pool.submit(self._ask, shot.jpeg, shot.mm)
        while not future.done():
            self._sleep(0.05)
        try:
            return future.result(), None
        except (Offline, Refused) as e:
            return None, str(e)

    @staticmethod
    def _plain(a):
        """An answer for the screen and the file. label None: it does not know the coin, but said what it looks like."""
        if a is None:
            return None
        coin = {"label": a.label, "country": a.country, "confidence": round(a.confidence, 3)} if a else {"label": None}
        return {**coin, "metal": a.metal, "read": a.read}

    @staticmethod
    def _circle(c):
        return c and {k: round(float(v), 1) for k, v in zip(("px", "py", "r"), c)}

    def _note(self, r):
        v = {"px": r["px"], "mm": r["mm"], "cents": r["us_cents"]}
        if not r["asked"]:
            self.log_to.add("test_photo", px=r["px"], mm=r["mm"], sharp=r["sharpness"])
        elif r["error"]:
            self.log_to.add("test_unanswered", why=r["error"], **v)
        elif r["source"] == "samples" and r["token"]:
            self.log_to.add("test_token", what=r["token"], score=round(r["score"] * 100), px=r["px"], mm=r["mm"])
        elif r["source"] == "samples" and r["known"]:
            self.log_to.add("test_local", currency=r["currency"], value=r["amount"], score=round(r["score"] * 100),
                            px=r["px"], mm=r["mm"])
        elif r["known"]:
            self.log_to.add("test_recognised", currency=r["currency"], value=r["amount"],
                            confidence=round(r["confidence"] * 100), **v)
        else:
            self.log_to.add("test_unrecognised", why=r["why"], **v)

    def _keep_files(self, shot, red, r):
        now = time.time()
        name = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}"
        try:
            os.makedirs(self.folder, exist_ok=True)
            files = {"sent.jpg": shot.jpeg, "full.jpg": self._jpeg(shot.picture), "data.json": json.dumps(r, indent=2).encode()}
            if red:
                files["edges.jpg"] = red
            if r["rejected"]:
                files["rejected.jpg"] = self._jpeg(shot.refused.picture)
            for end, data in files.items():
                with open(os.path.join(self.folder, f"{name}-{end}"), "wb") as f:
                    f.write(data)
            files = [m for m in map(NAME.fullmatch, os.listdir(self.folder)) if m]
            old = sorted({m[1] for m in files})[:-KEEP]
            for m in files:
                if m[1] in old:
                    os.remove(os.path.join(self.folder, m[0]))
        except OSError as e:                            # a full disk must not hide the answer
            log.warning("coin test not saved: %s", e)

    @staticmethod
    def _jpeg(picture):
        return cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()
