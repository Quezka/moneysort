#!/usr/bin/env python3
"""Torch on the arm's TIP: a light that travels with the camera (the end plate stays level at every pose).

    python cad/lamp_arm_tip.py [--side right] [--out DIR] [--no-render]

Two printed parts, no supports, joined by one M4 x 20 screw and nut (the screw is also the tilt adjustment).
lamp_tip_all = both on one plate. The camera mount of cad/camera_mount.py is the one fitted (confirmed, fits well):
  lamp_tip_boom    foot on top of the end plate, held by the camera mount's two FRONT bolts (now M3 x 10, from the
                   top), and a flat bar out to one side. Printed lying on its side.
  lamp_tip_holder  the torch channel of lamp_bracket.py with the joint's tongue moved against one side wall.
                   Printed standing on its front end.
Frame = cad/camera_mount.py: X toward the arm's tip, Y left, Z up, origin in the plate window on the plate's UNDERSIDE.
Modelled for the lamp on the left (+Y); --side right mirrors both parts.
"""
import os
import sys

import numpy as np
import trimesh
from shapely.geometry import Polygon
from trimesh.boolean import intersection

import camera_mount as cm
from lamp_bracket import (LAMP_G, LAMP_H, LAMP_L, LAMP_W, LAMP_PLAY, WALL_T, FLOOR_T, PIVOT_UNDER, JOINT_HOLE, M4_NUT_AF,
                          M4_NUT_T, add, sub, box, cyl, hexprism, prism_along, channel, joint_tongue, mock_lamp, draw,
                          overlap, gap, turned, as_manifold)

# ------------------------------------------- guesses about the real arm (only for clearance numbers) ----
WRIST_X, WRIST_Z = -110.0, 20.0   # GUESS: the wrist pivot (the forearm turns around it)
ARM_HALF_W = 35.0        # GUESS: half width of forearm, gusset, side plates
BASE_HALF_W = 90.0       # GUESS: half width of the base with its motor and electronics
# ----------------------------------------------- the camera's 1/4" screw head, behind the mount's wall ----
WALL_REAR = cm.PLATE_EDGE_X + 0.5
HEAD_MAX_T, HEAD_MAX_D = 9.0, 16.0   # the largest head the boom's body must stay 1 mm away from
HEAD_STD_T, HEAD_STD_D = 6.35, 9.5   # the socket head of the shopping list, sunk cm.HEAD_RECESS into the wall
HEAD_STD_X = WALL_REAR + cm.HEAD_RECESS - HEAD_STD_T
HEAD_Z = cm.Z_LENS + cm.CAM_D / 2
# ----------------------------------------------------------------------------------------- the light ----
LENS_ABOVE_COIN = 250.0  # photo pose (given)
NOZZLE_BELOW = 51.0      # plate underside to the coin when picking (docs/CAMERA_MOUNT.md)
OFFSET = 180.0           # torch front face, sideways from the middle of the picture
LOWEST = -2.0            # lowest point of bracket and holder; the nozzle's flange face is at z = -6
CAM_X = cm.PLATE_EDGE_X + 0.5 + cm.WALL_T - cm.POCKET_DEPTH + cm.CAM_H / 2
AIM = np.array([CAM_X, 0.0, cm.Z_LENS - LENS_ABOVE_COIN])
# ------------------------------------------------------------------------------------- printed geometry ----
BOOM_T, BOOM_T_ROOT = 9.0, 15.0   # thickness along the arm: at the joint, at the plate
BOOM_X1 = HEAD_STD_X - 1.05       # front face (on the bed): 1 mm from the standard screw head
NOTCH_X = WALL_REAR - HEAD_MAX_T - 1.0    # the body over the plate stays behind the largest head
NOTCH_Y = HEAD_MAX_D / 2 + 1.0
ROOT_H, MID_H, END_H = 12.0, 20.0, 14.0   # bar height: over the plate, just outside it, near the joint
TAB_T = 2.5              # the two bolts go through this thin tab, under the camera's screw head
BOOM_X0 = BOOM_X1 - BOOM_T
BOLT_X = cm.HOLES_DX / 2
OUTER = LAMP_W / 2 + LAMP_PLAY + WALL_T
FRONT = np.array([LAMP_L / 2, 0.0, PIVOT_UNDER + FLOOR_T + LAMP_H / 2])   # front face centre, holder frame
M_PLA = 1.24e-3          # g/mm3
SLICED_G = {"boom": 25.0, "holder": 19.1}   # CuraEngine, 4 walls, 15 % infill


def build_holder(detent=True):
    """Holder frame (as lamp_bracket): X = light, Y sideways, origin on the tilt axis. Tongue against the -Y wall."""
    tongue = joint_tongue()
    tongue.apply_translation((0, -OUTER + 4.0, 0))
    return sub(add(channel(detent), tongue), cyl("y", (0, -OUTER + 4.0, 0), JOINT_HOLE / 2, 30))


def to_arm(mesh, tilt, axis_y, axis_z):
    """Holder frame -> arm frame: light toward -Y (the middle), tilted down; the tongue lies against the boom."""
    m = mesh.copy()
    m.apply_transform(trimesh.transformations.euler_matrix(0, np.radians(tilt), -np.pi / 2, "sxyz"))
    m.apply_translation((BOOM_X1 + OUTER, axis_y, axis_z))
    return m


def solve(offset):
    """Tilt and axis position that put the front face `offset` out, the lowest point at LOWEST, the beam on AIM."""
    holder, tilt, ay, az = build_holder(), 55.0, offset, 20.0
    for _ in range(12):
        t = np.radians(tilt)
        # front face centre relative to the axis, in Y and Z
        fy = -(FRONT[0] * np.cos(t) + FRONT[2] * np.sin(t))
        fz = -FRONT[0] * np.sin(t) + FRONT[2] * np.cos(t)
        ay = offset - fy
        az += LOWEST - to_arm(holder, tilt, ay, az).bounds[0][2]
        tilt = float(np.degrees(np.arctan2(az + fz - AIM[2], offset)))
    return tilt, float(ay), float(az), np.array([BOOM_X1 + OUTER, ay + fy, az + fz])


def build_boom(offset=OFFSET):
    _, ay, az, _ = solve(offset)
    z0, x1 = cm.PLATE_T, BOOM_X1
    x0, y0 = x1 - BOOM_T, -11.0
    profile = [(y0, z0), (ay - 30, z0), (ay - 2, az - 8.0), (ay, az - 8.0), (ay, az + 8.0), (ay - 16, az + 8.0),
               (ay - 30, z0 + END_H), (32.0, z0 + MID_H), (18.0, z0 + ROOT_H), (y0, z0 + ROOT_H)]
    body = add(prism_along("x", profile, x1 - BOOM_T_ROOT, x1),
               cyl("x", (x1 - BOOM_T_ROOT / 2, ay, az), 8.0, BOOM_T_ROOT))
    # thicker toward the plate (that is what stops it swinging); the face against the holder stays flat (on the bed)
    plan = [(x1, -30), (x1, ay + 30), (x0, ay + 30), (x0, ay - 30), (x1 - BOOM_T_ROOT, 30), (x1 - BOOM_T_ROOT, -30)]
    body = intersection([body, trimesh.creation.extrude_polygon(Polygon(plan), 200).apply_translation((0, 0, -50))],
                        engine="manifold")
    body = sub(body, box(NOTCH_X, x1 + 5, -NOTCH_Y, NOTCH_Y, z0 - 1, 60))       # room for the camera screw's head
    body = add(body, box(NOTCH_X - 0.1, x1, -NOTCH_Y - 0.1, NOTCH_Y + 0.1, z0, z0 + TAB_T))
    cuts = [cyl("z", (BOLT_X, y, z0), 1.7, 20, sections=32) for y in (-cm.HOLES_DY / 2, cm.HOLES_DY / 2)]
    cuts.append(cyl("x", ((x0 + x1) / 2, ay, az), JOINT_HOLE / 2, 30))
    cuts.append(hexprism("x", (x0, ay, az), M4_NUT_AF, 2 * M4_NUT_T))
    return sub(body, *cuts)


def screw_head(x0, d):
    """The camera screw's head from x0 (its rearmost face) into the wall."""
    x1 = WALL_REAR + cm.HEAD_RECESS
    return cyl("x", ((x0 + x1) / 2, 0, HEAD_Z), d / 2, x1 - x0)


def statics():
    """What is already on the tip, from cad/camera_mount.py, plus the screw heads."""
    nozzle_bolts = trimesh.util.concatenate([cyl("z", (x, 0, cm.PLATE_T + 1.5), 2.75, 3.0) for x in (-9.0, 9.0)])
    return {"camera mount wall": cm.build(), "camera": cm.mock_camera(), "end plate": cm.mock_plate(),
            "camera screw head": screw_head(HEAD_STD_X, HEAD_STD_D), "nozzle holder's bolt heads": nozzle_bolts}


def arm_envelope(shoulder, elbow):
    """Forearm, gusset + side plates, upper arm and base as boxes in the tip's frame (all GUESSES but the lengths)."""
    y, x = np.radians(shoulder), np.radians(-elbow)
    w = np.array([WRIST_X, WRIST_Z])
    e = w + 210.1 * np.array([-np.cos(x), np.sin(x)])
    s = e - 161.2 * np.array([np.sin(y), np.cos(y)])

    def link(p, q, half):
        u = (q - p) / np.linalg.norm(q - p)
        n = np.array([-u[1], u[0]]) * half
        pts = [[c[0], k * ARM_HALF_W, c[1]] for c in (p + n, p - n, q + n, q - n) for k in (-1, 1)]
        return trimesh.Trimesh(np.array(pts)).convex_hull
    return {"gusset and side plates": box(WRIST_X - 20, -12, -ARM_HALF_W, ARM_HALF_W, -30, 60),
            "forearm": link(w, e, 30.0), "upper arm": link(e, s, 30.0),
            "base": box(s[0] - 90, s[0] + 90, -BASE_HALF_W, BASE_HALF_W, s[1] - 250, s[1] + 20)}


def glare_point(front):
    """Where on the coins a flat face mirrors the torch straight into the lens: distance from the picture's middle."""
    h_cam, h_lamp = LENS_ABOVE_COIN, front[2] - AIM[2]
    return abs(front[1]) * h_cam / (h_cam + h_lamp)


def compare():
    print("offset  tilt  shadow/height  mirror spot  boom+holder g (solid, filled 55%)")
    for d in (120.0, 150.0, 180.0, 220.0):
        tilt, _, _, front = solve(d)
        g = (build_boom(d).volume + build_holder().volume) * M_PLA * 0.55
        print(f"  {d:3.0f}   {tilt:4.1f}      {1 / np.tan(np.radians(tilt)):.2f}          {glare_point(front):3.0f} mm"
              f"        {g:.0f}")
    env = arm_envelope(40, 0)
    for d in (120.0, 150.0, 180.0, 220.0):
        x = CAM_X - d
        torch = box(x - 20, x + 20, -20, 20, LOWEST, LOWEST + 60)
        hit = [n for n in ("forearm", "gusset and side plates") if overlap(torch, env[n]) > 0]
        print(f"  backwards {d:.0f}: torch at X = {x:.0f} on the middle plane, "
              f"{'inside: ' + ', '.join(hit) if hit else 'clear'}")


def stiffness(ay, mass_g):
    """Boom as a cantilever from the plate's edge (y = 18): only 4 walls of 1.6 mm counted."""
    E, wall = 2500.0, 1.6
    ys = np.linspace(18.0, ay, 200)
    h = np.interp(ys, [18, 32, ay - 30, ay - 16, ay], [ROOT_H, MID_H, END_H, 15, 16])

    b = np.interp(ys, [18, 30, ay - 30, ay], [BOOM_T_ROOT, BOOM_T_ROOT, BOOM_T, BOOM_T])

    def inertia(b, h_):
        return (b * h_ ** 3 - (b - 2 * wall) * (h_ - 2 * wall) ** 3) / 12
    f = mass_g / 1000 * 9.81
    dy = ys[1] - ys[0]
    down = sum(f * (ay - y) ** 2 / (E * inertia(t, v)) * dy for y, v, t in zip(ys, h, b))
    side = sum(f * (ay - y) ** 2 / (E * inertia(v, t)) * dy for y, v, t in zip(ys, h, b))
    return down, side, [np.sqrt(9810.0 / d) / (2 * np.pi) for d in (down, side)]


def checks(boom, holder, side):
    tilt, ay, az, front = solve(OFFSET)
    placed, lamp = to_arm(holder, tilt, ay, az), to_arm(mock_lamp(), tilt, ay, az)
    print(f"lamp on the {side}: tilt {tilt:.1f} deg down; front face {front[1]:.0f} mm from the picture's middle, "
          f"{front[2] - AIM[2]:.0f} mm above the coin; screw axis at Y={ay:.0f}, Z={az:.0f}")
    for name, m in (("boom", boom), ("holder", holder)):
        print(f"  {name:6s} watertight={m.is_watertight} bodies={len(as_manifold(m).decompose())} "
              f"size={np.round(m.extents, 1)} solid {m.volume * M_PLA:.0f} g")
        assert m.is_watertight and len(as_manifold(m).decompose()) == 1
    print(f"  joint overlap boom/holder {overlap(boom, placed):.2f} mm3, boom/torch {overlap(boom, lamp):.2f} mm3")
    whole = trimesh.util.concatenate([boom, placed, lamp])
    for t in (tilt - 7, tilt, tilt + 5, tilt + 10):
        h = to_arm(holder, t, ay, az)
        low = min(h.bounds[0][2], to_arm(mock_lamp(), t, ay, az).bounds[0][2], boom.bounds[0][2])
        print(f"  tilt {t:.0f}: lowest point Z = {low:.1f} ({low + NOZZLE_BELOW:.0f} mm above the table when picking; "
              f"nozzle flange face -6); overlap with boom {overlap(boom, h):.2f} mm3")
    for name, m in statics().items():
        ov = max(overlap(p, m) for p in (boom, placed, lamp))
        g = min(gap(p, m) for p in (boom, placed, lamp))
        print(f"  {name:18s} overlap {ov:.2f} mm3, gap {g:.2f} mm")
    best = {}
    parts = [boom, placed, lamp]
    fixed_gap = {n: min(gap(p, arm_envelope(0, 0)[n]) for p in parts) for n in ("gusset and side plates",)}
    for el in range(-90, 1, 5):
        for sh in range(0, 81, 10):
            env = arm_envelope(sh, el)
            for n in ("forearm", "upper arm", "base"):
                g = min(0.0 if overlap(p, env[n]) > 0 else gap(p, env[n]) for p in parts)
                if g < best.get(n, (999, 0, 0))[0] - 1e-6:
                    best[n] = (g, sh, el)
    print(f"  gusset and side plates (move with the tip): {fixed_gap['gusset and side plates']:.0f} mm at every pose")
    for n, (g, sh, el) in best.items():
        print(f"  {n:10s} smallest {g:.0f}{'+' if g >= 99.9 else ''} mm at shoulder {sh}, elbow {el}")

    big = screw_head(WALL_REAR - HEAD_MAX_T, HEAD_MAX_D)
    tab = box(NOTCH_X, BOOM_X1 + 1, -NOTCH_Y, NOTCH_Y, 0, cm.PLATE_T + TAB_T + 0.01)
    print(f"  boom without its bolt tab to a {HEAD_MAX_D:.0f} x {HEAD_MAX_T:.0f} mm screw head: "
          f"{gap(sub(boom, tab), big):.2f} mm")
    # weight: the sliced grams, plus screws and nuts
    screws = 2 * 0.7 + 3.5
    for label, torch in (("torch 50 g", 50.0), ("torch 100 g", LAMP_G)):
        items = [(SLICED_G["boom"], boom.center_mass[0]), (SLICED_G["holder"], placed.center_mass[0]),
                 (torch, lamp.center_mass[0]), (screws, BOOM_X1)]
        m = sum(a for a, _ in items)
        x = sum(a * b for a, b in items) / m
        reach = 161.2 * np.sin(np.radians(80)) + 210.1 + 131.7
        mom = m / 1000 * 9.81 * (reach + x) / 1000
        ref = 0.110 * 9.81 * (reach + 40) / 1000
        print(f"  {label}: adds {m:.0f} g, {mom:.2f} Nm at the shoulder at full reach "
              f"(camera + mount: 110 g, {ref:.2f} Nm) -> +{100 * mom / ref:.0f} %")
    head = SLICED_G["holder"] + LAMP_G + SLICED_G["boom"] * 0.3
    down, sideways, hz = stiffness(ay, head)
    print(f"  stiffness with {head:.0f} g at the end (screws rigid): sag {down:.2f} mm, give along the arm at 1 g "
          f"{sideways:.2f} mm; first frequencies about {hz[1]:.0f} Hz (along the arm) and {hz[0]:.0f} Hz (up-down)")


def render(boom, holder, png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    tilt, ay, az, front = solve(OFFSET)
    placed, lamp = to_arm(holder, tilt, ay, az), to_arm(mock_lamp(), tilt, ay, az)
    st = statics()
    z = PIVOT_UNDER + FLOOR_T
    led = to_arm(box(LAMP_L / 2, LAMP_L / 2 + 0.8, -10, 10, z + 4, z + 11), tilt, ay, az)
    nozzle = cyl("z", (0, 0, -NOZZLE_BELOW / 2 - 6), 3.0, NOZZLE_BELOW - 12)
    part = [(boom, "#2f6fdb", 1), (placed, "#2a9d55", 1), (lamp, "#d5d8dd", 1), (led, "#ffd800", 1)]
    tip = [(st["end plate"], "#8d949c", 1), (st["camera mount wall"], "#7b57b8", 1), (st["camera"], "#555a60", 1),
           (st["camera screw head"], "#222222", 1), (nozzle, "#e07b00", 1),
           (st["nozzle holder's bolt heads"], "#222222", 1)] + [(b, "#222222", 1) for b in bolt_heads()]
    env = arm_envelope(40, -40)
    near = box(-190, 100, -100, 100, -40, 110)          # only the part of the arm next to the tip
    arm = [(intersection([env[n], near], engine="manifold"), "#9aa0a6", 0.35)
           for n in ("forearm", "gusset and side plates")]
    rng = np.random.default_rng(2)
    coins = [(cyl("z", (rng.uniform(-10, 110), rng.uniform(-70, 70), AIM[2] - rng.uniform(0, 8)), 12, 2.5, sections=20),
              "#b87333", 1) for _ in range(35)]
    fig, axes = plt.subplots(1, 2, figsize=(17, 9), dpi=110)
    r, u = draw(axes[0], part + tip + coins, (-1, 0, 0), (0, 0, 1))
    ax = axes[0]
    ax.plot([front @ r, AIM @ r], [front @ u, AIM @ u], "--", color="#e0a800", lw=1.6)
    lens = np.array([CAM_X, 0, cm.Z_LENS])
    for s in (-1, 1):     # colour picture, long side across the arm (about 69 deg)
        edge = np.array([CAM_X, s * LENS_ABOVE_COIN * np.tan(np.radians(34.5)), AIM[2]])
        ax.plot([lens @ r, edge @ r], [lens @ u, edge @ u], ":", color="#666666", lw=1)
    ax.axhline(AIM[2] - 9, color="#555555", lw=0.8)
    ax.axhline(-6, color="#c0392b", lw=0.8, ls=":")
    ax.text(-170, -16, "nozzle flange level", color="#c0392b", fontsize=8)
    ax.text((front @ r) + 25, front[2] - 75, f"{tilt:.0f} deg", fontsize=11)
    ax.text(20, AIM[2] + 40, f"photo pose: lens {LENS_ABOVE_COIN:.0f} mm above the coins, torch {OFFSET:.0f} mm "
            f"to the side", fontsize=9, ha="center", bbox=dict(fc="white", ec="none"))
    ax.autoscale_view()
    ax.set_title("Seen from in front of the tip [mm]", fontsize=11)
    ax.grid(alpha=0.2)
    draw(axes[1], part + tip + arm, (-0.75, -0.3, -0.6), (0, 0, 1))
    axes[1].set_title("3D view: boom (blue), holder (green); forearm and gusset are only rough guesses", fontsize=11)
    axes[1].axis("off")
    fig.tight_layout()
    fig.savefig(png)
    plt.close(fig)


def bolt_heads():
    z = cm.PLATE_T + TAB_T
    return [cyl("z", (BOLT_X, y, z + 0.85), 2.85, 1.7) for y in (-cm.HOLES_DY / 2, cm.HOLES_DY / 2)]


def render_fit(boom, png):
    """How the foot sits: from above, and cut through the camera screw and through a bolt."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    fig, axes = plt.subplots(1, 3, figsize=(19, 7), dpi=105)
    st = statics()

    def rect(ax, x0, x1, y0, y1, **kw):
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, **kw))

    def section(ax, mesh, y, color):
        slab = box(-80, 90, y - 0.05, y + 0.05, -40, 60)
        cut = intersection([mesh, slab], engine="manifold")
        if len(cut.faces):
            face = cut.face_normals[:, 1] < -0.99          # the cut face, toward the eye
            for tri in cut.triangles[face]:
                ax.fill(tri[:, 0], tri[:, 2], color=color, lw=0.4, ec=color)

    a = axes[0]
    draw(a, [(st["end plate"], "#d0d3d8", 1), (st["camera mount wall"], "#b9a6dd", 1), (st["camera"], "#777d85", 1),
             (boom, "#2f6fdb", 1)] + [(b, "#222222", 1) for b in bolt_heads()], (0, 0, -1), (0, 1, 0))
    a.set_xlim(-35, 70)
    a.set_ylim(-52, 75)
    a.annotate("2 x M3 x 10 (front holes,\nin place of the M3 x 8)", (BOLT_X, -5), (-33, -40), fontsize=10,
               arrowprops=dict(arrowstyle="->"))
    a.annotate("to the torch", (20, 70), (-25, 62), fontsize=10, arrowprops=dict(arrowstyle="->"))
    a.set_title("From above: tip to the right, lamp side up", fontsize=11)
    for ax, y, title in ((axes[1], 0.0, "Cut through the camera screw"), (axes[2], 5.0, "Cut through a front bolt")):
        section(ax, st["end plate"], y, "#d0d3d8")
        section(ax, st["camera mount wall"], y, "#b9a6dd")
        section(ax, st["camera"], y, "#777d85")
        section(ax, boom, y, "#2f6fdb")
        section(ax, st["camera screw head"], y, "#222222")
        big = HEAD_Z - np.sqrt((HEAD_MAX_D / 2) ** 2 - y * y)
        rect(ax, WALL_REAR - HEAD_MAX_T, WALL_REAR, big, 2 * HEAD_Z - big, fill=False, ec="#c0392b", ls="--")
        if y:
            for b in bolt_heads():
                section(ax, b, y, "#222222")
            rect(ax, BOLT_X - 1.5, BOLT_X + 1.5, cm.PLATE_T + TAB_T - 10, cm.PLATE_T + TAB_T, fc="#555555")
        ax.set_xlim(5, 48)
        ax.set_ylim(-13, 27)
        ax.set_title(title, fontsize=11)
        ax.text(6, 24, f"red dashes: a {HEAD_MAX_D:.0f} x {HEAD_MAX_T:.0f} mm head", color="#c0392b", fontsize=9)
    axes[1].annotate("usual 1/4\" socket head", (31, 9), (30, -11), fontsize=9, arrowprops=dict(arrowstyle="->"))
    for ax in axes:
        ax.set_aspect("equal")
        ax.grid(alpha=0.2)
    fig.suptitle("How the boom's foot goes on [mm]", fontsize=12)
    fig.tight_layout()
    fig.savefig(png)
    plt.close(fig)


def one_plate(a, b):
    """Both print-ready parts on one bed: the small one in the first free corner beside the diagonal boom."""
    from shapely.geometry import MultiPoint
    shape = None
    for tri in a.triangles[:, :, :2]:
        p = MultiPoint(tri).convex_hull
        if p.area > 1e-6:
            shape = [p] if shape is None else shape + [p]
    from shapely.ops import unary_union
    shape = unary_union(shape)
    lo, hi = a.bounds
    hw, hd = b.extents[:2] / 2
    spots = [(x, y) for x in (lo[0] + hw, hi[0] - hw) for y in (lo[1] + hd, hi[1] - hd)]
    far = max(spots, key=lambda c: shape.distance(Polygon([(c[0] + i * hw, c[1] + j * hd)
                                                           for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])))
    clear = shape.distance(Polygon([(far[0] + i * hw, far[1] + j * hd) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]))
    assert clear >= 6.0, clear
    other = b.copy()
    other.apply_translation((far[0], far[1], 0))
    print(f"one plate: {clear:.0f} mm between the parts")
    return trimesh.util.concatenate([a, other])


def main():
    side = "right" if "--side" in sys.argv and sys.argv[sys.argv.index("--side") + 1] == "right" else "left"
    out = os.path.dirname(os.path.abspath(__file__))
    if "--out" in sys.argv:
        out = os.path.abspath(sys.argv[sys.argv.index("--out") + 1])
    tilt, ay, az, _ = solve(OFFSET)
    boom, holder = build_boom(), build_holder()
    pboom = turned(boom, np.pi / 2, (0, 1, 0))                      # lying on the face that meets the holder
    pholder = turned(holder, np.pi / 2, (0, 1, 0))                  # standing on its front end
    pboom = min((turned(pboom, np.radians(a), (0, 0, 1)) for a in range(0, 180, 3)), key=lambda m: max(m.extents[:2]))
    plate = one_plate(pboom, pholder)
    assert max(plate.extents[:2]) <= 215
    for name, m in (("boom", pboom), ("holder", pholder), ("all", plate)):
        if side == "right":
            m = m.copy()
            m.apply_transform(np.diag([1.0, -1.0, 1.0, 1.0]))
            if m.volume < 0:
                m.invert()
        m.export(os.path.join(out, f"lamp_tip_{name}.stl"))
        assert max(m.extents[:2]) <= 215
        down = (m.face_normals[:, 2] < -0.72) & (m.triangles_center[:, 2] > 0.3)
        print(f"print {name}: {np.round(m.extents, 1)} mm, overhang beyond 45 deg above the bed "
              f"{m.area_faces[down].sum():.0f} mm2")
    compare()
    checks(boom, holder, "left" if side == "left" else "right (parts mirrored; numbers are the same)")
    if "--no-render" not in sys.argv:
        pics = os.path.expanduser("~/Pictures/lamp-bracket")
        render(boom, holder, os.path.join(pics, "lamp-arm-tip.png"))
        render_fit(boom, os.path.join(pics, "lamp-arm-tip-fit.png"))


if __name__ == "__main__":
    main()
