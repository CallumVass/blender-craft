"""The Roblox preset of `blender-craft export --for roblox`: FBX settings, units, a parts.json and the checks.

Called by export.py. The script models in metres (1 stud = 0.28 m, so `k` = 1/0.28) or, with --studs, directly
in studs (k = 1). The preset never edits the script's geometry for scale: the FBX exporter's `global_scale` = k
with "FBX Units Scale" bakes it into the vertices, and the scene unit system is set to None as Roblox's Blender
guide asks. Roblox coordinates are Blender's (x, y, z) -> (-x, z, y) times k: the model's front (-Y) lands
on Roblox -Z (LookVector), its own left (+X) on Roblox -X, up on +Y.

Static models (no armature) become separate parts, one flat colour each, transforms applied, every origin at the
model pivot (the scene origin = bottom centre) except parts with a `joint` custom property (a point, in the
script's units): their origin goes there, so a Motor6D or a tween turns them about it. A model with an armature
is exported as a skinned rig: nothing is moved, and one clip goes in the file.
"""

import json
import os
import re
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

import anim_util

STUD_M = 0.28
LIMIT = 20000  # triangles per mesh
GENERIC = re.compile(r"^(Cube|Cylinder|Sphere|Plane|Mesh|Icosphere|Torus|Circle|Cone|Text)(\.\d+)?$")
ANCHOR = re.compile(r"^anchor[_.\- ]?(.+)$", re.I)
OK_NODES = {"OUTPUT_MATERIAL", "BSDF_PRINCIPLED", "TEX_IMAGE", "NORMAL_MAP", "UVMAP", "MAPPING", "TEX_COORD"}
R15 = ["Root", "HumanoidRootNode", "LowerTorso", "UpperTorso", "Head", "LeftUpperArm", "LeftLowerArm", "LeftHand",
       "RightUpperArm", "RightLowerArm", "RightHand", "LeftUpperLeg", "LeftLowerLeg", "LeftFoot",
       "RightUpperLeg", "RightLowerLeg", "RightFoot"]


def rb(v, k=1.0):
    """A Blender vector as a Roblox one (studs, Y up, front at -Z)."""
    return np.array([-v[0], v[2], v[1]], dtype=float) * k


def hexcolor(rgb):
    """Linear Blender colour -> '#rrggbb' sRGB."""
    def enc(c):
        c = min(max(c, 0.0), 1.0)
        return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return "#" + "".join(f"{round(enc(c) * 255):02x}" for c in rgb[:3])


def r3(v):
    return [round(float(c), 3) + 0.0 for c in v]


def material_info(m):
    """A material as a flat Roblox part colour: {color, glow, textured, notes}; notes say what won't survive."""
    info = {"color": "#cccccc", "glow": False, "textured": False, "name": m.name if m else None, "notes": []}
    warn = info["notes"].append
    if m is None:
        return info
    b = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if m.use_nodes else None
    if b is None:
        info["color"] = hexcolor(m.diffuse_color)
        warn(f"no Principled BSDF, so the colour is the viewport colour")
        return info
    bc = b.inputs["Base Color"]
    info["color"] = hexcolor(bc.default_value)
    if bc.is_linked:
        src = bc.links[0].from_node
        if src.type == "TEX_IMAGE":
            info["textured"] = True
            warn(f"image texture on Base Color; it imports as a texture, not as a flat colour "
                 "(parts.json keeps the Base Color value)")
        else:
            warn(f"Base Color comes from a {src.type.lower()} node, which doesn't export; "
                 "parts.json has the plain Base Color value. Bake it to an image or use a flat colour")
    odd = sorted({n.type.lower() for n in m.node_tree.nodes if n.type not in OK_NODES}) if m.use_nodes else []
    if odd and not (bc.is_linked and bc.links[0].from_node.type != "TEX_IMAGE"):
        warn(f"nodes that won't survive the export ({', '.join(odd)})")
    em, st = b.inputs["Emission Color"], b.inputs["Emission Strength"]
    if st.default_value > 0 and (em.is_linked or max(em.default_value[:3]) > 0.01):
        info["glow"] = True
        if not em.is_linked:
            info["color"] = hexcolor(em.default_value)
    if b.inputs["Alpha"].default_value < 1 or b.inputs["Transmission Weight"].default_value > 0.1:
        warn(f"transparent; set Transparency (or Material = Glass) on the part in game")
    return info


class Part:
    """One mesh object measured in the script's world space, then in Roblox studs."""

    def __init__(self, ob, dg, k, warn, infos):
        self.ob = ob
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        n = len(me.vertices)
        co = np.empty(n * 3)
        me.vertices.foreach_get("co", co)
        w = np.array(ob.matrix_world)
        co = co.reshape(-1, 3) @ w[:3, :3].T + w[:3, 3]
        self.pts = np.stack([-co[:, 0], co[:, 2], co[:, 1]], axis=1) * k if n else np.zeros((0, 3))
        me.calc_loop_triangles()
        self.tris = len(me.loop_triangles)
        idx = np.empty(len(me.polygons), dtype=int)
        me.polygons.foreach_get("material_index", idx)
        slots = ob.material_slots
        self.mats = sorted({slots[i].material.name if i < len(slots) and slots[i].material else None
                            for i in idx}, key=str)
        ev.to_mesh_clear()
        used = [slots[i].material for i in sorted(set(idx)) if i < len(slots) and slots[i].material] or [None]
        for m in used:
            infos.setdefault(m.name if m else None, material_info(m))
        self.infos = [infos[m.name if m else None] for m in used]
        self.info = self.infos[0]  # the colour of a one-material part
        j = ob.get("joint")
        self.joint = None
        if j is not None:
            try:
                self.joint = Vector(tuple(float(c) for c in j))
                if len(self.joint) != 3:
                    raise ValueError
            except (TypeError, ValueError):
                warn(f"{ob.name}: custom property joint must be a point (x, y, z); ignored")


def anchors_of(scene_objs, k):
    """Empties called anchor_<name>: position and normal (their +Z axis) in Roblox coordinates."""
    out = {}
    for ob in scene_objs:
        m = ANCHOR.match(ob.name) if ob.type == "EMPTY" else None
        if m:
            n = np.array(ob.matrix_world.to_3x3() @ Vector((0, 0, 1)))
            n = n / (np.linalg.norm(n) or 1.0)
            out[m.group(1)] = {"pos": r3(rb(ob.matrix_world.translation, k)), "normal": r3(rb(n))}
    return out


def inspect_rig(arms, parts, k, warn):
    """Roblox's rig rules (art/modeling/specifications): frozen armature, root at 0, <= 4 influences."""
    for a in arms:
        m = np.array(a.matrix_world.to_3x3())
        if not np.allclose(m, np.eye(3), atol=1e-4) or np.linalg.norm(a.matrix_world.translation) > 1e-4:
            warn(f"armature {a.name}: transforms are not frozen (needs location 0, rotation 0, scale 1)")
        roots = [b for b in a.data.bones if b.parent is None]
        for b in roots:
            if np.linalg.norm(rb(a.matrix_world @ b.head_local, k)) > 0.01:
                warn(f"armature {a.name}: root bone {b.name} is not at 0, 0, 0 (Roblox expects the root there)")
        names = {b.name for b in a.data.bones}
        if names & {"HumanoidRootNode", "LowerTorso", "UpperTorso"}:
            missing = [n for n in R15 if n not in names]
            if missing:
                warn(f"armature {a.name} looks like an R15 rig but lacks bones: {', '.join(missing)}")
        for p in parts:
            vg = {g.index for g in p.ob.vertex_groups if g.name in names}
            if not vg:
                continue
            over = sum(1 for v in p.ob.data.vertices if sum(1 for g in v.groups if g.group in vg and g.weight > 0) > 4)
            if over:
                warn(f"{p.ob.name}: {over} vertices have more than 4 bone influences (Roblox's limit)")
    if any(c.constraints for a in arms for c in a.pose.bones):
        warn("bones have constraints or IK; run anim.bake_clips before export so the keys are plain")


def prepare_static(parts):
    """Bake each part's world transform and modifiers into its mesh and put its origin at the model pivot (the
    scene origin) or its `joint` point. Parts with shape keys are left as they are."""
    dg = bpy.context.evaluated_depsgraph_get()
    for p in parts:
        ob = p.ob
        if ob.type != "MESH" or ob.data.shape_keys:
            continue
        me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        origin = p.joint if p.joint is not None else Vector()
        me.transform(Matrix.Translation(-origin) @ ob.matrix_world)
        ob.modifiers.clear()
        ob.parent = None
        ob.matrix_parent_inverse = Matrix.Identity(4)
        ob.data = me
        ob.matrix_world = Matrix.Translation(origin)
        ob.animation_data_clear()


def skin_attached(arms, objs):
    """Roblox imports bone-parented parts (rig.attach) as a heap: no bones, the parts on flat Motor6Ds from a root,
    poses matching no part. Turn them into real skinning: modifiers applied at the rest pose, one vertex group
    (the bone) at full weight, an Armature modifier, joined into one mesh per material (one colour each, named
    <armature>_<material>). Returns the new mesh list in place of the attached parts and a note, or None."""
    attached = [o for o in objs if o.type == "MESH" and o.parent in arms and o.parent_type == "BONE"]
    if not attached:
        return objs, None
    keep = [o for o in objs if o not in attached]  # before the join removes objects
    for a in arms:
        a.data.pose_position = "REST"
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    groups = {}
    for ob in attached:
        arm, bone = ob.parent, ob.parent_bone
        world = ob.matrix_world.copy()
        me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        me.transform(world)
        ob.modifiers.clear()
        ob.parent, ob.parent_type = None, "OBJECT"
        ob.data = me
        ob.matrix_world = Matrix.Identity(4)
        ob.vertex_groups.clear()
        ob.vertex_groups.new(name=bone).add(list(range(len(me.vertices))), 1.0, "REPLACE")
        mat = ob.active_material
        groups.setdefault((arm, mat.name if mat else None), []).append(ob)
    made = []
    for (arm, mname), obs in groups.items():
        first = obs[0]
        if len(obs) > 1:
            with bpy.context.temp_override(active_object=first, selected_editable_objects=obs):
                bpy.ops.object.join()
        first.name = f"{arm.name}_{mname or 'Part'}"
        first.parent = arm
        first.matrix_parent_inverse = arm.matrix_world.inverted()
        mod = first.modifiers.new("Armature", "ARMATURE")
        mod.object = arm
        made.append(first)
    note = (f"skinned {len(attached)} bone-parented parts (rig.attach) into {len(made)} meshes, one per material: "
            "Roblox imports bone-parented parts as a heap of Motor6Ds, not a rig")
    return keep + made, note


def pick_clip(arms, name, die):
    """The one action to export. Roblox takes a single animation per file, so several need --clip."""
    acts = sorted((a for a in bpy.data.actions if anim_util.fcurves_of(a)), key=lambda a: a.name)
    if name:
        act = bpy.data.actions.get(name)
        if act is None or act not in acts:
            die(f"no clip named {name!r}; clips: " + (", ".join(a.name for a in acts) or "none"))
        return act
    if len(acts) > 1:
        die("Roblox imports one animation per file: pass --clip NAME (one of: " + ", ".join(a.name for a in acts)
            + "), once per clip")
    return acts[0] if acts else None


def use_clip(arms, act):
    """Make `act` the only action the FBX exporter sees, and the timeline its range."""
    for ob in bpy.data.objects:
        if ob.animation_data:
            for t in list(ob.animation_data.nla_tracks):
                ob.animation_data.nla_tracks.remove(t)
            ob.animation_data.action = None
    ad = arms[0].animation_data or arms[0].animation_data_create()
    ad.action = act
    if len(act.slots):
        from bpy_extras import anim_utils
        slot = anim_utils.action_get_first_suitable_slot(act, "OBJECT")
        if slot is not None:
            ad.action_slot = slot
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = int(act.frame_range[0]), int(act.frame_range[1])
    sc.frame_set(sc.frame_start)  # the pose the file's static transforms are written in


def export_fbx(dest, arms, anim, k):
    """Roblox's documented FBX settings (art/blender, art/modeling/export-requirements), plus toy-factory's."""
    sc = bpy.context.scene
    sc.unit_settings.system = "NONE"
    sc.unit_settings.scale_length = 1.0
    types = {"MESH", "ARMATURE"} | ({"EMPTY"} if arms else set())
    bpy.ops.export_scene.fbx(
        filepath=dest, use_selection=True, object_types=types, use_mesh_modifiers=True,
        global_scale=k, apply_unit_scale=True,
        apply_scale_options="FBX_SCALE_UNITS",  # custom scale into the data, the unit into the header
        bake_space_transform=True, axis_forward="Z", axis_up="Y",
        mesh_smooth_type="EDGE", add_leaf_bones=False, use_armature_deform_only=bool(arms),
        bake_anim=anim, bake_anim_use_all_actions=False, bake_anim_use_nla_strips=False,
        bake_anim_force_startend_keying=True, path_mode="COPY", embed_textures=True)


def raw_reimport(dest):
    """Import the FBX with no axis conversion: the numbers Roblox sees (Y up, front toward -Z)."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=dest, use_manual_orientation=True, axis_forward="Y", axis_up="Z",
                             global_scale=1.0)
    out = {"parts": {}, "bones": 0, "actions": 0, "bad_transform": [], "skinned": 0}
    allp = []
    sc = bpy.context.scene
    if bpy.data.actions:  # at the clip's first frame, as the source was measured
        sc.frame_set(int(min(a.frame_range[0] for a in bpy.data.actions)))
    for ob in bpy.context.scene.objects:
        if ob.type == "ARMATURE":
            out["bones"] += len(ob.data.bones)
        if ob.type != "MESH":
            continue
        co = np.empty(len(ob.data.vertices) * 3)
        ob.data.vertices.foreach_get("co", co)
        w = np.array(ob.matrix_world)
        pts = co.reshape(-1, 3) @ w[:3, :3].T + w[:3, 3]
        out["parts"][ob.name] = {"tris": sum(p.loop_total - 2 for p in ob.data.polygons), "n": len(pts)}
        if any(m.type == "ARMATURE" for m in ob.modifiers) and ob.vertex_groups:
            out["skinned"] += 1
        allp.append(pts)
        if any(abs(c - 1) > 1e-3 for c in ob.scale) or any(abs(c) > 1e-3 for c in ob.rotation_euler):
            out["bad_transform"].append(ob.name)
    out["actions"] = len([a for a in bpy.data.actions if anim_util.fcurves_of(a)])
    out["pts"] = np.concatenate(allp) if allp else np.zeros((0, 3))
    return out


def run(spec, objs, die, size_text):
    """The whole Roblox export: measure, convert, write the FBX and parts.json, re-import, check, report."""
    dest = spec["to"]
    k = 1.0 if spec.get("studs") else 1.0 / STUD_M
    warns = []
    warn = warns.append
    if os.path.splitext(dest)[1].lower() != ".fbx":
        die("--for roblox writes .fbx (Roblox's importer also reads .gltf, but this preset is the FBX one)")
    if spec.get("keep_modifiers"):
        warn("--keep-modifiers is ignored: the importer needs the final mesh")
    skip = [o.name for o in objs if o.type in ("CURVE", "SURFACE", "META", "FONT")]
    if skip:
        warn("not exported (convert to a mesh first): " + ", ".join(skip))
    arms = [o for o in objs if o.type == "ARMATURE"]
    act = None
    if arms:
        objs, skinned = skin_attached(arms, objs)
        if skinned:
            print("export: " + skinned, flush=True)
        for a in arms:  # measured at the rest pose: Roblox's bind pose, and what the re-import reads
            a.data.pose_position = "REST"
        act = pick_clip(arms, spec.get("clip"), die)
        if act:
            use_clip(arms, act)
    elif spec.get("clip"):
        die("--clip needs an armature: a part-by-part model has no animation to export")
    dg = bpy.context.evaluated_depsgraph_get()
    infos = {}
    parts = [Part(o, dg, k, warn, infos) for o in objs if o.type == "MESH" and len(o.data.polygons)]
    for key, info in infos.items():  # each material's notes once, with the parts that use it
        users = [p.ob.name for p in parts if info in p.infos]
        for note in info["notes"]:
            warn(f"material {key}: {note} (on {', '.join(users[:3])}{f' and {len(users) - 3} more' if len(users) > 3 else ''})")
    if not parts:
        die("nothing to export: no mesh with faces")
    anchors = anchors_of(bpy.context.scene.objects, k)

    pts = np.concatenate([p.pts for p in parts])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    size = hi - lo
    total = sum(p.tris for p in parts)
    tol = max(0.05, 0.01 * float(size.max()))
    centre = np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2])
    if np.abs(centre).max() > tol:
        warn(f"the pivot is not at the bottom centre: the model's bottom centre is at Roblox "
             f"({centre[0]:.2f}, {centre[1]:.2f}, {centre[2]:.2f}) studs, not 0, 0, 0. In the script centre it on the "
             "origin in X and Y and rest it on z = 0")
    for p in parts:
        if p.tris > LIMIT:
            warn(f"{p.ob.name}: {p.tris} triangles, over Roblox's {LIMIT} per mesh; split it or lower bevels/subdivision")
        if len([m for m in p.mats if m]) > 1:
            warn(f"{p.ob.name}: {len(p.mats)} materials; Roblox takes one per mesh, so split it into one mesh per colour")
        if None in p.mats:
            warn(f"{p.ob.name}: faces without a material get Roblox's default colour")
        if GENERIC.match(p.ob.name):
            warn(f"{p.ob.name}: a default name; name parts for what they are (parts.json and the game use it)")
    if arms:
        inspect_rig(arms, parts, k, warn)
    for p in parts:
        if p.joint is not None and arms:
            warn(f"{p.ob.name}: joint is ignored on a skinned rig; the bones are the pivots")
    if not arms and any(o.animation_data and o.animation_data.action for o in bpy.data.objects):
        warn("object animation is not exported; animate the parts in game, or build a skinned rig")
    if not arms and bpy.data.actions and any(anim_util.fcurves_of(a) for a in bpy.data.actions):
        warn("clips without an armature are dropped from the FBX")

    if not arms:
        prepare_static(parts)
    for a in arms:
        a.data.pose_position = "POSE"

    bpy.ops.object.select_all(action="DESELECT")
    chosen = [o for o in objs if o.type in ("MESH", "ARMATURE") or (arms and o.type == "EMPTY"
                                                                  and not ANCHOR.match(o.name))]
    for o in chosen:
        o.select_set(True)
    bpy.context.view_layer.objects.active = parts[0].ob
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    export_fbx(dest, arms, bool(act), k)
    if not os.path.exists(dest):
        die(f"the exporter did not write {dest}")

    meta = {
        "asset": os.path.splitext(os.path.basename(dest))[0],
        "file": os.path.basename(dest),
        "units": "studs", "frame": "Roblox: X right, Y up, the front faces -Z (LookVector)",
        "tris": total, "triangle_limit": LIMIT,
        "size_studs": {"x": round(float(size[0]), 2), "y": round(float(size[1]), 2), "z": round(float(size[2]), 2)},
        "bbox_min": r3(lo), "bbox_max": r3(hi),
        "parts": {},
        "glow": [p.ob.name for p in parts if p.info["glow"]],
        "anchors": anchors,
    }
    for p in parts:
        e = {"color": p.info["color"], "tris": p.tris}
        if p.info["glow"]:
            e["glow"] = True
        if p.info["textured"]:
            e["textured"] = True
        if p.joint is not None and not arms:
            e["pivot"] = r3(rb(p.joint, k))
        meta["parts"][p.ob.name] = e
    if arms:
        meta["rig"] = {"bones": [b.name for a in arms for b in a.data.bones], "clip": act.name if act else None}
    pj = os.path.splitext(dest)[0] + ".parts.json"
    text = json.dumps(meta, indent=1)
    with open(pj, "w") as f:  # numbers on one line: [x, y, z]
        f.write(re.sub(r"\[\s+([-\d.,\se+]+?)\s+\]", lambda m: "[" + re.sub(r"\s+", " ", m.group(1)) + "]", text) + "\n")

    big = max(parts, key=lambda p: p.tris)
    big_name, big_tris, n_parts = big.ob.name, big.tris, len(parts)
    n_bones, clip_name = sum(len(a.data.bones) for a in arms), act.name if act else None
    out = raw_reimport(dest)  # replaces the scene: nothing above may be touched after this
    problems = []
    got = out["pts"]
    if len(out["parts"]) != n_parts:
        problems.append(f"parts {n_parts} -> {len(out['parts'])}")
    if out["bones"] != n_bones:
        problems.append("bones went missing" if out["bones"] else "the skeleton went missing")
    if n_bones and out["skinned"] < len(out["parts"]):
        problems.append(f"{len(out['parts']) - out['skinned']} of {len(out['parts'])} meshes are not skinned to the "
                        "rig: Roblox only moves skinned meshes with bones")
    if clip_name and not out["actions"]:
        problems.append("the animation went missing")
    if sum(v["tris"] for v in out["parts"].values()) != total:
        problems.append(f"tris {total} -> {sum(v['tris'] for v in out['parts'].values())}")
    glo = ghi = np.zeros(3)
    if len(got):
        glo, ghi = got.min(axis=0), got.max(axis=0)
        bt = 0.01 + 0.002 * float(size.max())
        if np.abs(glo - lo).max() > bt or np.abs(ghi - hi).max() > bt:
            problems.append(f"the file's bounding box x {glo[0]:.2f}..{ghi[0]:.2f} y {glo[1]:.2f}..{ghi[1]:.2f} "
                            f"z {glo[2]:.2f}..{ghi[2]:.2f} is not the expected x {lo[0]:.2f}..{hi[0]:.2f} "
                            f"y {lo[1]:.2f}..{hi[1]:.2f} z {lo[2]:.2f}..{hi[2]:.2f} (scale or axes)")
        elif len(got) == len(pts) and np.abs(got.mean(axis=0) - pts.mean(axis=0)).max() > bt:
            problems.append("the model is mirrored or turned in the file: its centre of mass moved")
    if out["bad_transform"] and not n_bones:
        warn("transforms are not applied on re-import: " + ", ".join(out["bad_transform"]))
    ok = "ok" if not problems else "WRONG"

    print(f"export: {os.path.basename(dest)} {size_text(dest)} for Roblox (1 stud = {STUD_M} m; "
          + ("modelled in studs" if spec.get("studs") else "converted from metres") + ")", flush=True)
    print(f"  size     {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} studs (X wide, Y tall, Z deep)", flush=True)
    print(f"  parts    {n_parts}, {total} tris; largest {big_name} {big_tris} of {LIMIT}"
          + (f"; glow: {', '.join(meta['glow'])}" if meta["glow"] else ""), flush=True)
    if n_bones:
        print(f"  rig      {n_bones} bones, clip {clip_name or 'none'}", flush=True)
    print(f"  reimport raw file axes (no conversion): x {glo[0]:.2f}..{ghi[0]:.2f}  y(up) {glo[1]:.2f}..{ghi[1]:.2f}  "
          f"z {glo[2]:.2f}..{ghi[2]:.2f}  front at z {glo[2]:.2f} = Roblox -Z, bottom at y {glo[1]:.2f}  ({ok})", flush=True)
    if anchors:
        print("  anchors  " + ", ".join(f"{n} {tuple(a['pos'])}" for n, a in anchors.items()), flush=True)
    print(f"  wrote    {os.path.basename(pj)}", flush=True)
    for w in warns:
        print("  warning: " + w, flush=True)
    for pr in problems:
        print("  PROBLEM: " + pr, file=sys.stderr, flush=True)
    if problems:
        die("the re-imported file does not match the model")
