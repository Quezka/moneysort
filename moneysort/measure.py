"""Exact circle of a coin in a picture, and the close-up sent to the recogniser (OpenCV, no hardware).

Hough gives a circle good to a couple of pixels. Here rays from its centre look for the strongest edge
near the expected radius, and a circle is fitted to those edge points, dropping outliers (a neighbouring
coin, a glint).
"""
from dataclasses import dataclass
from typing import NamedTuple

import cv2
import numpy as np

from moneysort.vision import SHARPER, Rim, find_circles, washed_out

RAYS = 180
CROP_PX = 640        # side of the close-up
FIND_R = 50          # locate() works on a picture shrunk until the coin has this radius, about as in the normal picture
NEAR_PLACE = 0.35    # nearer than this there is no room for another coin: its colour is not looked at
IN_PLACE = 0.15      # a coin this near to the expected place and size (share of the radius) is the expected one
MOVED = 0.8          # it may have moved this far: the middle of a coin lying beside it is at least 1.7 away
RESIZED = 0.2
CLEAR = 0.55         # share of the edge that must be seen on a coin that is not in its place
MAX_TINT = 14        # colours further apart than this (Lab) are two coins


@dataclass(frozen=True)
class Measured:
    px: float
    py: float
    diameter_px: float
    spread: float        # rms distance of the kept edge points from the circle, px
    coverage: float      # share of the rays that agree with the circle


def _fit(x, y):
    a = np.column_stack([x, y, np.ones_like(x)])
    c, *_ = np.linalg.lstsq(a, x * x + y * y, rcond=None)
    cx, cy = c[0] / 2, c[1] / 2
    return cx, cy, float(np.sqrt(max(c[2] + cx * cx + cy * cy, 0)))


def measure(bgr, px, py, r):
    """Refine the circle (px, py, r). None if there is no clear round edge."""
    m = _off_the_shadow(bgr, _outermost(bgr, px, py, r), px, py, r)
    return None if m and washed_out(bgr, m.px, m.py, m.diameter_px / 2) else m


def _off_the_shadow(bgr, found, px, py, r):
    """With a lamp on one side the outermost edge is often the shadow's: take the sharp rim near by if it is another.

    The shadow's border is soft, the coin's rim is sharp, also where the coin lies on its own shadow.
    """
    seed = (found.px, found.py, found.diameter_px / 2) if found else (float(px), float(py), float(r))
    rim = Rim(bgr, *seed)
    now = rim.score(*seed) if found else 0.0
    sharp = rim.sharpest(*seed)
    then = rim.score(*sharp)
    if found and then <= now * SHARPER:
        return found
    m = _measure(bgr, *sharp, band=(0.95, 1.06))                  # the outer side of the rim, as everywhere else
    if m is None:
        return found
    if found is None:
        return m if m.coverage >= 0.75 and m.spread <= 1.5 else None
    edge = rim.score(m.px, m.py, m.diameter_px / 2)
    if m.coverage < 0.75 * found.coverage:                       # far less of a rim there than here
        return found
    if edge > now * SHARPER:
        return m
    return Measured(*sharp[:2], 2 * sharp[2], m.spread, m.coverage) if then > now * SHARPER else found


def _outermost(bgr, px, py, r):
    """The outermost clear round edge near the circle (px, py, r), None if there is none.

    The circle found first may be the inner disc of a two-colour coin (0.72 of the full size on 1 and 2
    euro), so larger circles round the same centre are tried too and the largest complete one wins.
    """
    best = _measure(bgr, px, py, r)
    for k in (1.2, 1.4):
        m = _measure(bgr, px, py, r * k)
        if m and m.coverage > 0.75 and m.spread < 1.0 and (best is None or m.diameter_px > best.diameter_px * 1.05):
            best = m
    if best and best.coverage < 0.75:       # maybe on one side the edge of the shadow was taken: try a little further in
        br = best.diameter_px / 2
        for d in (0.06, 0.15):
            tries = (_measure(bgr, best.px + br * d * np.cos(a), best.py + br * d * np.sin(a), br * k)
                     for a in np.arange(8) * np.pi / 4 for k in (0.78, 0.85))
            inner = max((m for m in tries if m and m.diameter_px > br * 2 * 0.88), key=lambda m: m.coverage, default=None)
            if inner and inner.coverage > best.coverage + 0.1:
                best = inner
                break
    return best


class Located(NamedTuple):
    coin: Measured | None        # the coin, None if it was not surely found
    nearest: Measured | None     # the most likely thing seen, for the log
    why: str | None              # why there is no coin


def locate(bgr, px, py, r, before, was):
    """Find in the sharp picture `bgr` the coin that should be at (px, py, r); `was` is that coin in the picture `before`.

    A large picture spreads a blurred edge over so many pixels that measure() does not see it, so this works on a small
    copy. A coin that is not in its place is looked for near it, and taken only if it is the only one there, clearly
    round, of the right size and colour, and not where a neighbour was.
    """
    h, w = bgr.shape[:2]
    x0, y0 = max(0, int(px - 3 * r)), max(0, int(py - 3 * r))
    part = bgr[y0:min(h, int(py + 3 * r)), x0:min(w, int(px + 3 * r))]
    if min(part.shape[:2]) < r:
        return Located(None, None, "the coin is outside it")
    k = min(1.0, FIND_R / r)
    small = cv2.resize(part, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else part
    ex, ey, er = (px - x0 + 0.5) * k - 0.5, (py - y0 + 0.5) * k - 0.5, r * k

    def off(m):
        return np.hypot(m.px - ex, m.py - ey) / er

    def full(m):
        return m and Measured((m.px + 0.5) / k - 0.5 + x0, (m.py + 0.5) / k - 0.5 + y0, m.diameter_px / k, m.spread / k, m.coverage)

    def found(m):
        f = full(m)
        if k < 1:                       # the shrunk copy blurs the rim into the shadow's border: look again at full size
            f = _off_the_shadow(bgr, f, f.px, f.py, f.diameter_px / 2)
        return Located(f, f, None)

    views = small, _stretched(small)
    seen = []
    for img in views:
        m = measure(img, ex, ey, er)
        if m and off(m) <= IN_PLACE and abs(m.diameter_px / 2 / er - 1) <= IN_PLACE:
            return found(m)
        if m:
            seen.append(m)
    clear = []
    for img in views:
        for m in _round_things(img, er * 0.75, er * 1.3):
            seen.append(m)
            whole = min(m.px, m.py, img.shape[1] - m.px, img.shape[0] - m.py) >= m.diameter_px / 2
            if whole and abs(m.diameter_px / 2 / er - 1) <= RESIZED and off(m) <= MOVED and all(
                    np.hypot(m.px - c.px, m.py - c.py) > er * 0.3 for c in clear):
                clear.append(m)
    nearest = full(min(seen, key=off)) if seen else None
    if not clear:
        return Located(None, nearest, "the edge is not clear")
    if len(clear) > 1:
        return Located(None, nearest, "more than one coin there")
    m, scale = clear[0], er / (was.diameter_px / 2)
    for x, y in _neighbours(before, was):
        if np.hypot(m.px - ex - (x - was.px) * scale, m.py - ey - (y - was.py) * scale) < np.hypot(m.px - ex, m.py - ey):
            return Located(None, full(m), "another coin is there")
    if off(m) > NEAR_PLACE and np.abs(_tint(small, m) - _tint(before, was)).max() > MAX_TINT:
        return Located(None, full(m), "another coin is there")
    return found(m)


def balance(bgr, px, py, r, before, was):
    """Give the sharp picture the colours of the normal one -> (picture, [blue, green, red] factors; None = left alone).

    The camera's automatic white balance starts anew for each sharp picture and may settle on green or pink. Compared is
    what lies around the coin, the same things in both pictures; the brightness stays as it is.
    """
    new, old = _around(bgr, px, py, r), _around(before, was.px, was.py, was.diameter_px / 2)
    if new is None or old is None:
        return bgr, None
    gain = old / new
    gain = gain * new.mean() / (new * gain).mean()
    if not 0.5 < gain.min() <= gain.max() < 2:
        return bgr, None
    return (bgr * gain.astype(np.float32)).clip(0, 255).astype(np.uint8), [round(float(g), 3) for g in gain]


def _around(bgr, px, py, r):
    """Middle colour of a ring around the coin, None if it is too dark or burnt out."""
    y, x = np.ogrid[:bgr.shape[0], :bgr.shape[1]]
    far = np.hypot(x - px, y - py)
    ring = bgr[(far > r * 1.5) & (far < r * 2.5)]
    mid = np.median(ring, axis=0) if len(ring) > 100 else np.zeros(3)
    return mid if mid.min() >= 20 and mid.max() <= 245 else None


def _stretched(img):
    """More contrast, for a picture exposed for a coin much brighter or darker than what lies around it."""
    low, high = np.percentile(img, (1, 99))
    gain = min(4.0, 255 / max(high - low, 1))
    return ((img.astype(np.float32) - low) * gain).clip(0, 255).astype(np.uint8)


def _round_things(bgr, low, high):
    """Everything clearly round with a radius between the two, measured."""
    found = find_circles(bgr, {"min_r": max(5, int(low)), "max_r": int(high) + 1, "min_dist": max(5, int(low * 0.5)), "param2": 26})
    all_ = [measure(bgr, *map(float, c)) for c in found[0]] if found is not None else []
    return [m for m in all_ if m and m.coverage >= CLEAR and m.spread <= 1.5]


def _neighbours(bgr, coin):
    """Middles of the other coins around this one."""
    r = coin.diameter_px / 2
    return [(m.px, m.py) for m in _round_things(bgr, r * 0.55, r * 1.8) if np.hypot(m.px - coin.px, m.py - coin.py) > r * 0.6]


def _tint(bgr, m):
    """Mean colour, without its brightness, of the middle of the coin and of its ring: they differ on a two-metal coin."""
    lab, out = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB), []
    for r, width in ((m.diameter_px * 0.14, -1), (m.diameter_px * 0.42, max(1, round(m.diameter_px * 0.08)))):
        mask = np.zeros(bgr.shape[:2], np.uint8)
        cv2.circle(mask, (round(m.px), round(m.py)), max(1, round(r)), 255, width)
        out += cv2.mean(lab, mask)[1:3]
    return np.array(out)


def _measure(bgr, px, py, r, band=(0.72, 1.3)):
    px, py, r = float(px), float(py), float(r)                   # a numpy float would make the arrays below float64
    reach = r * 1.3 + 8                                         # only this part of the picture matters
    x0, y0 = max(0, int(px - reach)), max(0, int(py - reach))
    part = bgr[y0:max(0, int(py + reach) + 1), x0:max(0, int(px + reach) + 1)]
    if not part.size:
        return None
    img = cv2.GaussianBlur(part, (0, 0), 1.0).astype(np.float32)
    ang = np.linspace(0, 2 * np.pi, RAYS, endpoint=False, dtype=np.float32)[:, None]
    rad = np.arange(r * band[0], r * band[1], 0.25, dtype=np.float32)[None, :]
    mx, my = px + rad * np.cos(ang), py + rad * np.sin(ang)
    prof = cv2.remap(img, mx - x0, my - y0, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    step = 2                                                     # compare samples half a px either side
    if rad.size < 2 * step + 3:                                  # so small a thing has no room for an edge in this band
        return None
    grad = np.abs(prof[:, 2 * step:] - prof[:, :-2 * step]).max(axis=2)
    # The outermost clear edge, not the strongest: the raised rim makes a stronger one just inside.
    need = np.maximum(9, 0.3 * grad.max(axis=1, keepdims=True))
    peak = np.zeros(grad.shape, bool)
    peak[:, 1:-1] = (grad[:, 1:-1] >= grad[:, :-2]) & (grad[:, 1:-1] > grad[:, 2:]) & (grad[:, 1:-1] >= need)
    ok = peak.any(axis=1)
    best = np.where(ok, grad.shape[1] - 1 - peak[:, ::-1].argmax(axis=1), 0)
    rows = np.arange(RAYS)
    if ok.sum() < RAYS * 0.4:
        return None
    x, y = mx[rows, best + step][ok].astype(float), my[rows, best + step][ok].astype(float)
    # Start from the median distance: robust while the first fit would still be pulled by outliers.
    cx, cy, cr = px, py, float(np.median(np.hypot(x - px, y - py)))
    tol = max(3.0, r * 0.12)
    for _ in range(6):
        d = np.hypot(x - cx, y - cy) - cr
        keep = np.abs(d) <= tol
        if keep.sum() < RAYS * 0.35:
            return None
        cx, cy, cr = _fit(x[keep], y[keep])
        tol = max(1.0, tol * 0.6)
    d = np.hypot(x - cx, y - cy) - cr
    keep = np.abs(d) <= max(1.5, tol)
    if keep.sum() < RAYS * 0.35 or np.hypot(cx - px, cy - py) > r * 0.4:
        return None
    return Measured(float(cx), float(cy), 2 * cr, float(np.sqrt(np.mean(d[keep] ** 2))), float(keep.sum() / RAYS))


def brightness(bgr, m):
    """(mean brightness 0..255 inside the coin, share of its area that is burnt out)"""
    mask = np.zeros(bgr.shape[:2], np.uint8)
    cv2.circle(mask, (round(m.px), round(m.py)), max(1, round(m.diameter_px * 0.45)), 255, -1)
    v = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)[mask > 0]
    return (float(v.mean()), float((v >= 250).mean())) if v.size else (0.0, 0.0)


def sharpness(bgr, m):
    """How much fine detail the coin shows, to compare photos of the same coin: variance of the Laplacian inside its rim.

    Always at the same size and mean brightness, so neither the distance nor the exposure counts by itself.
    """
    side = 200
    k = side / m.diameter_px
    mat = np.float32([[k, 0, side / 2 - k * m.px], [0, k, side / 2 - k * m.py]])
    if k < 1:                                                       # shrinking without this would invent detail
        bgr = cv2.GaussianBlur(bgr, (0, 0), 0.5 / k)
    grey = cv2.cvtColor(cv2.warpAffine(bgr, mat, (side, side), borderMode=cv2.BORDER_REPLICATE), cv2.COLOR_BGR2GRAY)
    y, x = np.ogrid[:side, :side]
    inside = np.hypot(x - side / 2, y - side / 2) < side * 0.43
    grey = grey.astype(np.float32) * (128 / max(1.0, float(grey[inside].mean())))
    return float(cv2.Laplacian(grey, cv2.CV_32F)[inside].var())


def crop_jpeg(bgr, m, margin=1.15, quality=92):
    """Square close-up of the coin as JPEG, enlarged to CROP_PX."""
    half = m.diameter_px / 2 * margin
    scale = CROP_PX / (2 * half)
    mat = np.float32([[scale, 0, CROP_PX / 2 - scale * m.px], [0, scale, CROP_PX / 2 - scale * m.py]])
    out = cv2.warpAffine(bgr, mat, (CROP_PX, CROP_PX), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("could not encode the coin photo")
    return buf.tobytes()
