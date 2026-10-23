"""Poly Haven assets (CC0) from blender-craft's cache: textured materials, HDRIs and models.

Fetch first, from the shell: `blender-craft asset search brick`, then `blender-craft asset get <id>`.
These helpers only read the cache, so a render never waits on the network.
"""

import json
import os

import bpy

from . import CACHE, light


def folder(asset_id):
    import craft
    path = os.path.join(craft.CACHE or CACHE or "", "polyhaven", asset_id)
    meta = os.path.join(path, "asset.json")
    if not os.path.exists(meta):
        raise FileNotFoundError(f"{asset_id} isn't downloaded: run `blender-craft asset get {asset_id}` first")
    with open(meta) as f:
        return path, json.load(f)


def texture(asset_id, name=None, scale=1.0, projection="box", displacement=0.0, tint=None):
    """A PBR material from a Poly Haven texture set. `scale` is metres per texture tile (most sets are
    made for 1-2 m). `projection="box"` maps by object position, so it needs no UVs and has no seams
    (renders only); `"uv"` uses the mesh's UVs (needed for glTF/FBX: call mesh.uv() first).
    `displacement` > 0 adds real bump from the height map; `tint` multiplies the colour."""
    path, meta = folder(asset_id)
    files = meta["files"]
    m = bpy.data.materials.new(name or asset_id)
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (500, 0)
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    b.location = (200, 0)
    nt.links.new(b.outputs[0], out.inputs[0])
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-1100, 0)
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.location = (-900, 0)
    mapping.inputs["Scale"].default_value = (1 / scale,) * 3
    nt.links.new(tc.outputs["Object" if projection == "box" else "UV"], mapping.inputs["Vector"])

    def tex(role, y, color=False):
        if role not in files:
            return None
        n = nt.nodes.new("ShaderNodeTexImage")
        n.location = (-600, y)
        n.image = bpy.data.images.load(os.path.join(path, files[role]), check_existing=True)
        n.image.colorspace_settings.name = "sRGB" if color else "Non-Color"
        if projection == "box":
            n.projection = "BOX"
            n.projection_blend = 0.25
        nt.links.new(mapping.outputs["Vector"], n.inputs["Vector"])
        return n

    diff = tex("diffuse", 300, color=True)
    if diff:
        if tint:
            from .mat import _color
            mix = nt.nodes.new("ShaderNodeMix")
            mix.data_type = "RGBA"
            mix.blend_type = "MULTIPLY"
            mix.location = (-250, 300)
            mix.inputs["Factor"].default_value = 1.0
            mix.inputs["B"].default_value = (*_color(tint), 1)
            nt.links.new(diff.outputs["Color"], mix.inputs["A"])
            nt.links.new(mix.outputs["Result"], b.inputs["Base Color"])
        else:
            nt.links.new(diff.outputs["Color"], b.inputs["Base Color"])
    rough = tex("roughness", 0)
    if rough:
        nt.links.new(rough.outputs["Color"], b.inputs["Roughness"])
    metal = tex("metal", -150)
    if metal:
        nt.links.new(metal.outputs["Color"], b.inputs["Metallic"])
    normal = tex("normal", -300)
    normal_out = None
    if normal:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.location = (-250, -300)
        nt.links.new(normal.outputs["Color"], nm.inputs["Color"])
        normal_out = nm.outputs["Normal"]
    disp = tex("displacement", -550) if displacement > 0 else None
    if disp:
        bump = nt.nodes.new("ShaderNodeBump")
        bump.location = (-50, -450)
        bump.inputs["Strength"].default_value = min(1.0, displacement)
        bump.inputs["Distance"].default_value = 0.02 * scale
        nt.links.new(disp.outputs["Color"], bump.inputs["Height"])
        if normal_out:
            nt.links.new(normal_out, bump.inputs["Normal"])
        normal_out = bump.outputs["Normal"]
    if normal_out:
        nt.links.new(normal_out, b.inputs["Normal"])
    return m


def hdri(asset_id, strength=1.0, rotation=0.0):
    """Light the world with a downloaded Poly Haven HDRI."""
    path, meta = folder(asset_id)
    return light.hdri(os.path.join(path, meta["files"]["hdri"]), strength, rotation)


def model(asset_id, at=(0, 0, 0)):
    """Import a downloaded Poly Haven model and return its top-level objects."""
    path, meta = folder(asset_id)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=os.path.join(path, meta["files"]["gltf"]))
    new = [o for o in bpy.data.objects if o not in before]
    tops = [o for o in new if o.parent not in new]
    for o in tops:
        o.location = (o.location[0] + at[0], o.location[1] + at[1], o.location[2] + at[2])
    return tops
