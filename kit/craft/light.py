"""Light and world: a studio rig sized to the subject, a sun and sky, HDRIs, and a ground to sit on.

Lighting does more for "good looking" than any modelling detail. Defaults: a big soft key from the
front-left above, a dimmer fill from the right, a rim from behind to separate the silhouette, and a
world that isn't black (black worlds give dead, inky shadows).
"""

import math

import bpy
from mathutils import Vector

from . import mat, scene


def _area(name, energy, size, color, at, target, coll):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = energy
    data.shape = "DISK"
    data.size = size
    data.color = color
    obj = bpy.data.objects.new(name, data)
    obj.location = at
    scene.aim(obj, target)
    return scene.link(obj, coll)


def studio(target=(0, 0, 0.5), radius=1.0, key=1.0, warm=True, coll=None):
    """Three-point lighting scaled to a subject of `radius` metres centred on `target`.

    `key` scales all three. Energies follow the inverse square law, so a subject twice the size gets
    four times the watts and looks the same.
    """
    t = Vector(target)
    d = radius * 4.0
    w = key * 220 * radius * radius
    key_col = (1.0, 0.93, 0.85) if warm else (1, 1, 1)
    fill_col = (0.85, 0.9, 1.0) if warm else (1, 1, 1)
    lights = [
        _area("Key", w, radius * 2.5, key_col, scene.orbit_point(t, d, -40, 40), t, coll),
        _area("Fill", w * 0.35, radius * 3.5, fill_col, scene.orbit_point(t, d, 60, 30), t, coll),
        _area("Rim", w * 0.8, radius * 1.5, (1, 1, 1), scene.orbit_point(t, d, 160, 35), t, coll),
    ]
    # Only the key casts shadows. The fill just lifts the shadow side and the rim just edges the
    # silhouette; shadows of their own read as stray dark blobs (and the rim's shows an EEVEE artefact
    # on large grounds even with nothing to shadow).
    lights[1].data.use_shadow = False
    lights[2].data.use_shadow = False
    return lights


def sun(energy=3.0, elevation=45, azimuth=-35, color=(1.0, 0.95, 0.88), softness=2.0, coll=None):
    """A sun: outdoor scenes and anything that needs one crisp shadow direction. `azimuth` as in
    scene.orbit_point (0 = from the front)."""
    data = bpy.data.lights.new("Sun", "SUN")
    data.energy = energy
    data.color = color
    data.angle = math.radians(softness)
    obj = bpy.data.objects.new("Sun", data)
    src = scene.orbit_point((0, 0, 0), 10, azimuth, elevation)
    obj.location = src
    scene.aim(obj, (0, 0, 0))
    return scene.link(obj, coll)


def _world(name="World"):
    w = bpy.data.worlds.get(name) or bpy.data.worlds.new(name)
    bpy.context.scene.world = w
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (400, 0)
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.location = (200, 0)
    nt.links.new(bg.outputs[0], out.inputs[0])
    return w, bg


def world_color(color=(0.05, 0.055, 0.065), strength=1.0):
    """A plain world: a little ambient light so shadows aren't black."""
    w, bg = _world()
    bg.inputs["Color"].default_value = (*mat._color(color), 1)
    bg.inputs["Strength"].default_value = strength
    return w


def gradient_world(top=(0.32, 0.36, 0.42), bottom=(0.06, 0.06, 0.07), strength=1.0):
    """A soft studio sweep: lighter above, darker below, for neutral product-shot reflections."""
    w, bg = _world()
    nt = w.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-600, 0)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-400, 0)
    nt.links.new(tc.outputs["Generated"], sep.inputs[0])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-200, 0)
    ramp.color_ramp.elements[0].position = 0.45
    ramp.color_ramp.elements[0].color = (*mat._color(bottom), 1)
    ramp.color_ramp.elements[1].position = 0.65
    ramp.color_ramp.elements[1].color = (*mat._color(top), 1)
    nt.links.new(sep.outputs["Z"], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = strength
    return w


def sky(elevation=35, azimuth=-35, strength=0.4, sun_light=True, sun_energy=4.0):
    """A physical daylight sky, plus (by default) a matching sun lamp for crisp shadows in EEVEE."""
    w, bg = _world()
    nt = w.node_tree
    s = nt.nodes.new("ShaderNodeTexSky")
    s.location = (0, 0)
    s.sky_type = "MULTIPLE_SCATTERING"
    s.sun_elevation = math.radians(elevation)
    s.sun_rotation = math.radians(azimuth - 90)
    nt.links.new(s.outputs[0], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = strength
    return sun(sun_energy, elevation, azimuth) if sun_light else None


def hdri(path, strength=1.0, rotation=0.0):
    """Light the scene with an HDRI (.hdr/.exr) — the quickest route to believable light and
    reflections. Get CC0 ones with `blender-craft asset get <id>` and load with assets.hdri()."""
    w, bg = _world()
    nt = w.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-700, 0)
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.location = (-500, 0)
    mapping.inputs["Rotation"].default_value[2] = math.radians(rotation)
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.location = (-250, 0)
    env.image = bpy.data.images.load(path, check_existing=True)
    nt.links.new(tc.outputs["Generated"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], env.inputs["Vector"])
    nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = strength
    return w


def ground(size=40.0, color=(0.32, 0.32, 0.32), rough=0.8, z=0.0, coll=None, name="Ground"):
    """A big flat ground so the subject has contact shadows and doesn't float."""
    from . import mesh
    g = mesh.box(name, (size, size, 0.02), at=(0, 0, z - 0.02), mat=mat.pbr(name, color, rough=rough),
                 coll=coll)
    return g
