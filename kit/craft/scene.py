"""The scene: a clean start, collections, linking, turning the finished model, and a camera aimed at a point."""

import math

import bpy
import numpy as np
from bpy_extras import anim_utils
from mathutils import Matrix, Quaternion, Vector

GEOM = {"MESH", "CURVE", "SURFACE", "META", "FONT"}


def reset(fps=24, frames=(1, 48), name="craft"):
    """An empty scene in metres at `fps`: no cube, no light, no camera. Start every build script with it,
    so running the script twice gives the same file.

    Headless, it starts from an empty file. In an open Blender (the Blender MCP), it never touches the
    person's work: it replaces only its own scene `name` and switches the window to it.
    """
    if bpy.app.background:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc = bpy.context.scene
    else:
        old = bpy.data.scenes.get(name)
        if old is not None:
            for obj in list(old.collection.all_objects):
                if len(obj.users_scene) <= 1:
                    bpy.data.objects.remove(obj)
            for coll in list(old.collection.children_recursive):
                bpy.data.collections.remove(coll)
        sc = bpy.data.scenes.new(name + "_new")
        bpy.context.window.scene = sc
        if old is not None:
            bpy.data.scenes.remove(old)
        sc.name = name
    sc.unit_settings.system = "METRIC"
    sc.unit_settings.scale_length = 1.0
    sc.render.fps = fps
    sc.frame_start, sc.frame_end = frames
    sc.frame_set(frames[0])
    return sc


def collection(name, parent=None):
    """The collection called `name`, made and linked under `parent` (the scene's) if it isn't there."""
    coll = bpy.data.collections.get(name)
    if coll is None:
        coll = bpy.data.collections.new(name)
        (parent or bpy.context.scene.collection).children.link(coll)
    return coll


def link(obj, coll=None):
    """Put `obj` in `coll` (the scene's root collection by default), once."""
    coll = coll or bpy.context.scene.collection
    if obj.name not in coll.objects:
        coll.objects.link(obj)
    return obj


def empty(name, at=(0, 0, 0), coll=None, size=0.25):
    """A plain axes empty: a pivot to parent parts to, or a target to aim at."""
    obj = bpy.data.objects.new(name, None)
    obj.empty_display_size = size
    obj.location = at
    return link(obj, coll)


def parent(child, par, keep_world=True):
    """Parent `child` to `par` without moving it on screen."""
    bpy.context.view_layer.update()  # objects made a moment ago have a stale matrix_world until this
    world = child.matrix_world.copy()
    child.parent = par
    if keep_world:
        child.matrix_parent_inverse = par.matrix_world.inverted()
        child.matrix_world = world
    return child


def turn(degrees, objects=None):
    """Turn the finished model `degrees` about Z around the origin (positive: anticlockwise seen from above),
    for "the interesting face ended up on the shaded side". Call it last. Every root object (not lights or
    cameras) turns with its children, so armatures, bone-parented parts and skinned meshes follow, and so
    do keys on the roots' own location and rotation (foot targets, empties). Pose bones are relative to
    their armature and need nothing. `objects` limits it to those roots."""
    rot = Matrix.Rotation(math.radians(degrees), 4, "Z")
    roots = objects or [o for o in bpy.context.scene.objects if o.parent is None and o.type not in ("LIGHT", "CAMERA")]
    bpy.context.view_layer.update()
    for obj in roots:
        for act in bpy.data.actions:
            for slot in act.slots:
                if slot.identifier == "OB" + obj.name:
                    bag = anim_utils.action_get_channelbag_for_slot(act, slot)
                    _turn_keys(obj, list(bag.fcurves) if bag else [], rot, math.radians(degrees))
    for obj in roots:
        obj.matrix_world = rot @ obj.matrix_world
    bpy.context.view_layer.update()
    return roots


def _turn_keys(obj, curves, rot, angle):
    """Turn the keyed location and rotation of root `obj` (its keys in `curves`) about Z by `angle`."""
    by = {}
    for fc in curves:
        by.setdefault(fc.data_path, {})[fc.array_index] = fc
    if "rotation_euler" in by and obj.rotation_mode != "XYZ":
        raise ValueError(f"{obj.name} keys rotation_euler in {obj.rotation_mode} order: turn() handles XYZ or quaternions")
    c, s = math.cos(angle), math.sin(angle)
    if 0 in by.get("location", {}) and 1 in by["location"]:
        fx, fy = by["location"][0], by["location"][1]
        for kx, ky in zip(fx.keyframe_points, fy.keyframe_points):
            for px, py in ((kx.co, ky.co), (kx.handle_left, ky.handle_left), (kx.handle_right, ky.handle_right)):
                px.y, py.y = c * px.y - s * py.y, s * px.y + c * py.y
    elif "location" in by:
        raise ValueError(f"{obj.name} keys only one of location x and y: turn() needs both to move it round the origin")
    if 2 in by.get("rotation_euler", {}):
        for kp in by["rotation_euler"][2].keyframe_points:
            kp.co.y += angle
            kp.handle_left.y += angle
            kp.handle_right.y += angle
    if len(by.get("rotation_quaternion", {})) == 4:
        q = Quaternion((0, 0, 1), angle)
        for kps in zip(*(by["rotation_quaternion"][i].keyframe_points for i in range(4))):
            turned = q @ Quaternion([kp.co.y for kp in kps])
            for kp, v in zip(kps, turned):
                kp.handle_left.y += v - kp.co.y
                kp.handle_right.y += v - kp.co.y
                kp.co.y = v
    for fc in curves:
        fc.update()


def aim(obj, target):
    """Turn a camera or light so it looks at `target` (a point), with +Z kept up."""
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return obj


def camera(name="Camera", at=(4, -6, 3), target=(0, 0, 0.8), lens=50, coll=None):
    """A camera at `at` looking at `target`, made the scene camera."""
    cam = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    cam.data.lens = lens
    cam.data.clip_start = 0.01
    cam.data.clip_end = 1000
    cam.location = at
    aim(cam, target)
    link(cam, coll)
    bpy.context.scene.camera = cam
    return cam


def orbit_point(target, distance, azimuth, elevation):
    """The point `distance` from `target` at `azimuth` degrees round +Z (0 = in front, on -Y; 90 = on +X)
    and `elevation` degrees up."""
    az, el = math.radians(azimuth), math.radians(elevation)
    t = Vector(target)
    return t + Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el))) * distance


def bounds(objects=None):
    """World-space (min, max) corners of the evaluated meshes in `objects` (every visible mesh that renders
    by default), so modifiers and armature poses count. Boxes of each object's own axes, so rotated parts
    read a little larger than they are; `points()` is exact."""
    deps = bpy.context.evaluated_depsgraph_get()
    objects = objects or [o for o in bpy.context.scene.objects if o.type in ("MESH", "CURVE", "FONT")
                          and o.visible_get() and not o.hide_render]
    lo = Vector((math.inf,) * 3)
    hi = Vector((-math.inf,) * 3)
    for obj in objects:
        ev = obj.evaluated_get(deps)
        for corner in ev.bound_box:
            p = ev.matrix_world @ Vector(corner)
            lo = Vector(map(min, lo, p))
            hi = Vector(map(max, hi, p))
    return lo, hi


def points(skip=None, cap=6000):
    """World-space vertices (N x 3 numpy) of every mesh, curve and text object that renders, as the
    depsgraph evaluates it right now (modifiers and armature poses count), thinned to about `cap` per
    object with the extremes kept. `skip(object)` leaves an object out. Exact where `bounds()` is a box."""
    chunks = []
    for inst in bpy.context.evaluated_depsgraph_get().object_instances:
        ob = inst.object
        orig = ob.original
        if ob.type not in GEOM or orig.hide_render or (skip is not None and skip(orig)):
            continue
        me = ob.to_mesh()
        if me is not None and len(me.vertices):
            co = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            if len(co) > cap:
                extra = np.stack([co.min(0), co.max(0)])
                co = np.concatenate([co[::len(co) // cap + 1], extra])
            m = np.array(inst.matrix_world)
            chunks.append(co @ m[:3, :3].T + m[:3, 3])
        ob.to_mesh_clear()
    return np.concatenate(chunks) if chunks else np.zeros((0, 3), np.float32)


def fit_view(pts, azimuth, elevation, lens=50.0, sensor=36.0, aspect=4 / 3, fill=0.8):
    """Where to put a camera so `pts` (N x 3) fill `fill` of the frame from `azimuth`/`elevation` (as in
    orbit_point), centred. Returns (target, distance): aim at `target` from `distance` away. `lens` and
    `sensor` (horizontal, mm) as on the camera; `aspect` is width / height. The frame is fitted on the
    projected points, so perspective counts."""
    a, e = math.radians(azimuth), math.radians(elevation)
    d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))  # target -> camera
    fwd = -d
    right = fwd.cross(Vector((0, 0, 1))).normalized()
    up = right.cross(fwd).normalized()
    P = np.asarray(pts, np.float64)
    dn, rn, un = np.array(d), np.array(right), np.array(up)
    kx = 2 * lens / sensor
    ky = kx * aspect
    target = (P.min(0) + P.max(0)) / 2
    for _ in range(5):  # re-centre on the projected extent a few times: it moves as the distance does
        rel = P - target
        x, y, dz = rel @ rn, rel @ un, rel @ dn
        D = max((kx * np.abs(x) / fill + dz).max(), (ky * np.abs(y) / fill + dz).max(), 1e-3)
        depth = D - dz
        nx, ny = kx * x / depth, ky * y / depth
        target = target + rn * (nx.max() + nx.min()) / 2 * D / kx + un * (ny.max() + ny.min()) / 2 * D / ky
    return Vector(target), float(D)
