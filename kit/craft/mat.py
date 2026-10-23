"""Materials that don't look like plastic toys: PBR bases with variation, wear and dirt.

The single biggest difference between programmer art and a believable object is that real surfaces
are never one flat colour or one roughness. `pbr()` gives a clean base; `vary()` breaks up its colour
and roughness with noise; `wear()` lightens edges and darkens creases from `mesh.curvature()`.
Everything here renders the same in EEVEE and Cycles. glTF only carries plain Principled values and
image textures, so bake (or keep to `pbr()`) for exports.
"""

import bpy

PALETTE = {
    # Measured-ish albedo for common materials (linear, before lighting). Real albedo stays between
    # about 0.03 (charcoal) and 0.85 (fresh snow); pure black or white looks fake.
    "oak": (0.42, 0.24, 0.11), "pine": (0.60, 0.42, 0.24), "dark_wood": (0.16, 0.08, 0.04),
    "iron": (0.33, 0.33, 0.34), "steel": (0.56, 0.57, 0.58), "gold": (1.0, 0.77, 0.34),
    "copper": (0.95, 0.64, 0.54), "brass": (0.91, 0.78, 0.42), "stone": (0.36, 0.34, 0.31),
    "brick": (0.40, 0.15, 0.08), "plaster": (0.72, 0.68, 0.60), "leather": (0.22, 0.10, 0.05),
    "cloth_red": (0.45, 0.04, 0.03), "grass": (0.12, 0.25, 0.05), "skin": (0.60, 0.38, 0.27),
    "rubber": (0.03, 0.03, 0.03), "paper": (0.80, 0.78, 0.72), "concrete": (0.45, 0.44, 0.42),
}


def hex_color(h):
    """'#c8a165' as a linear colour for Blender (sRGB hex is what palettes and references give)."""
    h = h.lstrip("#")
    srgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb)


def _color(c):
    if isinstance(c, str):
        return PALETTE[c] if c in PALETTE else hex_color(c)
    return tuple(c[:3])


def _new(name):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (400, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs[0], out.inputs[0])
    return m, bsdf


def bsdf(m):
    return next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")


def pbr(name, color=(0.5, 0.5, 0.5), rough=0.5, metal=0.0, coat=0.0, sheen=0.0, subsurface=0.0,
        transmission=0.0, ior=1.45, emission=None, emission_strength=0.0, alpha=1.0):
    """A Principled BSDF material. `color` is an RGB tuple, a '#hex' or a PALETTE name.

    Rules that read well: metal is 0 or 1, never between; roughness between 0.25 and 0.8 for nearly
    everything (0.05 only for glass, polished metal, wet things); coat for varnish, car paint and
    lacquer; sheen for cloth and velvet; subsurface for skin, wax, leaves and soap.
    """
    m, b = _new(name)
    b.inputs["Base Color"].default_value = (*_color(color), 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["IOR"].default_value = ior
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Sheen Weight"].default_value = sheen
    b.inputs["Subsurface Weight"].default_value = subsurface
    b.inputs["Transmission Weight"].default_value = transmission
    b.inputs["Alpha"].default_value = alpha
    if emission is not None:
        b.inputs["Emission Color"].default_value = (*_color(emission), 1)
        b.inputs["Emission Strength"].default_value = emission_strength or 5.0
    if transmission > 0:
        # EEVEE refracts only with raytraced refraction on the material (and raytracing in the scene).
        m.use_raytrace_refraction = True
        m.surface_render_method = "DITHERED"
    if alpha < 1:
        m.surface_render_method = "BLENDED"
        m.use_transparent_shadow = True
    m.diffuse_color = (*_color(color), 1)  # what the solid viewport shows
    return m


def glass(name="Glass", color=(0.9, 0.95, 1.0), rough=0.02, thin=True):
    """Clear or tinted glass. `thin` for panes, chimneys and bottles' walls (a slab, not a solid lens).
    Looks right in Cycles; in EEVEE it refracts the scene only (render.setup turns raytracing on)."""
    m = pbr(name, color, rough=rough, transmission=1.0, ior=1.5)
    m.thickness_mode = "SLAB" if thin else "SPHERE"
    return m


def emit(name, color=(1.0, 0.6, 0.25), strength=8.0):
    """A glowing surface: lamp flames, screens, lava, magic. Pair with a real light nearby, since an
    emissive surface lights little else in EEVEE."""
    return pbr(name, (0.02, 0.02, 0.02), rough=0.5, emission=color, emission_strength=strength)


def _coords(nt, space):
    tc = nt.nodes.get("craft_coords") or nt.nodes.new("ShaderNodeTexCoord")
    tc.name = "craft_coords"
    tc.location = (-1200, 0)
    return tc.outputs["Object" if space == "object" else "Generated" if space == "generated" else "UV"]


def vary(m, amount=0.15, scale=6.0, rough_amount=0.15, detail=6.0, space="object", tint=None):
    """Break up colour and roughness with noise, so a surface reads as a material, not a paint bucket.

    `amount` is how far the colour swings (0.1-0.25 is natural), `scale` how many blotches per metre-ish,
    `tint` an optional second colour the noise mixes towards (dirt, rust, moss, sun-bleach).
    """
    nt = m.node_tree
    b = bsdf(m)
    base = tuple(b.inputs["Base Color"].default_value)
    rough = b.inputs["Roughness"].default_value
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.location = (-900, 200)
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    n.inputs["Roughness"].default_value = 0.6
    nt.links.new(_coords(nt, space), n.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-650, 200)
    ramp.color_ramp.elements[0].position = 0.3
    ramp.color_ramp.elements[1].position = 0.7
    lo = tuple(max(0.0, c * (1 - amount)) for c in base[:3])
    hi = _color(tint) if tint else tuple(min(1.0, c * (1 + amount)) for c in base[:3])
    ramp.color_ramp.elements[0].color = (*lo, 1)
    ramp.color_ramp.elements[1].color = (*hi, 1)
    nt.links.new(n.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], b.inputs["Base Color"])
    rmap = nt.nodes.new("ShaderNodeMapRange")
    rmap.location = (-650, -100)
    rmap.inputs["To Min"].default_value = max(0.0, rough - rough_amount)
    rmap.inputs["To Max"].default_value = min(1.0, rough + rough_amount)
    nt.links.new(n.outputs["Fac"], rmap.inputs["Value"])
    nt.links.new(rmap.outputs["Result"], b.inputs["Roughness"])
    return m


def bumps(m, strength=0.2, scale=40.0, detail=8.0, distance=0.01, space="object"):
    """Fine surface bump from noise: grain, pitting, hammered metal, stone texture, skin pores."""
    nt = m.node_tree
    b = bsdf(m)
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.location = (-900, -400)
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    nt.links.new(_coords(nt, space), n.inputs["Vector"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-300, -400)
    bump.inputs["Strength"].default_value = strength
    bump.inputs["Distance"].default_value = distance
    nt.links.new(n.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m


def grain(m, color2=None, scale=(1.0, 1.0, 12.0), strength=0.6, axis_space="object"):
    """Wood grain: stretched noise bands mixed into the base colour. `scale` stretches the noise (the
    big number is across the grain: grain runs along the axis with the small numbers)."""
    nt = m.node_tree
    b = bsdf(m)
    base_link = b.inputs["Base Color"].links[0].from_socket if b.inputs["Base Color"].links else None
    base = tuple(b.inputs["Base Color"].default_value)
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.location = (-1050, 500)
    mapping.inputs["Scale"].default_value = scale
    nt.links.new(_coords(nt, axis_space), mapping.inputs["Vector"])
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.location = (-850, 500)
    wave.wave_type = "BANDS"
    wave.bands_direction = "Z"
    wave.inputs["Scale"].default_value = 2.0
    wave.inputs["Distortion"].default_value = 6.0
    wave.inputs["Detail"].default_value = 3.0
    nt.links.new(mapping.outputs["Vector"], wave.inputs["Vector"])
    mix = nt.nodes.new("ShaderNodeMix")
    mix.location = (-300, 400)
    mix.data_type = "RGBA"
    mix.blend_type = "MULTIPLY"
    mix.inputs["Factor"].default_value = strength
    if base_link:
        nt.links.new(base_link, mix.inputs["A"])
    else:
        mix.inputs["A"].default_value = base
    dark = _color(color2) if color2 else tuple(c * 0.55 for c in base[:3])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-600, 500)
    ramp.color_ramp.elements[0].color = (1, 1, 1, 1)
    ramp.color_ramp.elements[1].color = (*[d / max(c, 1e-4) for d, c in zip(dark, base[:3])], 1)
    nt.links.new(wave.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], mix.inputs["B"])
    nt.links.new(mix.outputs["Result"], b.inputs["Base Color"])
    return m


def wear(m, edge=(0.8, 0.75, 0.68), edge_amount=0.6, dirt=(0.05, 0.04, 0.03), dirt_amount=0.5,
         attribute="curvature", sharpness=0.08):
    """Lighten convex edges (paint chipped, metal polished by hands) and darken creases (grime),
    from the colour attribute `mesh.curvature()` wrote. Call it on every object that uses `m`."""
    nt = m.node_tree
    b = bsdf(m)
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.location = (-900, -700)
    attr.attribute_name = attribute
    attr.attribute_type = "GEOMETRY"
    src = b.inputs["Base Color"].links[0].from_socket if b.inputs["Base Color"].links else None
    base = tuple(b.inputs["Base Color"].default_value)
    # Edges: curvature above 0.5 + sharpness; creases: below 0.5 - sharpness.
    edge_mask = nt.nodes.new("ShaderNodeMapRange")
    edge_mask.location = (-650, -650)
    edge_mask.inputs["From Min"].default_value = 0.5 + sharpness * 0.25
    edge_mask.inputs["From Max"].default_value = 0.5 + sharpness
    nt.links.new(attr.outputs["Fac"], edge_mask.inputs["Value"])
    dirt_mask = nt.nodes.new("ShaderNodeMapRange")
    dirt_mask.location = (-650, -900)
    dirt_mask.inputs["From Min"].default_value = 0.5 - sharpness * 0.25
    dirt_mask.inputs["From Max"].default_value = 0.5 - sharpness
    nt.links.new(attr.outputs["Fac"], dirt_mask.inputs["Value"])
    m1 = nt.nodes.new("ShaderNodeMix")
    m1.data_type = "RGBA"
    m1.location = (-400, -650)
    if src:
        nt.links.new(src, m1.inputs["A"])
    else:
        m1.inputs["A"].default_value = base
    m1.inputs["B"].default_value = (*_color(edge), 1)
    em = nt.nodes.new("ShaderNodeMath")
    em.operation = "MULTIPLY"
    em.inputs[1].default_value = edge_amount
    nt.links.new(edge_mask.outputs["Result"], em.inputs[0])
    nt.links.new(em.outputs[0], m1.inputs["Factor"])
    m2 = nt.nodes.new("ShaderNodeMix")
    m2.data_type = "RGBA"
    m2.location = (-200, -650)
    nt.links.new(m1.outputs["Result"], m2.inputs["A"])
    m2.inputs["B"].default_value = (*_color(dirt), 1)
    dm = nt.nodes.new("ShaderNodeMath")
    dm.operation = "MULTIPLY"
    dm.inputs[1].default_value = dirt_amount
    nt.links.new(dirt_mask.outputs["Result"], dm.inputs[0])
    nt.links.new(dm.outputs[0], m2.inputs["Factor"])
    nt.links.new(m2.outputs["Result"], b.inputs["Base Color"])
    return m


def toon(name, color, shadow=0.45, steps=2):
    """Flat cel shading for EEVEE: lit and shadow tones only. Pair with render.outline() for ink lines.
    Cycles can't do Shader to RGB, so it renders these as plain diffuse."""
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    diff = nt.nodes.new("ShaderNodeBsdfDiffuse")
    diff.location = (-400, 0)
    s2r = nt.nodes.new("ShaderNodeShaderToRGB")
    s2r.location = (-200, 0)
    nt.links.new(diff.outputs[0], s2r.inputs[0])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (0, 0)
    ramp.color_ramp.interpolation = "CONSTANT"
    c = _color(color)
    ramp.color_ramp.elements[0].color = (*[x * shadow for x in c], 1)
    ramp.color_ramp.elements[1].position = 0.5 if steps == 2 else 0.33
    ramp.color_ramp.elements[1].color = (*c, 1)
    if steps == 3:
        mid = ramp.color_ramp.elements.new(0.66)
        mid.color = (*c, 1)
        ramp.color_ramp.elements[1].color = (*[x * (1 + shadow) / 2 for x in c], 1)
    nt.links.new(s2r.outputs[0], ramp.inputs[0])
    emission = nt.nodes.new("ShaderNodeEmission")
    emission.location = (300, 0)
    nt.links.new(ramp.outputs[0], emission.inputs[0])
    nt.links.new(emission.outputs[0], out.inputs[0])
    m.diffuse_color = (*c, 1)
    return m
