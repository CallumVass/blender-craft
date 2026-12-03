"""Blender cleanup, normalization, and export for `blender-craft sculpt` (runs inside Blender via bootstrap)."""

import math
import os
import runpy
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Matrix

import craft
import craft.mat
import craft.scene

spec = craft.spec


def _apply_modifier(ob, md):
    with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
        bpy.ops.object.modifier_apply(modifier=md.name)


def _tri_count(objs):
    total = 0
    for o in objs:
        if o.type == "MESH":
            total += sum(max(0, len(p.vertices) - 2) for p in o.data.polygons)
    return total


def _import_raw(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".ply":
        bpy.ops.wm.ply_import(filepath=path)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".stl":
        bpy.ops.wm.stl_import(filepath=path)
    else:
        raise RuntimeError(f"unsupported sculpt mesh format: {ext}")
    return ext


def _bake_object_transforms(meshes):
    bpy.context.view_layer.update()
    for o in meshes:
        if o.parent is not None:
            world = o.matrix_world.copy()
            o.parent = None
            o.matrix_world = world
        o.data.transform(o.matrix_world)
        o.matrix_world = Matrix.Identity(4)


def _has_textures(meshes):
    has_uv = any(len(o.data.uv_layers) > 0 for o in meshes)
    if not has_uv:
        return False
    for o in meshes:
        for sl in o.material_slots:
            m = sl.material
            if m and m.use_nodes:
                for n in m.node_tree.nodes:
                    if n.type == "TEX_IMAGE" and n.image is not None:
                        return True
    return False


def _world_verts(meshes):
    pts = []
    for o in meshes:
        n = len(o.data.vertices)
        if not n:
            continue
        co = np.empty(n * 3, dtype=np.float64)
        o.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        m = np.array(o.matrix_world, dtype=np.float64)
        pts.append(co @ m[:3, :3].T + m[:3, 3])
    return np.concatenate(pts, axis=0) if pts else np.zeros((0, 3), dtype=np.float64)


def _bounds(meshes):
    pts = _world_verts(meshes)
    if not len(pts):
        return np.zeros(3), np.zeros(3)
    return pts.min(axis=0), pts.max(axis=0)


def _transform_all(meshes, mat4):
    for o in meshes:
        o.data.transform(mat4)


def _level_base(meshes):
    pts = _world_verts(meshes)
    if len(pts) < 20:
        return
    zmin = pts[:, 2].min()
    span = max(1e-4, pts[:, 2].max() - zmin)
    sel = pts[pts[:, 2] < zmin + 0.10 * span]
    if len(sel) < 10:
        return
    for _ in range(4):
        A = np.c_[sel[:, 0], sel[:, 1], np.ones(len(sel))]
        a, b, c = np.linalg.lstsq(A, sel[:, 2], rcond=None)[0]
        res = np.abs(A @ np.array([a, b, c]) - sel[:, 2])
        thresh = max(0.02 * span, float(np.percentile(res, 70)))
        nxt = sel[res < thresh]
        if len(nxt) < 6:
            break
        sel = nxt
    n = np.array([-a, -b, 1.0], dtype=np.float64)
    n /= np.linalg.norm(n)
    ax = np.cross(n, np.array([0.0, 0.0, 1.0]))
    s = float(np.linalg.norm(ax))
    if s > 1e-6:
        ang = math.atan2(s, float(n[2]))
        rot = Matrix.Rotation(ang, 4, tuple(ax / s))
        _transform_all(meshes, rot)


def _normalize_size_and_ground(meshes):
    lo, hi = _bounds(meshes)
    ext = hi - lo
    axis = spec.get("size_axis", "max")
    target = float(spec.get("size_value", 1.0))
    idx = {"width": 0, "depth": 1, "height": 2}.get(axis)
    cur = float(ext[idx]) if idx is not None else float(ext.max())
    if cur > 1e-8:
        scale = target / cur
        _transform_all(meshes, Matrix.Diagonal((scale, scale, scale, 1.0)))
    lo, hi = _bounds(meshes)
    cx = (lo[0] + hi[0]) * 0.5
    cy = (lo[1] + hi[1]) * 0.5
    cz = lo[2]
    _transform_all(meshes, Matrix.Translation((-cx, -cy, -cz)))
    return _bounds(meshes)


def _filter_shells_bmesh(me, keep_parts=False):
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    # Drop loose verts/edges first.
    loose_v = [v for v in bm.verts if not v.link_faces]
    if loose_v:
        bmesh.ops.delete(bm, geom=loose_v, context="VERTS")
    bm.verts.ensure_lookup_table()
    seen = set()
    comps = []
    for v in bm.verts:
        if v.index in seen:
            continue
        stack = [v]
        comp = []
        seen.add(v.index)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.link_edges:
                other = e.other_vert(cur)
                if other.index not in seen:
                    seen.add(other.index)
                    stack.append(other)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    if len(comps) > 1:
        max_len = len(comps[0])
        if keep_parts:
            drop = [v for c in comps[1:] if len(c) < max(12, 0.01 * max_len) for v in c]
        else:
            drop = [v for c in comps[1:] for v in c]
        if drop:
            bmesh.ops.delete(bm, geom=drop, context="VERTS")
            kept_count = len(comps) - len([c for c in comps[1:] if (not keep_parts or len(c) < max(12, 0.01 * max_len))])
        else:
            kept_count = len(comps)
    else:
        kept_count = len(comps)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    return kept_count


def _smooth_object(ob, angle_deg=55):
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    try:
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(angle_deg))
    except Exception:
        ob.data.shade_smooth()


def _clean_remesh(meshes, target_tris, keep_parts=False):
    if len(meshes) > 1 and not keep_parts:
        bpy.ops.object.select_all(action="DESELECT")
        for o in meshes:
            o.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.object.join()
        meshes = [meshes[0]]

    lo, hi = _bounds(meshes)
    max_ext = max(1e-4, float((hi - lo).max()))
    voxel = spec.get("voxel_size") or min(0.02, max(0.0002, max_ext / 180.0))

    mat = craft.mat.pbr(
        f"{spec['name']}_Mat",
        color=spec.get("color", "#b8b8b8"),
        rough=float(spec.get("roughness", 0.55)),
    )

    shells = 0
    for ob in meshes:
        if len(ob.data.polygons) > 160000:
            d0 = ob.modifiers.new("_predec", "DECIMATE")
            d0.ratio = 160000.0 / len(ob.data.polygons)
            d0.use_collapse_triangulate = True
            _apply_modifier(ob, d0)

        ob.data.remesh_voxel_size = float(voxel)
        ob.data.remesh_voxel_adaptivity = 0.0
        with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
            bpy.ops.object.voxel_remesh()

        shells += _filter_shells_bmesh(ob.data, keep_parts=keep_parts)

        sm = ob.modifiers.new("_smooth", "CORRECTIVE_SMOOTH")
        sm.factor = 0.6
        sm.iterations = 6
        sm.smooth_type = "SIMPLE"
        sm.rest_source = "ORCO"
        _apply_modifier(ob, sm)

    total_after = max(1, _tri_count(meshes))
    for ob in meshes:
        part_budget = max(64, round(target_tris * (_tri_count([ob]) / total_after)))
        for _ in range(3):
            cur_tris = _tri_count([ob])
            if cur_tris <= part_budget * 1.02:
                break
            dec = ob.modifiers.new("_dec", "DECIMATE")
            dec.decimate_type = "COLLAPSE"
            dec.ratio = max(0.05, min(1.0, part_budget / cur_tris))
            dec.use_collapse_triangulate = True
            _apply_modifier(ob, dec)

        _smooth_object(ob, 55)

        # Smart UV project UV0 so the mesh is ready for texturing or AO baking.
        if "UV0" not in ob.data.uv_layers:
            ob.data.uv_layers.new(name="UV0")
        ob.data.uv_layers.active = ob.data.uv_layers["UV0"]
        bpy.ops.object.select_all(action="DESELECT")
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.01)
        bpy.ops.object.mode_set(mode="OBJECT")

        ob.data.materials.clear()
        ob.data.materials.append(mat)

    return meshes, shells


def _clean_textured(meshes, target_tris, keep_parts=False):
    if len(meshes) > 1 and not keep_parts:
        bpy.ops.object.select_all(action="DESELECT")
        for o in meshes:
            o.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.object.join()
        meshes = [meshes[0]]

    shells = 0
    for ob in meshes:
        shells += _filter_shells_bmesh(ob.data, keep_parts=keep_parts)

    cur_total = _tri_count(meshes)
    if cur_total > target_tris:
        ratio = max(0.02, float(target_tris) / cur_total)
        for ob in meshes:
            dec = ob.modifiers.new("_dec", "DECIMATE")
            dec.decimate_type = "COLLAPSE"
            dec.ratio = ratio
            try:
                dec.delimit = {"UV"}
            except Exception:
                pass
            dec.use_collapse_triangulate = True
            _apply_modifier(ob, dec)
    return meshes, shells


def _export_file(meshes, dest):
    ext = os.path.splitext(dest)[1].lower()
    bpy.ops.object.select_all(action="DESELECT")
    exportable = [o for o in bpy.context.scene.objects if o.type in ("MESH", "EMPTY", "ARMATURE") and not o.hide_render]
    for o in exportable:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    if ext in (".glb", ".gltf"):
        bpy.ops.export_scene.gltf(
            filepath=dest,
            export_format="GLB" if ext == ".glb" else "GLTF_SEPARATE",
            use_selection=True,
            export_apply=True,
            export_materials="EXPORT",
            export_yup=True,
            export_normals=True,
            export_texcoords=True,
            export_cameras=False,
            export_lights=False,
            export_extras=True,
        )
    elif ext == ".fbx":
        bpy.ops.export_scene.fbx(
            filepath=dest,
            use_selection=True,
            object_types={"MESH", "EMPTY", "ARMATURE"},
            use_mesh_modifiers=True,
            apply_scale_options="FBX_SCALE_ALL",
            bake_space_transform=True,
            path_mode="COPY",
            embed_textures=True,
        )
    elif ext == ".obj":
        bpy.ops.wm.obj_export(
            filepath=dest,
            export_selected_objects=True,
            apply_modifiers=True,
            export_materials=True,
            export_uv=True,
            export_normals=True,
        )
    else:
        raise RuntimeError(f"unsupported output format: {ext}")


def main():
    craft.scene.reset(fps=24, frames=(1, 1))
    ext = _import_raw(spec["mesh"])

    # Drop cameras/lights/helpers that an imported GLB/FBX may have brought along.
    for o in list(bpy.context.scene.objects):
        if o.type not in ("MESH", "EMPTY", "ARMATURE"):
            bpy.data.objects.remove(o, do_unlink=True)

    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError(f"no meshes found in {spec['mesh']}")

    _bake_object_transforms(meshes)
    if ext == ".ply":
        # Hunyuan3D raw .ply outputs are Y-up; rotate +90 deg around X -> Blender Z-up, front -Y.
        _transform_all(meshes, Matrix.Rotation(math.pi / 2, 4, "X"))

    if spec.get("level_base"):
        _level_base(meshes)
    if spec.get("yaw"):
        _transform_all(meshes, Matrix.Rotation(math.radians(float(spec["yaw"])), 4, "Z"))

    textured = _has_textures(meshes)
    do_remesh = spec["remesh"] if spec.get("remesh") is not None else (not textured)

    # Scale to target metres first so voxel size and normalization are consistent.
    _normalize_size_and_ground(meshes)

    keep_parts = bool(spec.get("keep_parts"))
    target_tris = int(spec.get("tris", 12000))
    if do_remesh:
        meshes, shells = _clean_remesh(meshes, target_tris, keep_parts=keep_parts)
    else:
        meshes, shells = _clean_textured(meshes, target_tris, keep_parts=keep_parts)

    lo, hi = _normalize_size_and_ground(meshes)
    if len(meshes) == 1:
        meshes[0].name = spec["name"]
        meshes[0].data.name = spec["name"]

    if spec.get("post"):
        runpy.run_path(spec["post"], run_name="__main__")
        meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
        lo, hi = _bounds(meshes)

    if spec.get("save"):
        if bpy.data.images:
            try:
                bpy.ops.file.pack_all()
            except Exception:
                pass
        # bootstrap handles saving spec["save"], so nothing extra needed here.

    if spec.get("to"):
        _export_file(meshes, spec["to"])

    ext_m = hi - lo
    print(
        f"sculpt: cleaned {spec['name']} ({'remeshed' if do_remesh else 'uv-preserved'}, "
        f"textured={'yes' if textured else 'no'}), {_tri_count(meshes)} tris, {shells} shell(s), "
        f"size {ext_m[0]:.3f}x{ext_m[1]:.3f}x{ext_m[2]:.3f} m, min_z={lo[2]:.4f}",
        flush=True,
    )


main()
