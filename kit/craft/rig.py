"""Armatures from code: a bone list, a biped template, skinning, rigid parts and IK.

Two ways to make a model move with bones:
- `skin()`: one deforming mesh, weighted automatically (characters, creatures, cloth, tails).
- `attach()`: separate rigid parts that each follow one bone (robots, armour, toys, low-poly units,
  anything mechanical). Simpler and never deforms badly; use it whenever the design allows.

Props (a bow, a rifle, a lantern) get bones of their own: `biped(extra=...)` bones that point +Y with their head
at the pivot and a parent that is never posed (`root`) have the world's axes, so their keys are world metres and
degrees. `ik()` and `stretch()` take bone names, `legs()` sets up IK legs with foot targets, and
`anim.bake_clips()` turns it all into plain keys.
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


def biped(name="Rig", height=1.8, at=(0, 0, 0), coll=None, extra=()):
    """A humanoid skeleton `height` tall, standing on z=0 and facing -Y, with .L/.R names (so
    Blender's mirror tools and most retargeters understand it). `extra` bones, in the same tuple format as
    `armature()`, are added after the standard ones and may name them as parents (a weapon bone under
    "chest", IK pole bones, a muzzle flash).

    Frames for keys: `hips`, `spine`, `chest`, `neck` and `head` point up, so their local Y is world up (a
    `location` of (0, z, 0) on `hips` is a vertical bob; only `hips` takes `location`, the others are connected
    to their parent) and local X is the model's left (+X, `rotation` X leans forward). An extra bone keys in its
    own rest axes, whatever its parent's (`axes()` prints them), carried along by the parent's pose: under a
    `chest` that is turned, its `location` and `rotation` turn with it. Parented to `root` (never posed), its
    axes are the world's."""
    h = height
    hip, chest, neck, head = h * 0.53, h * 0.72, h * 0.83, h * 0.88
    sh, el, wr = h * 0.82, h * 0.63, h * 0.47
    bones = [
        ("root", (0, 0, 0), (0, 0.25 * h / 1.8, 0), None, False),
        ("hips", (0, 0, hip), (0, 0, hip + h * 0.08), "root"),
        ("spine", (0, 0, hip + h * 0.08), (0, 0, chest), "hips"),
        ("chest", (0, 0, chest), (0, 0, neck), "spine"),
        ("neck", (0, 0, neck), (0, 0, head), "chest"),
        ("head", (0, 0, head), (0, 0, h), "neck"),
    ]
    for side, s in (("L", 1), ("R", -1)):
        bones += [
            (f"shoulder.{side}", (s * h * 0.02, 0, sh), (s * h * 0.1, 0, sh), "chest"),
            (f"upper_arm.{side}", (s * h * 0.1, 0, sh), (s * h * 0.12, 0.01, el), f"shoulder.{side}"),
            (f"forearm.{side}", (s * h * 0.12, 0.01, el), (s * h * 0.13, -0.01, wr), f"upper_arm.{side}"),
            (f"hand.{side}", (s * h * 0.13, -0.01, wr), (s * h * 0.135, -0.02, wr - h * 0.09), f"forearm.{side}"),
            (f"thigh.{side}", (s * h * 0.06, 0, hip), (s * h * 0.065, -0.01, h * 0.28), "hips"),
            (f"shin.{side}", (s * h * 0.065, -0.01, h * 0.28), (s * h * 0.065, 0.02, h * 0.05), f"thigh.{side}"),
            (f"foot.{side}", (s * h * 0.065, 0.02, h * 0.05), (s * h * 0.065, -h * 0.08, h * 0.015), f"shin.{side}"),
        ]
    return armature(name, bones + list(extra), at=at, coll=coll)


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


def ik(arm, bone, target, chain=2, pole=None, pole_angle=-90):
    """IK on `bone` reaching for `target` over `chain` bones. `target` and `pole` are objects (foot targets,
    empties) or names of bones of `arm` (a hand reaching for a grip bone on a rifle: `ik(arm, "forearm.L",
    "grip.L", pole="elbow.L")`). Bake before exporting (`anim.bake_clips`)."""
    c = arm.pose.bones[bone].constraints.new("IK")
    _bone_target(arm, target, c, "target")
    c.chain_count = chain
    if pole is not None:
        _bone_target(arm, pole, c, "pole")
        c.pole_angle = math.radians(pole_angle)
    return c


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

    def __init__(self, arm, toe=None, floor=None, pole=1.0, pole_angle=-90):
        bones = arm.data.bones
        self.arm = arm
        self.s = bones["head"].tail_local.z / 1.8  # the figure's size against the 1.8 m the numbers are for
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


def legs(arm, toe=None, floor=None, pole=1.0, pole_angle=-90):
    """IK legs with foot targets on a `biped()`: see `Legs`. `toe` is (y, z), the front of the boot's sole at rest
    (default: the foot bone's tail); `floor` m is how far the targets sit below the rest ankle so the sole meets
    z = 0 (default -0.014 for a 1.8 m figure)."""
    return Legs(arm, toe=toe, floor=floor, pole=pole, pole_angle=pole_angle)
