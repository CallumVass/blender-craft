"""A Commandos-style rifleman for a 2:1 isometric game: idle (4 sprite frames), walk (8) and shoot (6).

Game proportions, not true ones: the head is a fifth of the height, hands and boots are chunky, the rifle is
1.3x a real one, so all of it still reads at 47 px tall. Value does the work: a light face, olive jacket over
darker trousers, tan pack and gaiters, near-black boots. Team colour sits on the biggest areas that face the
camera from above: the beret and both armbands (a material named exactly `Team`, light grey because the game
multiplies it by the team colour: game.png shows it in three).

Built to look hand-made, not machined (the paint stage can only repaint the shapes it is given): the jacket, limbs,
boots, head and pack are `mesh.loft`s through a few cross-sections (chest wider than the waist, a hem that
flares, a calf and thigh that bulge, a boot with a heel and a toe that turns up), limb ends overlap their
neighbours so no bubble joint shows, and `mesh.handmade` takes what is left (pelvis, belt, pouches, hands, beret,
rifle wood) off the straight at small amounts, each part with its own seed. The beret is lumpy and slouched
(`mesh.bend`), the pack bulges at the bottom and sags at the sides.

Any height and build: every body part is sized from `rig.measure` (its limbs' lengths and thicknesses, the head, the
torso, the boots), the rifle and the poses are written for the 1.8 m adult and moved onto the figure with `m.fit`, and
bobs and sizes of props scale with `m.s`. Change `H` and `BUILD` below: 1.2 and "child", or 1.4 and "dwarf".

Shows: rig.biped with extra bones (a rifle bone under the chest, IK targets for both hands on the rifle, elbow
poles, a muzzle flash), rig.legs walking in place on IK foot targets at one steady speed (the stride is what
`blender-craft sprites` prints as the game speed), and anim.bake_clips turning it all into plain keys, so each
clip is an action the renderer, `inspect` and `export` all read.

    blender-craft sprites examples/iso_soldier.py
    blender-craft sprites examples/iso_soldier.py --mirror --to out/soldier-mirrored   # the rifle flips hands
"""

import math

from mathutils import Euler, Matrix, Vector

from craft import anim, iso, mat, mesh, rig, scene

scene.reset(fps=24, frames=(1, 48))

# ---- materials: flat colours, chosen so each part is a different value from its neighbours
def cloth(name, color):
    return mat.vary(mat.pbr(name, color, rough=0.9, sheen=0.2), amount=0.05, scale=10)


jacket = cloth("Jacket", "#a39c5c")
trousers = cloth("Trousers", "#5c6a3b")
skin = mat.pbr("Skin", "#e0b896", rough=0.6)
hair = mat.pbr("Hair", "#2d1d12", rough=0.8)
leather = mat.pbr("Leather", "#5e3b1f", rough=0.6)
canvas = cloth("Canvas", "#bfa062")
boots = mat.pbr("Boots", "#33241a", rough=0.5)
steel = mat.pbr("Steel", "#7c828b", rough=0.35, metal=1.0)
wood = mat.pbr("Wood", "#97602c", rough=0.55)
team = mat.pbr("Team", "#e6e6e6", rough=0.7)  # the one material the team mask picks out; light grey: the game multiplies it by the team colour
eyes = mat.pbr("Eyes", "#15110f", rough=0.3)
flash_mat = mat.emit("Flash", "#ffd36a", strength=7)

# ---- the rig: a biped plus a rifle held at low ready. The rifle is a bone, so poses move it and the hands
# follow it by IK; its rest pose is the ready pose. Points are worked out for the 1.8 m adult and moved onto the figure
# with m.fit; lengths of props scale with S.
H, BUILD = 1.8, "adult"  # the figure: "child" at 1.2, "dwarf" at 1.4, "heroic" at 1.9 also work
m = rig.measure(height=H, build=BUILD)
F, S, Z = m.fit, m.s, m.z
BUTT = F((-0.14, 0.04, 0.95))
PITCH, YAW, RIFLE = math.radians(32), math.radians(8), 1.43 * S  # muzzle up and a little across the body; 1.3x real
DIR = Vector((math.sin(YAW) * math.cos(PITCH), -math.cos(YAW) * math.cos(PITCH), math.sin(PITCH)))
MUZZLE = BUTT + DIR * RIFLE


def on_rifle(t):
    """The point `t` adult metres along the rifle from the butt (scaled to the figure)."""
    return BUTT + DIR * (t * S)


UP = Vector((0, 0, 0.05 * S))
BELOW = Vector((0, 0, 1)) - DIR * DIR.z  # the hands hold the rifle from under it
BELOW = -0.06 * S * BELOW.normalized()
extra = [
    ("aim", tuple(F((-0.14, 0, 1.30))), tuple(F((-0.14, 0, 1.42))), "chest", False),  # the ready pose and the walk pivot here
    ("rifle", tuple(BUTT), tuple(MUZZLE), "aim", False),
    ("grip.R", tuple(on_rifle(0.30) + BELOW), tuple(on_rifle(0.30) + BELOW + UP), "rifle", False),  # the wrist of the stock
    ("grip.L", tuple(on_rifle(0.50) + BELOW), tuple(on_rifle(0.50) + BELOW + UP), "rifle", False),  # under the barrel, as far as the arm reaches
    ("elbow.R", tuple(F((-0.75, 0.40, 1.10))), tuple(F((-0.75, 0.40, 1.20))), "chest", False),  # elbows bend toward these
    ("elbow.L", tuple(F((0.75, 0.40, 1.10))), tuple(F((0.75, 0.40, 1.20))), "chest", False),
    ("flash", tuple(MUZZLE), tuple(MUZZLE + DIR * 0.08 * S), "rifle", False),
]
arm = rig.biped("Soldier", height=H, build=BUILD, extra=extra)
bones = arm.data.bones
pb = arm.pose.bones


def bone_ends(name):
    b = bones[name]
    return arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local


def along(obj, a, b):
    """Stand an object built along its own Z (a box or cylinder) on the line a -> b, centred on it."""
    obj.location = (Vector(a) + Vector(b)) / 2
    obj.rotation_euler = (Vector(b) - Vector(a)).to_track_quat("Z", "Y").to_euler()
    return obj


def chunky(obj, bone, bevel=0.03):
    mesh.finish(obj, bevel=bevel)
    return rig.attach(obj, arm, bone)


def lofted(obj, bone, hand=0.0, seed=0):
    """A lofted part on `bone`: handmade at `hand` (lumps and a lean on top of its shape), then attached."""
    if hand:
        mesh.handmade(obj, hand, seed)
    obj.data.shade_smooth()
    return rig.attach(obj, arm, bone)


def limb(name, bone, sections, m, t=(0.0, 1.0), overlap=0.04, hand=0.3, seed=0):
    """A lofted limb along `bone`, from `t[0]` to `t[1]` of it; both ends reach `overlap` metres past, into the
    neighbouring part, so no bubble joint shows. `sections` run over the whole lofted length."""
    a, b = bone_ends(bone)
    d = (b - a).normalized()
    obj = mesh.loft(name, a + (b - a) * t[0] - d * overlap, a + (b - a) * t[1] + d * overlap, sections, segments=16, mat=m)
    return lofted(obj, bone, hand, seed)


# ---- body: a lofted jacket (sloped shoulders, chest wider than the waist, a hem that flares) over a lofted pelvis.
# Sizes come from m; `rows` are fractions of the reference size (t, width, depth, roundness).
L, T, h = m.length, m.thick, m.height


def rows(w, d, table):
    return [(t, w * fw, d * fd, r) for t, fw, fd, r in table]


def at(name, size, pos, mt, bone, bevel=0.03, hand=0.0, seed=0):
    obj = mesh.box(name, size, at=pos, base=False, mat=mt)
    if hand:
        mesh.handmade(obj, hand, seed)
    return chunky(obj, bone, bevel)


lofted(mesh.loft("Jacket", (0.0, 0.0, Z.hip + 0.01 * h), (0.0, 0.0, Z.neck + 0.02 * h),
                 rows(m.chest_w, m.chest_d, [(0, 1.02, 1.0, 0.5), (0.2, 0.85, 0.84, 0.6), (0.62, 1.0, 0.935, 0.7),
                                             (0.86, 0.915, 0.84, 0.8), (1, 0.70, 0.71, 0.9)]), mat=jacket), "chest", 0.6, 1)
lofted(mesh.loft("Pelvis", (0.0, 0.0, Z.hip - 0.14 * h), (0.0, 0.0, Z.waist - 0.02 * h),
                 rows(m.pelvis_w, m.pelvis_d, [(0, 0.88, 0.885, 0.6), (0.5, 1.0, 0.96, 0.6), (1, 1.013, 1.0, 0.5)]),
                 mat=trousers), "hips", 0.3, 2)
at("Belt", (m.pelvis_w * 1.027, m.pelvis_d * 1.04, 0.033 * h), (0, 0, Z.hip + 0.042 * h), leather, "hips", 0.015, hand=0.35, seed=3)
for i, x in enumerate((-1, 1)):
    at("Pouch", (0.1 * S, 0.07 * S, 0.12 * S), (x * 0.293 * m.pelvis_w, -0.577 * m.pelvis_d, Z.hip + 0.009 * h), leather,
       "hips", 0.02, hand=0.5, seed=4 + i)
# a pack that sags: fuller at the bottom, a lean off the back, the sides drooping (bend about X)
pack = mesh.loft("Pack", (0.0, 0.645 * m.chest_d, Z.hip + 0.048 * h), (0.0, 0.806 * m.chest_d, Z.neck - 0.035 * h),
                 rows(m.chest_w, m.chest_d, [(0, 0.745, 0.58, 0.4), (0.4, 0.787, 0.645, 0.5), (0.85, 0.68, 0.548, 0.5),
                                             (1, 0.596, 0.484, 0.6)]), mat=canvas)
mesh.bend(pack, 26, "X")
lofted(pack, "chest", 0.4, 5)
bedroll_z = Z.shoulder - 0.003 * h
bedroll = mesh.loft("Bedroll", (-0.447 * m.chest_w, 0.742 * m.chest_d, bedroll_z), (0.447 * m.chest_w, 0.742 * m.chest_d, bedroll_z),
                    rows(m.chest_d, m.chest_d, [(0, 0.48, 0.45, 1), (0.5, 0.55, 0.52, 1), (1, 0.45, 0.45, 1)]),
                    mat=jacket, segments=14)
lofted(bedroll, "chest", 0.35, 6)
lofted(mesh.loft("Neck", (0, 0, Z.neck - 0.035 * h), (0, 0, Z.head - 0.0135 * h),
                 rows(T.neck, T.neck, [(0, 1.0, 0.923, 1), (1, 0.923, 0.885, 1)]), segments=12, mat=skin), "neck")

CROWN = Z.crown - 0.011 * h
HEAD = Vector((0, 0, CROWN - m.head / 2))  # the head's centre; head sizes are fractions of its height
HD = m.head
lofted(mesh.loft("Head", (0, 0, CROWN - HD), (0, 0, CROWN),
                 rows(HD, HD, [(0, 0.694, 0.75, 1), (0.3, 0.903, 0.931, 1), (0.75, 0.931, 0.958, 1), (1, 0.806, 0.861, 1)]),
                 mat=skin), "head", 0.6, 7)
lofted(mesh.loft("Hair", (0, 0.194 * HD, CROWN - 0.944 * HD), (0, 0.222 * HD, CROWN - 0.056 * HD),
                 rows(HD, HD, [(0, 0.722, 0.694, 1), (0.5, 0.958, 0.833, 1), (1, 0.806, 0.694, 1)]), mat=hair), "head", 0.4, 8)
for x in (-0.172, 0.172):
    eye = mesh.sphere("Eye", radius=0.083 * HD, segments=10, rings=6, at=HEAD + Vector((x * HD, -0.45 * HD, 0.028 * HD)), mat=eyes)
    rig.attach(eye, arm, "head")
# a lumpy, slouched beret: a flat blob with lumps, sides drooping (bend about X), set on at a tilt
beret = mesh.blob("Beret", size=(1.194 * HD, 1.139 * HD, 0.417 * HD), base=False, detail=5, mat=team)
mesh.handmade(beret, 1.8, 9)
mesh.bend(beret, 34, "X")
beret.location = HEAD + Vector((0.056 * HD, 0.028 * HD, 0.417 * HD))
beret.rotation_euler = (math.radians(9), math.radians(-14), math.radians(10))
beret.data.shade_smooth()
rig.attach(beret, arm, "head")

# ---- limbs: lofted, so a thigh and a calf bulge and an arm tapers; each end overlaps its neighbour
SLEEVE = {  # bone: thickness, sections over the lofted length (fractions of it), material, overlap
    "upper_arm": (T.upper_arm, [(0, 1, 1, 1), (0.3, 1, 0.967, 1), (0.7, 0.833, 0.833, 1), (1, 0.767, 0.767, 1)], jacket, 0.05),
    "forearm": (T.forearm, [(0, 1, 1, 1), (0.25, 1.043, 1, 1), (0.75, 0.87, 0.87, 1), (1, 0.826, 0.826, 1)], jacket, 0.04),
    "thigh": (T.thigh, [(0, 1, 1, 0.8), (0.35, 0.907, 0.93, 0.9), (1, 0.651, 0.651, 1)], trousers, 0.05),
    "shin": (T.shin, [(0, 0.9, 0.9, 1), (0.3, 1.033, 0.967, 1), (0.7, 0.8, 0.833, 1), (1, 0.767, 0.8, 0.9)], trousers, 0.03),
}
for k, side in enumerate("LR"):
    for j, (base, (t, table, mt, over)) in enumerate(SLEEVE.items()):
        sleeve = limb(f"{base}_{side}", f"{base}.{side}", rows(t, t, table), mt, overlap=over * S, hand=0.5, seed=20 + 10 * k + j)
        if base == "forearm":
            sleeve["loose"] = "Belt Pouch*"  # a forearm resting on the hip lifts away from it (inspect's parts-separate check)
    a, b = bone_ends(f"upper_arm.{side}")  # the armband: team colour on a big, high, round part
    ta = T.upper_arm
    band = mesh.loft(f"Armband.{side}", a + (b - a) * 0.22, a + (b - a) * 0.6,
                     rows(ta, ta, [(0, 1.133, 1.1, 1), (0.5, 1.2, 1.167, 1), (1, 1.1, 1.067, 1)]), segments=16, mat=team)
    lofted(band, f"upper_arm.{side}", 0.3, 40 + k)
    a, b = bone_ends(f"hand.{side}")  # a chunky mitten
    hand = mesh.blob(f"Hand.{side}", size=(m.hand_w, m.hand_d, m.hand_l), at=a + (b - a) * 0.3, base=False, detail=4, mat=skin)
    lofted(hand, f"hand.{side}", 0.6, 50 + k)
    a, b = bone_ends(f"shin.{side}")  # tan gaiter: a light band between dark trousers and dark boot, flaring at the top
    gaiter = mesh.loft(f"Gaiter.{side}", a + (b - a) * 0.58, a + (b - a) * 1.0,
                       rows(T.shin, T.shin, [(0, 1.133, 1.133, 1), (0.5, 1.033, 1.033, 1), (1, 1.0, 1.067, 1)]), segments=16, mat=canvas)
    lofted(gaiter, f"shin.{side}", 0.3, 60 + k)
    # the boot: a lofted shoe from heel to toe with its toe rising, on a separate heel block; the sole's lowest
    # points are the heel and the ball of the foot
    x, ankle_y = bones[f"foot.{side}"].head_local.x, bones[f"foot.{side}"].head_local.y
    sole = 0.5 * m.foot_h + 0.0055 * h  # the boot's middle line: its underside is just off the ground
    boot = mesh.loft(f"Boot.{side}", (x, ankle_y + 0.155 * m.foot_len, sole), (x, ankle_y - 0.845 * m.foot_len, sole + 0.0039 * h),
                     rows(m.foot_w, m.foot_h, [(0, 0.9, 1.0, 0.5), (0.3, 1.0, 1.0, 0.6), (0.65, 1.067, 0.833, 0.6), (1, 0.9, 0.6, 0.7)]),
                     segments=16, mat=boots, side=(1, 0, 0))
    lofted(boot, f"foot.{side}", 0.35, 70 + k)
    heel = mesh.box(f"Heel.{side}", (0.8 * m.foot_w, 0.0472 * h, 0.0278 * h), at=(x, ankle_y, 0.0), base=True, mat=leather)
    mesh.handmade(heel, 0.4, 80 + k)
    chunky(heel, f"foot.{side}", 0.012)

# ---- the rifle, along its own line from the butt: wood stock and handguard, steel receiver and barrel
def part(name, t0, t1, size, mt, bevel=0.012, hand=0.0):
    obj = mesh.box(name, (size[0] * S, size[1] * S, (t1 - t0) * S), base=False, mat=mt)
    if hand:
        mesh.handmade(obj, hand, int(t0 * 100))
    along(obj, on_rifle(t0), on_rifle(t1))
    return chunky(obj, "rifle", bevel * S)


stock = part("Stock", 0.0, 0.58, (0.08, 0.16), wood, 0.025, hand=0.4)
stock["loose"] = "Belt Pouch* Pelvis thigh_*"  # held at the hip, then raised: inspect's parts-separate check skips these pairs
part("Receiver", 0.40, 0.66, (0.09, 0.10), steel, 0.015)
part("Handguard", 0.66, 1.08, (0.08, 0.09), wood, 0.02, hand=0.3)
barrel = mesh.cylinder("Barrel", radius=0.034 * S, depth=0.82 * S, verts=12, base=False, mat=steel)
chunky(along(barrel, on_rifle(0.6), MUZZLE), "rifle", 0.004 * S)
bolt = mesh.cylinder("Bolt", radius=0.022 * S, depth=0.16 * S, verts=8, base=False, mat=steel)
bolt.location = on_rifle(0.5) + Vector((0.09 * S, 0, 0))
bolt.rotation_euler = (0, math.pi / 2, 0)
rig.attach(bolt, arm, "rifle")
flash = mesh.cylinder("Flash", radius=0.12 * S, radius_top=0.0, verts=10, depth=0.32 * S, base=False, mat=flash_mat)
along(flash, MUZZLE + DIR * 0.33 * S, MUZZLE)  # a flare opening forward from the muzzle
rig.attach(flash, arm, "flash")
puff = mesh.sphere("FlashCore", radius=0.075 * S, segments=10, rings=6, at=MUZZLE + DIR * 0.04 * S, mat=flash_mat)
rig.attach(puff, arm, "flash")
for glow in (flash, puff):
    glow["ink"] = False  # no outline round the flare
    glow.visible_shadow = False

# ---- legs: IK on foot targets (rig.legs). The planted feet run backward at ONE constant speed; `toe` is where the
# boot's sole ends, so the heel lifts with the toe still on the ground
legs = rig.legs(arm, toe=m.toe)


# ---- walk (24 frames, two steps): a heavy, steady march with the rifle at ready. The hands ride the rifle
# (IK), so the arms don't swing; the body bobs, the chest twists against the hips, the muzzle dips and lifts.
anim.clip(arm, "walk")
for f, z, twist, dip in ((1, -0.06, 4, 2), (4, -0.05, 2, 1), (7, -0.02, 0, -1), (10, -0.03, -2, -2),
                         (13, -0.06, -4, 2), (16, -0.05, -2, 1), (19, -0.02, 0, -1), (22, -0.03, 2, -2)):
    anim.key(pb["hips"], "location", {f: (0, z * S, 0)})
    anim.key(pb["hips"], "rotation_euler", {f: (0, -twist, 0)})
    anim.key(pb["chest"], "rotation_euler", {f: (2, twist * 1.5, 0)})
    anim.key(pb["aim"], "rotation_euler", {f: (dip * 1.5, 0, 0)})
    anim.key(pb["head"], "rotation_euler", {(f + 1) % 24 + 1: (-2, -twist, 0)})
anim.key(pb["flash"], "scale", {1: (0.001,) * 3})
anim.loop(arm, period=24)
legs.walk("walk")

# ---- idle (48 frames): weight shifts, the chest breathes, the muzzle sways, the head looks round. Exaggerated:
# four sprite frames at 4 fps must differ by more than a pixel.
anim.clip(arm, "idle")
for f, breathe, shift, look in ((1, 0, 0, 0), (13, 1, 1, 10), (25, 0.3, 0, 0), (37, 1, -1, -10)):
    anim.key(pb["chest"], "rotation_euler", {f: (-2.5 * breathe, 0, 0)})
    anim.key(pb["spine"], "rotation_euler", {f: (0, 0, shift * 2)})
    anim.key(pb["hips"], "location", {f: (shift * 0.025 * S, (-0.04 - 0.02 * breathe) * S, 0)})
    anim.key(pb["aim"], "rotation_euler", {f: (5 * breathe - 2, 0, shift * 3)})
    anim.key(pb["head"], "rotation_euler", {f + 3: (breathe * 2, look * 0.6, 0)})
anim.key(pb["flash"], "scale", {1: (0.001,) * 3})
anim.loop(arm, period=48)

# ---- shoot (26 frames, not a loop): raise, shoulder and aim, fire (kick, muzzle flash), recover, lower. The rifle is
# posed as a hold: where the butt sits on the chest, which way the muzzle points. The body turns a quarter away
# (right shoulder back) so the left hand reaches under the barrel, the head turns down onto the stock, and the
# elbows stay down. Sprite frames fall on 1, 6, 11, 16, 21, 26, so the keys sit there too.
RIFLE_REST = bones["rifle"].matrix_local
_prev = {}


def hold(butt, yaw, pitch, back=0.0, roll=0.0):
    """Rifle bone (location, rotation in degrees) for the butt at `butt` and the muzzle `yaw` degrees left of the
    chest's front and `pitch` up, both in the chest's rest frame; `back` m pulls it back along the barrel."""
    y, p = math.radians(yaw), math.radians(pitch)
    d = Vector((math.sin(y) * math.cos(p), -math.cos(y) * math.cos(p), math.sin(p)))
    rot = DIR.rotation_difference(d).to_matrix() @ RIFLE_REST.to_3x3()
    rot = Matrix.Rotation(math.radians(roll), 3, d) @ rot
    basis = RIFLE_REST.inverted() @ (Matrix.Translation(butt - d * back * S) @ rot.to_4x4())
    _prev["e"] = basis.to_euler("XYZ", _prev.get("e", Euler((0, 0, 0))))
    return tuple(basis.translation), tuple(math.degrees(a) for a in _prev["e"])


def elbow_at(side, at):
    """Location of the elbow pole bone that puts it at `at` (the chest's rest frame)."""
    b = bones[f"elbow.{side}"]
    return tuple(b.matrix_local.to_3x3().inverted() @ (F(at) - b.head_local))


SHOULDER = F((-0.15, -0.10, 1.44))  # the butt, in the pocket of the right shoulder
SHOT = {  # frame: (rifle hold, hips/spine/chest twist and chest lean, head (nod, turn, tilt), elbow poles R, L)
    6: (hold(F((-0.17, -0.04, 1.20)), 14, 24), (-4, -3, -3, 2), (0, 8, 0), ((-0.5, 0.15, 0.98), (0.35, 0.05, 0.95))),
    11: (hold(SHOULDER, 24, 2), (-9, -7, -8, 5), (7, 22, -6), ((-0.40, 0.0, 0.95), (0.25, -0.10, 0.90))),
    16: (hold(SHOULDER, 24, 11, back=0.09), (-9, -7, -8, -1), (1, 22, -6), ((-0.40, 0.0, 0.95), (0.25, -0.10, 0.90))),
    21: (hold(SHOULDER, 24, 5, back=0.02), (-8, -6, -7, 3), (5, 20, -4), ((-0.42, 0.05, 0.97), (0.28, -0.05, 0.92))),
}
anim.clip(arm, "shoot")
READY = {"loc": (0, 0, 0), "rot": (0, 0, 0)}
for f in (1, 26):
    anim.key(pb["rifle"], "location", {f: (0, 0, 0)})
    anim.key(pb["rifle"], "rotation_euler", {f: (0, 0, 0)})
    anim.key(pb["elbow.R"], "location", {f: (0, 0, 0)})
    anim.key(pb["elbow.L"], "location", {f: (0, 0, 0)})
    anim.key(pb["hips"], "rotation_euler", {f: (0, 0, 0)})
    anim.key(pb["spine"], "rotation_euler", {f: (0, 0, 0)})
    anim.key(pb["chest"], "rotation_euler", {f: (0, 0, 0)})
    anim.key(pb["head"], "rotation_euler", {f: (0, 0, 0)})
    anim.key(pb["hips"], "location", {f: (0, 0, 0)})
    anim.key(pb["aim"], "rotation_euler", {f: (0, 0, 0)})
anim.key(pb["aim"], "location", {1: (0, 0, 0)})
for f, ((loc, rot), (hips, spine, chest, lean), (nod, turn, tilt), (er, el)) in SHOT.items():
    anim.key(pb["rifle"], "location", {f: loc})
    anim.key(pb["rifle"], "rotation_euler", {f: rot})
    anim.key(pb["elbow.R"], "location", {f: elbow_at("R", er)})
    anim.key(pb["elbow.L"], "location", {f: elbow_at("L", el)})
    anim.key(pb["hips"], "rotation_euler", {f: (0, hips, 0)})
    anim.key(pb["spine"], "rotation_euler", {f: (0, spine, 0)})
    anim.key(pb["chest"], "rotation_euler", {f: (lean, chest, 0)})
    anim.key(pb["head"], "rotation_euler", {f: (nod, turn, tilt)})
for f, drop in ((1, 0), (11, -0.03), (16, -0.04), (21, -0.03), (26, 0)):
    anim.key(pb["hips"], "location", {f: (0, drop * S, 0)})
anim.key(pb["flash"], "scale", {1: (0.001,) * 3, 15: (0.001,) * 3, 16: (1, 1, 1), 17: (0.001,) * 3}, interp="CONSTANT")


# ---- bake: the hands ride the rifle (IK to its grip bones), then IK and constraints become plain keys, so each
# clip is one action everything can read. The sprite settings of a clip live in the script too.
for side in "LR":
    rig.ik(arm, f"forearm.{side}", f"grip.{side}", chain=2, pole=f"elbow.{side}")
iso.clip("shoot", frames=6, loop=False)  # six sprite frames: the keys above sit on them
anim.bake_clips(arm, ["walk", "idle", "shoot"], helpers=legs.helpers)
anim.use(arm, "idle")
