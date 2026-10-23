"""Animation from code on Blender 5's layered actions: named clips, keys with easing, loops, noise.

A clip is an Action. Each object (or armature) can own several clips: `clip(obj, "walk")` makes and
assigns a new one, and later keys on that object go into it. Clips keep a fake user so they survive
being unassigned, and glTF/FBX exports list each one as its own animation.

Blender 5 removed Action.fcurves; `fcurves()` here reads the channelbag of the object's slot.
"""

import math

import bpy
from bpy_extras import anim_utils

ROTATIONS = ("rotation_euler", "rotation")


def clip(obj, name, start=1, end=None, loop=False):
    """Make a new action `name`, assign it to `obj`, and return it. `end` fixes the clip's frame range
    (exporters and look use it); `loop` marks it cyclic so the range wraps."""
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    ad = obj.animation_data or obj.animation_data_create()
    ad.action = act
    if end is not None:
        act.use_frame_range = True
        act.frame_start, act.frame_end = start, end
        act.use_cyclic = loop
    return act


def use(obj, action):
    """Assign an existing clip (an Action or its name) to `obj`, with the slot made for it."""
    act = bpy.data.actions[action] if isinstance(action, str) else action
    ad = obj.animation_data or obj.animation_data_create()
    ad.action = act
    slot = anim_utils.action_get_first_suitable_slot(act, obj.id_type) if act.slots else None
    if slot is not None:
        ad.action_slot = slot
    return act


def fcurves(obj):
    """The F-curves of `obj`'s current clip (empty when it has none)."""
    ad = obj.animation_data
    if not ad or not ad.action or not ad.action_slot:
        return []
    bag = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
    return list(bag.fcurves) if bag else []


def _owner(target):
    """Pose bones key on their armature object; everything else keys on itself."""
    return target.id_data if isinstance(target, bpy.types.PoseBone) else target


def key(target, path, keys, interp="BEZIER", easing="AUTO", degrees=True):
    """Key `path` on `target` (an object or pose bone) at each {frame: value}.

    Rotations are in degrees by default (`degrees=False` for radians); a pose bone keyed on rotation
    is switched to XYZ Euler first, which is what people expect to write.
    Interpolation: BEZIER (smooth, the default), LINEAR, CONSTANT (held poses, stop-motion) or a
    named ease: SINE, QUAD, CUBIC, QUART, QUINT, EXPO, CIRC, BACK (overshoot), BOUNCE, ELASTIC, with
    `easing` EASE_IN, EASE_OUT, EASE_IN_OUT or AUTO.
    """
    if path == "rotation":
        path = "rotation_euler"
    if path == "rotation_euler" and getattr(target, "rotation_mode", "XYZ") in ("QUATERNION", "AXIS_ANGLE"):
        target.rotation_mode = "XYZ"
    for frame in sorted(keys):
        value = keys[frame]
        if path == "rotation_euler" and degrees:
            value = tuple(math.radians(v) for v in value)
        setattr(target, path, value)
        target.keyframe_insert(path, frame=frame)
    _set_interp(target, path, set(keys), interp, easing)
    return target


def _set_interp(target, path, frames, interp, easing):
    owner = _owner(target)
    full = target.path_from_id(path) if isinstance(target, bpy.types.PoseBone) else path
    for fc in fcurves(owner):
        if fc.data_path != full:
            continue
        for kp in fc.keyframe_points:
            if round(kp.co.x) in frames:
                kp.interpolation = interp
                kp.easing = easing
        fc.update()


def pose(target, frame, interp="BEZIER", easing="AUTO", **paths):
    """Key several properties at one frame: pose(obj, 12, location=(0, 0, 1), rotation=(0, 0, 45))."""
    for path, value in paths.items():
        key(target, path, {frame: value}, interp, easing)
    return target


def ease(obj, interp="BEZIER", easing="AUTO", handles="AUTO_CLAMPED"):
    """Set interpolation (and Bezier handle type) on every key of `obj`'s current clip."""
    for fc in fcurves(obj):
        for kp in fc.keyframe_points:
            kp.interpolation = interp
            kp.easing = easing
            kp.handle_left_type = kp.handle_right_type = handles
        fc.update()
    return obj


def loop(obj, period=None):
    """Make `obj`'s current clip loop seamlessly: each curve gets its first key copied one `period`
    later (default: the clip's frame range) and a Cycles modifier, so playback and exports wrap
    without a hitch. Key the cycle once, from the first frame up to the frame before it repeats."""
    act = obj.animation_data.action
    start, end = act.frame_range
    if period is not None:
        end = start + period
    for fc in fcurves(obj):
        first = fc.keyframe_points[0]
        # Each curve repeats over the same period from its own first key, so offset keys (follow-through)
        # stay offset across the seam.
        seam = first.co.x + (end - start)
        if abs(fc.keyframe_points[-1].co.x - seam) > 1e-3:
            kp = fc.keyframe_points.insert(seam, first.co.y)
            kp.interpolation = first.interpolation
            kp.easing = first.easing
        if not any(m.type == "CYCLES" for m in fc.modifiers):
            fc.modifiers.new("CYCLES")
        fc.update()
    act.use_frame_range = True
    act.frame_start, act.frame_end = start, end - 1  # the last key equals the first: don't show it twice
    act.use_cyclic = True
    return act


def wobble(target, path, index=-1, strength=0.05, scale=12.0, phase=0.0):
    """Add procedural noise to a keyed curve: breathing, hovering, flicker, handheld camera.
    `scale` is frames per wiggle; `strength` in the property's units (radians for rotation)."""
    owner = _owner(target)
    full = target.path_from_id(path) if isinstance(target, bpy.types.PoseBone) else path
    hit = False
    for fc in fcurves(owner):
        if fc.data_path == full and (index < 0 or fc.array_index == index):
            m = fc.modifiers.new("NOISE")
            m.strength = strength * 2
            m.scale = scale
            m.phase = phase + fc.array_index * 7.3
            hit = True
    if not hit:
        raise ValueError(f"no keys on {full}: key it once before adding wobble")
    return target


def bake(objects, start, end, name=None):
    """Bake constraints, drivers and IK on `objects` into plain keys (exports and game engines only see
    keys). Returns the baked actions."""
    sc = bpy.context.scene
    opts = anim_utils.BakeOptions(only_selected=False, do_pose=True, do_object=True, do_visual_keying=True,
                                  do_constraint_clear=True, do_parents_clear=False, do_clean=True,
                                  do_location=True, do_rotation=True, do_scale=True, do_bbone=False,
                                  do_custom_props=False)
    out = []
    for obj in objects:
        act = anim_utils.bake_action(obj, action=None, frames=range(start, end + 1), bake_options=opts)
        if act:
            if name:
                act.name = name
            act.use_fake_user = True
            out.append(act)
    sc.frame_set(start)
    return out
