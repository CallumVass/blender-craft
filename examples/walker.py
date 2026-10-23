"""A wooden artist's mannequin walking in place: a 24-frame loop on a biped rig, and a 64-frame idle.

Shows: rig.biped, rigid parts on bones (rig.attach), two clips on one rig, IK legs driven by foot targets
(planted feet move backward at one constant speed, so a game can move the character at that speed with no
sliding), baking the IK to plain keys so the clips export, offsets for follow-through, and loops.

    blender-craft look examples/walker.py --anim all --onion --trails
    blender-craft inspect examples/walker.py     # reports the walk's steady speed (a walk in place)
"""

import math

import bpy
from bpy_extras import anim_utils
from mathutils import Quaternion, Vector

from craft import anim, mat, mesh, rig, scene

scene.reset(fps=24, frames=(1, 24))

wood = mat.grain(mat.vary(mat.pbr("Beech", "#c89a68", rough=0.45, coat=0.3), amount=0.12, scale=3),
                 along="Z", density=10, strength=0.3)  # limbs are built along their local Z
joint = mat.vary(mat.pbr("Joint", "#7a5536", rough=0.4, coat=0.3), amount=0.1)

arm = rig.biped("Mannequin", height=1.8)
bones = arm.data.bones


def capsule(name, a, b, r0, r1=None):
    """A tapered capsule from point a to point b: the mannequin's limb segments."""
    r1 = r0 if r1 is None else r1
    length = (b - a).length
    prof = [(0.0, 0.0)]
    for i in range(1, 7):  # rounded bottom cap
        t = i / 6 * math.pi / 2
        prof.append((r0 * math.sin(t), r0 * (1 - math.cos(t))))
    for i in range(1, 7):  # rounded top cap
        t = i / 6 * math.pi / 2
        prof.append((r1 * math.cos(t), length - r1 + r1 * math.sin(t)))
    prof.append((0.0, length))
    part = mesh.lathe(name, [(r, z) for r, z in prof if z >= 0], segments=24, mat=wood)
    part.data.shade_smooth()
    part.location = a
    part.rotation_euler = (b - a).to_track_quat("Z", "Y").to_euler()
    return part


def bone_ends(name, inset=0.0):
    bone = bones[name]
    head, tail = arm.matrix_world @ bone.head_local, arm.matrix_world @ bone.tail_local
    d = (tail - head).normalized() * inset
    return head + d, tail - d


SIZES = {  # bone: (radius at head, radius at tail)
    "spine": (0.13, 0.15), "chest": (0.16, 0.1), "neck": (0.04, 0.04),
    "upper_arm": (0.05, 0.04), "forearm": (0.04, 0.032), "hand": (0.035, 0.03),
    "thigh": (0.075, 0.055), "shin": (0.055, 0.04), "foot": (0.04, 0.035),
}

parts = []
for bname in [b.name for b in bones]:
    base = bname.split(".")[0]
    if base == "head":
        a, b = bone_ends(bname)
        head = mesh.sphere("Head", radius=0.11, at=(a + b) / 2 + Vector((0, 0, 0.01)), mat=wood)
        head.scale = (0.85, 0.95, 1.12)
        mesh.apply_scale(head)
        head.data.shade_smooth()
        rig.attach(head, arm, bname)
        continue
    if base not in SIZES:
        continue
    a, b = bone_ends(bname, inset=0.012)
    part = capsule(bname.replace(".", "_"), a, b, *SIZES[base])
    rig.attach(part, arm, bname)
    if base in ("forearm", "shin", "upper_arm", "thigh", "neck"):
        ball = mesh.sphere(bname + "_joint", radius=SIZES[base][0] * 0.9, segments=16, rings=8,
                           at=bone_ends(bname)[0], mat=joint)
        ball.data.shade_smooth()
        rig.attach(ball, arm, bname)


pb = arm.pose.bones
hips = pb["hips"]  # the hips bone points up, so its local Y is world up

# ---- legs: IK, so a planted foot stays exactly where the ground is.
# Keyed leg rotations can't do this: a foot's ground speed is the sum of two swinging bones and wobbles all
# through the step (the first version of this walk slid between 0.3 and 10 cm a frame while planted).
# Instead each foot has a target empty keyed in world space: planted = a straight line backward at ONE
# constant speed (a treadmill, so a game can move the character at exactly that speed and the feet never
# slide), swing = forward on an arc with clearance. IK bends the knees to follow.
CYCLE = 24
STANCE = 13   # frames a foot travels planted: over half a cycle, so both feet touch for a moment
REACH = 0.28  # m: a planted foot goes from REACH ahead of the hips to REACH behind them
LIFT = 0.13   # m: height of the swing's arc (the toe clears the ground by about 10 cm)
SPEED = 2 * REACH / STANCE  # m per frame: 0.043, 1.03 m/s at 24 fps. Move the character this fast.
# Frames of the left foot's cycle: lands, leaves, drags back, highest, reaches forward.
TOUCH, LIFTOFF, DRAG, TOP, OUT = 1, 1 + STANCE, 16, 19, 23

FLOOR = -0.014  # m: the rest ankle is a hair high, so the foot's underside would hover this far above the ground
TARGETS = {}
for side in ("L", "R"):
    ankle = bones[f"shin.{side}"].tail_local.copy()
    knee = bones[f"shin.{side}"].head_local
    foot = scene.empty(f"foot_target.{side}", at=ankle, size=0.06)
    foot.rotation_mode = "QUATERNION"
    # The foot copies this empty's rotation in world space, so the empty starts turned like the foot's rest pose.
    rest_q = (arm.matrix_world @ bones[f"foot.{side}"].matrix_local).to_quaternion()
    foot.rotation_quaternion = rest_q
    pole = scene.empty(f"knee_pole.{side}", at=(knee.x, -1.0, knee.z), size=0.06)  # knees bend toward it
    TARGETS[side] = (foot, pole, ankle, rest_q)


def legs_ik():
    """Put the IK on both legs (baking removes it, so it is added again before each bake)."""
    for side, (foot, pole, ankle, rest_q) in TARGETS.items():
        rig.ik(arm, f"shin.{side}", foot, chain=2, pole=pole, pole_angle=POLE_ANGLE)
        c = pb[f"foot.{side}"].constraints.new("COPY_ROTATION")
        c.target = foot  # the foot keeps the target's pitch whatever the shin does


POLE_ANGLE = -90


def planted_y(f):
    """Offset along Y (forward is -Y) of a planted left foot at frame f: constant speed backward."""
    return -REACH + 2 * REACH * (f - TOUCH) / STANCE


def toe_planted(line_y, p, side="L"):
    """Where the ankle must be (offset y, z) so the toe sits on the planted line at pitch p (toe down
    negative): the heel lifts and the toe stays put and keeps moving at the constant speed."""
    v0 = bones[f"foot.{side}"].tail_local - bones[f"foot.{side}"].head_local  # ankle to toe at rest
    turned = Quaternion((1, 0, 0), math.radians(-p)) @ v0
    return line_y - (turned.y - v0.y), v0.z - turned.z


def key_feet(side, delay):
    """Key a foot target over the cycle, `delay` frames after the left foot."""
    foot, _, ankle, rest_q = TARGETS[side]

    def at(f):
        return (f - 1 + delay) % CYCLE + 1

    anim.clip(foot, f"walk.{side}")
    # (frame: y offset, height). Planted keys lie on one straight line, so the speed between them is
    # constant. The heel lands a little high (toe up) and rises again before liftoff, the toe staying
    # planted. The foot drags on backward after liftoff and overshoots forward before landing, so its
    # speed turns through zero in the air instead of stopping dead the instant it leaves or meets the ground.
    drag, out = (REACH + 0.03, 0.075), (-REACH - 0.025, 0.035)
    along = (TOP - DRAG) / (OUT - DRAG)
    top = (drag[0] + (out[0] - drag[0]) * along, LIFT)
    spots = {TOUCH: (-REACH, 0.012), 4: (planted_y(4), 0.0), 12: (planted_y(12), 0.0),
             LIFTOFF: toe_planted(REACH, -22), DRAG: drag, TOP: top, OUT: out}
    # The planted keys are LINEAR; the swing's are BEZIER (smooth in and out).
    how = {TOUCH: "LINEAR", 4: "LINEAR", 12: "LINEAR", LIFTOFF: "BEZIER", DRAG: "BEZIER", TOP: "BEZIER",
           OUT: "BEZIER"}
    anim.key(foot, "location", {at(f): (ankle.x, ankle.y + y, ankle.z + FLOOR + z) for f, (y, z) in spots.items()},
             interp={at(f): h for f, h in how.items()})
    # Pitch in degrees, toe up positive: heel strike, flat, heel off, toe down in the air, toe up to land.
    pitch = {TOUCH: 14, 4: 0, 12: 0, LIFTOFF: -22, TOP: -10, 22: 4}
    how[22] = "BEZIER"
    anim.key(foot, "rotation_quaternion",
             {at(f): tuple(Quaternion((1, 0, 0), math.radians(-p)) @ rest_q) for f, p in pitch.items()},
             interp={at(f): how[f] for f in pitch})
    anim.loop(foot, period=CYCLE)


# ---- walk: arms, hips and head keyed from the walk table; the right side is the left half a cycle later.
anim.clip(arm, "walk")
WALK = {  # frame: (upper_arm, forearm) for the left side, degrees about X
    1: (18, -10), 4: (10, -12), 7: (0, -15), 10: (-12, -20),
    13: (-18, -25), 16: (-10, -22), 19: (0, -15), 22: (12, -10),
}
for frame, (upper, fore) in WALK.items():
    other = (frame - 1 + 12) % 24 + 1
    for side, f in (("L", frame), ("R", other)):
        # Arms swing opposite their own side's leg; the left arm goes with the right leg.
        opp = "R" if side == "L" else "L"
        anim.key(pb[f"upper_arm.{opp}"], "rotation_euler", {f: (upper, 0, 0)})
        anim.key(pb[f"forearm.{opp}"], "rotation_euler", {f: (fore, 0, 0)})
# Body: down on contact (1, 13), up at passing (7, 19); chest twists against the hips. The legs are IK, so
# the hips just need to stay low enough that the knees never lock straight (about 4 cm of bob).
for f, z, twist in ((1, -0.07, 4), (4, -0.06, 2), (7, -0.03, 0), (10, -0.04, -2),
                    (13, -0.07, -4), (16, -0.06, -2), (19, -0.03, 0), (22, -0.04, 2)):
    anim.key(hips, "location", {f: (0, z, 0)})
    anim.key(hips, "rotation_euler", {f: (0, -twist, 0)})
    anim.key(pb["chest"], "rotation_euler", {f: (3, twist * 1.5, 0)})
    # The head lags the chest by two frames and steadies the gaze: follow-through.
    anim.key(pb["head"], "rotation_euler", {(f + 1) % 24 + 1: (-3, -twist, 0)})
anim.loop(arm, period=24)
key_feet("L", 0)
key_feet("R", 12)

# ---- idle: slow breathing and a small weight shift, 64 frames. The feet stay planted where they are
# (the IK holds them while the hips shift; the hips sit 3 cm low so the knees stay a little bent).
anim.clip(arm, "idle")
for f, breathe, shift in ((1, 0, 0), (17, 1, 1), (33, 0, 0), (49, 1, -1)):
    anim.key(pb["chest"], "rotation_euler", {f: (-1.5 * breathe, 0, 0)})
    anim.key(pb["spine"], "rotation_euler", {f: (0, 0, shift * 1.5)})
    anim.key(hips, "location", {f: (shift * 0.015, -0.03 - 0.004 * breathe, 0)})  # a soft knee, never locked
    anim.key(pb["head"], "rotation_euler", {f + 4: (breathe * 1.5, shift * 3, 0)})
    for side, s in (("L", 1), ("R", -1)):
        anim.key(pb[f"upper_arm.{side}"], "rotation_euler", {f: (2 * breathe, 0, s * 4)})
        anim.key(pb[f"forearm.{side}"], "rotation_euler", {f: (-8, 0, 0)})
anim.loop(arm, period=64)


# ---- bake: exporters and game engines only see plain keys, not IK or constraints, so each clip is baked.
# Baking removes the constraints from the bones it keys, so they go back on before every clip, and each
# clip takes the foot targets' own clip (walk) or their rest pose (idle).
def bake_clip(name, end, feet):
    src = bpy.data.actions[name]
    src.name = name + ".src"  # the baked action takes the clip's name
    anim.use(arm, src)
    for side, (foot, pole, ankle, rest_q) in TARGETS.items():
        if feet:
            anim.use(foot, f"walk.{side}")
        else:
            foot.animation_data.action = None
            foot.location, foot.rotation_quaternion = ankle + Vector((0, 0, FLOOR)), rest_q
    legs_ik()
    bpy.context.view_layer.update()
    baked = anim.bake([arm], 1, end + 1, name)[0]  # one frame past the end: the closing key, equal to the first
    baked.use_frame_range = True
    baked.frame_start, baked.frame_end, baked.use_cyclic = 1, end, True
    # Baking keys every channel of every bone; drop the ones that never leave their default value.
    bag = anim_utils.action_get_channelbag_for_slot(baked, baked.slots[0])
    for fc in list(bag.fcurves):
        default = 1.0 if fc.data_path.endswith(".scale") or fc.data_path.endswith("rotation_quaternion") \
            and fc.array_index == 0 else 0.0
        if all(abs(kp.co.y - default) < 1e-5 for kp in fc.keyframe_points):
            bag.fcurves.remove(fc)
    bpy.data.actions.remove(src)
    return baked


bake_clip("walk", 24, feet=True)
bake_clip("idle", 64, feet=False)
for foot, pole, _, _ in TARGETS.values():  # the targets served their purpose
    for act in [a for a in bpy.data.actions if a.name.startswith("walk.")]:
        bpy.data.actions.remove(act)
    bpy.data.objects.remove(foot)
    bpy.data.objects.remove(pole)

anim.use(arm, "walk")
