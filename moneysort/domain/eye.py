"""From a pixel to a place on the table, and back -- pure geometry for the camera on the arm.

The camera looks straight down (the wrist stays level) and turns with the base. It needs three things:
the lens position relative to the nozzle (`off` = [outward, sideways] mm, sideways = to the arm's left),
the focal length, and `turn`: how far the camera is rotated in its mount (0 = top of the picture outward).
"""
import math


def turn_from_shift(shift_px, out_mm):
    """`turn` (radians) from how the picture moved when the arm moved `out_mm` outward."""
    dx, dy = (v * math.copysign(1, out_mm) for v in shift_px)
    return math.atan2(-dx, dy)                  # an unrotated picture slides down when the arm goes out


def _ground(px, mid, fx, depth_mm, turn):
    """Pixel -> [outward, sideways] mm from the point under the lens."""
    du, dv = px[0] - mid[0], px[1] - mid[1]
    c, s = math.cos(turn), math.sin(turn)
    du, dv = c * du + s * dv, -s * du + c * dv
    return -dv * depth_mm / fx, -du * depth_mm / fx


def to_table(px, tip, mid, fx, depth_mm, off, turn=0.0):
    """Pixel seen from nozzle position `tip` (x, y) -> (x, y) in the base frame, mm."""
    out, side = _ground(px, mid, fx, depth_mm, turn)
    a = math.atan2(tip[1], tip[0])
    r, t = math.hypot(*tip) + off[0] + out, off[1] + side
    return r * math.cos(a) - t * math.sin(a), r * math.sin(a) + t * math.cos(a)


def to_pixel(xy, tip, mid, fx, depth_mm, off, turn=0.0):
    """Where the table point `xy` appears from nozzle position `tip`."""
    a = math.atan2(tip[1], tip[0])
    r = xy[0] * math.cos(a) + xy[1] * math.sin(a) - math.hypot(*tip) - off[0]
    t = -xy[0] * math.sin(a) + xy[1] * math.cos(a) - off[1]
    du, dv = -t * fx / depth_mm, -r * fx / depth_mm
    c, s = math.cos(turn), math.sin(turn)
    return mid[0] + c * du - s * dv, mid[1] + s * du + c * dv


def nozzle_for_view(xy, off):
    """(distance, yaw in radians) of the nozzle that puts the lens right above `xy`."""
    d = math.hypot(*xy)
    if d <= abs(off[1]):
        raise ValueError("too close to the base")
    return math.sqrt(d * d - off[1] ** 2) - off[0], math.atan2(xy[1], xy[0]) - math.asin(off[1] / d)


def learn_offset(px, tip, touched, mid, fx, depth_mm, turn=0.0):
    """`off` from one coin: seen at `px` from `tip`, then touched by the nozzle at `touched`."""
    out, side = _ground(px, mid, fx, depth_mm, turn)
    a = math.atan2(tip[1], tip[0])
    r = touched[0] * math.cos(a) + touched[1] * math.sin(a) - math.hypot(*tip)
    t = -touched[0] * math.sin(a) + touched[1] * math.cos(a)
    return [r - out, t - side]
