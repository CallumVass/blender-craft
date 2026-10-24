"""Armatures from code: a bone list, a biped template, skinning, rigid parts and IK.

Two ways to make a model move with bones:
- `skin()`: one deforming mesh, weighted automatically (characters, creatures, cloth, tails).
- `attach()`: separate rigid parts that each follow one bone (robots, armour, toys, low-poly units,
  anything mechanical). Simpler and never deforms badly; use it whenever the design allows.

Props (a bow, a rifle, a lantern) get bones of their own: `biped(extra=...)` bones that point +Y with their head
at the pivot and a parent that is never posed (`root`) have the world's axes, so their keys are world metres and
degrees. `ik()` and `stretch()` take bone names, `legs()` sets up IK legs with foot targets, and
`anim.bake_clips()` turns it all into plain keys.

`biped(build=...)` makes figures of any height and build (adult, child, dwarf, heroic) with the same bones, and
`measure()` returns the sizes to draw their parts at, so no script hardcodes a 1.8 m adult.
"""

import math

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from . import anim, scene


def armature(name, bones, at=(0, 0, 0), coll=None):
    """An armature from [(bone, head, tail, parent or None, deform, roll), ...] in the armature's space.
    Tails point along the limb; parents must come before children. `deform` (default True) and `roll`
    (degrees about the bone's own Y, default 0) may be left off. A bone's local Y runs head to tail; roll
    turns its X and Z round that. Call `axes(arm, bone)` to see where a bone's axes point before keying it."""
    data = bpy.data.armatures.new(name)
    data.display_type = "OCTAHEDRAL"
    arm = bpy.data.objects.new(name, data)
    arm.location = at
    arm.show_in_front = True
    scene.link(arm, coll)
    with bpy.context.temp_override(active_object=arm, object=arm, selected_objects=[arm],
                                   selected_editable_objects=[arm]):
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        made = {}
        for spec in bones:
            bname, head, tail, par = spec[:4]
            deform = spec[4] if len(spec) > 4 else True
            roll = spec[5] if len(spec) > 5 else 0.0
            eb = data.edit_bones.new(bname)
            eb.head, eb.tail = Vector(head), Vector(tail)
            eb.use_deform = deform
            eb.roll = math.radians(roll)
            if par:
                eb.parent = made[par]
                eb.use_connect = (made[par].tail - eb.head).length < 1e-4
            made[bname] = eb
        bpy.ops.object.mode_set(mode="OBJECT")
    for pb in arm.pose.bones:
        pb.rotation_mode = "XYZ"
    return arm


def _direction(v):
    """A world direction as '+Z (up)', with the angle it is off when it is not along an axis."""
    names = (("X", "left", "right"), ("Y", "back", "front"), ("Z", "up", "down"))
    i = max(range(3), key=lambda k: abs(v[k]))
    name, plus, minus = names[i]
    text = f"{'+' if v[i] > 0 else '-'}{name} ({plus if v[i] > 0 else minus})"
    off = math.degrees(math.acos(min(1.0, abs(v[i]))))
    return text if off < 5 else f"~{text}, {off:.0f} deg off"


def axes(arm, bone, show=True):
    """Which world direction each of `bone`'s local axes points at rest: {"X": "+X (left)", "Y": "+Z (up)",
    "Z": "-Y (front)"}. Left and right are the model's own (it faces -Y, so its left is +X).
    `anim.key(pb, "rotation_euler", ...)` turns a bone about these axes, right-handed. `show` also prints
    them, with where positive X and Z swing the tip. Call it instead of guessing which axis swings a limb."""
    b = arm.data.bones[bone]
    m = arm.matrix_world.to_3x3() @ b.matrix_local.to_3x3()
    out = {a: _direction(m.col[i]) for i, a in enumerate("XYZ")}
    if show:
        tip = m.col[1]
        swing = {a: _direction(m.col[i].cross(tip)) for i, a in ((0, "X"), (2, "Z"))}
        print(f"rig.axes {bone}: " + ", ".join(f"{a} -> {d}" for a, d in out.items())
              + f"; +X swings the tip {swing['X']}, +Z swings it {swing['Z']}", flush=True)
    return out


# Body ratios as fractions of height, for `biped()`. The bone keys place the skeleton; the last four size the parts a
# script draws on it (`measure()`): `head_size` the drawn head's height (a game figure's, a fifth of the height for an
# adult), `girth` the limbs' and `chest_size` the torso's thickness, `hands` the hands' and feet's, all against adult 1.
_ADULT = dict(
    hip=0.53, hips=0.08, chest=0.72, neck=0.83, head=0.88,  # heights of the hip joint, hips bone length, chest, neck, head base
    shoulder=0.82, elbow=0.63, wrist=0.47, hand=0.09,  # arm joint heights, hand bone length
    knee=0.28, ankle=0.05, foot=0.08, toe=0.015,  # leg joint heights, foot bone length, toe height
    shoulder_in=0.02, shoulder_w=0.1, elbow_w=0.12, wrist_w=0.13, hand_w=0.135,  # arm x: collar, then the joints outward
    hip_w=0.06, stance=0.065,  # leg x: hip joint, knee and ankle
    head_size=0.2, girth=1.0, chest_size=1.0, hands=1.0)
BUILDS = {
    "adult": _ADULT,
    "child": dict(_ADULT, hip=0.45, hips=0.075, chest=0.66, neck=0.76, head=0.81, shoulder=0.73, elbow=0.575, wrist=0.415,
                  hand=0.08, knee=0.235, ankle=0.045, foot=0.085, shoulder_w=0.095, elbow_w=0.105, wrist_w=0.115,
                  hand_w=0.12, hip_w=0.055, stance=0.06, head_size=0.3, chest_size=0.9, hands=1.1),
    "dwarf": dict(_ADULT, hip=0.40, chest=0.62, neck=0.78, head=0.83, shoulder=0.77, elbow=0.58, wrist=0.40, hand=0.10,
                  knee=0.20, foot=0.09, shoulder_w=0.125, elbow_w=0.145, wrist_w=0.155, hand_w=0.16, hip_w=0.075,
                  stance=0.085, head_size=0.25, girth=1.2, chest_size=1.25, hands=1.3),
    "heroic": dict(_ADULT, hip=0.55, chest=0.735, neck=0.85, head=0.90, shoulder=0.84, elbow=0.645, wrist=0.48,
                   hand=0.095, knee=0.29, foot=0.085, shoulder_w=0.115, elbow_w=0.13, wrist_w=0.14, hand_w=0.145,
                   head_size=0.185, girth=1.1, chest_size=1.18, hands=1.1),
}


def _ratios(build):
    """The ratio table for a build: a preset name, or a dict of overrides (with an optional "build" key naming the
    preset they start from, default "adult"). Unknown names are an error, and so is a skeleton that doesn't stack."""
    base, over = (build, {}) if isinstance(build, str) else (build.get("build", "adult"), dict(build))
    over.pop("build", None)
    if base not in BUILDS:
        raise ValueError(f"unknown build {base!r}: {', '.join(BUILDS)}")
    bad = sorted(set(over) - set(_ADULT))
    if bad:
        raise ValueError(f"unknown ratio {', '.join(bad)}: {', '.join(_ADULT)}")
    r = {**BUILDS[base], **over}
    if not 0 < r["ankle"] < r["knee"] < r["hip"] < r["hip"] + r["hips"] < r["chest"] < r["neck"] < r["head"] < 1:
        raise ValueError("build: ankle < knee < hip < hip + hips < chest < neck < head < 1 must hold (fractions of height)")
    return r, base


def biped(name="Rig", height=1.8, at=(0, 0, 0), coll=None, extra=(), build="adult"):
    """A humanoid skeleton `height` tall, standing on z=0 and facing -Y, with .L/.R names (so
    Blender's mirror tools and most retargeters understand it). `extra` bones, in the same tuple format as
    `armature()`, are added after the standard ones and may name them as parents (a weapon bone under
    "chest", IK pole bones, a muzzle flash).

    `build` sets the proportions, with the same bone names and hierarchy whatever it is, so `legs()`, `anim` and the
    exporters work on any: "adult" (the default, 1.8 m), "child" (use height 1.1-1.3: big head, short legs and arms),
    "dwarf" (about 1.4: short legs, broad, big head and hands), "heroic" (long legs, broad shoulders). A dict
    overrides single ratios (fractions of height, see `BUILDS["adult"]`; "build" names the preset to start from):
    `build={"build": "child", "head_size": 0.3}`. Size the parts you draw with `measure(arm)`, not with metres.

    Frames for keys: `hips`, `spine`, `chest`, `neck` and `head` point up, so their local Y is world up (a
    `location` of (0, z, 0) on `hips` is a vertical bob; only `hips` takes `location`, the others are connected
    to their parent) and local X is the model's left (+X, `rotation` X leans forward). An extra bone keys in its
    own rest axes, whatever its parent's (`axes()` prints them), carried along by the parent's pose: under a
    `chest` that is turned, its `location` and `rotation` turn with it. Parented to `root` (never posed), its
    axes are the world's."""
    r, base = _ratios(build)
    arm = armature(name, _biped_bones(height, r) + list(extra), at=at, coll=coll)
    arm["craft_build"] = base if isinstance(build, str) else f"{base}+"
    arm["craft_sizes"] = {k: float(r[k]) for k in ("head_size", "girth", "chest_size", "hands")}
    return arm


def _biped_bones(h, r):
    """The standard skeleton's bones for height `h` and ratio table `r`, as `armature()` takes them."""
    hip, chest, neck, head = h * r["hip"], h * r["chest"], h * r["neck"], h * r["head"]
    sh, el, wr = h * r["shoulder"], h * r["elbow"], h * r["wrist"]
    top = hip + h * r["hips"]
    bones = [
        ("root", (0, 0, 0), (0, 0.25 * h / 1.8, 0), None, False),
        ("hips", (0, 0, hip), (0, 0, top), "root"),
        ("spine", (0, 0, top), (0, 0, chest), "hips"),
        ("chest", (0, 0, chest), (0, 0, neck), "spine"),
        ("neck", (0, 0, neck), (0, 0, head), "chest"),
        ("head", (0, 0, head), (0, 0, h), "neck"),
    ]
    for side, s in (("L", 1), ("R", -1)):
        bones += [
            (f"shoulder.{side}", (s * h * r["shoulder_in"], 0, sh), (s * h * r["shoulder_w"], 0, sh), "chest"),
            (f"upper_arm.{side}", (s * h * r["shoulder_w"], 0, sh), (s * h * r["elbow_w"], 0.01, el), f"shoulder.{side}"),
            (f"forearm.{side}", (s * h * r["elbow_w"], 0.01, el), (s * h * r["wrist_w"], -0.01, wr), f"upper_arm.{side}"),
            (f"hand.{side}", (s * h * r["wrist_w"], -0.01, wr), (s * h * r["hand_w"], -0.02, wr - h * r["hand"]), f"forearm.{side}"),
            (f"thigh.{side}", (s * h * r["hip_w"], 0, hip), (s * h * r["stance"], -0.01, h * r["knee"]), "hips"),
            (f"shin.{side}", (s * h * r["stance"], -0.01, h * r["knee"]), (s * h * r["stance"], 0.02, h * r["ankle"]), f"thigh.{side}"),
            (f"foot.{side}", (s * h * r["stance"], 0.02, h * r["ankle"]), (s * h * r["stance"], -h * r["foot"], h * r["toe"]), f"shin.{side}"),
        ]
    return bones


class Sizes(dict):
    """What `measure()` returns: a dict whose keys are also attributes (`m.head`, `m.thick.thigh`)."""
    __getattr__ = dict.__getitem__


def measure(arm=None, chunky=1.0, height=1.8, build="adult", at=(0, 0, 0)):
    """The sizes of a `biped()` figure, in metres, so a script draws every body part from them instead of
    hardcoding a 1.8 m adult, and one script serves any height and build. Read from the rig `arm`, or, before it
    exists (to place its extra bones), from the `height` and `build` you are about to give `biped()`. The
    thicknesses and the head are game proportions at `chunky` 1 (the head a fifth of an adult's height, as in
    `examples/iso_soldier.py`); `chunky` 0.7 is about true to life, 1.3 a cartoon. Lengths are the bones' and
    never change with it.

        m = rig.measure(arm)
        m.height, m.s                    # the height, and its size against 1.8 m (scale poses and bobs by m.s)
        m.head, m.head_w, m.head_d       # the drawn head: height, width, depth (it reaches down over the neck)
        m.shoulder_w, m.hip_w            # between the shoulder joints, between the hip joints
        m.chest_w, m.chest_d, m.waist_w, m.pelvis_w, m.pelvis_d   # the torso's widths and depths
        m.length.<seg>, m.thick.<seg>    # seg: upper_arm forearm hand thigh shin foot neck; thickness (not hand, foot)
        m.hand_w, m.hand_d, m.hand_l     # a mitten; m.foot_len, m.foot_w, m.foot_h: a boot, heel to toe, its width and height
        m.toe                            # (y, z) of the boot's toe at rest, for `legs(arm, toe=m.toe)`
        m.z.<mark>                       # heights: hip waist chest neck head crown shoulder elbow wrist knee ankle
        m.fit((x, y, z))                 # a point worked out for the 1.8 m adult -> the same spot on this figure

    `fit` is for props and poses written once in adult metres (a rifle's grip, where an elbow points): x follows the
    shoulder width, y the size, z runs piecewise between the hip, shoulder and crown. Body parts take the named sizes."""
    if arm is not None:
        w = arm.matrix_world
        ends = {b.name: (w @ b.head_local, w @ b.tail_local) for b in arm.data.bones}
        r = dict(_ADULT)
        r.update({k: float(v) for k, v in (arm.get("craft_sizes") or {}).items()})
        origin = w.translation
    else:
        ratios, _ = _ratios(build)
        origin = Vector(at)
        ends = {b[0]: (Vector(b[1]) + origin, Vector(b[2]) + origin) for b in _biped_bones(height, ratios)}
        r = ratios
    pt = lambda b, end: ends[b][0 if end == "head" else 1]
    z0 = origin.z
    h = pt("head", "tail").z - z0
    c = chunky
    girth, chest, hands = r["girth"] * c, r["chest_size"] * c, r["hands"] * c
    mark = {"hip": pt("hips", "head").z, "waist": pt("hips", "tail").z, "chest": pt("chest", "head").z,
            "neck": pt("neck", "head").z, "head": pt("head", "head").z, "crown": pt("head", "tail").z,
            "shoulder": pt("upper_arm.L", "head").z, "elbow": pt("forearm.L", "head").z, "wrist": pt("hand.L", "head").z,
            "knee": pt("shin.L", "head").z, "ankle": pt("foot.L", "head").z}
    length = {k: (pt(b, "tail") - pt(b, "head")).length for k, b in
              (("upper_arm", "upper_arm.L"), ("forearm", "forearm.L"), ("hand", "hand.L"), ("thigh", "thigh.L"),
               ("shin", "shin.L"), ("foot", "foot.L"), ("neck", "neck"))}
    # adult thicknesses in fractions of height: the soldier's sleeves, trousers and neck
    thick = {"upper_arm": 0.0833 * h * girth, "forearm": 0.0639 * h * girth, "thigh": 0.1194 * h * girth,
             "shin": 0.0833 * h * girth, "neck": 0.0722 * h * (girth + chest) / 2}
    head = r["head_size"] * h * c
    shoulder_w = abs(pt("upper_arm.L", "head").x - pt("upper_arm.R", "head").x)
    hip_w = abs(pt("thigh.L", "head").x - pt("thigh.R", "head").x)
    foot_len = 0.1611 * h * hands
    out = Sizes(
        height=h, s=h / 1.8, head=head, head_w=0.9 * head, head_d=0.95 * head,
        shoulder_w=shoulder_w, hip_w=hip_w,
        chest_w=0.2611 * h * chest, chest_d=0.1722 * h * (girth * chest) ** 0.5, waist_w=0.2222 * h * chest,
        pelvis_w=0.2083 * h * (hip_w / (0.12 * h)) * girth ** 0.5, pelvis_d=0.1444 * h * girth ** 0.5,
        length=Sizes(length), thick=Sizes(thick), z=Sizes(mark),
        hand_w=0.0889 * h * hands, hand_d=0.0833 * h * hands, hand_l=0.0944 * h * hands,
        foot_len=foot_len, foot_w=0.0833 * h * hands, foot_h=0.0833 * h,
        toe=(pt("foot.L", "head").y - 0.8276 * foot_len, z0))
    # fit: x by shoulder width, y by size, z piecewise between adult landmarks and this figure's
    adult_z = (0.0, 0.53 * 1.8, 0.82 * 1.8, 1.8)
    here_z = (0.0, mark["hip"] - z0, mark["shoulder"] - z0, mark["crown"] - z0)
    kx, ky = shoulder_w / (2 * 0.1 * 1.8), h / 1.8

    def fit(p):
        x, y, z = p
        i = 0 if z < adult_z[1] else 1 if z < adult_z[2] else 2
        t = (z - adult_z[i]) / (adult_z[i + 1] - adult_z[i])
        return Vector((origin.x + x * kx, origin.y + y * ky, z0 + here_z[i] + t * (here_z[i + 1] - here_z[i])))

    out["fit"] = fit
    return out


def skin(obj, arm, method="auto"):
    """Deform mesh `obj` by `arm`. method "auto" (heat weights: needs a closed, connected mesh near the
    bones), "envelope", or "none" (empty groups you fill yourself). Returns how many vertices got no
    weight: anything above 0 will stay behind when the rig moves, so fix it (often: the mesh has
    loose parts, or a bone sits outside the mesh)."""
    kind = {"auto": "ARMATURE_AUTO", "envelope": "ARMATURE_ENVELOPE", "none": "ARMATURE_NAME"}[method]
    with bpy.context.temp_override(active_object=arm, object=arm, selected_objects=[obj, arm],
                                   selected_editable_objects=[obj, arm]):
        bpy.ops.object.parent_set(type=kind)
    return unweighted(obj)


def unweighted(obj):
    """How many vertices of `obj` have no bone weight above zero."""
    names = {g.index for g in obj.vertex_groups}
    return sum(1 for v in obj.data.vertices if not any(g.group in names and g.weight > 0 for g in v.groups))


def attach(part, arm, bone, at=None, rot=None):
    """Make `part` follow `bone` rigidly (no deformation), keeping where it is now (or at world `at` metres
    and `rot` degrees, if given). Afterwards `part.location` and `rotation_euler` are NOT world values: a
    bone-parented part is positioned in the bone's own frame, from its TAIL (y along the bone, so a part
    1 m up the world on a bone ending at 1.5 m reads y = -0.5). Reading or setting them gives surprises;
    to move the part in world terms use `place()`, and animate the bone, not the part."""
    if at is not None:
        part.location = at
    if rot is not None:
        part.rotation_euler = tuple(math.radians(v) for v in rot)
    bpy.context.view_layer.update()  # a part made a moment ago has a stale matrix_world until this
    world = part.matrix_world.copy()
    part.parent = arm
    part.parent_type = "BONE"
    part.parent_bone = bone
    bpy.context.view_layer.update()
    part.matrix_world = world
    return part


def place(part, at=None, rot=None):
    """Put an attached (or any parented) part at world `at` metres and `rot` degrees, whatever its parent's
    frame, with the rig in its rest pose. Leave one of them out to keep it."""
    bpy.context.view_layer.update()
    loc, quat, scale = part.matrix_world.decompose()
    if at is not None:
        loc = Vector(at)
    if rot is not None:
        quat = Matrix.LocRotScale(None, Euler(tuple(math.radians(v) for v in rot)), None).to_quaternion()
    part.matrix_world = Matrix.LocRotScale(loc, quat, scale)
    return part


def _bone_target(arm, target, c, field):
    """Point constraint `field` ("target" or "pole") at an object, or at a bone of `arm` given by name."""
    if target is None:
        return
    if isinstance(target, str):
        setattr(c, field if field == "target" else "pole_target", arm)
        setattr(c, "subtarget" if field == "target" else "pole_subtarget", target)
    else:
        setattr(c, field if field == "target" else "pole_target", target)


def ik(arm, bone, target, chain=2, pole=None, pole_angle=None):
    """IK on `bone` reaching for `target` over `chain` bones. `target` and `pole` are objects (foot targets,
    empties) or names of bones of `arm` (a hand reaching for a grip bone on a rifle: `ik(arm, "forearm.L",
    "grip.L", pole="elbow.L")`). The middle joint (elbow, knee) points at `pole`: put it where the joint
    should go, behind and a little out for an elbow, in front for a knee. `pole_angle` (degrees) is worked
    out from the rest pose so that holds whatever the bones' roll; pass a number only to override it. Bake
    before exporting (`anim.bake_clips`)."""
    c = arm.pose.bones[bone].constraints.new("IK")
    _bone_target(arm, target, c, "target")
    c.chain_count = chain
    if pole is not None:
        _bone_target(arm, pole, c, "pole")
        if pole_angle is not None:
            c.pole_angle = math.radians(pole_angle)
        else:
            c.pole_angle = _pole_angle(arm, bone, chain, pole)
            for _ in range(4):  # then measure the solved joint and close the gap
                miss = _pole_miss(arm, bone, chain, pole)
                if abs(miss) < 1e-3:
                    break
                c.pole_angle -= miss
    return c


def _pole_miss(arm, bone, chain, pole):
    """Signed angle (radians) from the pole to where the chain's middle joint is now, around the chain's line."""
    bpy.context.view_layer.update()
    pb = arm.pose.bones[bone]
    base = pb
    for _ in range(chain - 1):
        base = base.parent
    s, e, h = base.head, pb.head, pb.tail  # armature space, as solved
    p = arm.pose.bones[pole].head if isinstance(pole, str) else arm.matrix_world.inverted() @ pole.matrix_world.translation
    axis = (h - s).normalized()
    flat = lambda v: (v - s) - axis * (v - s).dot(axis)
    a, b = flat(p), flat(e)
    if a.length < 1e-6 or b.length < 1e-6:
        return 0.0
    ang = a.angle(b)
    return ang if axis.dot(a.cross(b)) > 0 else -ang


def _pole_angle(arm, bone, chain, pole):
    """The IK pole angle that puts the chain's middle joint on the side of `pole`, from the rest pose. A fixed
    angle only suits one bone roll: -90 is right for rig.biped's legs and points its elbows the opposite way."""
    tip = arm.data.bones[bone]
    base = tip
    for _ in range(chain - 1):
        base = base.parent
    if isinstance(pole, str):
        p = arm.data.bones[pole].head_local
    else:
        bpy.context.view_layer.update()
        p = arm.matrix_world.inverted() @ pole.matrix_world.translation
    along = base.tail_local - base.head_local
    normal = (tip.tail_local - base.head_local).cross(p - base.head_local)
    want = normal.cross(along)
    x = base.matrix_local.to_3x3().col[0]
    angle = x.angle(want)
    return -angle if along.dot(x.cross(want)) > 0 else angle


def stretch(arm, bone, target, volume="NO_VOLUME"):
    """Stretch `bone` along its Y toward bone `target` (Stretch To): a bow string between a limb tip and the
    nock, a rope, a rubber band. Build the string as a thin 1 m part attached to `bone`; it scales to span the
    gap. `anim.bake` / `bake_clips` bake it, so it exports."""
    c = arm.pose.bones[bone].constraints.new("STRETCH_TO")
    c.target, c.subtarget, c.volume = arm, target, volume
    return c


class Legs:
    """IK legs on a biped: an empty foot target and a knee pole per leg, IK on the shins and the feet turned
    like their targets. Key the targets, not the legs: `walk()` a treadmill cycle, `key()` any other foot
    pose (a stance step in a shoot clip). The targets' clips are named `<clip>.<target name>` and
    `anim.bake_clips(arm, clips, helpers=legs.helpers)` bakes them into the rig and removes them."""

    def __init__(self, arm, toe=None, floor=None, pole=1.0, pole_angle=None):
        bones = arm.data.bones
        self.arm = arm
        self.s = bones["thigh.L"].head_local.z / (0.53 * 1.8)  # the legs' size against an adult 1.8 m's, which the numbers are for
        self.floor = -0.014 * self.s if floor is None else floor  # the rest ankle is a hair high: sole on the ground
        self.pole_distance = pole * self.s
        w = arm.matrix_world
        self.foot, self.pole, self.ankle, self.knee, self.rest_q, self.toe = {}, {}, {}, {}, {}, {}
        for side in ("L", "R"):
            shin, foot = bones[f"shin.{side}"], bones[f"foot.{side}"]
            self.ankle[side], self.knee[side] = w @ shin.tail_local, w @ shin.head_local
            self.rest_q[side] = (w @ foot.matrix_local).to_quaternion()
            # ankle to the front of the sole at rest, in world axes: the pitch turns the foot about the ankle
            self.toe[side] = (Vector((0, toe[0] - self.ankle[side].y, toe[1] - self.ankle[side].z)) if toe
                              else w.to_3x3() @ (foot.tail_local - foot.head_local))
            ft = scene.empty(f"foot_target.{side}", at=self.ankle[side] + Vector((0, 0, self.floor)), size=0.06)
            ft.rotation_mode = "QUATERNION"
            ft.rotation_quaternion = self.rest_q[side]  # the foot copies the target's rotation in world space
            pl = scene.empty(f"knee_pole.{side}", at=self._pole_at(side, self.ankle[side], 0.0), size=0.06)
            self.foot[side], self.pole[side] = ft, pl
            for ob in (ft, pl):  # the rest pose is a clip of its own, for every clip that doesn't key the leg
                anim.clip(ob, f"rest.{ob.name}")
                anim.key(ob, "location", {1: tuple(ob.location)})
                if ob is ft:
                    anim.key(ob, "rotation_quaternion", {1: tuple(ob.rotation_quaternion)})
            ik(arm, f"shin.{side}", ft, chain=2, pole=pl, pole_angle=pole_angle)
            arm.pose.bones[f"foot.{side}"].constraints.new("COPY_ROTATION").target = ft
        self.helpers = [self.foot["L"], self.pole["L"], self.foot["R"], self.pole["R"]]

    def _pole_at(self, side, at, yaw):
        """Where the knee pole stands for a foot at ground point `at` turned `yaw` degrees: ahead of the knee, on
        the foot's line, and moving with the foot."""
        rest, knee = self.ankle[side], self.knee[side]
        ahead = Matrix.Rotation(math.radians(yaw), 3, "Z") @ Vector((0, -self.pole_distance, 0))
        return Vector((knee.x + at.x - rest.x, at.y - rest.y, knee.z)) + ahead

    def _clip(self, ob, clip):
        name = f"{clip}.{ob.name}"
        if name in bpy.data.actions:
            return anim.use(ob, name)
        return anim.clip(ob, name)

    def key(self, clip, frame, side, at=None, lift=0.0, yaw=0.0, pitch=0.0):
        """Key foot `side` ("L" or "R") for `clip` at `frame`: the ankle over world ground point `at` (x, y; default
        where it stands at rest), `lift` m above the ground, turned `yaw` degrees about Z (positive
        anticlockwise from above) and `pitch` degrees toe up. The knee pole follows the foot's yaw. Keys of
        different clips don't mix: each clip gets its own action on the target."""
        rest = self.ankle[side]
        at = Vector((rest.x, rest.y)) if at is None else Vector(at[:2])
        ft, pl = self.foot[side], self.pole[side]
        pos = Vector((at.x, at.y, rest.z + self.floor + lift))
        q = Quaternion((0, 0, 1), math.radians(yaw)) @ Quaternion((1, 0, 0), math.radians(-pitch)) @ self.rest_q[side]
        self._clip(ft, clip)
        anim.key(ft, "location", {frame: tuple(pos)})
        anim.key(ft, "rotation_quaternion", {frame: tuple(q)})
        self._clip(pl, clip)
        anim.key(pl, "location", {frame: tuple(self._pole_at(side, at.to_3d(), yaw))})

    def walk(self, clip="walk", frames=24, stride=0.56, lift=0.13, stance=13):
        """Key both feet for a walk in place that loops over `frames` (the left foot lands on frame 1, the
        right half a cycle later). A planted foot travels `stride` m backward at ONE steady speed over `stance`
        of 24 frames, so the character can be moved at exactly `speed` and the feet never slide; the swing
        lifts `lift` m. The same figure at another size scales both. Returns that speed in m/s at the scene's
        frame rate. Key the body (hips bob, chest twist, arms) yourself and make that clip with `anim.clip`."""
        s, reach, lift = self.s, stride * self.s / 2, lift * self.s
        k = frames / 24

        def when(f, delay):  # a frame of the 24-frame table, scaled to `frames`, `delay` frames after the left foot
            return (round((f - 1) * k) + delay) % frames + 1

        touch, liftoff, drag_f, top_f, out_f = 1, 1 + stance, 16, 19, 23
        for side, delay in (("L", 0), ("R", frames // 2)):
            ankle, rest_q, ft = self.ankle[side], self.rest_q[side], self.foot[side]

            def planted(f):
                return -reach + 2 * reach * (f - touch) / stance

            def toe_down(p):  # where the ankle must be (y, z) so the sole's front stays on the planted line at pitch p
                v0 = self.toe[side]
                turned = Quaternion((1, 0, 0), math.radians(-p)) @ v0
                return reach - (turned.y - v0.y), v0.z - turned.z

            drag, out = (reach + 0.03 * s, 0.075 * s), (-reach - 0.025 * s, 0.035 * s)
            top_t = (top_f - drag_f) / (out_f - drag_f)
            top = (drag[0] + (out[0] - drag[0]) * top_t, lift)
            spots = {touch: (-reach, 0.012 * s), 4: (planted(4), 0.0), 12: (planted(12), 0.0),
                     liftoff: toe_down(-22), drag_f: drag, top_f: top, out_f: out}
            how = {touch: "LINEAR", 4: "LINEAR", 12: "LINEAR", liftoff: "BEZIER", drag_f: "BEZIER", top_f: "BEZIER", out_f: "BEZIER"}
            self._clip(ft, clip)
            anim.key(ft, "location", {when(f, delay): (ankle.x, ankle.y + y, ankle.z + self.floor + z) for f, (y, z) in spots.items()},
                     interp={when(f, delay): h for f, h in how.items()})
            pitch = {touch: 14, 4: 0, 12: 0, liftoff: -22, top_f: -10, 22: 4}  # heel strike, flat, heel off, toe down, toe up
            how[22] = "BEZIER"
            anim.key(ft, "rotation_quaternion",
                     {when(f, delay): tuple(Quaternion((1, 0, 0), math.radians(-p)) @ rest_q) for f, p in pitch.items()},
                     interp={when(f, delay): how[f] for f in pitch})
            anim.loop(ft, period=frames)
        fps = bpy.context.scene.render.fps / (bpy.context.scene.render.fps_base or 1)
        return 2 * reach / (stance * k) * fps


def legs(arm, toe=None, floor=None, pole=1.0, pole_angle=None):
    """IK legs with foot targets on a `biped()`: see `Legs`. `toe` is (y, z), the front of the boot's sole at rest
    (default: the foot bone's tail); `floor` m is how far the targets sit below the rest ankle so the sole meets
    z = 0 (default -0.014 for a 1.8 m figure)."""
    return Legs(arm, toe=toe, floor=floor, pole=pole, pole_angle=pole_angle)
