"""Test a coin: photograph the one lying under the camera and ask what it is, to see how good the photos are.

The same code as the count (job.py) finds, photographs and asks. It is given no arm, no pump and no tally, so nothing
here can move or count anything, and it works with the motors off. Each test is kept in data/tests/: the photo that was
sent, the whole picture it was cut from, and the figures.
"""
import json
import logging
import os
import re
import time
from types import SimpleNamespace

import cv2

from moneysort.job import CoinJob
from moneysort.measure import brightness
from moneysort.recognise import Offline, Refused

log = logging.getLogger("moneysort.trial")

DARK, BRIGHT, BURNT = 45, 220, 0.25     # mean brightness of the coin (0..255), share burnt out: beyond, details are lost
KEEP = 50                       # tests kept on disk
NAME = re.compile(r"(\d{8}-\d{6}-\d{3})-(?:sent\.jpg|full\.jpg|data\.json)")


class NoArm:
    """Stands where the arm would be. It has nothing that moves: calling a move is an error."""

    @staticmethod
    def status():
        return {"estopped": False}


class Trial(CoinJob):
    def __init__(self, camera, settings, recogniser, folder, log_to):
        super().__init__(SimpleNamespace(arm=NoArm(), camera=camera, gripper=None), settings, None, recogniser)
        self.folder, self.log_to = folder, log_to       # `events` stays silent: these are not coins of a count
        self.n, self.result = 0, None
        self.photo = None                               # (number of the test, the photo sent)

    def ready(self):
        self._stop.clear()
        self.result = None

    def state(self):
        return {"phase": self.phase, "result": self.result}

    def run(self):
        t0 = time.monotonic()
        try:
            self.phase = "photo"
            shot = self._shoot(self._middle_coin())
            self.phase = "identifying"
            who, cents, error = self._question(shot)
        finally:
            self.phase = "idle"
        light, burnt = brightness(shot.picture, shot.seen)
        how = shot.sharp and self.cam.still_info or {}
        h, w = shot.picture.shape[:2]
        r = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "seconds": round(time.monotonic() - t0, 1),
            "known": who is not None, "label": who and who.label, "currency": who and who.currency,
            "amount": who and format(who.amount, "f"), "country": who and who.country, "in_use": who and who.in_use,
            "confidence": who and round(who.confidence, 3), "error": error,
            "mm": shot.mm and round(shot.mm, 1), "distance_mm": round(shot.coin["depth_m"] * 1000) or None,
            "px": round(shot.seen.diameter_px), "picture": [w, h], "us_cents": cents,
            "brightness": round(light), "burnt": round(burnt, 2),
            "light": "dark" if light < DARK else "bright" if light > BRIGHT or burnt > BURNT else None,
            "exposure_100us": how.get("exposure"), "gain": how.get("gain"), "exposed_for_coin": how.get("on_coin", False),
        }
        self._note(r)
        self._keep_files(shot, r)
        self.n += 1
        self.photo = self.n, shot.jpeg                  # first: whoever sees the result finds its photo
        self.result = {**r, "n": self.n}

    def _question(self, shot):
        """(answer, its cost, why there is none). Asked aside, so that STOP need not wait for the internet."""
        def ask():
            return self._ask(shot.jpeg, shot.mm), getattr(getattr(self.recogniser, "last", None), "cents", None)
        future = self._pool.submit(ask)
        while not future.done():
            self._sleep(0.05)
        try:
            return *future.result(), None
        except (Offline, Refused) as e:
            return None, None, str(e)

    def _note(self, r):
        v = {"px": r["px"], "mm": r["mm"], "cents": r["us_cents"]}
        if r["error"]:
            self.log_to.add("test_unanswered", why=r["error"], **v)
        elif r["known"]:
            self.log_to.add("test_recognised", currency=r["currency"], value=r["amount"],
                            confidence=round(r["confidence"] * 100), **v)
        else:
            self.log_to.add("test_unrecognised", **v)

    def _keep_files(self, shot, r):
        now = time.time()
        name = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}"
        try:
            os.makedirs(self.folder, exist_ok=True)
            full = cv2.imencode(".jpg", shot.picture, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()
            for end, data in (("sent.jpg", shot.jpeg), ("full.jpg", full), ("data.json", json.dumps(r, indent=2).encode())):
                with open(os.path.join(self.folder, f"{name}-{end}"), "wb") as f:
                    f.write(data)
            files = [m for m in map(NAME.fullmatch, os.listdir(self.folder)) if m]
            old = sorted({m[1] for m in files})[:-KEEP]
            for m in files:
                if m[1] in old:
                    os.remove(os.path.join(self.folder, m[0]))
        except OSError as e:                            # a full disk must not hide the answer
            log.warning("coin test not saved: %s", e)
