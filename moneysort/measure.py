"""Exact circle of a coin in a picture, and the close-up sent to the recogniser (OpenCV, no hardware).

Hough gives a circle good to a couple of pixels. Here rays from its centre look for the strongest edge
near the expected radius, and a circle is fitted to those edge points, dropping outliers (a neighbouring
coin, a glint).
"""
from dataclasses import dataclass

import cv2
import numpy as np

RAYS = 180
CROP_PX = 640        # side of the close-up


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
    """Refine the circle (px, py, r). None if there is no clear round edge.

    The circle found first may be the inner disc of a two-colour coin (0.72 of the full size on 1 and 2
    euro), so larger circles round the same centre are tried too and the largest complete one wins.
    """
    best = _measure(bgr, px, py, r)
    for k in (1.2, 1.4):
        m = _measure(bgr, px, py, r * k)
        if m and m.coverage > 0.75 and m.spread < 1.0 and (best is None or m.diameter_px > best.diameter_px * 1.05):
            best = m
    return best


def _measure(bgr, px, py, r):
    img = cv2.GaussianBlur(bgr, (0, 0), 1.0).astype(np.float32)
    ang = np.linspace(0, 2 * np.pi, RAYS, endpoint=False, dtype=np.float32)[:, None]
    rad = np.arange(r * 0.72, r * 1.3, 0.25, dtype=np.float32)[None, :]
    mx, my = px + rad * np.cos(ang), py + rad * np.sin(ang)
    prof = cv2.remap(img, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    step = 2                                                     # compare samples half a px either side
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
