"""A Commandos-style rifleman for a 2:1 isometric game: idle (4 sprite frames), walk (8) and shoot (6).

Game proportions, not true ones: the head is a fifth of the height, hands and boots are chunky, the rifle is
1.3x a real one, so all of it still reads at 47 px tall. Value does the work: a light face, olive jacket over
darker trousers, tan pack and gaiters, near-black boots. Team colour sits on the biggest areas that face the
camera from above: the beret and both armbands (a material named exactly `Team`, light grey because the game
multiplies it by the team colour: game.png shows it in three).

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
# follow it by IK; its rest pose is the ready pose.
H = 1.8
BUTT = Vector((-0.14, 0.04, 0.95))
PITCH, YAW, RIFLE = math.radians(32), math.radians(8), 1.43  # muzzle up and a little across the body; 1.3x real
DIR = Vector((math.sin(YAW) * math.cos(PITCH), -math.cos(YAW) * math.cos(PITCH), math.sin(PITCH)))
MUZZLE = BUTT + DIR * RIFLE


def on_rifle(t):
    return BUTT + DIR * t


UP = Vector((0, 0, 0.05))
BELOW = Vector((0, 0, 1)) - DIR * DIR.z  # the hands hold the rifle from under it
BELOW = -0.06 * BELOW.normalized()
extra = [
    ("aim", (-0.14, 0, 1.30), (-0.14, 0, 1.42), "chest", False),  # the ready pose and the walk pivot here
    ("rifle", tuple(BUTT), tuple(MUZZLE), "aim", False),
    ("grip.R", tuple(on_rifle(0.30) + BELOW), tuple(on_rifle(0.30) + BELOW + UP), "rifle", False),  # the wrist of the stock
    ("grip.L", tuple(on_rifle(0.50) + BELOW), tuple(on_rifle(0.50) + BELOW + UP), "rifle", False),  # under the barrel, as far as the arm reaches
    ("elbow.R", (-0.75, 0.40, 1.10), (-0.75, 0.40, 1.20), "chest", False),  # elbows bend toward these
    ("elbow.L", (0.75, 0.40, 1.10), (0.75, 0.40, 1.20), "chest", False),
    ("flash", tuple(MUZZLE), tuple(MUZZLE + DIR * 0.08), "rifle", False),
]
arm = rig.biped("Soldier", height=H, extra=extra)
bones = arm.data.bones
pb = arm.pose.bones


def bone_ends(name):
    b = bones[name]
    return arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local


def capsule(name, a, b, r0, r1, m):
    """A tapered capsule from point a to point b."""
    length = (b - a).length
    prof = [(0.0, 0.0)] + [(r0 * math.sin(i / 6 * math.pi / 2), r0 * (1 - math.cos(i / 6 * math.pi / 2))) for i in range(1, 7)]
    prof += [(r1 * math.cos(i / 6 * math.pi / 2), length - r1 + r1 * math.sin(i / 6 * math.pi / 2)) for i in range(1, 7)]
    prof.append((0.0, length))
    part = mesh.lathe(name, [(r, z) for r, z in prof if z >= 0], segments=16, mat=m)
    part.data.shade_smooth()
    part.location = a
    part.rotation_euler = (b - a).to_track_quat("Z", "Y").to_euler()
    return part


def along(obj, a, b):
    """Stand an object built along its own Z (a box or cylinder) on the line a -> b, centred on it."""
    obj.location = (Vector(a) + Vector(b)) / 2
    obj.rotation_euler = (Vector(b) - Vector(a)).to_track_quat("Z", "Y").to_euler()
    return obj


def chunky(obj, bone, bevel=0.03):
    mesh.finish(obj, bevel=bevel)
    return rig.attach(obj, arm, bone)


# ---- body
def at(name, size, pos, m, bone, bevel=0.03):
    return chunky(mesh.box(name, size, at=pos, base=False, mat=m), bone, bevel)


at("Jacket", (0.42, 0.26, 0.46), (0, 0, 1.24), jacket, "chest", 0.07)
at("Pelvis", (0.36, 0.24, 0.30), (0, 0, 0.88), trousers, "hips", 0.06)
at("Belt", (0.385, 0.27, 0.06), (0, 0, 1.03), leather, "hips", 0.015)
for x in (-0.11, 0.11):
    at("Pouch", (0.1, 0.07, 0.12), (x, -0.15, 0.97), leather, "hips", 0.02)
at("Pack", (0.34, 0.16, 0.36), (0, 0.21, 1.22), canvas, "chest", 0.04)
bedroll = mesh.cylinder("Bedroll", radius=0.075, depth=0.4, verts=16, base=False, mat=jacket)
bedroll.rotation_euler = (0, math.pi / 2, 0)
bedroll.location = (0, 0.22, 1.46)
chunky(bedroll, "chest", 0.015)
neck = mesh.cylinder("Neck", radius=0.06, depth=0.1, verts=12, at=(0, 0, 1.46), base=False, mat=skin)
rig.attach(neck, arm, "neck")

HEAD = Vector((0, 0, 1.6))
head = mesh.sphere("Head", radius=0.17, at=HEAD, mat=skin)
head.scale = (0.95, 1.0, 1.05)
mesh.apply_scale(head)
head.data.shade_smooth()
rig.attach(head, arm, "head")
back = mesh.sphere("Hair", radius=0.172, at=HEAD + Vector((0, 0.085, -0.005)), mat=hair)
back.scale = (0.97, 1.0, 1.05)
mesh.apply_scale(back)
back.data.shade_smooth()
rig.attach(back, arm, "head")
for x in (-0.062, 0.062):
    eye = mesh.sphere("Eye", radius=0.03, segments=10, rings=6, at=HEAD + Vector((x, -0.155, 0.01)), mat=eyes)
    rig.attach(eye, arm, "head")
beret = mesh.sphere("Beret", radius=0.2, at=HEAD + Vector((0.02, 0.01, 0.15)), mat=team)
beret.scale = (1.0, 1.0, 0.36)
beret.rotation_euler = (math.radians(6), math.radians(-9), 0)
mesh.apply_scale(beret)
beret.data.shade_smooth()
rig.attach(beret, arm, "head")

# ---- limbs
LIMBS = {  # bone: (radius at head, radius at tail, material)
    "upper_arm": (0.068, 0.058, jacket), "forearm": (0.058, 0.05, jacket),
    "thigh": (0.1, 0.078, trousers), "shin": (0.078, 0.066, trousers),
}
for side in "LR":
    for base, (r0, r1, m) in LIMBS.items():
        name = f"{base}.{side}"
        a, b = bone_ends(name)
        d = (b - a).normalized() * 0.012
        rig.attach(capsule(name.replace(".", "_"), a + d, b - d, r0, r1, m), arm, name)
    sh = mesh.sphere(f"Shoulder.{side}", radius=0.075, segments=16, rings=8, at=bone_ends(f"upper_arm.{side}")[0], mat=jacket)
    sh.data.shade_smooth()
    rig.attach(sh, arm, f"upper_arm.{side}")
    a, b = bone_ends(f"upper_arm.{side}")  # the armband: team colour on a big, high, round part
    band = mesh.cylinder(f"Armband.{side}", radius=0.082, depth=0.13, verts=20, base=False, mat=team)
    along(band, a + (b - a) * 0.28, a + (b - a) * 0.58)
    band.data.shade_smooth()
    rig.attach(band, arm, f"upper_arm.{side}")
    a, b = bone_ends(f"hand.{side}")
    hand = mesh.sphere(f"Hand.{side}", radius=0.075, segments=14, rings=8, at=a + (b - a) * 0.3, mat=skin)
    hand.data.shade_smooth()
    rig.attach(hand, arm, f"hand.{side}")
    a, b = bone_ends(f"shin.{side}")  # tan gaiter: a light band between dark trousers and dark boot
    gaiter = mesh.cylinder(f"Gaiter.{side}", radius=0.082, depth=0.2, verts=20, base=False, mat=canvas)
    along(gaiter, a + (b - a) * 0.62, a + (b - a) * 0.97)
    gaiter.data.shade_smooth()
    rig.attach(gaiter, arm, f"shin.{side}")
    x = bones[f"foot.{side}"].head_local.x
    boot = mesh.box(f"Boot.{side}", (0.15, 0.27, 0.14), at=(x, -0.085, 0.0), base=True, mat=boots)
    chunky(boot, f"foot.{side}", 0.04)

# ---- the rifle, along its own line from the butt: wood stock and handguard, steel receiver and barrel
def part(name, t0, t1, size, m, bevel=0.012):
    obj = mesh.box(name, (*size, t1 - t0), base=False, mat=m)
    along(obj, on_rifle(t0), on_rifle(t1))
    return chunky(obj, "rifle", bevel)


part("Stock", 0.0, 0.58, (0.08, 0.16), wood, 0.025)
part("Receiver", 0.40, 0.66, (0.09, 0.10), steel, 0.015)
part("Handguard", 0.66, 1.08, (0.08, 0.09), wood, 0.02)
barrel = mesh.cylinder("Barrel", radius=0.034, depth=0.82, verts=12, base=False, mat=steel)
chunky(along(barrel, on_rifle(0.6), on_rifle(RIFLE)), "rifle", 0.004)
bolt = mesh.cylinder("Bolt", radius=0.022, depth=0.16, verts=8, base=False, mat=steel)
bolt.location = on_rifle(0.5) + Vector((0.09, 0, 0))
bolt.rotation_euler = (0, math.pi / 2, 0)
rig.attach(bolt, arm, "rifle")
flash = mesh.cylinder("Flash", radius=0.12, radius_top=0.0, verts=10, depth=0.32, base=False, mat=flash_mat)
along(flash, MUZZLE + DIR * 0.33, MUZZLE)  # a flare opening forward from the muzzle
rig.attach(flash, arm, "flash")
puff = mesh.sphere("FlashCore", radius=0.075, segments=10, rings=6, at=MUZZLE + DIR * 0.04, mat=flash_mat)
rig.attach(puff, arm, "flash")
for glow in (flash, puff):
    glow["ink"] = False  # no outline round the flare
    glow.visible_shadow = False

# ---- legs: IK on foot targets (rig.legs). The planted feet run backward at ONE constant speed; `toe` is where the
# boot's sole ends, so the heel lifts with the toe still on the ground
legs = rig.legs(arm, toe=(-0.22, 0.0))


# ---- walk (24 frames, two steps): a heavy, steady march with the rifle at ready. The hands ride the rifle
# (IK), so the arms don't swing; the body bobs, the chest twists against the hips, the muzzle dips and lifts.
anim.clip(arm, "walk")
for f, z, twist, dip in ((1, -0.06, 4, 2), (4, -0.05, 2, 1), (7, -0.02, 0, -1), (10, -0.03, -2, -2),
                         (13, -0.06, -4, 2), (16, -0.05, -2, 1), (19, -0.02, 0, -1), (22, -0.03, 2, -2)):
    anim.key(pb["hips"], "location", {f: (0, z, 0)})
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
    anim.key(pb["hips"], "location", {f: (shift * 0.025, -0.04 - 0.02 * breathe, 0)})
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
    basis = RIFLE_REST.inverted() @ (Matrix.Translation(butt - d * back) @ rot.to_4x4())
    _prev["e"] = basis.to_euler("XYZ", _prev.get("e", Euler((0, 0, 0))))
    return tuple(basis.translation), tuple(math.degrees(a) for a in _prev["e"])


def elbow_at(side, at):
    """Location of the elbow pole bone that puts it at `at` (the chest's rest frame)."""
    b = bones[f"elbow.{side}"]
    return tuple(b.matrix_local.to_3x3().inverted() @ (Vector(at) - b.head_local))


SHOULDER = Vector((-0.15, -0.10, 1.44))  # the butt, in the pocket of the right shoulder
SHOT = {  # frame: (rifle hold, hips/spine/chest twist and chest lean, head (nod, turn, tilt), elbow poles R, L)
    6: (hold(Vector((-0.17, -0.04, 1.20)), 14, 24), (-4, -3, -3, 2), (0, 8, 0), ((-0.5, 0.15, 0.98), (0.35, 0.05, 0.95))),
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
    anim.key(pb["hips"], "location", {f: (0, drop, 0)})
anim.key(pb["flash"], "scale", {1: (0.001,) * 3, 15: (0.001,) * 3, 16: (1, 1, 1), 17: (0.001,) * 3}, interp="CONSTANT")


# ---- bake: the hands ride the rifle (IK to its grip bones), then IK and constraints become plain keys, so each
# clip is one action everything can read. The sprite settings of a clip live in the script too.
for side in "LR":
    rig.ik(arm, f"forearm.{side}", f"grip.{side}", chain=2, pole=f"elbow.{side}")
iso.clip("shoot", frames=6, loop=False)  # six sprite frames: the keys above sit on them
anim.bake_clips(arm, ["walk", "idle", "shoot"], helpers=legs.helpers)
anim.use(arm, "idle")
