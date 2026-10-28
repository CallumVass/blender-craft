"""blender-craft inspect: a technical report on the subject, written to spec["report"] as JSON.

  {"objects": [...], "actions": [...], "images": [...], "scene": {...},
   "warnings": [...], "errors": [...], "notes": [...], "text": "<compact summary for an agent>"}

errors   things that will break: missing textures, unweighted vertices on a skinned mesh, F-curves that
         point at bones or properties that don't exist, a modifier that needs an object it doesn't have.
warnings things worth fixing: unapplied or negative scale, n-gons, flipped normals, duplicate vertices,
         loose geometry, empty material slots, open meshes, unused actions.
notes    plain information (lowest point, origin outside the bounds); not problems.
Animation checks (actions[i]["checks"]) pose the scene at every frame of each action and follow object
origins, a tip on each animated object and every bone tail: pops (a one-frame jump), euler flips (a rotation
the long way round), loop seams (last frame to first of a cyclic clip), foot sliding (a planted foot that
moves; a steady speed in one direction is reported as a walk in place) and keys outside the frame range.
Rig checks (rigcheck.py) pose the scene the same way: mesh parts that touch at rest or on the first frame and later
come apart (set the custom property `loose` on a part that is meant to), and bone chains whose middle joint flips
or bends the wrong way.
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
import rigcheck
import craft.load

warnings.filterwarnings("ignore", category=DeprecationWarning)
spec = craft.spec
GEOM = {"MESH", "CURVE", "SURFACE", "META", "FONT"}
EPS = 1e-4

warns, errors, notes = [], [], []
BOUNDS = {}  # geometry object name -> (lo, hi) world bounds as loaded, for the scale-snap check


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
        "parent_bone": ob.parent_bone if ob.parent and ob.parent_type == "BONE" else None,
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
            BOUNDS[name] = (lo, hi)
            # a rigid part on a bone is placed by the bone, so its own origin and rotation mean nothing
            if not inside and not d["parent_bone"]:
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


# ---- animation checks: pose the scene at every frame of an action and look for what a viewer would see

POP_MIN = 0.02        # m: a frame-to-frame jump must be at least this big to be a pop...
POP_RATIO = 4.0       # ...and this many times the point's median step
SEAM_MIN = 0.01       # m: last frame -> first frame jump that is worth a warning
PLANT_HEIGHT = 0.02   # m: within this of its lowest height over the clip, a foot is planted
SLIDE_SPEED = 0.015   # m/frame: a planted foot moving faster than this slides
FLIP_DEG = 90.0       # a rotation channel changing more than this in one frame is a flip
SHOW = 3              # parts named per finding
JERK_RATIO = 5.0      # a snap: the change in acceleration (third difference) this many times the point's median...
JERK_MIN = 0.02       # m: ...and at least this big
SCALE_MOVE = 0.25     # a scale channel moving geometry more than this share of the model's size in one frame is a snap


def named(items, fmt):
    """'a 34 cm, b 12 cm +3 more' from [(name, value)], biggest first."""
    names = {n for n, _ in items}
    items = sorted((it for it in items if not (it[0].endswith(">tip") and it[0][:-4] in names)),  # origin says it
                   key=lambda it: -it[1])
    text = ", ".join(fmt(n, v) for n, v in items[:SHOW])
    return text + (f" +{len(items) - SHOW} more" if len(items) > SHOW else "")


def check_pops(pos, frames, tracks, stepped):
    """A frame-to-frame jump much bigger than the point's usual step and than the steps on either side."""
    steps = np.linalg.norm(np.diff(pos, axis=0), axis=2)  # [frame step, track]
    found = {}
    for j, t in enumerate(tracks):
        st = steps[:, j]
        med = float(np.median(st))
        thr = max(POP_MIN, POP_RATIO * med)
        for i in range(len(st)):
            if st[i] <= thr or frames[i] in stepped:  # held (CONSTANT) keys jump on purpose
                continue
            near = max(st[i - 1] if i > 0 else 0.0, st[i + 1] if i + 1 < len(st) else 0.0)
            if st[i] > 2.5 * near:
                found.setdefault(i, []).append((t.label, float(st[i]), med))
    return [{"frames": [int(frames[i]), int(frames[i + 1])],
             "parts": [{"part": n, "cm": round(v * 100, 1)} for n, v, _ in found[i]],
             "typical_step_cm": round(max(m for _, _, m in found[i]) * 100, 2)} for i in sorted(found)]


def is_impact(z, i):
    """A landing: within the window starting at i the point falls fast (5+ cm in one frame) and is
    arrested within two frames (the fall slows to 30% or less). That is an impact, not a kink."""
    w = z[i:i + 6]
    drops = w[:-1] - w[1:]
    k = int(drops[:3].argmax())
    return bool(drops[k] >= 0.05 and drops[k + 1:k + 3].size and drops[k + 1:k + 3].min() <= 0.3 * drops[k])


def check_jerk(pos, frames, tracks, skip, circular):
    """Snaps: where the acceleration changes abruptly (third difference of position) with no pop. It is
    what reads as 'choppy': a jerky start, a keyframe that kinks the motion. A window is four consecutive
    frames; `skip` is the set of frames that are already explained (held keys, pops). With `circular` the
    clip is treated as a loop, so a kink at the loop point is found too."""
    n = len(pos)
    if n < 6:
        return [], []
    p = np.concatenate([pos, pos[:3]]) if circular else pos
    j3 = np.linalg.norm(p[3:] - 3 * p[2:-1] + 3 * p[1:-2] - p[:-3], axis=2)  # [window start, track]
    found, landings = {}, {}
    for j, t in enumerate(tracks):
        v = j3[:, j]
        thr = max(JERK_MIN, JERK_RATIO * float(np.median(v)))
        hot = [i for i in range(len(v)) if v[i] > thr
               and not any(frames[(i + k) % n] in skip for k in range(4))]
        if JERK_DEBUG:
            with open(JERK_DEBUG, "a") as dbg:
                dbg.write(f"jerk {t.label}: max {v.max() * 100:.2f} cm at f{frames[int(v.argmax())]}, median "
                          f"{np.median(v) * 100:.2f} cm, thr {thr * 100:.2f}\n")
        if hot:
            top = max(hot, key=lambda i: v[i])
            where = landings if is_impact(p[:, j, 2], int(top)) else found
            where.setdefault(int(top), []).append((t.label, float(v[top]), float(np.median(v))))

    # Parts riding on something that lands (an antenna, a tail, arms) are thrown by the same impact:
    # a snap on the same object within two frames of its landing is part of the landing, not a kink.
    owners = {t.label: t.ob for t in tracks}
    for i in list(found):
        for li, parts in landings.items():
            near = min(abs(i - li), len(j3) - abs(i - li)) if circular else abs(i - li)
            hit_obs = {owners[nm] for nm, _, _ in parts}
            if near <= 2 and all(owners[nm] in hit_obs for nm, _, _ in found[i]):
                parts.extend(found.pop(i))
                break

    def listed(d):
        return [{"frames": [int(frames[i]), int(frames[(i + 3) % n])],
                 "parts": [{"part": nm, "cm": round(v * 100, 1)} for nm, v, _ in d[i]],
                 "typical_cm": round(max(m for _, _, m in d[i]) * 100, 2)} for i in sorted(d)]
    return listed(found), listed(landings)


JERK_DEBUG = os.environ.get("BLENDER_CRAFT_JERK_DEBUG")  # a file to log every point's numbers to


def box_corners(lo, hi):
    return np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])


def scale_reach(slot, path, index):
    """How far (m) the geometry a scale channel drives sits from its pivot, along the scaled axis: a step of
    d in the channel moves the far end by d times this. For a bone, the rigid parts on it and on its child
    bones plus the bones themselves (skinned meshes count only through the bone lengths); for an object,
    its own geometry and its children's. 0 when nothing is drawn."""
    ident = slot.identifier if slot is not None else ""
    ob = bpy.data.objects.get(ident[2:]) if ident.startswith("OB") else None
    if ob is None:
        return 0.0
    bone, _ = anim_util.split_path(path)
    pts = []
    if bone is not None:
        pb = ob.pose.bones.get(bone)
        if pb is None:
            return 0.0
        names = {b.name for b in pb.bone.children_recursive} | {bone}
        for n in names:
            b = ob.data.bones[n]
            pts += [ob.matrix_world @ b.head_local, ob.matrix_world @ b.tail_local]
        owners = [o for o in bpy.data.objects if o.parent == ob and o.parent_type == "BONE" and o.parent_bone in names]
        owners += [c for o in owners for c in o.children_recursive]
        origin = ob.matrix_world @ pb.bone.head_local
        axis = (ob.matrix_world.to_3x3() @ pb.bone.matrix_local.to_3x3().col[index]).normalized()
    else:
        owners = [ob] + list(ob.children_recursive)
        origin = ob.matrix_world.translation
        axis = ob.matrix_world.to_3x3().col[index].normalized()
    for o in owners:
        if o.name in BOUNDS:
            pts += [tuple(c) for c in box_corners(*BOUNDS[o.name])]
    if not pts:
        return 0.0
    rel = np.array([tuple(p) for p in pts]) - np.array(tuple(origin))
    return float(np.abs(rel @ np.array(tuple(axis))).max())


def check_scale(act, frames, model):
    """A scale channel that moves geometry too far in one frame: the step times how far the part reaches from
    its pivot, against the model's size (like the pop check, for position). A small part (an eye) can blink
    in two frames; the whole body squashing in one is a pop."""
    out = []
    fcs = [fc for _, fc in anim_util.channels(act)]
    limit = max(POP_MIN, SCALE_MOVE * model)
    for slot, fc in anim_util.channels(act):
        if anim_util.split_path(fc.data_path)[1].split(".")[-1] not in ("scale", "delta_scale"):
            continue
        v = anim_util.eval_curve(fc, frames)
        steps = np.abs(np.diff(v))
        if steps.max(initial=0.0) < 1e-3:
            continue
        reach = scale_reach(slot, fc.data_path, fc.array_index)
        over = np.nonzero(steps * reach > limit)[0]
        for run in np.split(over, np.nonzero(np.diff(over) > 1)[0] + 1) if len(over) else []:
            i, j = int(run[0]), int(run[-1]) + 1  # one run of fast frames is one finding
            move = abs(v[j] - v[i]) * reach
            out.append({"channel": anim_util.channel_label(fc, fcs), "frames": [int(frames[i]), int(frames[j])],
                        "from": round(float(v[i]), 3), "to": round(float(v[j]), 3),
                        "cm": round(float(move) * 100, 1), "percent_of_model": round(float(move / model) * 100),
                        "frames_needed": int(math.ceil(1.5 * move / limit))})
    return out


def check_flips(act, frames):
    """Two ways a rotation channel spins the long way round: it changes more than 90 degrees in one frame,
    or two neighbouring keys differ by more than 180 degrees although the short way is under 90 (170 then
    -170: a 340 degree spin where 20 was meant). A full turn on purpose (0 to 360) is not reported."""
    out = []
    fcs = [fc for _, fc in anim_util.channels(act)]
    for _, fc in anim_util.channels(act):
        if anim_util.split_path(fc.data_path)[1].split(".")[-1] not in anim_util.ROTATION_PROPS:
            continue
        label = anim_util.channel_label(fc, fcs)
        found = []
        kps = sorted(fc.keyframe_points, key=lambda k: k.co.x)
        for a, b in zip(kps[:-1], kps[1:]):
            d = abs(math.degrees(b.co.y - a.co.y))
            short = min(d % 360, 360 - d % 360)
            if d > 180 and 1 < short < 90:
                found.append({"channel": label, "frames": [round(a.co.x), round(b.co.x)], "kind": "keys",
                              "from_deg": round(math.degrees(a.co.y), 1), "to_deg": round(math.degrees(b.co.y), 1),
                              "long_deg": round(d, 1), "short_deg": round(short, 1)})
        v = np.degrees(anim_util.eval_curve(fc, frames))
        for i in np.nonzero(np.abs(np.diff(v)) > FLIP_DEG)[0]:
            if not any(f["frames"][0] <= frames[i] < f["frames"][1] for f in found):  # already said by its keys
                found.append({"channel": label, "frames": [int(frames[i]), int(frames[i + 1])], "kind": "per_frame",
                              "from_deg": round(float(v[i]), 1), "to_deg": round(float(v[i + 1]), 1)})
        out += found
    return out


def check_seam(pos, tracks, frames, act):
    """Playback goes from the last frame straight back to the first: that step should look like any other.
    `pos` has one extra sample (frame_end + 1) when the action has Cycles modifiers."""
    cycles = anim_util.has_cycles(act)
    last = len(pos) - (2 if cycles else 1)
    lo, hi = int(frames[0]), int(frames[last])
    jumps, dups, off = [], [], []
    for j, t in enumerate(tracks):
        p = pos[:, j]
        wrap = float(np.linalg.norm(p[last] - p[0]))
        s0 = float(np.linalg.norm(p[1] - p[0]))
        s1 = float(np.linalg.norm(p[last] - p[last - 1]))
        if wrap > SEAM_MIN and wrap > 3 * max(s0, s1, 0.003):
            jumps.append((t.label, wrap))
        elif min(s0, s1) > 0.005 and wrap < 0.1 * min(s0, s1):
            dups.append(t.label)
        if cycles:
            d = float(np.linalg.norm(p[-1] - p[0]))
            if d > SEAM_MIN:
                off.append((t.label, d))
    out = []
    if jumps:
        out.append({"kind": "jump", "frames": [hi, lo],
                    "parts": [{"part": n, "cm": round(v * 100, 1)} for n, v in sorted(jumps, key=lambda it: -it[1])]})
    if dups:
        out.append({"kind": "duplicate", "frames": [hi, lo], "parts": dups})
    if off:
        out.append({"kind": "cycle", "frames": [hi + 1, lo],
                    "parts": [{"part": n, "cm": round(v * 100, 1)} for n, v in sorted(off, key=lambda it: -it[1])]})
    return out


def check_slide(pos, frames, tracks, fps, cyclic=False):
    """Planted = within PLANT_HEIGHT of the point's lowest height over the clip. A planted foot that moves
    sideways slides, unless it moves smoothly at one steady speed in one direction every time it plants:
    that is a walk in place (the ground moves instead of the character). Measured in world space."""
    sliding, treadmill = [], []
    for j, t in enumerate(tracks):
        if not anim_util.is_foot(t) or len(pos) < 3:
            continue
        p, fr = pos[:, j], np.array(frames)
        planted = p[:, 2] - p[:, 2].min() < PLANT_HEIGHT
        if cyclic and planted.any() and not planted.all():
            # start at the beginning of a plant so one that straddles the loop point stays in one piece
            start = next(i for i in range(len(p)) if planted[i] and not planted[i - 1])
            p, fr = np.roll(p, -start, axis=0), np.roll(fr, -start)
            p, fr = np.concatenate([p, p[:1]]), np.concatenate([fr, fr[:1]])
            planted = np.concatenate([np.roll(planted, -start), [planted[start]]])
        low = p[:, 2].min()
        hits = np.nonzero(planted)[0]
        for a, b in zip(hits[:-1], hits[1:]):  # one stance whose middle rides a little higher: bridge it
            if 1 < b - a <= 8 and (p[a:b, 2] - low < 2 * PLANT_HEIGHT).all():
                planted[a:b] = True
        h = p[1:, :2] - p[:-1, :2]
        speed = np.linalg.norm(h, axis=1)
        idx = np.nonzero(planted[:-1] & planted[1:])[0]  # steps where the foot stays planted
        runs, cur = [], []
        for i in idx:
            if cur and i != cur[-1] + 1:
                runs.append(cur)
                cur = []
            cur.append(i)
        if cur:
            runs.append(cur)
        runs = [r for r in runs if speed[r].max() > SLIDE_SPEED]  # only the plants that move
        if not runs:
            continue
        means = [float(speed[r].mean()) for r in runs]
        dirs = [h[r].sum(0) / (np.linalg.norm(h[r].sum(0)) or 1) for r in runs]
        steady = all(float(speed[r].std()) < 0.25 * float(speed[r].mean()) for r in runs if len(r) > 1)
        same_way = all(float(d @ dirs[0]) > 0.9 for d in dirs)
        same_speed = max(means) < 1.3 * min(means)
        every = np.concatenate([speed[r] for r in runs])
        mean = float(every.mean())
        info = {"part": t.label, "cm_per_frame": round(mean * 100, 2), "m_per_s": round(mean * fps, 3),
                "min_cm_per_frame": round(float(every.min()) * 100, 2),
                "max_cm_per_frame": round(float(every.max()) * 100, 2),
                "direction": [round(float(x), 2) for x in np.mean(dirs, axis=0)],
                "planted_runs": [[int(fr[r[0]]), int(fr[r[-1] + 1])] for r in runs]}
        (treadmill if steady and same_way and same_speed else sliding).append(info)
    return sliding, treadmill


def check_outside(act, labelled):
    """Keys beyond the frame range the action is limited to (except a loop's deliberate closing key)."""
    if not act.use_frame_range:
        return []
    lo, hi = act.frame_start, act.frame_end
    out = []
    for label, fc in labelled:
        kps = fc.keyframe_points
        first = min(kps, key=lambda k: k.co.x) if len(kps) else None
        # a loop's closing key (the first key one period on) is deliberate, so it is not reported
        far = [kp.co.x for kp in kps
               if (kp.co.x < lo - 1e-3 or kp.co.x > hi + 1e-3)
               and not (act.use_cyclic and abs(kp.co.x - (first.co.x + hi + 1 - lo)) < 1e-3)]
        if far:
            out.append({"channel": label, "frames": [round(f, 1) for f in far]})
    return out


def anim_checks(act, targets, fps, model):
    """Run every animation check on one action; returns the dict stored as actions[i]["checks"]."""
    lo, hi = int(round(act.frame_range[0])), int(round(act.frame_range[1]))
    cycles = anim_util.has_cycles(act)
    cyc = bool(act.use_cyclic or cycles)
    frames = list(range(lo, hi + 1 + (1 if cycles else 0)))
    chans = anim_util.channels(act)
    fcs = [fc for _, fc in chans]
    owners = {slot.identifier for slot, _ in chans if slot is not None}
    labelled = [(anim_util.channel_label(fc, fcs, slot.identifier[2:] if len(owners) > 1 and slot else None), fc)
                for slot, fc in chans]
    checks = {"frames": [lo, hi], "sampled": len(frames)}
    outside = check_outside(act, labelled)
    if outside:
        checks["keys_outside_range"] = outside
    flips = check_flips(act, frames)
    if flips:
        checks["euler_flips"] = flips
    scale = check_scale(act, frames, model)
    if scale:
        checks["scale_snaps"] = scale
    apart = rigcheck.check_parts(act, targets, lo, hi)
    if apart:
        checks["separated_parts"] = apart
    bent = rigcheck.check_joints(act, targets, list(range(lo, hi + 1)))
    if bent:
        checks["joint_flips"] = bent
    tracks = anim_util.candidate_tracks(act, targets)
    checks["tracked"] = len(tracks)
    if tracks and len(frames) >= 3:
        with anim_util.ActionPreview(act):
            pos = anim_util.sample_tracks(tracks, frames)
        n = hi - lo + 1
        main = frames[:n]
        stepped = anim_util.stepped_frames(act)
        pops = check_pops(pos[:n], main, tracks, stepped)
        if pops:
            checks["pops"] = pops
        seam = check_seam(pos, tracks, frames, act) if cyc else []
        if seam:
            checks["seam"] = seam
        explained = set(stepped) | {f for p in pops for f in range(p["frames"][0] - 3, p["frames"][1] + 4)}
        circular = cyc and not any(s["kind"] == "jump" for s in seam)  # a seam jump is already reported
        snaps, impacts = check_jerk(pos[:n], main, tracks, explained, circular)
        if snaps:
            checks["snaps"] = snaps
        if impacts:
            checks["impacts"] = impacts
        slide, tread = check_slide(pos[:n], main, tracks, fps, cyc)
        if slide:
            checks["foot_slide"] = slide
        if tread:
            checks["walk_in_place"] = tread
    return checks


def report_checks(name, c):
    """Turn a checks dict into warnings and notes: short sentences an agent can act on."""
    pre = f"action {name}: "
    for p in c.get("pops", [])[:4]:
        warns.append(pre + f"pop at f{p['frames'][0]}->f{p['frames'][1]}: "
                     + named([(x["part"], x["cm"]) for x in p["parts"]], lambda n, v: f"{n} jumps {v:g} cm")
                     + f" (typical step {p['typical_step_cm']:g} cm)")
    if len(c.get("pops", [])) > 4:
        warns.append(pre + f"{len(c['pops']) - 4} more pops")
    for f in c.get("euler_flips", [])[:4]:
        if f["kind"] == "keys":
            warns.append(pre + f"euler flip: {f['channel']} keys go {f['from_deg']:g} -> {f['to_deg']:g} deg "
                         f"(f{f['frames'][0]} to f{f['frames'][1]}): a {f['long_deg']:g} deg spin where "
                         f"{f['short_deg']:g} was probably meant; key the nearer angle (or ignore if it is a spin)")
        else:
            warns.append(pre + f"euler flip: {f['channel']} changes {abs(f['to_deg'] - f['from_deg']):g} deg in one "
                         f"frame (f{f['frames'][0]} {f['from_deg']:g} -> f{f['frames'][1]} {f['to_deg']:g})")
    for p in c.get("separated_parts", [])[:4]:
        warns.append(pre + f"parts separate: {p['a']} and {p['b']} touch at the start, then are {p['gap_cm']:g} cm "
                     f"apart at f{p['frames'][1]} (apart from f{p['frames'][0]}, {p['percent_of_model']}% of the "
                     "model's size): a part not following its neighbour, or IK out of reach; set obj[\"loose\"] = True "
                     "if it is meant to come apart")
    if len(c.get("separated_parts", [])) > 4:
        warns.append(pre + f"{len(c['separated_parts']) - 4} more separated pairs")
    for j in c.get("joint_flips", [])[:4]:
        if j["kind"] == "flip":
            fr = j["frames"]
            warns.append(pre + f"joint flip: {j['bone']} (on {j['parent']}) bends the other way at "
                         + ", ".join(f"f{f}" for f in fr[:SHOW]) + (f" +{len(fr) - SHOW} more" if len(fr) > SHOW else "")
                         + f" (bent up to {j['bend_deg']} deg): its pole or target flips side, or is zero or blended through zero")
        else:
            a, b = j["frames"]
            warns.append(pre + f"joint bends backward: {j['bone']} (on {j['parent']}) bends against its usual way, "
                         f"f{a}-f{b}, up to {j['bend_deg']} deg (past straight)")
    if len(c.get("joint_flips", [])) > 4:
        warns.append(pre + f"{len(c['joint_flips']) - 4} more joint flips")
    for sn in c.get("snaps", [])[:4]:
        warns.append(pre + f"snap at f{sn['frames'][0]}-f{sn['frames'][1]}: "
                     + named([(x["part"], x["cm"]) for x in sn["parts"]], lambda n, v: f"{n} acceleration jumps {v:g} cm")
                     + f" (typical {sn['typical_cm']:g} cm): reads as choppy, ease into or out of the key")
    if len(c.get("snaps", [])) > 4:
        warns.append(pre + f"{len(c['snaps']) - 4} more snaps")
    for im in c.get("impacts", [])[:3]:
        notes.append(pre + f"impact at f{im['frames'][0]}-f{im['frames'][1]}: "
                     + named([(x["part"], x["cm"]) for x in im["parts"]], lambda n, v: f"{n} stops dead ({v:g} cm)")
                     + " (a fast fall arrested within two frames: a landing, fine if it should hit hard)")
    for sc_ in c.get("scale_snaps", [])[:4]:
        warns.append(pre + f"scale snap: {sc_['channel']} goes {sc_['from']:g} -> {sc_['to']:g} between "
                     f"f{sc_['frames'][0]} and f{sc_['frames'][1]}, moving geometry {sc_['cm']:g} cm "
                     f"({sc_['percent_of_model']}% of the model's size) in about a frame: spread it over "
                     f"{sc_['frames_needed']}+ frames or make the change smaller")
    for s in c.get("seam", []):
        a, b = s["frames"]
        if s["kind"] == "jump":
            warns.append(pre + "seam: " + named([(x["part"], x["cm"]) for x in s["parts"]],
                                                lambda n, v: f"{n} jumps {v:g} cm")
                         + f" from last frame (f{a}) to first (f{b}) when it loops")
        elif s["kind"] == "duplicate":
            warns.append(pre + f"seam: {', '.join(s['parts'][:SHOW])} don't move from f{a} to f{b} though they move "
                         "before and after: the last frame repeats the first (a hitch every loop)")
        else:
            warns.append(pre + "seam: " + named([(x["part"], x["cm"]) for x in s["parts"]],
                                                lambda n, v: f"{n} is {v:g} cm off")
                         + f" at f{a} vs f{b} (the Cycles period doesn't match the frame range)")
    for s in c.get("foot_slide", []):
        warns.append(pre + f"foot slide: {s['part']} moves {s['min_cm_per_frame']:g}-{s['max_cm_per_frame']:g} "
                     f"cm/frame (mean {s['cm_per_frame']:g} = {s['m_per_s']:g} m/s) while planted, "
                     + ", ".join(f"f{a}-{b}" for a, b in s["planted_runs"][:4])
                     + ", world space: not steady, so it slides against the ground at any constant move speed")
    for t in c.get("walk_in_place", []):
        notes.append(pre + f"walk in place: planted {t['part']} moves {t['cm_per_frame']:g} cm/frame = "
                     f"{t['m_per_s']:g} m/s in world space at a steady speed (right for an in-place walk; a "
                     f"character that travels should move {t['m_per_s']:g} m/s the other way)")
    groups = {}
    for o in c.get("keys_outside_range", []):
        groups.setdefault(tuple(o["frames"][:4]), []).append(o["channel"])
    for frames, chans in list(groups.items())[:3]:
        notes.append(pre + "keys outside the frame range (" + ", ".join(f"f{f:g}" for f in frames) + ") on "
                     + ", ".join(chans[:SHOW]) + (f" +{len(chans) - SHOW} more" if len(chans) > SHOW else "")
                     + ": ignored by playback and export")


def model_size(objects):
    """The largest dimension of everything visible, as loaded (m)."""
    gx = [o for o in objects if "bounds_min" in o and not o["hidden"]]
    if not gx:
        return 1.0
    lo = np.min([o["bounds_min"] for o in gx], axis=0)
    hi = np.max([o["bounds_max"] for o in gx], axis=0)
    return float((hi - lo).max()) or 1.0


def inspect_actions(model):
    out = []
    fps = bpy.context.scene.render.fps / (bpy.context.scene.render.fps_base or 1)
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
        if fcs and targets:
            d["checks"] = anim_checks(act, targets, fps, model)
            report_checks(act.name, d["checks"])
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
    if any(abs(r) > 0.05 for r in o["rotation_deg"]) and not o.get("parent_bone"):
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
        c = a.get("checks")
        if c:
            bad = [k for k in ("pops", "snaps", "scale_snaps", "euler_flips", "separated_parts", "joint_flips", "seam", "foot_slide",
                                    "keys_outside_range") if c.get(k)]
            lines.append(f"  checks: {c['sampled']} frames, {c['tracked']} points followed: "
                         + ("all clear" if not bad else "see " + ", ".join(bad))
                         + (" (walk in place)" if c.get("walk_in_place") else ""))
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
    actions = inspect_actions(model_size(objects))
    if rigcheck.SPENT["skipped"]:
        notes.append(f"parts-separate check skipped for {len(rigcheck.SPENT['skipped'])} action(s) "
                     f"({', '.join(rigcheck.SPENT['skipped'][:SHOW])}...): the scene is heavy, run it on fewer actions")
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
