#!/usr/bin/env python3
"""Parametric 3D model of a side bracket for a key-ring torch (Boruit V10), on the arm's TURNING base part.

    python cad/lamp_bracket.py [--out DIR] [--no-render]   # STL files (+ PNG previews) into DIR (default: cad/)

Needs: pip install trimesh manifold3d numpy scipy matplotlib shapely mapbox_earcut

Printed parts:
  lamp_arm     screwed to the outside of the vertical side plate, reaches forward and sideways      (fixed side)
  lamp_swivel  turns on the end of the arm (yaw); its fork is the socket of the STANDARD JOINT      (fixed side)
  lamp_holder  channel for the torch with the joint's tongue: slides the torch in from the rear     (replaceable)
  lamp_blank   the same tongue under a flat plate with M3 holes and slots, for another light        (replaceable)
  lamp_fixed   arm and torch channel in ONE piece at the nominal angles: instead of the first three
  lamp_test    2 mm plate: check the two hole positions and find the screw size. PRINT THIS FIRST.

THE STANDARD JOINT (for any future holder: use joint_tongue() and keep these numbers)
  A tongue TONGUE_T = 8 mm thick, round end radius EAR_R = 7, hole JOINT_HOLE = 4.4 (M4) on the tilt axis.
  The holder's plate underside is PIVOT_UNDER = 10 mm above the axis. Below that underside a holder may only have
  the tongue (nothing else lower than EAR_R + 1 = 8 mm above the axis): the fork's ears are there.
  Fork: gap TONGUE_T + FORK_PLAY = 8.4, ears EAR_T = 6 (20.4 over both). One M4 x 25 screw and nut: the ears
  squeeze the tongue (friction lock). Changing the holder = take out that one screw.

Frame (mm): X = forward (toward the coins), Y = out from the side plate (away from the arm), Z = up.
Origin = midway between the two screws, on the side plate's OUTER face. The yaw axis is at X = 0, Y = -PLATE_Y.
Holders and swivel are modelled around the tilt axis: X = light direction.
"""
import os
import sys

import numpy as np
import trimesh
from shapely.geometry import Polygon
from trimesh.boolean import difference, intersection, union

# ------------------------------------------------------------ the arm: check these before printing ----
SIDE = "right"           # side of the arm that carries the bracket, seen from behind it. Everything is modelled for the
                         # left side; for the right one the printed lamp_arm is mirrored (the other parts fit both)
SCREW_SPACING = 40.0     # MEASURED (roughly, by the user): between the two screw centres, horizontal
SLOT_RANGE = (37.0, 43.0)  # chosen: centre distances the slot accepts
SCREW_D = 4.5            # MEASURED with the test plate: M4 self-tapping (passes the 4.3 hole, cuts into the 3.2)
HEAD_D, HEAD_DEPTH = 10.0, 5.0   # washer 8 mm MEASURED; 10 leaves room for the tool. 4 mm of plastic under it, screws 20 mm long
PLATE_Y = 35.0           # ESTIMATE: side plate's outer face to the arm's middle plane
BELOW_SCREWS = 7.0       # ESTIMATE: free height under the screw line (the turning base is down there)
# ------------------------------------------------------------------------------ where the light goes ----
LAMP_FRONT_X = 150.0     # ESTIMATE: torch front face, ahead of the yaw axis
LAMP_UNDER_Z = 44.0      # ESTIMATE: torch underside (at its middle) above the screw line
LAMP_OFF_MID = 67.0      # chosen (>= 60): torch centre from the arm's middle plane, at nominal pose
COIN_X = 270.0           # ESTIMATE: coin, ahead of the yaw axis, on the middle plane
TILT_NOM = 12.0          # near the setup that gave the best photos (lamp almost level, table ~40 mm above the screws: estimate)
TILT_ADJ, YAW_ADJ = 17.0, 20.0
# ----------------------------------------------------------------------------------------- the torch ----
LAMP_L, LAMP_W, LAMP_H = 67.0, 35.0, 15.0   # MEASURED by the user: length, width, thickness
LAMP_G = 100.0           # worst case for the calculation (shops list the Boruit V10 at about 50 g)
LAMP_PLAY = 0.5          # per side
# ------------------------------------------------------------------- the standard joint (see above) ----
TONGUE_T = 8.0
EAR_R = 7.0
EAR_T = 6.0
FORK_PLAY = 0.4
PIVOT_UNDER = 10.0
JOINT_HOLE = 4.4         # M4
M4_NUT_AF, M4_NUT_T = 7.2, 3.4
M4_HEAD_D, M4_HEAD_H = 8.0, 5.0
# ----------------------------------------------------------------------------------- printed geometry ----
FLANGE_X = (-28.0, 34.0)
FLANGE_T = 9.0
FLANGE_TOP = 22.0
PAD_TOP = 12.0           # top of the reaching arm; the swivel sits on it
PAD_R = 14.0
SWIVEL_T = 6.0
FLOOR_T = 3.0
WALL_T = 2.4
LIP, LIP_T, LIP_LEN = 1.5, 1.6, 14.0   # overlap on the torch's button face, only near the two ends
STOP, STOP_T = 3.0, 1.5  # front corner stops: how far in from each side, thickness (the LEDs stay free)
FINGER_L, FINGER_H, BUMP = 30.0, 9.0, 0.9   # sprung finger in one wall: holds the torch against rattling
PETG_RHO, E_MPA = 1.27, 2000.0
BED = 200.0

OUT = os.path.dirname(os.path.abspath(__file__))


def box(x0, x1, y0, y1, z0, z1):
    m = trimesh.creation.box(extents=(x1 - x0, y1 - y0, z1 - z0))
    m.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    return m


def cyl(axis, center, r, h, sections=64):
    m = trimesh.creation.cylinder(radius=r, height=h, sections=sections)
    if axis == "x":
        m.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (0, 1, 0)))
    elif axis == "y":
        m.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (1, 0, 0)))
    m.apply_translation(center)
    return m


def hexprism(axis, center, af, h):
    return cyl(axis, center, af / np.sqrt(3), h, sections=6)


def prism(pts, z0, z1):
    m = trimesh.creation.extrude_polygon(Polygon(pts), z1 - z0)
    m.apply_translation((0, 0, z0))
    return m


def prism_along(axis, pts, a0, a1):
    """Extrude a profile along 'x' (points are y, z) or along 'y' (points are x, z) from a0 to a1."""
    m = prism(pts, 0, a1 - a0)
    order = [[0, 0, 1], [1, 0, 0], [0, 1, 0]] if axis == "x" else [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
    t = np.eye(4)
    t[:3, :3] = order
    t[0 if axis == "x" else 1, 3] = a0 if axis == "x" else a1
    m.apply_transform(t)
    return m


def sub(a, *cuts):
    return difference([a, *cuts], engine="manifold")


def add(*parts):
    return union(list(parts), engine="manifold")


def pose():
    """Nominal yaw (deg, negative = turned in toward the middle plane) and the tilt-axis position."""
    t = np.radians(TILT_NOM)
    d = PIVOT_UNDER + FLOOR_T + LAMP_H / 2          # tilt axis to torch centre
    reach = LAMP_L / 2 * np.cos(t) + d * np.sin(t)  # tilt axis to the front face, horizontally
    lamp_y = LAMP_OFF_MID - PLATE_Y
    yaw = 0.0
    for _ in range(20):
        lamp_x = LAMP_FRONT_X - (reach - d * np.sin(t)) * np.cos(yaw)
        yaw = np.arctan2(-LAMP_OFF_MID, COIN_X - lamp_x)
    px = LAMP_FRONT_X - reach * np.cos(yaw)
    py = lamp_y - d * np.sin(t) * np.sin(yaw)
    pz = LAMP_UNDER_Z - (PIVOT_UNDER + FLOOR_T) * np.cos(t)
    return float(np.degrees(yaw)), np.array([px, py, pz])


YAW_NOM, PIVOT = pose()


# ------------------------------------------------------------------------------------------ fixed side ----
def screw_slot(x0, x1, d, y0, y1):
    """Slot along X (centres x0..x1) on the screw line, cut through in Y."""
    parts = [cyl("y", (x, (y0 + y1) / 2, 0), d / 2, y1 - y0) for x in (x0, x1)]
    parts.append(box(x0, x1, y0, y1, -d / 2, d / 2))
    return add(*parts)


def screw_cuts(y_seat=None, depth=60.0):
    """Round hole at the rear, slot at the front; with y_seat also the head recesses / key access."""
    hx = -SCREW_SPACING / 2
    s0, s1 = (hx + SLOT_RANGE[0], hx + SLOT_RANGE[1])
    cuts = [cyl("y", (hx, 0, 0), SCREW_D / 2, depth), screw_slot(s0, s1, SCREW_D, -depth / 2, depth / 2)]
    if y_seat is not None:
        cuts.append(cyl("y", (hx, y_seat + 30, 0), HEAD_D / 2, 60))
        cuts.append(screw_slot(s0, s1, HEAD_D, y_seat, y_seat + 60))
    return cuts


def build_arm():
    z0, px, py = -BELOW_SCREWS, PIVOT[0], PIVOT[1]
    flange = box(*FLANGE_X, 0, FLANGE_T, z0, FLANGE_TOP)
    # deep beam: a plain extrusion from the bed up, so it prints without supports
    beam = prism([(0, 0), (50, 0), (px + 8, py - 11), (px - 9, py + 10), (28, FLANGE_T), (0, FLANGE_T)],
                 z0, PAD_TOP)
    pad = cyl("z", (px, py, (z0 + PAD_TOP) / 2), PAD_R, PAD_TOP - z0)
    cuts = screw_cuts(y_seat=FLANGE_T - HEAD_DEPTH)
    cuts.append(cyl("z", (px, py, 0), JOINT_HOLE / 2, 80))
    cuts.append(cyl("z", (px, py, z0 + M4_HEAD_H / 2 - 0.5), M4_HEAD_D / 2, M4_HEAD_H + 1))
    return sub(add(flange, beam, pad), *cuts)


def fork_ear(y0, y1, z_from):
    return add(box(-EAR_R, EAR_R, y0, y1, z_from, 0), cyl("y", (0, (y0 + y1) / 2, 0), EAR_R, y1 - y0))


def build_swivel():
    top = PAD_TOP + SWIVEL_T - PIVOT[2]
    base = cyl("z", (0, 0, top - SWIVEL_T / 2), PAD_R, SWIVEL_T)
    g = (TONGUE_T + FORK_PLAY) / 2
    body = add(base, fork_ear(g, g + EAR_T, top - 0.1), fork_ear(-g - EAR_T, -g, top - 0.1))
    return sub(body,
               cyl("z", (0, 0, top), JOINT_HOLE / 2, 30),
               hexprism("z", (0, 0, top), M4_NUT_AF, 2 * M4_NUT_T),
               cyl("y", (0, 0, 0), JOINT_HOLE / 2, 40),
               hexprism("y", (0, g + EAR_T, 0), M4_NUT_AF, 6.0))


# ------------------------------------------------------------------------------------ replaceable side ----
def joint_tongue():
    """The standard tongue, hanging under a plate whose underside is at z = PIVOT_UNDER. Its front side runs up at
    45 deg, so it also prints without support with the holder standing on its front end."""
    r45 = EAR_R / np.sqrt(2)
    top = PIVOT_UNDER + 0.1
    profile = [(-EAR_R, 0), (-EAR_R, top), (r45 + r45 + top, top), (r45, -r45)]
    wedge = prism_along("y", profile, -TONGUE_T / 2, TONGUE_T / 2)
    body = add(wedge, cyl("y", (0, 0, 0), EAR_R, TONGUE_T))
    return sub(body, cyl("y", (0, 0, 0), JOINT_HOLE / 2, 40))


def channel(detent=True, flat=False):
    """The torch channel without the tongue. Torch centre at x = 0, front toward +X, buttons up.
    flat = printed lying on its floor: no sprung finger (it would hang in the air) but two ribs per wall."""
    hl, inner = LAMP_L / 2, LAMP_W / 2 + LAMP_PLAY
    outer = inner + WALL_T
    z0, zf = PIVOT_UNDER, PIVOT_UNDER + FLOOR_T            # floor underside, torch seat
    zl = zf + LAMP_H + 2 * LAMP_PLAY                       # under the lips
    back, stop0 = -hl, hl + LAMP_PLAY
    front = stop0 + STOP_T
    parts = [box(back, front, -outer, outer, z0, zf)]
    for s in (-1, 1):
        ya, yb = sorted((s * inner, s * outer))
        parts.append(box(back, front, ya, yb, zf - 0.1, zl + LIP_T))
        ya, yb = sorted((s * (LAMP_W / 2 - LIP), s * (inner + 0.1)))
        parts.append(box(back, back + LIP_LEN, ya, yb, zl, zl + LIP_T))
        parts.append(box(front - LIP_LEN, front, ya, yb, zl, zl + LIP_T))
        ya, yb = sorted((s * (LAMP_W / 2 - STOP), s * (inner + 0.1)))
        parts.append(box(stop0, front, ya, yb, zf - 0.1, zl + LIP_T))   # corner stop in front of the end face
    body = add(*parts)
    if flat:
        ribs = [box(x - 1, x + 1, *sorted((s * (inner - LAMP_PLAY + 0.1), s * (inner + 0.1))), zf - 0.1, zl)
                for x in (-22, 22) for s in (-1, 1)]
        return sub(add(body, *ribs), box(-13, 13, -outer - 1, -inner + 0.01, zf + 3, zl + 9))
    # window in the -Y wall (side switch / port, if the torch has one there)
    zm = zf + LAMP_PLAY + LAMP_H / 2
    cuts = [box(-13, 13, -outer - 1, -inner + 0.01, zm - 4.5, zm + 4.5)]
    # sprung finger in the +Y wall: two slits along it and one across its free (rear) end
    xr, xf = -FINGER_L / 2, FINGER_L / 2
    for z in (zm - FINGER_H / 2 - 1.0, zm + FINGER_H / 2):
        cuts.append(box(xr, xf, inner - 0.5, outer + 1, z, z + 1.0))
    cuts.append(box(xr, xr + 1.2, inner - 0.5, outer + 1, zm - FINGER_H / 2 - 1.0, zm + FINGER_H / 2 + 1.0))
    body = sub(body, *cuts)
    if detent:
        b = BUMP
        pts = [(xr + 1.2, inner + 0.1), (xr + 1.2 + b + 0.1, inner - b), (xr + 3.2 + b, inner - b),
               (xr + 3.3 + 2 * b, inner + 0.1)]
        body = add(body, prism(pts, zm - FINGER_H / 2, zm + FINGER_H / 2))
    return body


def build_holder(detent=True):
    return sub(add(channel(detent), joint_tongue()), cyl("y", (0, 0, 0), JOINT_HOLE / 2, 40))


def build_fixed():
    """Everything in ONE piece at the nominal angles: no joint, no extra screws. Prints as it stands, no supports."""
    z0, px, py = -BELOW_SCREWS, PIVOT[0], PIVOT[1]
    flange = box(*FLANGE_X, 0, FLANGE_T, z0, FLANGE_TOP)
    beam = prism([(0, 0), (50, 0), (px + 8, py - 11), (px - 9, py + 10), (28, FLANGE_T), (0, FLANGE_T)], z0, PAD_TOP)
    pad = cyl("z", (px, py, (z0 + PAD_TOP) / 2), PAD_R, PAD_TOP - z0)
    outer = LAMP_W / 2 + LAMP_PLAY + WALL_T
    floor = box(-LAMP_L / 2, LAMP_L / 2 + LAMP_PLAY + STOP_T, -outer, outer, PIVOT_UNDER, PIVOT_UNDER + 1.0)
    foot = trimesh.util.concatenate([pad, place(floor, YAW_NOM, TILT_NOM)]).convex_hull    # widens upward
    cuts = screw_cuts(y_seat=FLANGE_T - HEAD_DEPTH)
    body = sub(add(flange, beam, foot), *cuts)
    return add(body, place(channel(flat=True), YAW_NOM, TILT_NOM))


def build_blank():
    """Flat plate on the standard tongue, for a light not yet known. M3 holes and slots outside the fork."""
    z0, z1 = PIVOT_UNDER, PIVOT_UNDER + FLOOR_T
    cuts = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            cuts.append(cyl("z", (sx * 20.0, sy * 15.0, z0), 1.7, 20))
    for sy in (-1, 1):
        y = sy * 15.0
        cuts.append(add(box(-9, 9, y - 1.7, y + 1.7, z0 - 2, z1 + 2),
                        cyl("z", (-9, y, z0), 1.7, 10), cyl("z", (9, y, z0), 1.7, 10)))
    return sub(add(box(-25, 25, -20, 20, z0, z1), joint_tongue()), *cuts)


def mock_lamp():
    z = PIVOT_UNDER + FLOOR_T
    return box(-LAMP_L / 2, LAMP_L / 2, -LAMP_W / 2, LAMP_W / 2, z, z + LAMP_H)


def place(mesh, yaw, tilt=None):
    """Tilt-axis frame -> bracket frame. yaw, tilt in degrees; tilt positive = down."""
    m = mesh.copy()
    if tilt is not None:
        m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(tilt), (0, 1, 0)))
    m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(yaw), (0, 0, 1)))
    m.apply_translation(PIVOT)
    return m


# --------------------------------------------------------------------------------------------- test plate ----
def text_prisms(s, x, y, size, z0, z1):
    """Text as solids in the XY plane, centred on x, baseline at y."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath
    path = TextPath((0, 0), s, size=size, prop=FontProperties(family="DejaVu Sans", weight="bold"))
    rings = [Polygon(p) for p in path.to_polygons() if len(p) > 3]
    shape = Polygon()
    for r in sorted(rings, key=lambda r: -r.area):
        shape = shape.symmetric_difference(r)   # inner rings become holes
    w = shape.bounds[2] - shape.bounds[0]
    out = []
    for p in getattr(shape, "geoms", [shape]):
        m = trimesh.creation.extrude_polygon(p, z1 - z0)
        m.apply_translation((x - w / 2 - shape.bounds[0], y, z0))
        out.append(m)
    return out


def build_test():
    """Flat plate in the XY plane: its Y is the arm's Z. Hold it on the side plate with the letters facing out: the
    slot is then toward the front of the arm, the round hole toward the rear, and the outline is the flange's."""
    t = 2.0
    plate = box(-FLANGE_X[1], -FLANGE_X[0], -BELOW_SCREWS, 30.0, 0, t)   # mirrored: seen from outside, front = left
    flat = trimesh.transformations.rotation_matrix(np.pi / 2, (1, 0, 0))   # (x, y, z) -> (x, -z, y)
    cuts = []
    for c in screw_cuts(depth=20.0):
        c = c.copy()
        c.apply_transform(np.diag([-1.0, 1.0, 1.0, 1.0]))     # mirror: arm X (forward) = the plate's left
        c.apply_transform(flat)
        c.apply_translation((0, 0, t / 2))
        cuts.append(c)
    for i, (name, d) in enumerate((("M3", 3.2), ("M4", 4.3), ("M5", 5.3), ("M6", 6.4))):
        x = -18.0 + 13.0 * i
        cuts.append(cyl("z", (x, 14.0, t / 2), d / 2, t + 2))
        cuts += text_prisms(name, x, 21.0, 5.0, t - 0.6, t + 1)
    return sub(plate, *cuts)


# ------------------------------------------------------------------------------------------------- checks ----
def overlap(a, b):
    m = intersection([a, b], engine="manifold")
    return float(m.volume) if len(m.faces) else 0.0


def as_manifold(m):
    import manifold3d as mf
    return mf.Manifold(mf.Mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32)))


def gap(a, b):
    return float(as_manifold(a).min_gap(as_manifold(b), 100.0))


def checks(parts, print_parts):
    arm, swivel, holder = parts["arm"], parts["swivel"], parts["holder"]
    total = 0.0
    for name, m in print_parts.items():
        dims = m.bounds[1] - m.bounds[0]
        solid = m.volume / 1000.0 * PETG_RHO
        total += solid * 0.75 if name in ("arm", "swivel", "holder") else 0.0
        bodies = len(as_manifold(m).decompose())
        print(f"{name:7s} watertight={m.is_watertight} bodies={bodies} size={np.round(dims, 1)} "
              f"vol={m.volume / 1000:.1f} cm3  solid={solid:.0f} g  printed~{solid * 0.75:.0f} g")
        assert m.is_watertight and bodies == 1 and max(dims) <= BED
    print(f"arm + swivel + torch holder, printed ~{total:.0f} g")
    print(f"nominal yaw {YAW_NOM:.1f} deg, tilt axis at {np.round(PIVOT, 1)} from the screw-line origin")

    # moving parts over the whole adjustment range (+5 deg of extra tilt)
    lamp = mock_lamp()
    plate = box(-60, 60, -4, 0, -BELOW_SCREWS, 110)          # the side plate (its size is an ESTIMATE)
    rigid = build_holder(detent=False)
    body = channel()
    blank = parts["blank"]
    print(f"torch against its holder: detent interference {overlap(build_holder(), lamp):.1f} mm3 (intended, "
          f"{BUMP - LAMP_PLAY:.1f} mm), rest {overlap(rigid, lamp):.2f} mm3")
    worst, ov = {}, 0.0
    off_mid, rear_x = [], []
    for yaw in np.linspace(YAW_NOM - YAW_ADJ, YAW_NOM + YAW_ADJ, 9):
        sw = place(swivel, yaw)
        for tilt in np.arange(TILT_NOM - TILT_ADJ, TILT_NOM + TILT_ADJ + 6, 5):
            h, lp = place(holder, yaw, tilt), place(lamp, yaw, tilt)
            bk = place(blank, yaw, tilt)
            ov = max(ov, overlap(h, sw), overlap(h, arm), overlap(lp, sw), overlap(lp, arm), overlap(sw, arm),
                     overlap(h, plate), overlap(lp, plate), overlap(bk, sw), overlap(bk, arm))
            for k, v in (("holder channel - fork", gap(place(body, yaw, tilt), sw)), ("holder - arm", gap(h, arm)),
                         ("torch - arm", gap(lp, arm)), ("holder - side plate", gap(h, plate)),
                         ("blank - arm", gap(bk, arm))):
                worst[k] = min(worst.get(k, 999.0), v)
            off_mid.append(lp.center_mass[1] + PLATE_Y)
            rear_x.append(lp.bounds[0][0])
    print(f"over yaw {YAW_NOM - YAW_ADJ:.0f}..{YAW_NOM + YAW_ADJ:.0f}, tilt {TILT_NOM - TILT_ADJ:.0f}.."
          f"{TILT_NOM + TILT_ADJ + 5:.0f} deg: largest overlap {ov:.2f} mm3; smallest gaps (mm):")
    for k, v in worst.items():
        print(f"  {k:24s} {v:.2f}")
    print(f"  fork play per tongue face {FORK_PLAY / 2:.2f} (closed by the tilt screw)")
    print(f"  torch centre from middle plane {min(off_mid):.1f}..{max(off_mid):.1f} mm")
    print(f"  torch rear end reaches back to X = {min(rear_x):.0f} mm (screws at X = -20/+20, flange ends at 34)")
    assert ov < 1.0 and min(off_mid) >= 60

    front = place(trimesh.Trimesh([[LAMP_L / 2, 0, PIVOT_UNDER + FLOOR_T + LAMP_H / 2]] * 3, [[0, 1, 2]],
                                  process=False), YAW_NOM, TILT_NOM).vertices[0]
    horiz = np.hypot(COIN_X - front[0], -PLATE_Y - front[1])
    print(f"torch front face centre at {np.round(front, 1)}")
    for tilt in (TILT_NOM - TILT_ADJ, TILT_NOM, TILT_NOM + TILT_ADJ):
        print(f"  tilt {tilt:2.0f}: beam centre is at the coin if the table is "
              f"{horiz * np.tan(np.radians(tilt)) - front[2]:.0f} mm below the screw line")

    # hand calculation: cantilever from the flange end to the joint
    mass = (LAMP_G + 50.0) / 1000.0              # torch + holder + swivel + screws
    f = mass * 9.81
    span = float(np.hypot(PIVOT[0] - FLANGE_X[1], PIVOT[1] - FLANGE_T / 2))
    h, b = PAD_TOP + BELOW_SCREWS, 12.0         # the narrowest section, at the flange end
    iv, il = b * h ** 3 / 12, h * b ** 3 / 12
    dv, dl = f * span ** 3 / (3 * E_MPA * iv), f * span ** 3 / (3 * E_MPA * il)
    hz = np.sqrt(f / (dv / 1000) / mass) / (2 * np.pi)
    print(f"bending: F={f:.2f} N, L={span:.0f} mm, section {b:.0f}x{h:.0f}, E={E_MPA:.0f} MPa: "
          f"down {dv:.3f} mm, sideways (same force) {dl:.3f} mm, first frequency about {hz:.0f} Hz")
    k_f = 3 * E_MPA * (FINGER_H * WALL_T ** 3 / 12) / (FINGER_L - 2) ** 3
    print(f"detent finger: {k_f * (BUMP - LAMP_PLAY):.1f} N against the torch's side")


# ----------------------------------------------------------------------------------------------- pictures ----
def draw(ax, items, view_dir, up):
    """Orthographic painter's-algorithm drawing (no OpenGL)."""
    from matplotlib.collections import PolyCollection
    from matplotlib.colors import to_rgb
    f = np.array(view_dir, float)
    f /= np.linalg.norm(f)                       # from the eye into the scene
    r = np.cross(f, up)
    r /= np.linalg.norm(r)
    u = np.cross(r, f)
    tris, cols, depth = [], [], []
    light = -f + 0.5 * np.array([0.2, 0.3, 0.9])
    light /= np.linalg.norm(light)
    for mesh, color, alpha in items:
        v, fc = trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, 3.0, max_iter=12)
        t = v[fc]
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1)[:, None], 1e-12)
        keep = n @ f < 0
        t, n = t[keep], n[keep]
        shade = 0.4 + 0.6 * np.clip(n @ light, 0, 1)
        tris.append(np.stack([t @ r, t @ u], axis=2))
        cols.append(np.c_[np.array(to_rgb(color)) * shade[:, None], np.full(len(t), alpha)])
        depth.append(t.mean(axis=1) @ f)
    tris, cols, depth = np.vstack(tris), np.vstack(cols), np.concatenate(depth)
    o = np.argsort(-depth)
    ax.add_collection(PolyCollection(tris[o], facecolors=cols[o], edgecolors=cols[o], linewidths=0.2))
    ax.autoscale_view()
    ax.set_aspect("equal")
    return r, u


def on_bed(m):
    m = m.copy()
    b = m.bounds
    m.apply_translation((-(b[0][0] + b[1][0]) / 2, -(b[0][1] + b[1][1]) / 2, -b[0][2]))
    return m


def turned(m, angle, axis):
    m = m.copy()
    m.apply_transform(trimesh.transformations.rotation_matrix(angle, axis))
    return on_bed(m)


def render(parts, print_parts):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    lamp = place(mock_lamp(), YAW_NOM, TILT_NOM)
    z = PIVOT_UNDER + FLOOR_T
    leds = [place(box(LAMP_L / 2, LAMP_L / 2 + 0.8, y - 4, y + 4, z + 4, z + 11), YAW_NOM, TILT_NOM) for y in (-7, 7)]
    buttons = [place(cyl("z", (x, 0, z + LAMP_H + 0.5), 4, 1.0), YAW_NOM, TILT_NOM) for x in (-7, 7)]
    ring = trimesh.creation.torus(major_radius=10, minor_radius=1.2)
    ring.apply_translation((-LAMP_L / 2 - 8, 0, z + LAMP_H / 2))
    ring = place(ring, YAW_NOM, TILT_NOM)
    # outline of the arm (all ESTIMATES, for orientation only)
    plate = box(-45, 45, -4, -0.2, -BELOW_SCREWS, 105)
    other = box(-45, 45, -2 * PLATE_Y, -2 * PLATE_Y + 4, -BELOW_SCREWS, 105)
    turntable = cyl("z", (0, -PLATE_Y, -BELOW_SCREWS - 8), 55, 14)
    boom = box(-12, 190, -PLATE_Y - 12, -PLATE_Y + 12, 105, 125)
    screws = [cyl("y", (x, FLANGE_T - HEAD_DEPTH + 2, 0), 4.2, 4) for x in (-SCREW_SPACING / 2, SCREW_SPACING / 2)]
    coin = cyl("z", (COIN_X, -PLATE_Y, -75), 12, 3)
    moving = [(parts["arm"], "#2f6fdb", 1), (place(parts["swivel"], YAW_NOM), "#e07b00", 1),
              (place(parts["holder"], YAW_NOM, TILT_NOM), "#2a9d55", 1), (lamp, "#c9ccd1", 1), (ring, "#666666", 1)]
    moving += [(m, "#ffd800", 1) for m in leds] + [(m, "#c0392b", 1) for m in buttons]
    moving += [(s, "#333333", 1) for s in screws]
    ghost = [(m, "#9aa0a6", 0.3) for m in (plate, other, turntable, boom)]

    aim = np.array([np.cos(np.radians(YAW_NOM)) * np.cos(np.radians(TILT_NOM)),
                    np.sin(np.radians(YAW_NOM)) * np.cos(np.radians(TILT_NOM)), -np.sin(np.radians(TILT_NOM))])
    start = (leds[0].center_mass + leds[1].center_mass) / 2
    end = start + aim * np.hypot(COIN_X - start[0], -PLATE_Y - start[1]) / np.cos(np.radians(TILT_NOM))
    views = {"side": ((0, -1, 0), "Side view from outside (front of the arm to the LEFT)", (13, 7)),
             "top": ((0, 0, -1), "Top view (coins to the right, arm below the bracket)", (13, 8)),
             "3d": ((-0.45, -0.7, -0.55), "3D view from outside and in front", (12, 9))}
    for name, (d, title, size) in views.items():
        fig, ax = plt.subplots(figsize=size, dpi=130)
        if name == "side":
            items = moving + [(plate, "#9aa0a6", 0.3), (turntable, "#9aa0a6", 0.6), (coin, "#b87333", 1)]
        else:
            items = moving + ghost + [(coin, "#b87333", 1)]
        r, u = draw(ax, items, d, (0, 1, 0) if name == "top" else (0, 0, 1))
        line = np.array([start, end])
        ax.plot(line @ r, line @ u, "--", color="#e0a800", lw=1.5)
        for p, label in ((np.array([0, 0, 0]), "screw line"), (np.array([0, -PLATE_Y, 0]), "yaw axis"),
                         (lamp.center_mass, "torch"), (coin.center_mass, "coin")):
            ax.annotate(label, (p @ r, p @ u), xytext=(8, -20 if label == "yaw axis" else 18), textcoords="offset points", fontsize=8,
                        arrowprops=dict(arrowstyle="-", lw=0.6))
        ax.autoscale_view()
        ax.set_title(title + "  [mm]; arm shape is only an outline", fontsize=10)
        ax.grid(alpha=0.2)
        fig.tight_layout()
        fig.savefig(os.path.join(OUT, f"lamp-{name}.png"))
        plt.close(fig)

    fig, axes = plt.subplots(2, 4, figsize=(18, 9), dpi=120)
    iso = (-0.6, -0.55, -0.55)
    shots = [(print_parts["arm"], (-0.4, -0.7, -0.6), "lamp_arm (as printed)"),
             (print_parts["swivel"], iso, "lamp_swivel (as printed)"),
             (print_parts["holder"], (0.6, -0.55, -0.55), "lamp_holder (as printed: on its front end)"),
             (print_parts["blank"], iso, "lamp_blank (as printed: upside down)"),
             (parts["holder"], iso, "lamp_holder as used"),
             (parts["holder"], (-1, 0, -0.25), "lamp_holder seen from the front"),
             (parts["arm"], (0.3, -0.6, 0.7), "lamp_arm from below"),
             (print_parts["test"], (0.15, 0.45, -1), "lamp_test")]
    for ax, (m, d, title) in zip(axes.flat, shots):
        draw(ax, [(m, "#4a86e8", 1)], d, (0, 1, 0) if title == "lamp_test" else (0, 0, 1))
        ax.set_title(title, fontsize=10)
        ax.axis("off")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "lamp-parts.png"))
    plt.close(fig)


def for_side(arm):
    arm = arm.copy()
    if SIDE == "right":
        arm.apply_transform(np.diag([1.0, -1.0, 1.0, 1.0]))
    return arm


def main():
    global OUT
    if "--out" in sys.argv:
        OUT = os.path.abspath(sys.argv[sys.argv.index("--out") + 1])
    os.makedirs(OUT, exist_ok=True)
    parts = {"arm": build_arm(), "swivel": build_swivel(), "holder": build_holder(), "blank": build_blank(), "fixed": build_fixed()}
    print_parts = {"arm": on_bed(for_side(parts["arm"])), "swivel": on_bed(parts["swivel"]),
                   "holder": turned(parts["holder"], np.pi / 2, (0, 1, 0)),     # front end on the bed
                   "blank": turned(parts["blank"], np.pi, (1, 0, 0)), "test": on_bed(build_test()),
                   "fixed": on_bed(for_side(parts["fixed"]))}
    for name, m in print_parts.items():
        m.export(os.path.join(OUT, f"lamp_{name}.stl"))
    checks(parts, print_parts)
    if "--no-render" not in sys.argv:
        render(parts, print_parts)


if __name__ == "__main__":
    main()
