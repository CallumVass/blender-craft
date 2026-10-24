"""A 2x2-tile stone-and-timber house for a 2:1 isometric game, with a Team banner and pennant.

A building is one picture on the tile grid: its footprint (here 2x2 tiles, sized from the game's `tile_m`) is
centred on the origin, its -Y front is the lower-left face on screen and its +X side the lower-right one, so
the door and the interesting faces go there. Chunky on purpose: timbers about twice their real thickness, a
steep roof whose shingle rows each cast a line, big team-coloured cloth on the faces the camera sees.

Hand-made, not machined: the footing is individual `mesh.stone`s of different sizes, every timber a `mesh.plank`
(a bow, uneven ends, a chipped corner), walls, posts, chimney and panels `mesh.handmade` (a lean and a wobble, each
part its own seed), the roof sags in the middle (`mesh.bend` on the ridge and on every row, so the eaves dip too),
shingle rows are uneven and jittered, the barrel is a `mesh.lathe` with a bulge. Edges are beveled unevenly
(`finish(uneven=...)`). Order for every part: build, handmade, then turn it, then finish.

    blender-craft sprites examples/iso_house.py        # --facings 1 is implied by iso.mark below
"""

import math
import random

import bmesh
import bpy
from mathutils import Vector

from craft import iso, mat, mesh, scene

scene.reset()
prof = iso.profile()
iso.mark("building", footprint=(2, 2))

W = 2 * prof.tile_m  # the footprint's side in metres
HW = W / 2 - 0.17  # half the wall's width: walls sit inside the footprint, roof and steps may overhang
BASE, WALL = 0.45, 1.75  # stone footing height, wall height above it
EAVE = BASE + WALL  # top of the walls
SLOPE = math.radians(42)
R = HW + 0.32  # the roof's half-span with its overhang
ROOF_Z = EAVE - 0.08  # the roof's lower edge at the eaves
RIDGE = ROOF_Z + R * math.tan(SLOPE)

stone = mat.bumps(mat.vary(mat.pbr("Stone", "#9a968a", rough=0.9), amount=0.2, scale=14), strength=0.5, scale=30)
plaster = mat.vary(mat.pbr("Plaster", "#eadcb6", rough=0.95), amount=0.06, scale=8)
timber = mat.pbr("Timber", "#5c3a21", rough=0.7)
slate_a = mat.pbr("SlateA", "#5d6978", rough=0.9)
slate_b = mat.pbr("SlateB", "#4b5664", rough=0.9)
door_wood = mat.pbr("DoorWood", "#3d2616", rough=0.7)
glass = mat.pbr("Glass", "#223447", rough=0.15)
wood = mat.pbr("Wood", "#93602f", rough=0.6)
hoop = mat.pbr("Hoop", "#2d2d32", rough=0.5, metal=1.0)
team = mat.pbr("Team", "#e6e6e6", rough=0.8)  # light grey: the game multiplies it by the team colour


_seed = iter(range(1, 10_000))


def box(name, size, at, m, bevel=0.02, hand=0.0):
    """A finished box; `hand` > 0 makes it hand-made first (its own seed from a running count)."""
    obj = mesh.box(name, size, at=at, base=False, mat=m)
    if hand:
        mesh.handmade(obj, hand, next(_seed))
    return mesh.finish(obj, bevel=bevel, uneven=0.4, seed=next(_seed))


def beam(a, b, thick, m, normal=(0, -1, 0)):
    """A timber from point a to point b: a plank, so it bows a little, ends off square, one corner chipped."""
    obj = mesh.plank("Beam", a, b, thick, thick * 0.9, seed=next(_seed), mat=m, normal=normal)
    return mesh.finish(obj, bevel=0.012, uneven=0.5, seed=next(_seed))


def at_face(face, u, z, out=0.0):
    """A point on the front wall (y = -HW) or the side wall (x = +HW), `u` along it, `out` clear of it."""
    return (u, -HW - out, z) if face == "front" else (HW + out, u, z)


def panel(face, u0, u1, z0, z1, depth, out, m, bevel=0.01, hand=0.4):
    """A flat box on a wall face between u0..u1 and z0..z1, `depth` thick, its back `out` from the wall."""
    c = at_face(face, (u0 + u1) / 2, (z0 + z1) / 2, out + depth / 2)
    size = (u1 - u0, depth, z1 - z0) if face == "front" else (depth, u1 - u0, z1 - z0)
    return box("Panel", size, c, m, bevel, hand)


def along_wall(face):
    """The way a board on this wall face points: out of the wall."""
    return (0, -1, 0) if face == "front" else (1, 0, 0)


# ---- body: a footing of single stones, plaster walls with a lean, corner posts
rnd = random.Random(7)
FOOT = HW + 0.08  # the footing's outer face
ST_D = 0.22  # stone depth
box("FootingCore", (2 * FOOT - 0.2, 2 * FOOT - 0.2, BASE), (0, 0, BASE / 2), stone, 0.02)
for course, z0 in enumerate((0.0, 0.225)):
    for side in range(4):  # front, +X, back, -X; each side's stones run end to end, laid with uneven joints
        span = 2 * FOOT - (0 if side % 2 == 0 else 2 * ST_D)
        x = -span / 2
        while x < span / 2 - 0.05:
            n = rnd.uniform(0.34, 0.62)
            n = min(n, span / 2 - x)
            if span / 2 - x - n < 0.2:
                n = span / 2 - x
            h = rnd.uniform(0.215, 0.245)
            u, v = x + n / 2, FOOT - ST_D / 2 + rnd.uniform(-0.01, 0.015)
            px, py = [(u, -v), (v, u), (-u, v), (-v, -u)][side]
            st = mesh.stone("FootStone", (n + 0.01, ST_D, h), at=(px, py, z0), seed=next(_seed), mat=stone)
            st.rotation_euler = (0, 0, math.radians(90 * side))
            x += n
box("Walls", (2 * HW, 2 * HW, WALL), (0, 0, BASE + WALL / 2), plaster, 0.03, hand=0.6)
for sx in (-1, 1):
    for sy in (-1, 1):
        post = mesh.plank("Post", (sx * HW, sy * HW, BASE - 0.03), (sx * HW, sy * HW, BASE + WALL + 0.06), 0.19, 0.19,
                          seed=next(_seed), mat=timber)
        mesh.finish(post, bevel=0.02, uneven=0.5, seed=next(_seed))

# ---- timber frame on the two faces the camera sees
T = 0.13
for face, lo, hi in (("front", -HW, HW), ("side", -HW, HW)):
    n = along_wall(face)
    for z in (EAVE - 0.07, BASE + 0.05, BASE + 0.9):  # top plate, sill, mid rail
        beam(at_face(face, lo, z, 0.04), at_face(face, hi, z, 0.04), T, timber, n)
    beam(at_face(face, 0.0, BASE, 0.04), at_face(face, 0.0, EAVE, 0.04), T, timber, n)
side_n = along_wall("side")
beam(at_face("side", -HW, BASE + 0.05, 0.04), at_face("side", -HW * 0.0 - 0.1, BASE + 0.9, 0.04), 0.1, timber, side_n)  # braces
beam(at_face("side", HW, BASE + 0.05, 0.04), at_face("side", 0.1, BASE + 0.9, 0.04), 0.1, timber, side_n)
beam(at_face("side", -HW, EAVE - 0.07, 0.04), at_face("side", -0.1, BASE + 0.9, 0.04), 0.1, timber, side_n)
beam(at_face("side", HW, EAVE - 0.07, 0.04), at_face("side", 0.1, BASE + 0.9, 0.04), 0.1, timber, side_n)

# door and steps on the front, the banner beside it
panel("front", -0.95, -0.15, BASE, BASE + 1.45, 0.07, 0.0, timber, 0.015)
panel("front", -0.85, -0.25, BASE, BASE + 1.35, 0.05, 0.07, door_wood, 0.015)
beam((-0.58, -HW - 0.1, BASE + 0.1), (-0.58, -HW - 0.1, BASE + 1.3), 0.05, timber)
mesh.stone("Step", (1.2, 0.34, 0.16), at=(-0.55, -HW - 0.2, 0), seed=next(_seed), mat=stone)
mesh.stone("Step", (1.0, 0.24, 0.32), at=(-0.55, -HW - 0.12, 0), seed=next(_seed), mat=stone)
beam((0.3, -HW - 0.14, EAVE - 0.17), (1.2, -HW - 0.14, EAVE - 0.17), 0.06, timber)  # the banner's bar
panel("front", 0.4, 1.05, BASE + 0.55, EAVE - 0.2, 0.04, 0.06, team, 0.006)
panel("front", 0.4, 1.05, BASE + 0.46, BASE + 0.55, 0.04, 0.06, team, 0.006)

# windows: frame, dark glass, muntins, shutters (one face each: front gable, side)
for face, u in (("side", -0.62), ("side", 0.62)):
    panel(face, u - 0.3, u + 0.3, BASE + 0.62, BASE + 1.48, 0.07, 0.0, timber, 0.012)
    panel(face, u - 0.22, u + 0.22, BASE + 0.7, BASE + 1.4, 0.05, 0.07, glass, 0.008)
    beam(at_face(face, u, BASE + 0.7, 0.1), at_face(face, u, BASE + 1.4, 0.1), 0.04, timber)
    beam(at_face(face, u - 0.22, BASE + 1.05, 0.1), at_face(face, u + 0.22, BASE + 1.05, 0.1), 0.04, timber)
    for s in (-1, 1):
        panel(face, u + s * 0.4 - 0.1, u + s * 0.4 + 0.1, BASE + 0.62, BASE + 1.48, 0.04, 0.03, wood, 0.01)

# ---- the roof: two slopes of shingle rows, each row a little proud of the one below, so each casts a line
def roof_point(s, u):
    """Point `u` metres up slope s (+1: the +X slope, -1: the -X slope) from its eave."""
    return Vector((s * R - s * u * math.cos(SLOPE), 0, ROOF_Z + u * math.sin(SLOPE)))


def normal(s):
    return Vector((s * math.sin(SLOPE), 0, math.cos(SLOPE)))


LENGTH = R / math.cos(SLOPE)
ROWS = 8
RIDGE_LEN = 2 * HW + 0.55
SAG = 0.06  # the ridge dips this much in the middle (m); the rows follow it, so the eaves dip too
SAG_RIDGE = -math.degrees(8 * SAG / RIDGE_LEN)  # a bend lifts the ends of a part: negative degrees sag its middle
SAG_ROW = SAG_RIDGE / math.cos(SLOPE)  # a row bends along its own normal, which is only partly vertical


def sag(obj, degrees):
    """Bend `obj` about its middle along the ridge (Y) while it is still straight and unfinished."""
    return mesh.bend(obj, degrees, "Y")


for s in (-1, 1):
    deck = mesh.box("RoofDeck", (LENGTH - 0.1, RIDGE_LEN, 0.1), at=roof_point(s, LENGTH / 2 + 0.05) - normal(s) * 0.03 - Vector((0, 0, SAG)),
                    base=False, mat=slate_b)
    sag(mesh.handmade(deck, 1.0, next(_seed)), SAG_ROW)
    deck.rotation_euler = (0, s * SLOPE, 0)
    mesh.finish(deck, bevel=0.01)
    for i in range(ROWS):  # each row its own length, overhang, wobble and bow, as uneven as hand-laid
        lo, hi = LENGTH * i / ROWS - (0.04 if i else 0.0), LENGTH * (i + 1) / ROWS + 0.07
        ends = RIDGE_LEN - rnd.uniform(0.0, 0.08)
        row = mesh.box("Shingles", ((hi - lo) * rnd.uniform(0.97, 1.05), ends, 0.06), base=False,
                       mat=slate_a if i % 2 else slate_b)
        sag(mesh.handmade(row, 0.6, next(_seed)), SAG_ROW)
        row.location = (roof_point(s, (lo + hi) / 2) + normal(s) * (0.045 + 0.012 * i)
                        + Vector((0, rnd.uniform(-0.04, 0.04), -SAG)))
        row.rotation_euler = (0, s * SLOPE, math.radians(rnd.uniform(-0.8, 0.8)))
        mesh.finish(row, bevel=0.012, uneven=0.5, seed=next(_seed))
# bargeboards on the front gable cover the row ends, as on a real cottage: one clean line where hand-laid
# rows would otherwise show as a ragged step at sprite size
for s in (-1, 1):
    y = -RIDGE_LEN / 2 - 0.06
    lift = normal(s) * 0.04
    board = mesh.plank("Barge", roof_point(s, -0.05) + lift + Vector((0, y, 0)), roof_point(s, LENGTH + 0.02) + lift + Vector((0, y, 0)),
                       0.2, 0.05, seed=next(_seed), mat=timber, normal=(0, -1, 0))
    mesh.finish(board, bevel=0.012, uneven=0.5, seed=next(_seed))
cap = mesh.box("Ridge", (0.2, RIDGE_LEN + 0.04, 0.12), at=(0, 0, RIDGE + 0.03 - SAG), base=False, mat=timber)
sag(mesh.handmade(cap, 0.8, next(_seed)), SAG_RIDGE)
mesh.finish(cap, bevel=0.02, uneven=0.5, seed=next(_seed))

# gable ends: plaster up to the roof, with a few timbers
for sy in (-1, 1):
    zr = lambda x: ROOF_Z + (R - abs(x)) * math.tan(SLOPE) - 0.09
    outline = [(-HW, EAVE), (HW, EAVE), (HW, zr(HW)), (0, zr(0)), (-HW, zr(HW))]
    gable = mesh.extrude("Gable", outline, 0.1, at=(0, sy * (HW - 0.05), 0), mat=plaster, axis="Y")
    mesh.finish(gable, bevel=0.01)
    if sy < 0:
        y = -HW - 0.02
        beam((0, y, EAVE), (0, y, zr(0) - 0.02), 0.1, timber)
        beam((-HW, y, EAVE), (0, y, zr(0) - 0.1), 0.09, timber)
        beam((HW, y, EAVE), (0, y, zr(0) - 0.1), 0.09, timber)
        panel("front", -0.2, 0.2, EAVE + 0.28, EAVE + 0.62, 0.06, 0.0, timber, 0.01)
        panel("front", -0.14, 0.14, EAVE + 0.33, EAVE + 0.57, 0.05, 0.06, glass, 0.008)

# chimney through the roof (a lean), and a pennant on a pole at the front of the ridge
box("Chimney", (0.5, 0.5, 1.9), (-0.25, 0.55, RIDGE - 0.35 - SAG * 0.4), stone, 0.04, hand=1.2)
box("ChimneyCap", (0.62, 0.62, 0.1), (-0.25, 0.55, RIDGE + 0.62 - SAG * 0.4), stone, 0.02, hand=1.0)
pole = mesh.cylinder("Pole", radius=0.035, depth=1.15, verts=10, at=(0, -HW - 0.2, RIDGE), mat=timber)
pole.rotation_euler = (math.radians(-3), math.radians(2), 0)  # not quite upright
flag = mesh.extrude("Pennant", [(0, 0), (-0.95, 0.12), (0, 0.3)], 0.03, at=(0, -HW - 0.2, RIDGE + 0.8), mat=team, axis="Y")

# a barrel by the door, close to the wall: props that stray far outside the footprint sit on the next tile.
# A lathe profile gives the bulge; handmade the lean.
BARREL = [(0, 0), (0.2, 0), (0.235, 0.09), (0.26, 0.33), (0.235, 0.57), (0.2, 0.66), (0, 0.66)]


def barrel_r(z):
    for (r0, z0), (r1, z1) in zip(BARREL, BARREL[1:]):
        if z0 <= z <= z1 and z1 > z0:
            return r0 + (r1 - r0) * (z - z0) / (z1 - z0)
    return 0.2


BX, BY = 1.0, -HW - 0.22
barrel = mesh.lathe("Barrel", BARREL, segments=24, at=(BX, BY, 0), mat=wood)
mesh.handmade(barrel, 0.5, next(_seed))
mesh.finish(barrel, bevel=0.012, segments=2)
for z in (0.15, 0.51):
    ring = mesh.torus("Hoop", major=barrel_r(z) + 0.006, minor=0.02, segments=24, sides=8, at=(BX, BY, z), mat=hoop)
    ring.data.shade_smooth()
