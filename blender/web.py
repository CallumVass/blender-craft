"""The web/three.js preset of `blender-craft export --for web`: optional AO bake, GLB export, and .meta.json."""

import json
import os
import re

import bpy
import numpy as np

import craft
import craft.bake
import craft.mat


def _gltf_vec(v):
    """Blender (X, Y, Z_up) -> glTF (+X, +Y_up, +Z_back/-front)."""
    return [round(float(v[0]), 4) + 0.0, round(float(v[2]), 4) + 0.0, round(float(-v[1]), 4) + 0.0]


def _world_bounds(meshes):
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for ob in meshes:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        n = len(me.vertices)
        if n:
            co = np.empty(n * 3, dtype=np.float64)
            me.vertices.foreach_get("co", co)
            m = np.array(ob.matrix_world, dtype=np.float64)
            pts.append(co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])
        ev.to_mesh_clear()
    if not pts:
        return np.zeros(3), np.zeros(3)
    all_pts = np.concatenate(pts, axis=0)
    return all_pts.min(axis=0), all_pts.max(axis=0)


def _isolate_shared_materials(meshes):
    """Ensure each mesh object owns unique materials before attaching per-object AO maps."""
    seen = set()
    for ob in meshes:
        for idx, sl in enumerate(ob.material_slots):
            m = sl.material
            if m is None:
                continue
            if m.name in seen:
                copy = m.copy()
                copy.name = f"{m.name}_{ob.name}"
                sl.material = copy
                seen.add(copy.name)
            else:
                seen.add(m.name)


def run(spec, objs, die, size_text, helpers):
    dest = spec["to"]
    if spec["ext"] != ".glb":
        die("--for web requires a .glb output path")

    meshes = [o for o in objs if o.type == "MESH"]
    apply_modifiers = not spec.get("keep_modifiers")
    src = helpers["summary"](objs, apply_modifiers)
    src_anim = src["actions"] if not spec.get("no_anim") else 0

    baked_ao = False
    if spec.get("bake_ao"):
        ao_dir = spec.get("ao_dir") or os.path.dirname(dest)
        os.makedirs(ao_dir, exist_ok=True)
        _isolate_shared_materials(meshes)
        for i, ob in enumerate(meshes):
            if not ob.data.materials:
                ob.data.materials.append(craft.mat.pbr(f"{ob.name}_Mat", (0.7, 0.7, 0.7)))
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", ob.name)
            ao_path = os.path.join(ao_dir, f"ao_{i}_{safe}.png")
            craft.bake.unwrap_ao(ob, uv="UV1")
            craft.bake.ao(
                ob,
                ao_path,
                size=int(spec.get("ao_size", 512)),
                dist=spec.get("ao_dist"),
                samples=int(spec.get("ao_samples", 64)),
                floor=True,
                uv="UV1",
            )
            for sl in ob.material_slots:
                if sl.material:
                    craft.bake.wire_gltf_ao(sl.material, ao_path, uv="UV1")
        baked_ao = True

    lo_b, hi_b = _world_bounds(meshes)
    lo_g = _gltf_vec([lo_b[0], hi_b[1], lo_b[2]])
    hi_g = _gltf_vec([hi_b[0], lo_b[1], hi_b[2]])
    size_g = [round(hi_g[i] - lo_g[i], 4) + 0.0 for i in range(3)]

    mesh_meta = []
    dg = bpy.context.evaluated_depsgraph_get()
    for ob in meshes:
        ev = ob.evaluated_get(dg) if apply_modifiers else ob
        me = ev.to_mesh() if apply_modifiers else ob.data
        tris = sum(max(0, p.loop_total - 2) for p in me.polygons)
        mats = [sl.material.name for sl in ob.material_slots if sl.material]
        uvs = [uv.name for uv in me.uv_layers]
        if apply_modifiers:
            ev.to_mesh_clear()
        mesh_meta.append({"name": ob.name, "tris": int(tris), "materials": mats, "uv_layers": uvs})

    bpy.context.view_layer.update()
    sockets = {}
    for ob in objs:
        if ob.type == "EMPTY":
            sockets[ob.name] = _gltf_vec(ob.matrix_world.translation)

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    helpers["select"](objs)
    helpers["export_gltf"](objs, apply_modifiers)
    if not os.path.exists(dest):
        die(f"the exporter did not write {dest}")

    out = helpers["reimport"]()
    problems = []
    if src["meshes"] and not out["meshes"]:
        problems.append("every mesh went missing")
    if src_anim and not out["actions"]:
        problems.append("every animation went missing")
    notes = []
    if out["meshes"] != src["meshes"]:
        notes.append(f"meshes {src['meshes']} -> {out['meshes']}")
    if out["tris"] != src["tris"]:
        notes.append(f"tris {src['tris']} -> {out['tris']}")
    if out["materials"] != src["materials"]:
        notes.append(f"materials {src['materials']} -> {out['materials']}")
    if src_anim and out["actions"] != src_anim:
        notes.append(f"actions {src_anim} -> {out['actions']}")

    meta = {
        "file": os.path.basename(dest),
        "units": "metres",
        "frame": "glTF: +X right, +Y up, +Z forward (from Blender -Y)",
        "size_m": size_g,
        "bounds_m": {"min": lo_g, "max": hi_g},
        "on_ground": abs(lo_g[1]) < 0.002,
        "total_tris": int(src["tris"]),
        "meshes": mesh_meta,
        "sockets": sockets,
        "actions": src["action_names"] if src_anim else [],
        "baked_ao": baked_ao,
        "bytes": os.path.getsize(dest),
    }
    meta_path = spec.get("meta_out") or (os.path.splitext(dest)[0] + ".meta.json")
    with open(meta_path, "w") as f:
        json.dump(meta, f, indent=1)

    print(f"export: {os.path.basename(dest)} {size_text(dest)} for web (glTF Y-up metres)", flush=True)
    print(f"  source:   {helpers['fmt'](src)}", flush=True)
    print(f"  reimport: {helpers['fmt'](out)}" + ("  (matches)" if not notes else "  (differs: " + "; ".join(notes) + ")"),
          flush=True)
    print(f"  size_m:   {size_g[0]:.3f} x {size_g[1]:.3f} x {size_g[2]:.3f}  on_ground={meta['on_ground']}", flush=True)
    if sockets:
        print("  sockets:  " + ", ".join(f"{k} {v}" for k, v in sockets.items()), flush=True)
    if problems:
        die("; ".join(problems))
