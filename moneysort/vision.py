"""Coin detection on a colour frame -- OpenCV only, no RealSense import.

Given a BGR image plus callables to look up depth and deproject a pixel to a 3D
point, find coin-like circles, keep those whose centre depth is in range
(this rejects the background), and return each with its pixel + camera-frame 3D
point (mm). Kept hardware-free (the caller supplies depth_at / deproject) so the
detection logic can be exercised with a plain image + stub callables.

A circle is found in two steps. Hough proposes many, on brightness, colour saturation, blue-yellow and locally stretched
contrast.
Each proposal is then checked: along 90 rays an edge whose slope points along the ray is looked for, a circle is fitted
to those edges, and it counts only if enough of its rim is really there. So a coin whose edge melts into the light of a
lamp on one side is still found from the rest of the rim, and letters, lamps and holes are not taken for coins.
Of two circles that overlap, the one whose rim is missing inside the other is under it and is left out: in a pile only
the coins on top are given, and each carries the share of its rim that is seen ("seen"), so the clearest is taken first.
"""
import cv2
import numpy as np

DEFAULTS = dict(min_r=18, max_r=45, min_dist=22, param2=26, min_z=0.20, max_z=0.60,
                require_depth=True, highlight=None)   # highlight=(px, py): mark the coin there



ANGLES = 90
ALIGN = 0.9          # |cos| between an edge's gradient and the circle's radius
EDGE = 3.0           # weakest gradient taken as an edge, grey levels per px
BURNT = 248           # this bright in every colour = burnt out
SUPPORT = 0.6         # share of the rim that must be seen
SHARPER = 1.06        # a circle moves to the sharp edge near it only if that is this much sharper
WASHED = 0.55         # share of the surroundings burnt out above which there is no telling where a coin ends
INSIDE = 8            # points of a rim inside another circle before it is judged who lies on whom
HIDDEN = 0.55         # a rim seen on less than this share of them may be hidden under the other
CLEARLY = 0.3         # and it is, if the other's rim is seen on this much more
CAP = 16.0            # a slope across the rim steeper than this, grey levels per px, counts no more (see Rim)


def _gradients(img):
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    gx = gy = mag = None
    for ch, gain in ((cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 1.0), (lab[:, :, 1], 2.0), (lab[:, :, 2], 2.0)):
        c = cv2.GaussianBlur(ch.astype(np.float32), (0, 0), 1.2)
        x = cv2.Scharr(c, cv2.CV_32F, 1, 0, scale=gain / 32)
        y = cv2.Scharr(c, cv2.CV_32F, 0, 1, scale=gain / 32)
        m = x * x + y * y
        if mag is None:
            gx, gy, mag = x, y, m
        else:
            better = m > mag
            gx, gy, mag = np.where(better, x, gx), np.where(better, y, gy), np.maximum(m, mag)
    light = cv2.GaussianBlur(cv2.resize(img.max(axis=2), None, fx=0.125, fy=0.125, interpolation=cv2.INTER_AREA), (0, 0), 4)
    light = cv2.resize(light, (mag.shape[1], mag.shape[0])).astype(np.float32)
    k = 1 / np.clip(light / 150, 0.35, 1.0)               # in a shadow or a dim picture every edge is weaker
    return gx * k, gy * k, np.sqrt(mag) * k


def _candidates(img, lo, hi):
    """Proposals, many of them wrong: brightness, saturation, blue-yellow and stretched contrast each see rims the
    others miss, above all between coins of one metal lying on each other. Searched at half size: less grain."""
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    yellow = cv2.normalize(cv2.cvtColor(img, cv2.COLOR_BGR2LAB)[:, :, 2], None, 0, 255, cv2.NORM_MINMAX)
    half = [cv2.resize(c, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA) for c in
            (grey, cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[:, :, 1], cv2.createCLAHE(2.0, (8, 8)).apply(grey), yellow)]
    out = []
    for ch in half:
        ch = cv2.GaussianBlur(ch, (0, 0), 1.0)
        a = max(lo, 6)
        while a < hi:
            b = min(hi, int(a * 1.6) + 1)
            c = cv2.HoughCircles(ch, cv2.HOUGH_GRADIENT, dp=1.0, minDist=max(4, a * 0.2), param1=70, param2=12,
                                 minRadius=max(3, a // 2), maxRadius=b // 2 + 1)
            if c is not None:
                out.extend(c[0][:40] * 2)
            a = b
    return out


_A = np.linspace(0, 2 * np.pi, ANGLES, endpoint=False)
COS, SIN = np.cos(_A)[:, None], np.sin(_A)[:, None]


_B = np.linspace(0, 2 * np.pi, 72, endpoint=False, dtype=np.float32)
_RC, _RS = np.cos(_B), np.sin(_B)


_ACROSS = np.array([-1.5, -0.75, 0.0, 0.75, 1.5])


def _fit(px, py, keep):
    """Least squares circles through the kept points of each row."""
    w = keep.astype(np.float64)
    n = np.maximum(w.sum(1), 1)
    mx, my = (px * w).sum(1) / n, (py * w).sum(1) / n
    u, v = (px - mx[:, None]) * w, (py - my[:, None]) * w
    uu, vv, uv = (u * u).sum(1), (v * v).sum(1), (u * v).sum(1)
    z = u * u + v * v
    zu, zv = (z * u).sum(1) / 2, (z * v).sum(1) / 2
    det = np.where(np.abs(uu * vv - uv * uv) < 1e-6, 1e-6, uu * vv - uv * uv)
    a, b = (zu * vv - zv * uv) / det, (zv * uu - zu * uv) / det
    return a + mx, b + my, np.sqrt(a * a + b * b + (uu + vv) / n)


def _rim_gradients(part):
    """Slopes of the picture with hardly any smoothing: a coin's rim stays a step, a shadow's border stays soft."""
    lab = cv2.cvtColor(part, cv2.COLOR_BGR2LAB)
    gx = gy = mag = None
    for ch, gain in ((cv2.cvtColor(part, cv2.COLOR_BGR2GRAY), 1.0), (lab[:, :, 1], 2.0), (lab[:, :, 2], 2.0)):
        c = cv2.GaussianBlur(ch.astype(np.float32), (0, 0), 0.7)
        x = cv2.Scharr(c, cv2.CV_32F, 1, 0, scale=gain / 32)
        y = cv2.Scharr(c, cv2.CV_32F, 0, 1, scale=gain / 32)
        m = x * x + y * y
        if mag is None:
            gx, gy, mag = x, y, m
        else:
            better = m > mag
            gx, gy, mag = np.where(better, x, gx), np.where(better, y, gy), np.maximum(m, mag)
    return gx, gy


class Rim:
    """How sharp an edge runs along a circle, in the neighbourhood of (x, y, r) of a picture.

    The score of a circle is the mean, over its points, of the slope across it, each cut off at `cap` so that a few
    glints do not decide. A coin's own rim scores high even where it lies on its shadow; the shadow's border is soft,
    and a circle round coin and shadow together follows that border for part of the way.
    """

    def __init__(self, bgr, x, y, r):
        size = int(r * 1.7) + 4
        self.x0, self.y0 = max(0, int(x) - size), max(0, int(y) - size)
        part = bgr[self.y0:max(0, int(y) + size), self.x0:max(0, int(x) + size)]
        self.ok = min(part.shape[:2]) >= 8
        if self.ok:
            self.gx, self.gy = _rim_gradients(part)
            light = float(np.percentile(part[::4, ::4].max(axis=2), 75))
            self.cap = CAP * float(np.clip(light / 150, 0.35, 1.0))

    def _scores(self, xs, ys, rs):
        h, w = self.gx.shape
        px = np.rint(xs[None, :, None, None] + rs[None, None, :, None] * _RC).astype(np.int32)
        py = np.rint(ys[:, None, None, None] + rs[None, None, :, None] * _RS).astype(np.int32)
        at = np.clip(py, 0, h - 1) * w + np.clip(px, 0, w - 1)                      # y, x, radius, angle
        v = np.abs(self.gx.ravel()[at] * _RC + self.gy.ravel()[at] * _RS)
        return np.minimum(v, self.cap).mean(axis=-1)

    def score(self, x, y, r):
        """0..1: how sharp the circle is, a pixel of play allowed."""
        if not self.ok:
            return 0.0
        near = np.float32([-1, 0, 1])
        return float(self._scores(x - self.x0 + near, y - self.y0 + near, r + near).max()) / self.cap

    def sharpest(self, x, y, r, lo=0.85, hi=1.15, reach=0.3):
        """The sharpest circle with its middle within `reach` r of (x, y) and its radius between lo r and hi r."""
        if not self.ok:
            return x, y, r
        cx, cy, step, span = x - self.x0, y - self.y0, max(1.5, r / 20), r * reach
        rs = np.arange(r * lo, r * hi + 0.1, step, dtype=np.float32)
        for _ in range(3):
            off = np.arange(-span, span + 0.01, step, dtype=np.float32)
            s = self._scores(cx + off, cy + off, rs)
            j, i, k = np.unravel_index(s.argmax(), s.shape)
            cx, cy, cr = float(cx + off[i]), float(cy + off[j]), float(rs[k])
            span, step = step * 1.5, step / 3
            rs = np.arange(cr - span, cr + span + 0.01, step, dtype=np.float32)
        return cx + self.x0, cy + self.y0, cr


def supports(g, circles, reach=0.18, samples=17):
    """Fit a circle to the radial edges near each (x, y, r) -> arrays x, y, r, share of the rim found, rms px; good."""
    gx, gy, mag = g
    H, W = mag.shape
    x, y, r = (np.asarray(circles, np.float64)[:, i] for i in range(3))
    x0, y0, r0 = x, y, r
    good = np.ones(len(x), bool)
    for pass_ in range(2):
        rel = np.linspace(1 - reach, 1 + reach, samples)
        rad = r[:, None] * rel
        px = x[:, None, None] + rad[:, None, :] * COS          # circle, angle, radius
        py = y[:, None, None] + rad[:, None, :] * SIN
        ix, iy = (px + 0.5).astype(np.int32), (py + 0.5).astype(np.int32)
        inside = (px > -0.5) & (py > -0.5) & (ix < W) & (iy < H)
        at = np.clip(iy, 0, H - 1) * W + np.clip(ix, 0, W - 1)
        m = mag.ravel()[at]
        al = np.abs(gx.ravel()[at] * COS + gy.ravel()[at] * SIN) / (m + 1e-6)
        score = np.where(inside & (m >= EDGE) & (al >= ALIGN), np.sqrt(m) * al ** 4, 0) * np.exp(-((rel - 1) / 0.12) ** 2)
        best = score.argmax(2)[:, :, None]
        have = np.take_along_axis(score, best, 2)[:, :, 0] > 0
        ex, ey = np.take_along_axis(px, best, 2)[:, :, 0], np.take_along_axis(py, best, 2)[:, :, 0]
        good &= have.sum(1) >= ANGLES * 0.35
        d = np.where(have, np.hypot(ex - x[:, None], ey - y[:, None]), np.nan)
        d[~have.any(1)] = 0
        cx, cy, cr = x, y, np.nanmedian(d, 1)
        tol = np.maximum(3.0, r * 0.1)
        for _ in range(5):
            keep = have & (np.abs(np.hypot(ex - cx[:, None], ey - cy[:, None]) - cr[:, None]) <= tol[:, None])
            ok = keep.sum(1) >= 12
            good &= ok
            fx, fy, fr = _fit(ex, ey, keep)
            cx, cy, cr = np.where(ok, fx, cx), np.where(ok, fy, cy), np.where(ok, fr, cr)
            tol = np.maximum(np.maximum(1.2, r * 0.03), tol * 0.6)
        good &= (cr > 0.8 * r) & (cr < 1.2 * r) & (np.hypot(cx - x, cy - y) < 0.25 * r)
        x, y, r, reach = cx, cy, np.maximum(cr, 3), 0.08
        samples = 11
    d = np.abs(np.hypot(ex - x[:, None], ey - y[:, None]) - r[:, None])
    keep = have & (d <= np.maximum(1.2, r * 0.03)[:, None])
    n = keep.sum(1)
    rms = np.sqrt((np.where(keep, d, 0) ** 2).sum(1) / np.maximum(n, 1))
    return x, y, r, n / ANGLES, rms, good


def _burnt_around(img, x, y, r):
    """Share of the ring just outside the circle that is burnt out."""
    reach = int(r * 1.35) + 1
    x0, y0 = max(0, int(x) - reach), max(0, int(y) - reach)
    part = img[y0:max(0, int(y) + reach), x0:max(0, int(x) + reach)]
    yy, xx = np.ogrid[:part.shape[0], :part.shape[1]]
    d = np.hypot(xx - (x - x0), yy - (y - y0))
    ring = part[(d > r * 1.12) & (d < r * 1.35)]
    return float((ring.min(axis=1) >= BURNT).mean()) if len(ring) else 0.0


def washed_out(img, x, y, r):
    """The lamp burns out what lies round the circle: no rim can be seen there, what is found is a part of the coin."""
    return _burnt_around(img, x, y, r) > WASHED


def _plausible(img, x, y, r):
    """Not a hole (black and flat inside)."""
    h = int(r * 0.6)
    part = img[max(0, int(y) - h):int(y) + h + 1, max(0, int(x) - h):int(x) + h + 1]
    if not part.size:
        return False
    if (part.min(axis=2) >= BURNT).mean() > 0.5 and _burnt_around(img, x, y, r) > 0.2:
        return False                                    # the lamp's own head, in its glow
    v = part.max(axis=2)
    return not (np.median(v) < 35 and v.std() < 8)


def _arc(gx, gy, x, y, r):
    """At which of the ANGLES points of the circle an edge runs along it -> (points x, points y, seen)."""
    px, py = x + COS * (r + _ACROSS), y + SIN * (r + _ACROSS)              # angle, offset
    ix = np.clip(np.rint(px).astype(np.int32), 0, gx.shape[1] - 1)
    iy = np.clip(np.rint(py).astype(np.int32), 0, gx.shape[0] - 1)
    dx, dy = gx[iy, ix], gy[iy, ix]
    across = np.abs(dx * COS + dy * SIN)
    v = np.where(across >= 0.85 * np.hypot(dx, dy), across, 0).max(axis=1)
    some = v[v > 0]
    least = max(2.0, 0.35 * float(np.median(some))) if len(some) else 2.0
    return x + COS[:, 0] * r, y + SIN[:, 0] * r, v >= least


def rim_seen(img, circles):
    """For each (x, y, r) the share 0..1 of its rim that is seen: near 1 = a coin lying on top, with nothing on it."""
    if not len(circles):
        return []
    gx, gy = _rim_gradients(img)
    return [float(_arc(gx, gy, x, y, r)[2].mean()) for x, y, r in circles]


def _uncovered(img, circles):
    """Drop what lies under another circle: of two that overlap, the upper coin's rim runs on through the lower one,
    while the lower one's rim is missing inside the upper. A circle put together from the rims of several coins goes
    the same way. Covered coins are found once those on top are gone."""
    if len(circles) < 2:
        return circles
    gx, gy = _rim_gradients(img)
    arcs = [_arc(gx, gy, *s[:3]) for s in circles]
    worst = np.zeros(len(circles))
    for i, a in enumerate(circles):
        for j, b in enumerate(circles):
            if j <= i or np.hypot(a[0] - b[0], a[1] - b[1]) >= a[2] + b[2] - 3:
                continue
            seen = []                                          # share of each one's rim seen inside the other
            for (px, py, have), o in ((arcs[i], b), (arcs[j], a)):
                inside = np.hypot(px - o[0], py - o[1]) < o[2] - 2.5
                seen.append(float(have[inside].mean()) if inside.sum() >= INSIDE else None)
            if None not in seen:
                under, over = (i, j) if seen[0] < seen[1] else (j, i)
                if min(seen) < HIDDEN and max(seen) - min(seen) > CLEARLY:
                    worst[under] = max(worst[under], max(seen) - min(seen))
    return [s for s, w in zip(circles, worst) if not w]


def _distinct(circles):
    """The same proposal once, the first of each."""
    c = np.float64(circles).reshape(-1, 3)
    out = []
    while len(c):
        x, y, r = c[0]
        out.append((x, y, r))
        near = np.abs(c[:, :2] - c[0, :2]).max(axis=1) < max(4, 0.12 * r)
        c = c[~(near & (np.abs(c[:, 2] - r) < 0.1 * r))]
    return out


def find(img, min_r, max_r, need=SUPPORT):
    """Circles (x, y, r, share of the rim seen, rms px), the surest first."""
    g = _gradients(img)
    seen = _distinct(_candidates(img, min_r, max_r))
    if not seen:
        return []
    *cols, ok = supports(g, seen)
    good = []
    for x, y, r, q, rms in sorted(zip(*(c[ok] for c in cols)), key=lambda s: s[4] * 0.04 - s[3]):
        if any(abs(x - s[0]) < 2 and abs(y - s[1]) < 2 and abs(r - s[2]) < 2 for s in good):
            continue
        if not (q >= need and min_r * 0.92 <= r <= max_r * 1.08 and _plausible(img, x, y, r)) or washed_out(img, x, y, r):
            continue
        out = _stands_out(img, x, y, r)
        if out >= 5 and (out >= 10 or q >= need + 0.11):
            good.append((float(x), float(y), float(r), float(q), float(rms)))
    return _uncovered(img, _on_the_rim(img, _merge(good)))


def _on_the_rim(img, circles):
    """Move each circle onto the sharp edge near it, and drop what is only a shadow beside a coin.

    With a lamp on one side a coin and its shadow make one long round shape, often with more of a rim than the coin.
    """
    done = []
    for x, y, r, q, rms in circles:
        rim = Rim(img, x, y, r)
        now = rim.score(x, y, r)
        better = rim.sharpest(x, y, r)
        then = rim.score(*better)
        if then > now * SHARPER:
            (x, y, r), now = better, then
        done.append((x, y, r, q, rms, now))
    out = []
    for s in sorted(done, key=lambda s: -s[5]):
        x, y, r = s[:3]
        for o in out:
            apart = np.hypot(x - o[0], y - o[1])
            if apart < 0.75 * max(r, o[2]) or apart < 0.85 * (r + o[2]) and s[5] < 0.75 * o[5] \
                    or apart < 0.5 * (r + o[2]) and s[5] < 0.85 * o[5]:
                break                                  # touching coins are at least r + r apart
        else:
            out.append(s)
    return [s[:5] for s in out]


def _stands_out(img, x, y, r):
    """How far the colour inside is from the colour around (Lab): a letter or a printed ring shows the paper inside."""
    reach = int(r * 1.45) + 1
    x0, y0 = max(0, int(x) - reach), max(0, int(y) - reach)
    part = img[y0:int(y) + reach, x0:int(x) + reach]
    lab = cv2.cvtColor(part, cv2.COLOR_BGR2LAB)
    yy, xx = np.ogrid[:part.shape[0], :part.shape[1]]
    d = np.hypot(xx - (x - x0), yy - (y - y0))
    around = lab[(d > r * 1.15) & (d < r * 1.4)]
    if len(around) < 8:
        return 99.0
    return float(np.linalg.norm(np.median(lab[d < r * 0.85], axis=0) - np.median(around, axis=0)))


def _merge(good):
    good.sort(key=lambda s: -(s[3] - 0.04 * s[4]))
    out = []
    for s in good:
        x, y, r, q = s[:4]
        clash = [o for o in out if np.hypot(x - o[0], y - o[1]) < 0.75 * max(r, o[2])]
        if not clash:
            out.append(s)
        elif all(r > o[2] * 1.08 and q >= o[3] - 0.35 and np.hypot(x - o[0], y - o[1]) + o[2] < r * 1.12
                 and (np.hypot(x - o[0], y - o[1]) < 0.15 * r or o[2] < 0.55 * r)     # concentric, or far smaller
                 for o in clash):                   # what was taken is only the inner disc or a numeral
            out = [o for o in out if o not in clash] + [s]
    return out


def find_near(img, x, y, r, need=0.5):
    """Circles close to where a coin is expected, with less of the rim asked for than find() does: (x, y, r, share, rms).

    Only for following a coin already known: on its own this would take too many things for coins.
    """
    reach = int(r * 2.2) + 8
    x0, y0 = max(0, int(x) - reach), max(0, int(y) - reach)
    part = img[y0:max(0, int(y) + reach), x0:max(0, int(x) + reach)]
    if min(part.shape[:2]) < r:
        return []
    ex, ey, step = x - x0, y - y0, 0.25 * r
    seeds = [(ex + i * step, ey + j * step, r * k) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (0.9, 1.0, 1.12)]
    *cols, ok = supports(_gradients(part), seeds)
    good = [tuple(map(float, s)) for s in zip(*(c[ok] for c in cols))]
    good = [s for s in good if s[3] >= need and 0.8 < s[2] / r < 1.25 and _plausible(part, *s[:3]) and not washed_out(part, *s[:3])]
    good = [s for s in good if _stands_out(part, *s[:3]) >= 10]            # a textured table has arcs everywhere
    return [(cx + x0, cy + y0, cr, q, rms) for cx, cy, cr, q, rms in _merge(good)]


def find_circles(img, p):
    """Coin-like circles as cv2.HoughCircles gives them: [[(x, y, r), ...]] or None.

    p: min_r, max_r, and param2: how much proof is asked (26 = the usual; higher = fewer circles). min_dist is not
    used: two circles are one coin when their middles are nearer than 3/4 of the larger radius.
    """
    need = float(np.clip(SUPPORT + (p.get("param2", 26) - 26) * 0.01, 0.45, 0.8))
    found = [s[:3] for s in find(img, p["min_r"], p["max_r"], need)]
    return np.array([found], dtype=np.float32) if found else None


def detect_coins(bgr, depth_at, deproject, *, square=True, **params):
    """Detect coins. Returns (coins, annotated_bgr).

    depth_at(px, py) -> metres (0 = none); deproject(px, py, d) -> (x,y,z) metres.
    coins: list of {px, py, r, depth_ok, depth_m, cam_mm=[x,y,z]} in FULL-frame pixels.

    The D435 can't read depth much closer than min_z. With require_depth=False a
    circle whose depth is missing/out of range is still returned, with
    depth_ok=False, depth_m=0 and cam_mm=None: enough to centre it in the image. depth_raw is
    what the sensor read there (0 = no reading), so yellow can be told apart: out of range vs a hole.
    """
    p = {**DEFAULTS, **params}
    H, W = bgr.shape[:2]
    if square and W != H:                       # centre-square crop, drop clutter
        s = min(H, W)
        ox, oy = (W - s) // 2, (H - s) // 2
        img = bgr[oy:oy + s, ox:ox + s]
    else:
        ox = oy = 0
        img = bgr

    circles = find_circles(img, p)

    out = img.copy()
    coins = []
    if circles is not None:
        for (cx, cy, r), seen in zip(np.round(circles[0]).astype(int), rim_seen(img, circles[0])):
            fx, fy = int(cx + ox), int(cy + oy)         # full-frame pixel
            d = depth_at(fx, fy)
            if not d or not (p["min_z"] <= d <= p["max_z"]):
                if not p["require_depth"]:
                    coins.append({"px": fx, "py": fy, "r": int(r), "depth_ok": False,
                                  "depth_m": 0.0, "depth_raw": float(d or 0.0), "cam_mm": None, "seen": seen})
                    cv2.circle(out, (cx, cy), r, (0, 220, 255), 2)      # yellow = no depth
                    cv2.putText(out, f"{d:.2f}m" if d else "hole", (cx - r, cy - r - 4),   # why: out of range or no reading
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 220, 255), 1)
                    cv2.circle(out, (cx, cy), 2, (0, 0, 255), 3)
                else:
                    cv2.circle(out, (cx, cy), r, (60, 60, 60), 1)       # grey = rejected
                continue
            x, y, z = deproject(fx, fy, d)
            coins.append({"px": fx, "py": fy, "r": int(r), "depth_ok": True, "depth_m": float(d),
                          "cam_mm": [x * 1000.0, y * 1000.0, z * 1000.0], "seen": seen})
            cv2.circle(out, (cx, cy), r, (0, 255, 0), 2)
            cv2.circle(out, (cx, cy), 2, (0, 0, 255), 3)
            cv2.putText(out, f"{d:.2f}m", (cx - r, cy - r - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
    hl = p["highlight"]
    if hl and coins:                                    # the coin we are locked on: magenta ring
        c = min(coins, key=lambda k: (k["px"] - hl[0]) ** 2 + (k["py"] - hl[1]) ** 2)
        if (c["px"] - hl[0]) ** 2 + (c["py"] - hl[1]) ** 2 <= 60 ** 2:
            cx, cy = c["px"] - ox, c["py"] - oy
            cv2.circle(out, (cx, cy), c["r"] + 8, (255, 0, 255), 3)
            cv2.putText(out, "TARGET", (cx - 30, cy + c["r"] + 26),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 0, 255), 2)
    return coins, out
