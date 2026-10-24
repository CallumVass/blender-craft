"""A market stall for a 2:1 isometric game: a striped cloth awning over a counter of goods, on a 2x1-tile footprint.

A building is one picture on the tile grid (see `iso_house.py`): the long -Y face is the lower-left one, lit, so the
counter, the goods, the valance and the hanging sign go there; the +X end is the shaded lower-right face, plain
boards and a barrel. The Team colour is the awning's stripes, the biggest area the camera sees from above.

Cloth is what this example shows:
  - `mesh.drape` is the awning: one sheet from the back rail down to the front rail that sags between its
    supports (`sag`), folds softly (`folds`) and ends in a scalloped valance (`hem`). `stripes=([team, cream], 10)`
    stripes it as material slots of one mesh, each stripe as wide as a scallop (`hem_width`) so they line up.
    Folds a half metre wide and scallops about 0.3 m read at 47 px; anything finer is speckle in the painted
    style. `edge=0` because the rails hold the sheet's edges straight.
  - `mesh.banner` is the skirt hung from the counter's edge, with a scalloped hem.
  - `mesh.sack` is a tied grain sack: a flat base, creased sides, a rope tie and a ruffle above it.

Hand-made, not machined: boards and posts are `mesh.plank`s, the counter, crate and shelf `mesh.handmade`, the
footings single `mesh.stone`s, goods `mesh.blob`s and `lathe`s, each with its own seed. Value contrast does the rest:
light cloth over dark timber over a bright counter top, the goods in saturated colours against the plank.

    blender-craft sprites examples/iso_stall.py        # --facings 1 is implied by iso.mark below
"""

import math
import random

from mathutils import Vector

from craft import iso, mat, mesh, scene

scene.reset()
prof = iso.profile()
iso.mark("building", footprint=(2, 1))

HX, HY = prof.tile_m, prof.tile_m / 2  # half the footprint: the stall is 3 m wide and 1.5 m deep
PX = HX - 0.1  # the posts' x
YF, YB = -0.62, 0.6  # front and back post lines
ZF, ZB = 2.4, 2.85  # post tops: the awning slopes down toward the front, the lit face
TOP = 1.0  # the counter's top
SLOPE = (ZB - ZF) / (YB - YF)

timber = mat.pbr("Timber", "#8c5a2f", rough=0.8)
timber_d = mat.pbr("TimberDark", "#4f321a", rough=0.8)
plank_m = mat.pbr("Plank", "#b88346", rough=0.75)
plank_l = mat.pbr("PlankLight", "#dcb273", rough=0.7)
back_m = mat.pbr("BackWall", "#7d5733", rough=0.85)
floor_m = mat.pbr("Floor", "#8f7248", rough=0.9)
stone = mat.bumps(mat.vary(mat.pbr("Stone", "#928d80", rough=0.9), amount=0.2, scale=14), strength=0.4, scale=30)
cream = mat.pbr("Cream", "#e8d5a0", rough=0.95, sheen=0.3)
team = mat.pbr("Team", "#e6e6e6", rough=0.9, sheen=0.3)  # light grey: the game multiplies it by the team colour
skirt = mat.pbr("Skirt", "#3f5c8c", rough=0.95)
sack_m = mat.pbr("Sack", "#c9aa6c", rough=0.95, sheen=0.2)
rope = mat.pbr("Rope", "#6b4e2a", rough=0.9)
apple = mat.pbr("Apple", "#cf3320", rough=0.4)
cabbage = mat.pbr("Cabbage", "#7fb04a", rough=0.6)
bread = mat.pbr("Bread", "#b36f2c", rough=0.7)
clay = mat.pbr("Clay", "#bd6c3e", rough=0.7)
cheese = mat.pbr("Cheese", "#f2dc72", rough=0.6)
hoop = mat.pbr("Hoop", "#2d2d32", rough=0.5, metal=1.0)

_seed = iter(range(1, 10_000))  # every part its own seed: no two share a wobble
rnd = random.Random(11)


def plank(name, a, b, w, t, m, normal=None, bevel=0.012):
    """A finished timber or board from a to b: bowed, uneven ends, a chipped corner."""
    obj = mesh.plank(name, a, b, w, t, seed=next(_seed), mat=m, normal=normal)
    return mesh.finish(obj, bevel=bevel, uneven=0.5, seed=next(_seed))


def box(name, size, at, m, bevel=0.015, hand=0.5):
    """A finished, hand-made box (bottom centre at `at`: a part standing on something)."""
    obj = mesh.box(name, size, at=at, mat=m)
    if hand:
        mesh.handmade(obj, hand, next(_seed))
    return mesh.finish(obj, bevel=bevel, uneven=0.4, seed=next(_seed))


# ---- deck and footings: boards across the stall, a stone under every post
box("Deck", (2 * PX + 0.1, 2 * HY - 0.1, 0.1), (0, 0, 0), floor_m, 0.012, hand=0.8)
for i in range(6):
    x = -PX + 0.25 + i * (2 * PX - 0.5) / 5
    plank("DeckBoard", (x, -HY + 0.08, 0.105), (x, HY - 0.08, 0.105), 0.45, 0.03, plank_m if i % 2 else floor_m, normal=(0, 0, 1), bevel=0.01)
for x in (-PX, PX):
    for y in (YF, YB):
        mesh.stone("PostStone", (0.3, 0.3, 0.14), at=(x, y, 0.0), seed=next(_seed), mat=stone)

# ---- frame: posts, rails, braces
for x in (-PX, PX):
    plank("FrontPost", (x, YF, 0.1), (x, YF, ZF + 0.05), 0.15, 0.15, timber, normal=(0, -1, 0), bevel=0.02)
    plank("BackPost", (x, YB, 0.1), (x, YB, ZB + 0.05), 0.15, 0.15, timber, normal=(0, -1, 0), bevel=0.02)
    plank("SideRail", (x, YB, ZB - 0.03), (x, YF, ZF - 0.03), 0.13, 0.12, timber_d, normal=(1, 0, 0))
    plank("Brace", (x * 0.96, YF, ZF - 0.55), (x * 0.78, YF, ZF - 0.03), 0.09, 0.09, timber, normal=(0, -1, 0), bevel=0.01)
plank("BackPost", (0, YB, 0.1), (0, YB, ZB + 0.05), 0.15, 0.15, timber, normal=(0, -1, 0), bevel=0.02)
plank("BackRail", (-PX - 0.1, YB, ZB - 0.03), (PX + 0.1, YB, ZB - 0.03), 0.14, 0.12, timber_d, normal=(0, -1, 0))
plank("FrontRail", (-PX - 0.1, YF - 0.02, ZF - 0.03), (PX + 0.1, YF - 0.02, ZF - 0.03), 0.14, 0.12, timber_d, normal=(0, -1, 0))

# ---- back wall of boards, seen behind the goods
for i in range(8):
    z = 0.22 + i * 0.2
    plank("BackBoard", (-PX + 0.08, YB - 0.1, z), (PX - 0.08, YB - 0.1, z), 0.2, 0.05, back_m if i % 2 else plank_m, normal=(0, -1, 0), bevel=0.008)

# ---- the shaded +X end: boards between the posts, a crate in the gap beside the counter
for i in range(5):
    z = 0.22 + i * 0.2
    plank("EndBoard", (PX, YF + 0.1, z), (PX, YB - 0.1, z), 0.2, 0.05, plank_l if i % 2 else plank_m, normal=(1, 0, 0), bevel=0.008)
box("Crate", (0.4, 0.4, 0.4), (PX - 0.28, -0.25, 0.1), plank_l, 0.014, hand=0.7)

# ---- counter on the lit face: a body of boards, a thick top with an overhang, a cloth skirt hung from its edge
CL = 0.85  # half its length
box("CounterBody", (2 * CL, 0.5, 0.82), (0, -0.32, 0.1), timber, 0.02, hand=0.9)
for i in range(9):  # upright boards on the front
    x = -CL + 0.1 + i * (2 * CL - 0.2) / 8
    plank("FrontBoard", (x, -0.58, 0.14), (x, -0.58, 0.9), 0.2, 0.04, plank_m if i % 2 else timber, normal=(0, -1, 0), bevel=0.008)
box("CounterTop", (2 * CL + 0.14, 0.66, 0.07), (0, -0.32, TOP - 0.07), plank_l, 0.02, hand=0.9)
mesh.banner("Skirt", (-0.62, -0.665, TOP - 0.1), (0.62, -0.665, TOP - 0.1), 0.58, folds=0.04, hem="scallop", hem_depth=0.2,
            seed=5, mat=skirt)

# ---- goods on the counter: saturated colours on pale planks, each a clear shape
box("AppleCrate", (0.46, 0.4, 0.2), (-0.5, -0.3, TOP), plank_l, 0.012, hand=0.6)
for _ in range(9):
    a, d = rnd.uniform(0, 6.283), rnd.uniform(0, 0.15)
    o = mesh.blob("Apple", size=(0.2, 0.2, 0.19), at=(-0.5 + d * math.cos(a), -0.3 + 0.8 * d * math.sin(a), TOP + 0.16), detail=3, mat=apple)
    mesh.handmade(o, 0.3, next(_seed))
for x, y, s in ((-0.08, -0.4, 0.2), (0.12, -0.25, 0.18), (-0.05, -0.2, 0.17)):
    o = mesh.blob("Cabbage", size=(2 * s, 2 * s, 1.7 * s), at=(x, y, TOP), detail=3, mat=cabbage)
    mesh.handmade(o, 0.5, next(_seed))
box("BreadBoard", (0.5, 0.4, 0.035), (0.5, -0.32, TOP), plank_m, 0.008, hand=0.4)
for x, y, turn in ((0.38, -0.4, 12), (0.52, -0.28, -15), (0.64, -0.38, 6), (0.45, -0.22, 20)):
    o = mesh.blob("Loaf", size=(0.32, 0.18, 0.15), at=(x, y, TOP + 0.035), taper=0.1, detail=3, mat=bread)
    mesh.handmade(o, 0.4, next(_seed))
    o.rotation_euler.z = math.radians(turn)
for z in (0, 1):  # two cheeses, one on the other
    o = mesh.cylinder("Cheese", radius=0.15 - 0.015 * z, depth=0.1, verts=18, at=(0.8, -0.34, TOP + 0.1 * z), mat=cheese)
    mesh.handmade(o, 0.4, next(_seed))
    mesh.finish(o, bevel=0.012, segments=2)
jug = mesh.lathe("Jug", [(0, 0), (0.07, 0), (0.1, 0.07), (0.1, 0.17), (0.055, 0.25), (0.05, 0.3), (0.07, 0.32), (0, 0.32)], segments=14,
                 at=(0.83, -0.12, TOP), mat=clay)
mesh.handmade(jug, 0.4, next(_seed))
mesh.finish(jug, bevel=0.008, segments=2)

# ---- on the ground: tied sacks in front of the lit face's left end, a barrel against the shaded end
for x, y, size, seed in ((-1.2, -0.88, (0.46, 0.36, 0.6), 1), (-0.8, -1.0, (0.42, 0.34, 0.5), 2), (-1.42, -0.5, (0.4, 0.32, 0.46), 3)):
    mesh.sack("Sack", size=size, seed=seed, at=(x, y, 0.0), mat=sack_m, tie=rope)
BARREL = [(0, 0), (0.2, 0), (0.235, 0.09), (0.26, 0.33), (0.235, 0.57), (0.2, 0.66), (0, 0.66)]
BX, BY = PX + 0.3, -0.25
barrel = mesh.lathe("Barrel", BARREL, segments=20, at=(BX, BY, 0.0), mat=plank_m)
mesh.handmade(barrel, 0.5, next(_seed))
mesh.finish(barrel, bevel=0.012, segments=2)
for z, r in ((0.15, 0.236), (0.5, 0.246)):
    ring = mesh.torus("Hoop", major=r, minor=0.02, segments=20, sides=8, at=(BX, BY, z), mat=hoop)
    ring.data.shade_smooth()

# ---- the awning: one sagging striped cloth from the back rail to the front rail, a scalloped valance over the counter
BACK_Y, FRONT_Y = YB + 0.12, YF - 0.1  # it laps over the rails


def rail_z(y):
    return ZF - 0.03 + (y - YF) * SLOPE + 0.07  # the top of the rails at y, plus the cloth's own thickness


XW = PX + 0.12
mesh.drape("Awning", [(-XW, BACK_Y, rail_z(BACK_Y)), (XW, BACK_Y, rail_z(BACK_Y)), (XW, FRONT_Y, rail_z(FRONT_Y)), (-XW, FRONT_Y, rail_z(FRONT_Y))],
           sag=0.14, folds=0.06, edge=0, hem="scallop", hem_depth=0.28, hem_width=0.3, stripes=([team, cream], 10), seed=3)
plank("AwningBar", (-XW - 0.02, FRONT_Y + 0.04, rail_z(FRONT_Y) - 0.07), (XW + 0.02, FRONT_Y + 0.04, rail_z(FRONT_Y) - 0.07), 0.06, 0.06, timber_d, normal=(0, 0, 1))

# a hanging sign on the lit face: a board on two cords, an apple painted on it
SX = -1.12
for dx in (-0.2, 0.2):
    mesh.sweep("SignCord", [(SX + dx, FRONT_Y + 0.04, rail_z(FRONT_Y) - 0.07), (SX + dx, FRONT_Y + 0.04, rail_z(FRONT_Y) - 0.36)],
               radius=0.014, profile_sides=6, mat=rope)
box("Sign", (0.56, 0.05, 0.34), (SX, FRONT_Y + 0.04, rail_z(FRONT_Y) - 0.7), plank_l, 0.01, hand=0.5)
mesh.blob("SignApple", size=(0.2, 0.05, 0.2), at=(SX, FRONT_Y - 0.0, rail_z(FRONT_Y) - 0.53), base=False, detail=3, mat=apple)
