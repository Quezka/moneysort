"""Know the user's own coins again, without the internet: a photo against photos taken earlier (OpenCV, no hardware).

A coin is found in its close-up, scaled to one size and unwrapped round its centre, so that a turned coin is a shifted
picture and all turns are compared at once with an FFT. Compared are only the directions of the edges of the relief,
modulo half a turn and relative to the radius: an edge lit from the other side turns bright into dark but keeps its
direction. Brightness is not compared: the lamp stands still while the coin turns, so its shading is the same on every
coin and was matched better than the coin. Edges still move a little with their highlights and shadows, so several
samples of every side, turned differently, help. Diameter and the two metals only reject, they never choose.

A sample is two files, NAME.jpg (the close-up) and NAME.json (what it is), written in that order, each to a temporary
file first: a sample exists once its json does. `match` prefers nothing to a wrong label.
`candidates` needs no samples: the coins of domain/circulation.py that have this size and number of metals.
"""
import json
import os
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple

import cv2
import numpy as np

from moneysort.domain import circulation
from moneysort.measure import measure

R = 48                      # radius of the coin after scaling, px: the camera gives a coin about 96 px wide
HALF = 55                   # half side of the scaled picture
RADII = np.linspace(0.10, 0.85, 32) * R     # the outer edge and rim are left out: every coin has them
TURNS = 180                 # 2 degrees a step
# the query is also tried a little off centre and a little larger and smaller: (dx, dy, scale)
JITTER = tuple((x * 1.2, y * 1.2, 1) for x, y in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1),
                                                  (-1, 1))) + ((0, 0, 0.97), (0, 0, 1.03))
STORE_PX = 400              # longer side of a stored close-up, at most

# Chosen in December 2026 so that 39 photos of 12 coins, each compared with the others, give no wrong label. The nearest
# wrong one had a margin of 0.074, the best score between two different coins was 0.24: not much room.
MIN_SCORE = 0.20
MIN_MARGIN = 0.10           # over the best other label
MIN_ALONE = 0.30            # score needed when there is no other label to compare with
MM_OFF, MM_SHARE = 1.5, 0.08        # as domain/circulation.py
# Lab b of the inner disc minus that of the outer ring: at most 4 on one-metal coins, 8 to 28 on two-metal ones
ONE_METAL, TWO_METALS = 5.0, 7.0
COPPER = 5.0                # Lab a of the coin minus that of the table round it: copper 8 to 16, others -2 to 2


class Label(NamedTuple):
    currency: str
    value: str              # as written by format(Decimal, "f"): "0.2", "5"
    in_use: bool = True


@dataclass(frozen=True)
class Sample:
    name: str
    label: Label
    side: str               # free text, e.g. "value" or "other"; the two sides are separate samples
    mm: float | None
    metal: str


class Match(NamedTuple):
    label: Label
    score: float            # correlation of the best sample with this label, at most 1
    margin: float           # score minus that of the best sample with another label (minus 0 if none is enrolled)


class _Look(NamedTuple):
    spectra: np.ndarray     # (variants, 2, radii, TURNS // 2 + 1), complex64
    step: float             # b of the inner disc minus b of the outer ring


def _value(value):
    d = Decimal(str(value))
    if not d.is_finite() or d <= 0:
        raise ValueError(f"not a coin value: {value!r}")
    return format(d.normalize(), "f")


def find_coin(bgr):
    """(centre x, centre y, radius) of the coin that fills most of a close-up, or None."""
    h, w = bgr.shape[:2]
    k = 200 / max(h, w)
    small = cv2.resize(bgr, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
    side = min(small.shape[:2])
    grey = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 1.2)
    found = cv2.HoughCircles(grey, cv2.HOUGH_GRADIENT, dp=1.5, minDist=side, param1=60, param2=20,
                             minRadius=int(side * 0.34),       # not the inner disc of a two-metal coin
                             maxRadius=int(side * 0.55))
    if found is None:
        return None
    x, y, r = (float(v) for v in found[0][0])
    fine = measure(small, x, y, r)
    if fine and abs(fine.diameter_px / 2 / r - 1) < 0.3 and np.hypot(fine.px - x, fine.py - y) < 0.3 * r:
        x, y, r = fine.px, fine.py, fine.diameter_px / 2
    return (x + 0.5) / k - 0.5, (y + 0.5) / k - 0.5, r / k


def _scaled(bgr, circle):
    """The coin at radius R in the middle of a square of side 2 * HALF."""
    x, y, r = circle
    k = R / r
    if k < 1:       # shrink first, or fine relief would alias
        bgr = cv2.resize(bgr, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        x, y, k = (x + 0.5) * k - 0.5, (y + 0.5) * k - 0.5, 1.0
    m = np.float32([[k, 0, HALF - k * x], [0, k, HALF - k * y]])
    return cv2.warpAffine(bgr, m, (2 * HALF, 2 * HALF), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


_ANGLES = np.arange(TURNS) * 2 * np.pi / TURNS
_COS = np.cos(_ANGLES)[None, :]
_SIN = np.sin(_ANGLES)[None, :]


def _polar(image, dx=0, dy=0, scale=1.0):
    x = (HALF + dx + RADII[:, None] * scale * _COS).astype(np.float32)
    y = (HALF + dy + RADII[:, None] * scale * _SIN).astype(np.float32)
    return cv2.remap(image, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _picture(grey):
    """The gradient as (strength*cos 2a, strength*sin 2a), strength evened out over the neighbourhood."""
    g = cv2.GaussianBlur(grey.astype(np.float32), (0, 0), 0.7)
    gx, gy = cv2.Scharr(g, cv2.CV_32F, 1, 0), cv2.Scharr(g, cv2.CV_32F, 0, 1)
    square = gx * gx + gy * gy
    local = cv2.GaussianBlur(square, (0, 0), R / 8)
    floor = 0.05 * float(local.mean()) + 1e-6           # a flat field must not be blown up to noise
    strength = np.sqrt(square / (local + floor))
    strength /= 1 + strength / 2                        # a glint is not more of an edge than the relief
    unit = strength / (square + 1e-6)
    return cv2.merge([(gx * gx - gy * gy) * unit, 2 * gx * gy * unit])


_TWICE_COS = np.cos(2 * _ANGLES)[None, :].astype(np.float32)
_TWICE_SIN = np.sin(2 * _ANGLES)[None, :].astype(np.float32)
_AREA = np.sqrt(RADII / R)[None, :, None].astype(np.float32)        # a ring further out holds more coin


def _channels(picture, jitter):
    p = _polar(picture, *jitter)
    c, s = p[..., 0], p[..., 1]
    # relative to the radius, so that turning the coin only shifts the columns
    out = np.stack([c * _TWICE_COS + s * _TWICE_SIN, s * _TWICE_COS - c * _TWICE_SIN])
    out -= out.mean(axis=2, keepdims=True)              # rings and the two-metal border look alike on many coins
    out *= _AREA
    return out / (np.linalg.norm(out) + 1e-9)


def _step(face):
    b = cv2.cvtColor(face, cv2.COLOR_BGR2LAB)[..., 2].astype(np.float32)
    yy, xx = np.mgrid[-HALF:HALF, -HALF:HALF]
    rr = np.hypot(xx, yy) / R
    return float(np.median(b[rr < 0.6]) - np.median(b[(rr > 0.77) & (rr < 0.92)]))


def _metals(step):
    """"one", "yellow" or "silver" (two metals, by the centre), or "" if it is in between."""
    if abs(step) < ONE_METAL:
        return "one"
    if abs(step) <= TWO_METALS:
        return ""
    return "yellow" if step > 0 else "silver"


def metal_seen(bgr, circle=None):
    """What the colours tell, in the words of domain/coins.METALS, or "" if no coin or unclear.

    Only two things can be told under this lamp: one metal or two, and copper or not. So "silver" here means
    any one metal that is not copper (yellow and silver look alike in these pictures).
    """
    circle = circle or find_coin(bgr)
    if circle is None:
        return ""
    metals = _metals(_step(_scaled(bgr, circle)))
    if metals != "one":
        return f"bimetal, {metals} centre" if metals else ""
    # the table round the coin is the white to compare with: the colours of the camera drift
    x, y, r = circle
    wide = cv2.cvtColor(_scaled(bgr, (x, y, r * 1.25)), cv2.COLOR_BGR2LAB).astype(np.float32)
    yy, xx = np.mgrid[-HALF:HALF, -HALF:HALF]
    rr = np.hypot(xx, yy) / R * 1.25        # in coin radii
    table = wide[(rr > 1.1) & (rr < 1.35)]
    table = table[table[:, 0] >= np.percentile(table[:, 0], 60)]        # not the shadow
    red = np.median(wide[rr < 0.9][:, 1]) - np.median(table[:, 1])
    return "copper" if red > COPPER else "silver"


class Candidate(NamedTuple):
    currency: str
    value: str              # as in Label
    mm: float               # the diameter in the table


def candidates(mm, metal="", currencies=None):
    """The coins of domain/circulation.py that fit a measured diameter and `metal` (see `metal_seen`), nearest first.

    This is a list to choose from, never a recognition: several coins share every size.
    """
    out = []
    for currency, coins in circulation.COINS.items():
        if currencies and currency not in currencies:
            continue
        for value, versions in coins.items():
            if not circulation.fits(currency, value, mm) or metal and not circulation.metal_fits(currency, value, metal, mm):
                continue
            sizes = [d for d, _ in versions if d and abs(mm - d) <= max(circulation.OFF_MM, d * circulation.OFF)]
            if sizes:
                out.append(Candidate(currency, _value(value), min(sizes, key=lambda d: abs(mm - d))))
    return sorted(out, key=lambda c: (abs(mm - c.mm), c.currency, Decimal(c.value)))


def _look(bgr, circle, jitter):
    if circle is None:
        circle = find_coin(bgr)
    if circle is None:
        return None
    face = _scaled(bgr, circle)
    picture = _picture(cv2.cvtColor(face, cv2.COLOR_BGR2GRAY))
    spectra = np.fft.rfft(np.stack([_channels(picture, j) for j in jitter]), axis=-1).astype(np.complex64)
    return _Look(spectra, _step(face))


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Samples:
    """The samples in one folder. Not for use from two threads at once."""

    def __init__(self, folder):
        self.folder = os.fspath(folder)
        self.broken = []            # (file name, why) of samples that could not be read
        self.samples = []
        self._looks = []
        self._stack = None
        os.makedirs(self.folder, exist_ok=True)
        for file in sorted(os.listdir(self.folder)):
            if file.endswith(".json"):
                try:
                    self._load(file[:-5])
                except Exception as e:      # one bad file (json, picture, OpenCV) must not stop the rest
                    self.broken.append((file, str(e) or type(e).__name__))

    def __len__(self):
        return len(self.samples)

    def _path(self, name, ext):
        return os.path.join(self.folder, name + ext)

    def _load(self, name):
        with open(self._path(name, ".json"), encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d["currency"], str) or not d["currency"] or not isinstance(d["in_use"], bool):
            raise ValueError("currency or in_use is wrong")
        mm = None if d.get("mm") is None else float(d["mm"])
        crop = cv2.imread(self._path(name, ".jpg"), cv2.IMREAD_COLOR)
        if crop is None:
            raise ValueError("no readable picture")
        circle = tuple(float(v) for v in d["circle"])
        if len(circle) != 3 or not circle[2] > 0:
            raise ValueError("circle is wrong")
        sample = Sample(name, Label(d["currency"], _value(d["value"]), d["in_use"]), str(d.get("side", "")), mm,
                        str(d.get("metal", "")))
        self._keep(sample, _look(crop, circle, JITTER[:1]))

    def _keep(self, sample, look):
        self.samples.append(sample)
        self._looks.append(look)
        self._stack = None

    def add(self, crop, currency, value, in_use=True, side="", mm=None, metal="", circle=None):
        """Save a close-up as a sample and return it. ValueError if no coin is seen in it or the label is nonsense.

        `circle` = (x, y, radius) in `crop` if the caller has measured it, else it is looked for.
        """
        label = Label(str(currency), _value(value), bool(in_use))
        if not label.currency:
            raise ValueError("no currency")
        circle = circle or find_coin(crop)
        if circle is None:
            raise ValueError("no coin seen in the picture")
        k = min(1.0, STORE_PX / max(crop.shape[:2]))
        if k < 1:
            crop = cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            circle = (circle[0] + 0.5) * k - 0.5, (circle[1] + 0.5) * k - 0.5, circle[2] * k
        ok, jpg = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            raise ValueError("picture cannot be written")
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
        _write(self._path(name, ".jpg"), jpg.tobytes())
        meta = {"currency": label.currency, "value": label.value, "in_use": label.in_use, "side": side,
                "mm": None if mm is None else float(mm), "metal": metal, "circle": [round(float(v), 2) for v in circle]}
        _write(self._path(name, ".json"), json.dumps(meta).encode("utf-8"))
        sample = Sample(name, label, side, meta["mm"], metal)
        # from the stored picture, so that it is the same before and after a restart
        self._keep(sample, _look(cv2.imdecode(jpg, cv2.IMREAD_COLOR), tuple(meta["circle"]), JITTER[:1]))
        return sample

    def remove(self, name):
        for i, s in enumerate(self.samples):
            if s.name == name:
                os.remove(self._path(name, ".json"))    # first: without it there is no sample
                if os.path.exists(self._path(name, ".jpg")):
                    os.remove(self._path(name, ".jpg"))
                del self.samples[i], self._looks[i]
                self._stack = None
                return True
        return False

    def _scores(self, crop, mm, circle):
        """[(score, sample, not rejected by size or metals)] of all samples, best first."""
        if not self.samples:
            return []
        query = _look(crop, circle, JITTER)
        if query is None:
            return []
        if self._stack is None:
            self._stack = np.stack([look.spectra[0] for look in self._looks])
        flat = self._stack.reshape(len(self.samples), -1, TURNS // 2 + 1)
        best = np.full(len(self.samples), -1.0)
        for variant in query.spectra:
            cross = np.einsum("skf,kf->sf", flat, np.conj(variant.reshape(-1, TURNS // 2 + 1)))
            best = np.maximum(best, np.fft.irfft(cross, TURNS, axis=1).max(axis=1))
        seen = _metals(query.step)
        out = [(float(score), s, (not mm or not s.mm or abs(mm - s.mm) <= max(MM_OFF, s.mm * MM_SHARE))
                and (not seen or _metals(look.step) in ("", seen)))
               for score, s, look in zip(best, self.samples, self._looks)]
        return sorted(out, key=lambda o: -o[0])

    def ranking(self, crop, mm=None, circle=None):
        """[(score, sample)] of the samples not rejected by size or metals, best first; no thresholds. For diagnosis."""
        return [(score, sample) for score, sample, fits in self._scores(crop, mm, circle) if fits]

    def closest(self, crop, circle, label, side):
        """[(score, degrees turned)] against every sample of this label and side, the nearest turn of each."""
        mine = [look for s, look in zip(self.samples, self._looks) if s.label == label and s.side == side]
        query = _look(crop, circle, JITTER) if mine else None
        out = []
        for look in mine if query else ():
            flat = look.spectra[0].reshape(-1, TURNS // 2 + 1)
            turns = np.fft.irfft(np.einsum("kf,vkf->vf", flat, np.conj(query.spectra.reshape(len(query.spectra), -1, TURNS // 2 + 1))),
                                 TURNS, axis=1)
            step = int(turns.max(axis=0).argmax())
            out.append((float(turns.max()), (step * 360 // TURNS + 180) % 360 - 180))
        return out

    def match(self, crop, mm=None, circle=None):
        """The Match for this close-up, or None if no sample is clearly the same coin.

        `mm` is the measured diameter, `circle` = (x, y, radius) of the coin in `crop` if already measured.
        Size and metals only take samples out of the choice. The margin is still taken over every other label:
        else a filter that leaves one label would make any likeness look like a clear lead.
        """
        scores = self._scores(crop, mm, circle)
        found = next(((score, sample) for score, sample, fits in scores if fits), None)
        if found is None:
            return None
        score, sample = found
        other = next((v for v, s, _ in scores if s.label != sample.label), None)
        margin = score - max(other or 0.0, 0.0)
        if score < (MIN_ALONE if other is None else MIN_SCORE) or margin < MIN_MARGIN:
            return None
        return Match(sample.label, score, margin)
