"""A grass ground tile for a 2:1 isometric game: a diamond that repeats seamlessly in every direction.

A tile is a flat material seen through the game's camera and light, cropped to its diamond. It tiles because
the colour comes from `iso.variant_noise`: noise that repeats exactly every `tile_m` along X and Y in world
space (plain noise would not meet itself at the edges), blended in the middle of the tile into noise seeded
per variant. So `--variants N` renders N different tiles that still meet each other on every edge, and the
game picks one at random per cell. Units and buildings are lit by the same sun, so they sit on it like on the
rest of the map.

    blender-craft sprites examples/iso_grass.py --tile --variants 4
"""

from craft import iso, mat, scene

scene.reset()
prof = iso.profile()

grass = mat.pbr("Grass", "#4f8a2f", rough=1.0)
nt, bsdf = grass.node_tree, mat.bsdf(grass)


def ramp(source, stops):
    """A colour ramp over the `source` socket: stops are (position, '#hex')."""
    node = nt.nodes.new("ShaderNodeValToRGB")
    elements = node.color_ramp.elements
    elements[0].position, elements[0].color = stops[0][0], (*mat.hex_color(stops[0][1]), 1)
    elements[1].position, elements[1].color = stops[1][0], (*mat.hex_color(stops[1][1]), 1)
    for pos, color in stops[2:]:
        e = elements.new(pos)
        e.color = (*mat.hex_color(color), 1)
    nt.links.new(source, node.inputs["Fac"])
    return node


patches = iso.variant_noise(nt, prof, scale=1.3, detail=3)  # big drifts of lighter and darker grass
tufts = iso.variant_noise(nt, prof, scale=6.0, detail=2, roughness=0.6)  # a few centimetres: individual tufts
base = ramp(patches, [(0.3, "#2f6422"), (0.5, "#4f8a2f"), (0.7, "#78ad3c")])
speck = ramp(tufts, [(0.35, "#9a9a9a"), (0.65, "#ffffff")])
mix = nt.nodes.new("ShaderNodeMix")
mix.data_type, mix.blend_type = "RGBA", "MULTIPLY"
mix.inputs["Factor"].default_value = 0.6
nt.links.new(base.outputs["Color"], mix.inputs["A"])
nt.links.new(speck.outputs["Color"], mix.inputs["B"])
nt.links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
bump = nt.nodes.new("ShaderNodeBump")
bump.inputs["Strength"].default_value = 0.5
bump.inputs["Distance"].default_value = 0.04
nt.links.new(tufts, bump.inputs["Height"])
nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

iso.tile_plane(prof, grass, "Grass")
