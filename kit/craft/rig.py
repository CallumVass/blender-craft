"""Armatures from code: a bone list, a biped template, skinning, rigid parts and IK.

Two ways to make a model move with bones:
- `skin()`: one deforming mesh, weighted automatically (characters, creatures, cloth, tails).
- `attach()`: separate rigid parts that each follow one bone (robots, armour, toys, low-poly units,
  anything mechanical). Simpler and never deforms badly; use it whenever the design allows.
"""

import math

import bpy
from mathutils import Vector

from . import scene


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
    "chest", IK pole bones, a muzzle flash)."""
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


def attach(part, arm, bone):
    """Make `part` follow `bone` rigidly (no deformation), keeping where it is now."""
    bpy.context.view_layer.update()  # a part made a moment ago has a stale matrix_world until this
    world = part.matrix_world.copy()
    part.parent = arm
    part.parent_type = "BONE"
    part.parent_bone = bone
    bpy.context.view_layer.update()
    part.matrix_world = world
    return part


def ik(arm, bone, target, chain=2, pole=None, pole_angle=-90):
    """IK on `bone` reaching for `target` (an object), over `chain` bones. Bake before exporting."""
    c = arm.pose.bones[bone].constraints.new("IK")
    c.target = target
    c.chain_count = chain
    if pole is not None:
        c.pole_target = pole
        c.pole_angle = math.radians(pole_angle)
    return c
