"""Baking helpers for game/web exports: UV1 unwrap, Cycles AO bake, and glTF Occlusion wiring."""

import math
import os

import bpy
import bmesh
import numpy as np

from . import render


def _world_bounds(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    n = len(me.vertices)
    if not n:
        ev.to_mesh_clear()
        return np.zeros(3), np.zeros(3)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    ev.to_mesh_clear()
    m = np.array(obj.matrix_world, dtype=np.float64)
    pts = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
    return pts.min(axis=0), pts.max(axis=0)


def unwrap_ao(obj, uv="UV1", margin=0.012):
    """Ensure `obj` has a non-overlapping `uv` layer (at index >= 1 when possible) for baked AO."""
    if obj.type != "MESH":
        return None
    me = obj.data
    prev = me.uv_layers.active
    # Keep UV1 at index 1 (glTF texCoord 1) by creating UV0 first if the mesh had no UVs at all.
    if len(me.uv_layers) == 0 and uv != "UV0":
        uv0 = me.uv_layers.new(name="UV0")
        me.uv_layers.active = uv0
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=margin)
        bpy.ops.object.mode_set(mode="OBJECT")
        prev = uv0

    layer = me.uv_layers.get(uv) or me.uv_layers.new(name=uv)
    me.uv_layers.active = layer
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=margin)
    bpy.ops.object.mode_set(mode="OBJECT")
    me.uv_layers.active = prev or me.uv_layers[0]
    return layer


def ao(obj, path, size=512, dist=None, samples=64, floor=True, uv="UV1"):
    """Bake Cycles ambient occlusion of `obj` onto `uv` into an 8-bit grayscale PNG at `path`."""
    if obj.type != "MESH":
        raise ValueError(f"bake.ao expects a MESH, got {obj.type}")
    me = obj.data
    if uv not in me.uv_layers:
        unwrap_ao(obj, uv=uv)

    lo, hi = _world_bounds(obj)
    ext = hi - lo
    if dist is None:
        dist = max(0.03, 0.25 * float(ext.max()))

    sc = bpy.context.scene
    saved_engine = sc.render.engine
    saved_vt = sc.view_settings.view_transform
    saved_world = sc.world
    saved_samples = sc.cycles.samples
    saved_denoise = sc.cycles.use_denoising
    saved_device = sc.cycles.device
    saved_uv = me.uv_layers.active
    saved_mats = [sl.material for sl in obj.material_slots]
    had_slots = len(obj.material_slots) > 0

    sc.render.engine = "CYCLES"
    sc.cycles.device = "GPU" if render.gpu() else "CPU"
    sc.cycles.samples = int(samples)
    sc.cycles.use_denoising = False
    sc.view_settings.view_transform = "Standard"

    w = bpy.data.worlds.new("_craft_aoworld")
    w.use_nodes = False
    sc.world = w

    fl = None
    if floor:
        bm = bmesh.new()
        span = max(4.0, 4.0 * float(max(ext[0], ext[1], 1.0)))
        bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=span)
        fme = bpy.data.meshes.new("_craft_bakefloor")
        bm.to_mesh(fme)
        bm.free()
        fl = bpy.data.objects.new("_craft_bakefloor", fme)
        sc.collection.objects.link(fl)
        fl.location = (float((lo[0] + hi[0]) * 0.5), float((lo[1] + hi[1]) * 0.5), float(min(0.0, lo[2]) - 0.0004))

    img = bpy.data.images.new(f"_ao_{obj.name}", int(size), int(size), alpha=False)
    img.colorspace_settings.name = "Non-Color"

    tm = bpy.data.materials.new("_craft_aobake")
    tm.use_nodes = True
    nt = tm.node_tree
    nt.nodes.clear()
    ao_node = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao_node.inputs["Distance"].default_value = float(dist)
    ao_node.samples = min(int(samples), 32)
    em = nt.nodes.new("ShaderNodeEmission")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    nt.links.new(ao_node.outputs["AO"], em.inputs["Color"])
    nt.links.new(em.outputs[0], out.inputs[0])
    nt.nodes.active = tex

    try:
        if not had_slots:
            me.materials.append(tm)
        else:
            for sl in obj.material_slots:
                sl.material = tm
        me.uv_layers.active = me.uv_layers[uv]
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.bake(type="EMIT", margin=6, use_clear=True)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        img.filepath_raw = path
        img.file_format = "PNG"
        img.save()
    finally:
        me.uv_layers.active = saved_uv or me.uv_layers[0]
        if not had_slots:
            me.materials.clear()
        else:
            for sl, m_ in zip(obj.material_slots, saved_mats):
                sl.material = m_
        sc.render.engine = saved_engine
        sc.view_settings.view_transform = saved_vt
        sc.world = saved_world
        sc.cycles.samples = saved_samples
        sc.cycles.use_denoising = saved_denoise
        sc.cycles.device = saved_device
        bpy.data.materials.remove(tm)
        bpy.data.images.remove(img)
        if fl is not None:
            fme = fl.data
            bpy.data.objects.remove(fl, do_unlink=True)
            bpy.data.meshes.remove(fme)
        bpy.data.worlds.remove(w)
    return path


def wire_gltf_ao(material, image_path, uv="UV1"):
    """Attach `image_path` as the glTF occlusionTexture (using `uv`) on `material`."""
    material.use_nodes = True
    nt = material.node_tree
    img = bpy.data.images.load(image_path, check_existing=True)
    img.colorspace_settings.name = "Non-Color"

    ng = bpy.data.node_groups.get("glTF Material Output") or bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
    if "Occlusion" not in [i.name for i in ng.interface.items_tree]:
        ng.interface.new_socket(name="Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")

    grp = next((n for n in nt.nodes if n.type == "GROUP" and n.node_tree == ng), None)
    if grp is None:
        grp = nt.nodes.new("ShaderNodeGroup")
        grp.node_tree = ng
        grp.location = (400, -250)

    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.location = (100, -250)
    uv_node = nt.nodes.new("ShaderNodeUVMap")
    uv_node.uv_map = uv
    uv_node.location = (-120, -250)
    nt.links.new(uv_node.outputs["UV"], tex.inputs["Vector"])
    nt.links.new(tex.outputs["Color"], grp.inputs["Occlusion"])
    return material
