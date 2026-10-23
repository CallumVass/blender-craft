"""Action helpers shared by look.py, inspect.py and export.py (Blender 5 slotted actions).

Blender 5 keeps F-curves in action.layers[].strips[].channelbags[], one channelbag per slot, and an ID
animated by an action also needs the right slot. These helpers hide that.
"""

import re

import bpy
import numpy as np
from mathutils import Vector

# the two-letter prefix of a slot identifier ("OBCube") -> bpy.data collection holding that kind of ID
ID_COLLECTIONS = {"OB": "objects", "KE": "shape_keys", "CA": "cameras", "LA": "lights", "MA": "materials",
                  "WO": "worlds", "ME": "meshes", "CU": "curves", "AR": "armatures"}


def fcurves_of(action):
    """Every F-curve of an action, across all slots."""
    out = []
    for layer in action.layers:
        for strip in layer.strips:
            for cb in getattr(strip, "channelbags", []):
                out.extend(cb.fcurves)
    return out


def animatable_ids(skip=lambda ob: False):
    """Objects and shape-key blocks: what the actions we deal with can animate."""
    return [ob for ob in bpy.data.objects if not skip(ob)] + list(bpy.data.shape_keys)


def action_targets(action, skip=lambda ob: False):
    """[(id, slot)] that this action animates: its current users, else the ID a slot is named after,
    else (for bone-path actions) any armature that has those bones, else any object with animation data."""
    found = []
    for idb in animatable_ids(skip):
        ad = idb.animation_data
        if ad and ad.action == action:
            found.append((idb, ad.action_slot))
    if found:
        return found
    for slot in action.slots:
        coll = ID_COLLECTIONS.get(slot.identifier[:2])
        idb = getattr(bpy.data, coll).get(slot.identifier[2:]) if coll else None
        if idb is not None:
            found.append((idb, slot))
    if found:
        return found
    bones = {fc.data_path.split('"')[1] for fc in fcurves_of(action) if fc.data_path.startswith("pose.bones[")}
    slot = action.slots[0] if len(action.slots) else None
    if bones:
        return [(ob, slot) for ob in bpy.data.objects
                if ob.type == "ARMATURE" and bones <= {b.name for b in ob.pose.bones}]
    return [(ob, slot) for ob in bpy.data.objects if ob.animation_data and not skip(ob)]


class ActionPreview:
    """Assign an action (with the right slot) to its owners, NLA off, and put everything back afterwards."""

    def __init__(self, action, skip=lambda ob: False):
        self.action = action
        self.targets = action_targets(action, skip)
        self.saved = []

    def __enter__(self):
        for idb, slot in self.targets:
            ad = idb.animation_data or idb.animation_data_create()
            self.saved.append((idb, ad.action, ad.action_slot, ad.use_nla))
            ad.use_nla = False  # an NLA stack would be added on top of the action being previewed
            ad.action = self.action
            if slot is not None:
                try:
                    ad.action_slot = slot
                except (TypeError, RuntimeError):
                    pass
        bpy.context.view_layer.update()
        return self

    def __exit__(self, *exc):
        for idb, act, slot, nla in self.saved:
            ad = idb.animation_data
            ad.action = act
            if act is not None and slot is not None:
                ad.action_slot = slot
            ad.use_nla = nla
        bpy.context.view_layer.update()


# ---------------------------------------------------------------- channels, curves and tracked points

VECTOR_PROPS = {"location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale",
                "delta_location", "delta_rotation_euler", "delta_scale", "color"}
ROTATION_PROPS = {"rotation_euler", "delta_rotation_euler"}
BONE_PATH = re.compile(r'^pose\.bones\["(.+?)"\]\.(.+)$')
TRAIL_BONES = re.compile(r"hand|foot|head|tail|toe|tip", re.I)
FOOT_BONES = re.compile(r"foot|toe", re.I)


def channels(action):
    """[(slot, fcurve)] across all slots, in the action's own order."""
    out = []
    for layer in action.layers:
        for strip in layer.strips:
            for cb in getattr(strip, "channelbags", []):
                out.extend((cb.slot, fc) for fc in cb.fcurves)
    return out


def split_path(data_path):
    """('thigh.L', 'rotation_euler') for a pose-bone path, (None, path) for anything else."""
    m = BONE_PATH.match(data_path)
    return (m.group(1), m.group(2)) if m else (None, data_path)


def channel_label(fc, siblings, owner=None):
    """thigh.L.rotation_euler[0]; plain 'location[2]' for object channels; `owner` prefixes when the action
    animates several IDs. The [i] is dropped for single properties (a shape key's value)."""
    bone, prop = split_path(fc.data_path)
    multi = prop.split(".")[-1] in VECTOR_PROPS or sum(1 for o in siblings if o.data_path == fc.data_path) > 1
    text = (f"{bone}." if bone else "") + prop + (f"[{fc.array_index}]" if multi else "")
    return f"{owner}:{text}" if owner else text


def display_unit(data_path):
    """(multiplier, unit tag) that makes a channel's numbers readable: degrees, centimetres, else raw."""
    prop = split_path(data_path)[1].split(".")[-1]
    if prop in ROTATION_PROPS:
        return 180.0 / np.pi, "DEG"
    if prop in ("location", "delta_location"):
        return 100.0, "CM"
    return 1.0, ""


QUAT_PROPS = {"rotation_quaternion", "delta_rotation_quaternion", "rotation_axis_angle"}


def quat_key(slot, fc):
    """(slot id, bone, property) when `fc` is a component of a quaternion or axis-angle rotation, else None."""
    bone, prop = split_path(fc.data_path)
    if prop.split(".")[-1] not in QUAT_PROPS:
        return None
    return (slot.identifier if slot is not None else "", bone, prop)


def degrees_from_first(curves, frames):
    """A quaternion (or axis-angle) rotation as one number per frame: degrees away from its first frame.
    `curves` is {component index: fcurve}; components not keyed keep their default (w=1, others 0)."""
    frames = np.asarray(frames, np.float64)
    axis_angle = any(split_path(fc.data_path)[1].endswith("axis_angle") for fc in curves.values())
    comp = np.zeros((len(frames), 4))
    if axis_angle:
        comp[:, 2] = 1.0  # default axis Y, angle 0
    else:
        comp[:, 0] = 1.0
    for i, fc in curves.items():
        comp[:, i] = eval_curve(fc, frames)
    if axis_angle:
        ax = comp[:, 1:] / np.maximum(np.linalg.norm(comp[:, 1:], axis=1, keepdims=True), 1e-9)
        q = np.concatenate([np.cos(comp[:, :1] / 2), np.sin(comp[:, :1] / 2) * ax], axis=1)
    else:
        q = comp / np.maximum(np.linalg.norm(comp, axis=1, keepdims=True), 1e-9)
    d = np.clip(np.abs((q * q[0]).sum(1)), 0, 1)
    return np.degrees(2 * np.arccos(d))


def has_cycles(action):
    return any(m.type == "CYCLES" for _, fc in channels(action) for m in fc.modifiers)


def eval_curve(fc, frames):
    """The F-curve's value at each frame, modifiers included (Cycles, Noise...)."""
    return np.array([fc.evaluate(float(f)) for f in frames], np.float64)


def stepped_frames(action):
    """Frames covered by a CONSTANT-interpolated segment (the frame a held pose changes on included): a
    jump there is the animator's choice."""
    out = set()
    for _, fc in channels(action):
        kps = sorted(fc.keyframe_points, key=lambda k: k.co.x)
        for a, b in zip(kps[:-1], kps[1:]):
            if a.interpolation == "CONSTANT":
                out.update(range(int(round(a.co.x)), int(round(b.co.x))))
    return out


class Track:
    """A point on an animated thing whose world position we follow: an object's origin, a point rigidly
    attached to an object (its 'tip': the far corner of its own and its children's bounds), or a bone's tail."""

    def __init__(self, label, ob, bone=None, local=None, kind="origin"):
        self.label, self.ob, self.bone, self.local, self.kind = label, ob, bone, local, kind

    def world(self, dg):
        ev = self.ob.evaluated_get(dg)
        if self.bone is not None:
            return ev.matrix_world @ ev.pose.bones[self.bone].tail
        if self.local is not None:
            return ev.matrix_world @ self.local
        return ev.matrix_world.translation.copy()


def tip_local(ob):
    """The point (in `ob`'s local space) of the bounds of `ob` and its descendants farthest from its origin,
    or None when nothing is out there: lets a pivot that only rotates still show motion."""
    origin = ob.matrix_world.translation
    best, far = None, 0.01
    for o in [ob] + list(ob.children_recursive):
        if o.get("_look"):
            continue
        if o.type == "EMPTY":
            corners = [Vector((0, 0, 0))]
        elif o.type in ("MESH", "CURVE", "SURFACE", "META", "FONT"):
            corners = [Vector(c) for c in o.bound_box]
        else:
            continue
        for c in corners:
            w = o.matrix_world @ c
            d = (w - origin).length
            if d > far:
                best, far = w, d
    return ob.matrix_world.inverted_safe() @ best if best is not None else None


def candidate_tracks(action, targets):
    """Every point worth following for what `action` animates: [Track]. Armatures give all their bone
    tails (plus the object origin when the object itself is keyed); other objects give their origin and,
    when they have geometry or children, a tip."""
    tracks = []
    objects = [i for i, _ in targets if isinstance(i, bpy.types.Object)]
    solo = len({o.name for o in objects}) == 1
    object_level = any(split_path(fc.data_path)[0] is None for _, fc in channels(action))
    for ob in objects:
        if ob.type == "ARMATURE":
            if object_level:
                tracks.append(Track(ob.name, ob))
            for pb in ob.pose.bones:
                tracks.append(Track(pb.name if solo else f"{ob.name}:{pb.name}", ob, bone=pb.name, kind="tail"))
        else:
            tracks.append(Track(ob.name, ob))
            tip = tip_local(ob)
            if tip is not None:
                tracks.append(Track(ob.name + ">tip", ob, local=tip, kind="tip"))
    return tracks


def sample_tracks(tracks, frames):
    """World positions, array [frame, track, xyz], posing the scene at each frame (restored afterwards)."""
    sc = bpy.context.scene
    keep = sc.frame_current
    out = np.zeros((len(frames), len(tracks), 3), np.float64)
    try:
        for i, f in enumerate(frames):
            sc.frame_set(int(f))
            dg = bpy.context.evaluated_depsgraph_get()
            for j, t in enumerate(tracks):
                out[i, j] = t.world(dg)
    finally:
        sc.frame_set(keep)
    return out


def path_lengths(pos):
    """Distance each track travels over the sampled frames, [track]."""
    if len(pos) < 2:
        return np.zeros(pos.shape[1])
    return np.linalg.norm(np.diff(pos, axis=0), axis=2).sum(0)


def is_foot(track):
    """Foot/toe bone tails, and objects carrying a custom property `contact`: the things that plant."""
    if track.bone is not None:
        return bool(FOOT_BONES.search(track.bone))
    return track.kind == "origin" and "contact" in track.ob.keys()
