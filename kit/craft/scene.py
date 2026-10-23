"""The scene: a clean start, collections, linking, and a camera aimed at a point."""

import math

import bpy
from mathutils import Vector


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
    """World-space (min, max) corners of the evaluated meshes in `objects` (every visible mesh by default),
    so modifiers and armature poses count."""
    deps = bpy.context.evaluated_depsgraph_get()
    objects = objects or [o for o in bpy.context.scene.objects if o.type in ("MESH", "CURVE", "FONT")
                          and o.visible_get()]
    lo = Vector((math.inf,) * 3)
    hi = Vector((-math.inf,) * 3)
    for obj in objects:
        ev = obj.evaluated_get(deps)
        for corner in ev.bound_box:
            p = ev.matrix_world @ Vector(corner)
            lo = Vector(map(min, lo, p))
            hi = Vector(map(max, hi, p))
    return lo, hi
