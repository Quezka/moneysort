"""The relief of a coin drawn in red over its photo: the camera looks down and the lamp comes from the side.

Pure OpenCV. `red_edges` takes the square close-up of a coin (measure.crop_jpeg) and gives the same picture with the
edges of its relief painted red; `edges_jpeg` does the same from JPEG to JPEG. Neither ever raises.
"""
import functools
import logging
import threading

import cv2
import numpy as np

log = logging.getLogger("moneysort.edges")

SIDE = 600              # the picture is worked on at this size, whatever it comes in: the figures below are for it
RIM = 0.45              # of the side: farther from the middle is table (the rim of crop_jpeg's coin is at 0.435)
FROM, FULL = 73, 93     # percentiles of the edge strength inside: nothing below the first, pure red above the second
QUALITY = 92
_lock = threading.Lock()


def _wide(img, sigma):
    """A wide Gaussian blur, done on a quarter-size picture: the same to the eye, many times faster on the Pi."""
    small = cv2.resize(img, (SIDE // 4, SIDE // 4), interpolation=cv2.INTER_AREA)
    return cv2.resize(cv2.GaussianBlur(small, (0, 0), sigma / 4), (SIDE, SIDE), interpolation=cv2.INTER_LINEAR)


@functools.lru_cache(maxsize=1)
def _inside():
    y, x = np.ogrid[:SIDE, :SIDE]
    return np.hypot(x - SIDE / 2, y - SIDE / 2) <= SIDE * RIM


def red_edges(crop):
    """BGR picture of the same size. What cannot be worked on comes back as it is (nothing at all: a black picture)."""
    try:
        if crop.ndim == 2:
            crop = cv2.cvtColor(crop, cv2.COLOR_GRAY2BGR)
        h, w = crop.shape[:2]
        k = cv2.resize(crop, (SIDE, SIDE), interpolation=cv2.INTER_CUBIC)
        s = cv2.bilateralFilter(cv2.cvtColor(k, cv2.COLOR_BGR2GRAY), 9, 30, 7).astype(np.float32)
        # each place against its surroundings, so that the shadow side of the lamp counts as much as the lit one
        rel = s - _wide(s, 17)
        spread = np.sqrt(_wide(rel * rel, 20)) + 4                              # + 4: a flat place stays flat
        f = cv2.GaussianBlur(rel / spread, (0, 0), 2)
        e = cv2.magnitude(cv2.Scharr(f, cv2.CV_32F, 1, 0), cv2.Scharr(f, cv2.CV_32F, 0, 1))
        inside = _inside()
        lo, hi = np.percentile(e[inside][::4], (FROM, FULL))
        a = np.clip((e - lo) / max(float(hi - lo), 1.0), 0, 1).astype(np.float32)   # 1.0: noise on a blank stays faint
        a[~inside] = 0
        a = cv2.merge([cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA)] * 3)
        red = np.full_like(crop, (0, 0, 255))
        return cv2.add(cv2.multiply(crop, 1 - a, dtype=cv2.CV_32F), cv2.multiply(red, a, dtype=cv2.CV_32F),
                       dtype=cv2.CV_8U)
    except Exception as e:                      # an extra picture must never stop a count
        log.warning("red edges not drawn: %s", e)
        return crop if isinstance(crop, np.ndarray) and crop.size else np.zeros((SIDE, SIDE, 3), np.uint8)


@functools.lru_cache(maxsize=4)
def _from_jpeg(jpeg):
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None
    ok, buf = cv2.imencode(".jpg", red_edges(img), [cv2.IMWRITE_JPEG_QUALITY, QUALITY])
    return buf.tobytes() if ok else None


def edges_jpeg(jpeg):
    """The red picture of a JPEG photo, None if it cannot be made. The last ones are kept: a coin is asked twice."""
    try:
        with _lock:                             # the two questions about a coin come at once: draw it once
            return _from_jpeg(jpeg)
    except Exception as e:
        log.warning("red edges not drawn: %s", e)
        return None
