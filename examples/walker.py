"""A wooden artist's mannequin walking in place: a 24-frame loop on a biped rig, and a 64-frame idle.

Shows: rig.biped, rigid parts on bones (rig.attach), two clips on one rig, rig.legs: IK legs driven by foot
targets (planted feet move backward at one constant speed, so a game can move the character at that speed with
no sliding), anim.bake_clips baking the IK to plain keys so the clips export, offsets for follow-through, and loops.

    blender-craft look examples/walker.py --anim all --onion --trails
    blender-craft inspect examples/walker.py     # reports the walk's steady speed (a walk in place)
"""

import math

from mathutils import Vector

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
    h0, h1 = min(r0, length / 2), min(r1, length / 2)  # a part wider than it is long gets flattened caps, not cut ones
    prof = [(0.0, 0.0)]
    for i in range(1, 7):  # rounded bottom cap
        t = i / 6 * math.pi / 2
        prof.append((r0 * math.sin(t), h0 * (1 - math.cos(t))))
    for i in range(1, 7):  # rounded top cap
        t = i / 6 * math.pi / 2
        prof.append((r1 * math.cos(t), length - h1 + h1 * math.sin(t)))
    prof.append((0.0, length))
    part = mesh.lathe(name, prof, segments=24, mat=wood)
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
    "neck": (0.04, 0.04),
    "upper_arm": (0.05, 0.04), "forearm": (0.04, 0.032), "hand": (0.035, 0.03),
    "thigh": (0.075, 0.055), "shin": (0.055, 0.04), "foot": (0.04, 0.035),
}

# The torso bones are short and wide (a 0.2 m chest is 0.3 m across), which a capsule can't do: loft them
# through cross-sections instead (t along the bone, width, depth, roundness), each end tucked into the next.
TORSO = {  # bone: (extend below head, extend above tail, sections)
    "hips": (0.06, 0.02, [(0, 0.24, 0.16, 0.6), (0.45, 0.31, 0.19, 0.5), (1, 0.25, 0.16, 0.7)]),
    "spine": (0.0, 0.02, [(0, 0.22, 0.15, 0.8), (0.5, 0.2, 0.14, 0.9), (1, 0.25, 0.16, 0.8)]),
    "chest": (0.02, -0.03, [(0, 0.25, 0.17, 0.8), (0.6, 0.34, 0.2, 0.6), (1, 0.26, 0.15, 0.6)]),
}
for bname, (below, above, sections) in TORSO.items():
    a, b = bone_ends(bname)
    up = (b - a).normalized()
    rig.attach(mesh.loft(bname.capitalize(), a - up * below, b + up * above, sections, segments=24, mat=wood),
               arm, bname)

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

# ---- legs: IK, so a planted foot stays exactly where the ground is.
# Keyed leg rotations can't do this: a foot's ground speed is the sum of two swinging bones and wobbles all
# through the step (the first version of this walk slid between 0.3 and 10 cm a frame while planted).
# rig.legs puts IK on both shins with a foot target and a knee pole each; legs.walk keys the targets in world
# space: planted = a straight line backward at ONE constant speed (a treadmill, so a game can move the character
# at exactly that speed and the feet never slide), swing = forward on an arc with clearance.
legs = rig.legs(arm)
hips = pb["hips"]  # the hips bone points up, so its local Y is world up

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
legs.walk("walk")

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


# ---- bake: exporters and game engines only see plain keys, not IK or constraints. bake_clips bakes each clip with
# the foot targets playing their own clip (walk) or standing at rest (idle), then removes the IK and the targets.
anim.bake_clips(arm, ["walk", "idle"], helpers=legs.helpers)
anim.use(arm, "walk")
