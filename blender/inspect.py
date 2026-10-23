"""blender-craft inspect: a technical report on the subject, written to spec["report"] as JSON.

  {"objects": [...], "actions": [...], "images": [...], "scene": {...},
   "warnings": [...], "errors": [...], "notes": [...], "text": "<compact summary for an agent>"}

errors   things that will break: missing textures, unweighted vertices on a skinned mesh, F-curves that
         point at bones or properties that don't exist, a modifier that needs an object it doesn't have.
warnings things worth fixing: unapplied or negative scale, n-gons, flipped normals, duplicate vertices,
         loose geometry, empty material slots, open meshes, unused actions.
notes    plain information (lowest point, origin outside the bounds); not problems.
Mesh checks are vectorised with numpy so a 500k-face mesh takes about a second.
"""

import json
import math
import os
import warnings

import bmesh
import bpy
import numpy as np

import anim_util
import craft
import craft.load

warnings.filterwarnings("ignore", category=DeprecationWarning)
spec = craft.spec
GEOM = {"MESH", "CURVE", "SURFACE", "META", "FONT"}
EPS = 1e-4

warns, errors, notes = [], [], []


def f3(v, digits=3):
    return [round(float(x), digits) for x in v]


def short(v, digits=2):
    """1.0 -> '1', 0.4200001 -> '0.42' for the one-line summaries."""
    return f"{round(float(v), digits):g}"


def triple(v, digits=2):
    return "x".join(short(x, digits) for x in v)


# ---------------------------------------------------------------- meshes


def mesh_stats(me):
    """Topology checks on one mesh datablock (base mesh, before modifiers)."""
    nv, ne, nf, nl = len(me.vertices), len(me.edges), len(me.polygons), len(me.loops)
    out = {"verts": nv, "edges": ne, "faces": nf}
    if nf:
        sizes = np.empty(nf, np.int32)
        me.polygons.foreach_get("loop_total", sizes)
    else:
        sizes = np.zeros(0, np.int32)
    out["tris"] = int((sizes - 2).sum())
    out["quads"] = int((sizes == 4).sum())
    out["ngons"] = int((sizes > 4).sum())

    edge_verts = np.empty(ne * 2, np.int32)
    me.edges.foreach_get("vertices", edge_verts)
    loop_edge = np.empty(nl, np.int32)
    me.loops.foreach_get("edge_index", loop_edge)
    faces_per_edge = np.bincount(loop_edge, minlength=ne) if nl else np.zeros(ne, np.int64)
    out["boundary_edges"] = int((faces_per_edge == 1).sum())  # open edge: one face only
    out["overshared_edges"] = int((faces_per_edge > 2).sum())  # three or more faces meet
    out["non_manifold_edges"] = out["boundary_edges"] + out["overshared_edges"]
    out["loose_edges"] = int((faces_per_edge == 0).sum())
    out["loose_verts"] = int((np.bincount(edge_verts, minlength=nv) == 0).sum()) if nv else 0

    if nf:
        areas = np.empty(nf, np.float32)
        me.polygons.foreach_get("area", areas)
        out["zero_area_faces"] = int((areas < 1e-10).sum())
        smooth = np.empty(nf, bool)
        me.polygons.foreach_get("use_smooth", smooth)
        out["smooth"] = "all" if smooth.all() else "none" if not smooth.any() else "mixed"
    else:
        out["zero_area_faces"] = 0
        out["smooth"] = "n/a"

    bm = bmesh.new()
    bm.from_mesh(me)
    doubles = bmesh.ops.find_doubles(bm, verts=bm.verts, dist=0.0001)["targetmap"]
    out["duplicate_verts"] = len(doubles)  # vertices that a 0.0001 m merge would remove
    out["flipped_faces"] = 0
    if nf:
        # recalculate normals on a copy (outward for closed shells) and count faces that disagree
        before = np.empty(nf * 3, np.float32)
        me.polygons.foreach_get("normal", before)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        tmp = bpy.data.meshes.new("_inspect_tmp")
        bm.to_mesh(tmp)
        after = np.empty(len(tmp.polygons) * 3, np.float32)
        tmp.polygons.foreach_get("normal", after)
        bpy.data.meshes.remove(tmp)
        if len(after) == len(before):
            dots = (before.reshape(-1, 3) * after.reshape(-1, 3)).sum(1)
            out["flipped_faces"] = int((dots < -0.5).sum())
    bm.free()
    out["uv_layers"] = [uv.name for uv in me.uv_layers]
    out["shape_keys"] = len(me.shape_keys.key_blocks) - 1 if me.shape_keys else 0
    return out


def unweighted_verts(ob, arm_ob):
    """Vertices with no weight on any deforming bone of the armature that skins this mesh."""
    me = ob.data
    deform = {b.name for b in arm_ob.data.bones if b.use_deform}
    good = {vg.index for vg in ob.vertex_groups if vg.name in deform}
    if not good:
        return len(me.vertices)
    n = 0
    for v in me.vertices:
        if not any(g.group in good and g.weight > 1e-6 for g in v.groups):
            n += 1
    return n


def eval_geometry(ob, dg):
    """(tris, world-space points) of the object as it renders: modifiers and deformation applied."""
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        tris = len(me.loop_triangles)
        n = len(me.vertices)
        co = np.empty(n * 3, np.float32)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        m = np.array(ev.matrix_world)
        return tris, (co @ m[:3, :3].T + m[:3, 3] if n else co)
    finally:
        ev.to_mesh_clear()


def inspect_object(ob, dg):
    d = {
        "name": ob.name,
        "type": ob.type,
        "parent": ob.parent.name if ob.parent else None,
        "collections": [c.name for c in ob.users_collection],
        "hidden": bool(ob.hide_render),
        "location": f3(ob.matrix_world.translation),
        "rotation_deg": f3([math.degrees(a) for a in ob.rotation_euler], 1),
        "scale": f3(ob.scale),
        "modifiers": [f"{m.type}:{m.name}" for m in ob.modifiers],
    }
    name = ob.name
    sx, sy, sz = ob.scale
    if ob.type in GEOM and any(abs(abs(s) - 1) > EPS for s in (sx, sy, sz)):
        warns.append(f"{name}: scale {triple(ob.scale)} is not applied (it distorts normals, modifiers, "
                     "physics and some exporters; apply with Object > Apply > Scale)")
    if ob.type in GEOM and (sx < 0 or sy < 0 or sz < 0):
        warns.append(f"{name}: negative scale {triple(ob.scale)} flips its faces (apply the scale, then "
                     "recalculate normals)")
    for m in ob.modifiers:
        if m.type == "ARMATURE" and m.object is None:
            errors.append(f"{name}: Armature modifier '{m.name}' has no armature object")
        if m.type in ("BOOLEAN", "SHRINKWRAP", "CURVE", "LATTICE") and m.object is None \
                and not (m.type == "BOOLEAN" and m.operand_type == "COLLECTION"):
            warns.append(f"{name}: {m.type.title()} modifier '{m.name}' has no object, so it does nothing")

    if ob.type in GEOM:
        tris, pts = eval_geometry(ob, dg)
        d["eval_tris"] = tris
        if len(pts):
            lo, hi = pts.min(0), pts.max(0)
            d["bounds_min"], d["bounds_max"] = f3(lo), f3(hi)
            d["dimensions"] = f3(hi - lo)
            d["lowest_z"] = round(float(lo[2]), 3)
            loc = np.array(ob.matrix_world.translation)
            span = float(np.linalg.norm(hi - lo))
            inside = bool(np.all(loc >= lo - span * 0.5) and np.all(loc <= hi + span * 0.5))
            d["origin_near_bounds"] = inside
            if not inside:
                notes.append(f"{name}: origin ({triple(loc)}) is far outside its bounds "
                             f"({triple(lo)} to {triple(hi)}); rotating or scaling it pivots about empty space")
    if ob.type == "MESH":
        me = ob.data
        d.update(mesh_stats(me))
        d["data"] = me.name
        mats = [s.material.name if s.material else None for s in ob.material_slots]
        d["materials"] = mats
        d["empty_slots"] = sum(1 for m in mats if m is None)
        if d["empty_slots"]:
            warns.append(f"{name}: {d['empty_slots']} empty material slot(s)")
        if d["faces"] and not mats:
            notes.append(f"{name}: no materials (renders with the default grey)")
        if d["faces"]:
            idx = np.empty(d["faces"], np.int32)
            me.polygons.foreach_get("material_index", idx)
            if mats and int(idx.max()) >= len(mats):
                warns.append(f"{name}: faces use material slot {int(idx.max())} but there are only "
                             f"{len(mats)} slot(s)")
        if d["ngons"]:
            # An n-gon only hurts where the surface bends: on a skinned or subdivided mesh. A flat cylinder
            # cap on a rigid part is fine, and warning about it teaches whoever reads this to skip warnings.
            bends = any(m.type in ("ARMATURE", "SUBSURF") for m in ob.modifiers)
            (warns if bends else notes).append(
                f"{name}: {d['ngons']} n-gon(s) (5+ sides)" + (" on a mesh that deforms or subdivides: "
                "make them quads" if bends else ""))
        if d["overshared_edges"]:
            warns.append(f"{name}: {d['overshared_edges']} edge(s) shared by 3+ faces (non-manifold)")
        if d["boundary_edges"]:
            warns.append(f"{name}: {d['boundary_edges']} open boundary edge(s); the mesh is not closed "
                         "(fine for planes and cloth)")
        if d["loose_verts"] or d["loose_edges"]:
            warns.append(f"{name}: loose geometry: {d['loose_verts']} vert(s), {d['loose_edges']} edge(s)")
        if d["duplicate_verts"]:
            warns.append(f"{name}: ~{d['duplicate_verts']} duplicate vertices within 0.0001 m (merge by distance)")
        if d["zero_area_faces"]:
            warns.append(f"{name}: {d['zero_area_faces']} zero-area face(s)")
        if d["flipped_faces"]:
            warns.append(f"{name}: {d['flipped_faces']} face(s) with normals pointing the wrong way "
                         "(Recalculate Outside)")
        if d["smooth"] == "mixed":
            notes.append(f"{name}: mixed flat/smooth shading")
        if d["faces"] and not d["uv_layers"] and any(
                m and m_uses_image(m) for m in (s.material for s in ob.material_slots)):
            warns.append(f"{name}: a material uses an image texture but the mesh has no UV map")
        d["vertex_groups"] = len(ob.vertex_groups)
        arm_mod = next((m for m in ob.modifiers if m.type == "ARMATURE" and m.object), None)
        if arm_mod:
            d["armature"] = arm_mod.object.name
            d["unweighted_verts"] = unweighted_verts(ob, arm_mod.object)
            if d["unweighted_verts"]:
                errors.append(f"{name}: {d['unweighted_verts']} of {d['verts']} vertices have no weight on a "
                              f"deforming bone of {arm_mod.object.name} (they won't move with the rig)")
    elif ob.type == "ARMATURE":
        bones = list(ob.data.bones)
        roots = [b.name for b in bones if b.parent is None]
        deform = [b.name for b in bones if b.use_deform]
        d.update({"bones": len(bones), "root_bones": roots, "deform_bones": len(deform)})
        if bones and not deform:
            warns.append(f"{name}: no bone has Deform enabled, so nothing will be skinned")
        if len(roots) > 1:
            notes.append(f"{name}: {len(roots)} root bones ({', '.join(roots[:4])}); game engines like one root")
        zero = [b.name for b in bones if b.length < 1e-5]
        if zero:
            warns.append(f"{name}: zero-length bone(s): {', '.join(zero[:4])}")
    elif ob.type == "CAMERA":
        d["lens"] = round(ob.data.lens, 1)
    elif ob.type == "LIGHT":
        d["light"] = ob.data.type
        d["energy"] = round(ob.data.energy, 2)
    return d


def m_uses_image(mat):
    return bool(mat.node_tree and any(n.type == "TEX_IMAGE" for n in mat.node_tree.nodes))


# ---------------------------------------------------------------- images and actions


def inspect_images():
    out = []
    for img in bpy.data.images:
        if img.type in ("RENDER_RESULT", "COMPOSITING") or img.source not in ("FILE", "SEQUENCE", "MOVIE"):
            continue
        path = bpy.path.abspath(img.filepath) if img.filepath else ""
        packed = bool(img.packed_file)
        exists = packed or (bool(path) and os.path.exists(path))
        d = {"name": img.name, "path": path, "packed": packed, "exists": exists, "users": img.users,
             "size": list(img.size), "colorspace": img.colorspace_settings.name}
        out.append(d)
        if not exists and img.users:
            errors.append(f"image {img.name}: file is missing ({path or 'no path'}) and it is not packed")
    for mat in bpy.data.materials:
        if mat.node_tree and mat.users:
            for n in mat.node_tree.nodes:
                if n.type == "TEX_IMAGE" and n.image is None:
                    warns.append(f"material {mat.name}: image texture node '{n.name}' has no image")
    return out


def resolves(owner, path):
    try:
        owner.path_resolve(path)
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def inspect_actions():
    out = []
    for act in bpy.data.actions:
        fcs = anim_util.fcurves_of(act)
        targets = anim_util.action_targets(act)
        used_by = [i.name for i, _ in targets if i.animation_data and i.animation_data.action == act]
        nla = [o.name for o in bpy.data.objects if o.animation_data
               for t in o.animation_data.nla_tracks for s in t.strips if s.action == act]
        d = {
            "name": act.name,
            "slots": [s.identifier for s in act.slots],
            "frame_range": [round(act.frame_range[0], 2), round(act.frame_range[1], 2)],
            "fcurves": len(fcs),
            "keyframes": sum(len(fc.keyframe_points) for fc in fcs),
            "use_cyclic": bool(act.use_cyclic),
            "fake_user": bool(act.use_fake_user),
            "assigned_to": used_by,
            "in_nla_of": sorted(set(nla)),
        }
        if not fcs:
            warns.append(f"action {act.name}: has no F-curves")
        elif not used_by and not nla and not act.use_fake_user:
            warns.append(f"action {act.name}: not used by anything and has no fake user (lost when saved)")
        # first and last key values: does it loop?
        mismatch = 0
        for fc in fcs:
            kps = fc.keyframe_points
            if len(kps) > 1 and abs(kps[0].co[1] - kps[-1].co[1]) > 1e-3:
                mismatch += 1
        d["first_last_mismatch_fcurves"] = mismatch
        if act.use_cyclic and mismatch:
            warns.append(f"action {act.name}: marked cyclic but {mismatch} F-curve(s) start and end on "
                         "different values (it will pop at the loop point)")
        # F-curves aimed at bones/properties that aren't there
        broken = 0
        owners = [i for i, _ in targets if isinstance(i, bpy.types.Object)]
        if owners:
            for fc in fcs:
                if not any(resolves(o, fc.data_path) for o in owners):
                    broken += 1
        d["broken_fcurves"] = broken
        if broken:
            errors.append(f"action {act.name}: {broken} F-curve(s) target bones or properties that "
                          f"don't exist on {', '.join(o.name for o in owners)}")
        out.append(d)
    return out


# ---------------------------------------------------------------- scene and text


def inspect_scene(sc, objects, dg):
    gx = [o for o in objects if "eval_tris" in o and not o["hidden"]]
    total = sum(o["eval_tris"] for o in gx)
    lows = [o["lowest_z"] for o in gx if "lowest_z" in o]
    highs = [o["bounds_max"][2] for o in gx if "bounds_max" in o]
    s = {
        "unit_system": sc.unit_settings.system,
        "unit_scale": round(sc.unit_settings.scale_length, 6),
        "fps": sc.render.fps / (sc.render.fps_base or 1),
        "frame_range": [sc.frame_start, sc.frame_end],
        "engine": sc.render.engine,
        "cameras": sum(1 for o in sc.objects if o.type == "CAMERA"),
        "lights": sum(1 for o in sc.objects if o.type == "LIGHT"),
        "total_tris": total,
        "lowest_z": min(lows) if lows else None,
        "highest_z": max(highs) if highs else None,
    }
    if gx and gx[0] is not None:
        lo = np.min([o["bounds_min"] for o in gx if "bounds_min" in o], axis=0)
        hi = np.max([o["bounds_max"] for o in gx if "bounds_max" in o], axis=0)
        s["bounds_min"], s["bounds_max"], s["size"] = f3(lo), f3(hi), f3(hi - lo)
    if sc.unit_settings.system != "METRIC" or abs(sc.unit_settings.scale_length - 1.0) > 1e-6:
        warns.append(f"scene units: {sc.unit_settings.system} with scale {sc.unit_settings.scale_length:g} "
                     "(the kit and exporters assume 1 unit = 1 m)")
    if s["lowest_z"] is not None and abs(s["lowest_z"]) > 0.005:
        notes.append(f"lowest point z={s['lowest_z']:g} (a standing model usually has its feet at z=0)")
    if sc.render.fps_base and abs(sc.render.fps_base - 1) > 1e-6:
        notes.append(f"fps is {s['fps']:g} (fps_base {sc.render.fps_base:g})")
    return s


def line_for(o):
    """One line per object for the text summary."""
    t = o["type"]
    parts = [f"{o['name']}  {t}"]
    if t == "MESH":
        parts.append(f"{o['verts']}v {o['faces']}f {o['tris']}t")
        if o.get("eval_tris") not in (None, o["tris"]):
            parts.append(f"(eval {o['eval_tris']}t)")
        facets = []
        if o["ngons"]:
            facets.append(f"{o['ngons']} ngon")
        parts.append("quads+tris" if not facets else ", ".join(facets))
        parts.append("smooth:" + o["smooth"])
        parts.append("uv:" + (",".join(o["uv_layers"]) or "none"))
        mats = [m or "<empty>" for m in o["materials"]]
        parts.append("mat:" + (",".join(mats) or "none"))
        if o["modifiers"]:
            parts.append("mods:" + ",".join(m.split(":")[0] for m in o["modifiers"]))
        if o["vertex_groups"]:
            parts.append(f"vgroups:{o['vertex_groups']}")
        if "armature" in o:
            parts.append(f"skin:{o['armature']} unweighted:{o['unweighted_verts']}")
        bad = []
        for key, label in (("non_manifold_edges", "nonmanifold"), ("loose_verts", "loose_v"),
                           ("loose_edges", "loose_e"), ("duplicate_verts", "dupes"),
                           ("zero_area_faces", "zero_area"), ("flipped_faces", "flipped")):
            if o[key]:
                bad.append(f"{label}:{o[key]}")
        if bad:
            parts.append("!" + " ".join(bad))
    elif t == "ARMATURE":
        parts.append(f"{o['bones']} bones, {o['deform_bones']} deform, root:{','.join(o['root_bones'][:3])}")
    elif t == "LIGHT":
        parts.append(f"{o['light']} {o['energy']}")
    elif t == "CAMERA":
        parts.append(f"{o['lens']}mm")
    elif "eval_tris" in o:
        parts.append(f"{o['eval_tris']}t")
    if "dimensions" in o:
        parts.append("dim " + triple(o["dimensions"]))
        parts.append(f"z {short(o['lowest_z'])}..{short(o['bounds_max'][2])}")
    parts.append("loc " + ",".join(short(x) for x in o["location"]))
    if any(abs(r) > 0.05 for r in o["rotation_deg"]):
        parts.append("rot " + ",".join(short(x, 1) for x in o["rotation_deg"]))
    if any(abs(s - 1) > EPS for s in o["scale"]):
        parts.append("scale " + triple(o["scale"]))
    if o["hidden"]:
        parts.append("(hidden)")
    return "  ".join(parts)


def build_text(sc_info, objects, actions, images):
    lines = []
    s = sc_info
    head = (f"scene: {s['unit_system'].lower()} x{s['unit_scale']:g}, {s['fps']:g} fps, frames "
            f"{s['frame_range'][0]}-{s['frame_range'][1]}, {s['engine']}, {s['cameras']} camera(s), "
            f"{s['lights']} light(s), {s['total_tris']} tris")
    if "size" in s:
        head += f", size {triple(s['size'])} m"
    lines.append(head)
    lines += [line_for(o) for o in objects]
    for a in actions:
        who = ",".join(a["assigned_to"] or a["in_nla_of"]) or "unassigned"
        extra = []
        if a["use_cyclic"]:
            extra.append("cyclic")
        if a["broken_fcurves"]:
            extra.append(f"{a['broken_fcurves']} broken curves")
        lines.append(f"action {a['name']}  frames {a['frame_range'][0]:g}-{a['frame_range'][1]:g}  "
                     f"{a['fcurves']} fcurves {a['keyframes']} keys  slots:{len(a['slots'])}  on:{who}"
                     + ("  " + " ".join(extra) if extra else ""))
    for im in images:
        lines.append(f"image {im['name']}  {im['size'][0]}x{im['size'][1]}  "
                     + ("packed" if im["packed"] else "external" if im["exists"] else "MISSING"))
    for title, items in (("ERRORS", errors), ("warnings", warns), ("notes", notes)):
        if items:
            lines.append(f"{title} ({len(items)}):")
            lines += [f"  - {m}" for m in items]
    if not errors and not warns:
        lines.append("no errors or warnings")
    return "\n".join(lines)


def main():
    craft.load.source(spec)
    sc = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    objects = [inspect_object(ob, dg) for ob in sc.objects]
    actions = inspect_actions()
    images = inspect_images()
    scene_info = inspect_scene(sc, objects, dg)
    if not any(o["type"] in GEOM for o in objects):
        warns.append("the scene has no mesh, curve or text objects")
    report = {"objects": objects, "actions": actions, "images": images, "scene": scene_info,
              "warnings": warns, "errors": errors, "notes": notes}
    report["text"] = build_text(scene_info, objects, actions, images)
    with open(spec["report"], "w") as f:
        json.dump(report, f, indent=1)


main()
