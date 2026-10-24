"""Light and world: a studio rig sized to the subject, a sun and sky, HDRIs, and a ground to sit on.

Lighting does more for "good looking" than any modelling detail. Defaults: a big soft key from the
front-left above, a dimmer fill from the right, a rim from behind to separate the silhouette, and a
world that isn't black (black worlds give dead, inky shadows). `sweep_world`, `sweep_ground` and
`fit_sweep` make the seamless grey backdrop `look` and `reel` use: floor and sky meet with no horizon line.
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


def studio(target=(0, 0, 0.5), radius=1.0, key=1.0, warm=True, coll=None, azimuth=0):
    """Three-point lighting scaled to a subject of `radius` metres centred on `target`.

    `key` scales all three. Energies follow the inverse square law, so a subject twice the size gets
    four times the watts and looks the same. The rig is laid out for a camera in front (azimuth 0, on -Y);
    `azimuth` turns it round +Z to suit a camera at that azimuth (as in scene.orbit_point).
    """
    t = Vector(target)
    d = radius * 4.0
    w = key * 220 * radius * radius
    key_col = (1.0, 0.93, 0.85) if warm else (1, 1, 1)
    fill_col = (0.85, 0.9, 1.0) if warm else (1, 1, 1)
    lights = [
        _area("Key", w, radius * 2.5, key_col, scene.orbit_point(t, d, azimuth - 40, 40), t, coll),
        _area("Fill", w * 0.35, radius * 3.5, fill_col, scene.orbit_point(t, d, azimuth + 60, 30), t, coll),
        _area("Rim", w * 0.8, radius * 1.5, (1, 1, 1), scene.orbit_point(t, d, azimuth + 160, 35), t, coll),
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


HORIZON = (0.76, 0.76, 0.77)  # the studio sweep's horizon grey: the far floor and the sky meet in it


def sweep_world(hdri=None, name="World"):
    """The studio backdrop's sky: soft light grey, a little lighter overhead (or an HDRI file). Pair it
    with `sweep_ground`, whose far floor fades into the same grey, so the frame shows one seamless sweep
    with no horizon line and no dark band. `blender-craft look` and `reel` both use it."""
    w, bg = _world(name)
    nt = w.node_tree
    if hdri:
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(hdri, check_existing=True)
        nt.links.new(env.outputs[0], bg.inputs[0])
        bg.inputs[1].default_value = 1.0
        return w
    coord = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    nt.links.new(coord.outputs["Generated"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], ramp.inputs[0])
    cr = ramp.color_ramp
    cr.elements[0].position, cr.elements[0].color = 0.35, (*HORIZON, 1)  # below the horizon
    cr.elements[1].position, cr.elements[1].color = 1.0, (0.92, 0.93, 0.95, 1)  # zenith
    mid = cr.elements.new(0.5)
    mid.color = (*HORIZON, 1)  # horizon
    nt.links.new(ramp.outputs[0], bg.inputs[0])
    bg.inputs[1].default_value = 1.0
    return w


def sweep_ground(coll=None, name="Ground"):
    """A neutral grey floor that fades into HORIZON far from the subject. Size and fade come from
    `fit_sweep(ground, lo, hi)`, which also puts it under the subject."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (0.45, 0.45, 0.45, 1)
    bsdf.inputs["Roughness"].default_value = 0.9
    m.diffuse_color = (0.45, 0.45, 0.45, 1)
    out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    flat = nt.nodes.new("ShaderNodeVectorMath")  # distance along the floor only: drop z first
    flat.operation = "MULTIPLY"
    flat.inputs[1].default_value = (1, 1, 0)
    dist = nt.nodes.new("ShaderNodeVectorMath")
    dist.operation = "DISTANCE"
    dist.name = "sweep_dist"
    fade = nt.nodes.new("ShaderNodeMapRange")
    fade.name = "sweep_fade"
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs[0].default_value = (*HORIZON, 1)
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(geo.outputs["Position"], flat.inputs[0])
    nt.links.new(flat.outputs[0], dist.inputs[0])
    nt.links.new(dist.outputs["Value"], fade.inputs["Value"])
    nt.links.new(fade.outputs[0], mix.inputs[0])
    nt.links.new(bsdf.outputs[0], mix.inputs[1])
    nt.links.new(em.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs[0])
    me = bpy.data.meshes.new(name)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
    me.materials.append(m)
    return scene.link(bpy.data.objects.new(name, me), coll)


def fit_sweep(ground, lo, hi):
    """Size a `sweep_ground` to a subject with world bounds `lo`..`hi`: the floor at its lowest point,
    solid out to 1.5 diagonals and fully faded into the sky by 5."""
    lo, hi = Vector(map(float, lo)), Vector(map(float, hi))
    center = (lo + hi) / 2
    diag = (hi - lo).length or 1.0
    s = diag * 40
    for v, (dx, dy) in zip(ground.data.vertices, ((-1, -1), (1, -1), (1, 1), (-1, 1))):
        v.co = (center.x + dx * s, center.y + dy * s, 0)
    ground.location.z = lo.z
    nt = ground.data.materials[0].node_tree
    nt.nodes["sweep_dist"].inputs[1].default_value = (center.x, center.y, 0.0)
    nt.nodes["sweep_fade"].inputs["From Min"].default_value = diag * 0.8
    nt.nodes["sweep_fade"].inputs["From Max"].default_value = diag * 3.5
    return ground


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
