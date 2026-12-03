"""blender-craft export: write the subject to .glb/.gltf, .fbx or .obj, then check the file by re-importing it.

Spec: to (path), ext, no_anim, selected (a collection name), keep_modifiers, draco, source, and for the Roblox
preset (roblox.py) target, studs, clip.

What goes out: visible mesh/curve/text/armature/empty objects (cameras and lights are left out), or only
those in the collection named by `selected`, plus the armatures and parents they need. Modifiers are
applied unless keep_modifiers. Each action becomes its own clip (glTF) or take (FBX).

Verification: the file is imported into an empty scene and compared with the source (meshes, triangles,
materials, actions, bones); exits non-zero if every mesh, or every animation, went missing.
"""

import os
import sys
import warnings

import bpy

import anim_util
import craft
import craft.load
import roblox
import web

warnings.filterwarnings("ignore", category=DeprecationWarning)
spec = craft.spec
ext = spec["ext"]
dest = spec["to"]
EXPORTABLE = {"MESH", "CURVE", "SURFACE", "META", "FONT", "ARMATURE", "EMPTY"}


def die(msg):
    print("export: " + msg, file=sys.stderr, flush=True)
    sys.stdout.flush()
    os._exit(1)


def usable(ob):
    return not ob.hide_render and not ob.hide_viewport and ob.type in EXPORTABLE


def export_set():
    """Objects to write: everything visible, or one collection, plus what they need to work."""
    if spec.get("selected"):
        col = bpy.data.collections.get(spec["selected"])
        if col is None:
            die(f"no collection named {spec['selected']!r}; collections: "
                + (", ".join(c.name for c in bpy.data.collections) or "none"))
        objs = [o for o in col.all_objects if usable(o)]
    else:
        objs = [o for o in bpy.context.scene.objects if usable(o)]
    chosen = set(objs)
    for ob in list(objs):  # armatures that skin them, and every ancestor, so the hierarchy survives
        need = [m.object for m in ob.modifiers if m.type == "ARMATURE" and m.object]
        p = ob.parent
        while p:
            need.append(p)
            p = p.parent
        chosen.update(need)
    return [o for o in bpy.context.scene.objects if o in chosen]


def summary(objs, apply_modifiers):
    """The numbers the source and the re-imported file are compared on."""
    dg = bpy.context.evaluated_depsgraph_get()
    # bone-display helper meshes (the glTF importer adds an icosphere) are not part of the model
    shapes = {pb.custom_shape for o in objs if o.type == "ARMATURE" for pb in o.pose.bones if pb.custom_shape}
    meshes = [o for o in objs if o.type in ("MESH", "CURVE", "SURFACE", "META", "FONT") and o not in shapes]
    tris, count, mats = 0, 0, set()
    for ob in meshes:
        ev = ob.evaluated_get(dg) if apply_modifiers else ob
        me = ev.to_mesh() if apply_modifiers else ob.data
        if len(me.polygons):
            count += 1
            tris += sum(p.loop_total - 2 for p in me.polygons)
        if apply_modifiers:
            ev.to_mesh_clear()
        mats.update(s.material.name for s in ob.material_slots if s.material)
    arms = [o for o in objs if o.type == "ARMATURE"]
    return {"meshes": count, "tris": tris, "materials": len(mats),
            "action_names": sorted(a.name for a in bpy.data.actions if anim_util.fcurves_of(a)),
            "actions": len([a for a in bpy.data.actions if anim_util.fcurves_of(a)]),
            "bones": sum(len(a.data.bones) for a in arms)}


def queue_loose_actions(objs):
    """The glTF exporter writes the active action and NLA actions. An action nothing is using would be
    skipped, so park it on an NLA track of the object it animates (the file is never saved)."""
    for act in bpy.data.actions:
        if not anim_util.fcurves_of(act):
            continue
        targets = anim_util.action_targets(act)
        if any(i.animation_data and i.animation_data.action == act for i, _ in targets):
            continue
        if any(s.action == act for o in bpy.data.objects if o.animation_data
               for t in o.animation_data.nla_tracks for s in t.strips):
            continue
        owner = next(((i, s) for i, s in targets if isinstance(i, bpy.types.Object) and i in objs), None)
        if owner is None:
            continue
        ob, slot = owner
        ad = ob.animation_data or ob.animation_data_create()
        track = ad.nla_tracks.new()
        track.name = act.name
        strip = track.strips.new(act.name, int(act.frame_range[0]), act)
        if slot is not None:
            try:
                strip.action_slot = slot
            except (TypeError, RuntimeError):
                pass


def select(objs):
    bpy.ops.object.select_all(action="DESELECT")
    for ob in objs:
        ob.select_set(True)
    first = next((o for o in objs if o.type == "MESH"), objs[0])
    bpy.context.view_layer.objects.active = first


DATA_COLOURS = {"curvature"}  # colour attributes the kit writes as data, never meant as vertex colours


def drop_data_colours(objs):
    """mesh.curvature() is data for mat.wear(), not a colour. Exported, it becomes a vertex colour that
    three.js multiplies into the base colour (near black) and the glTF importer splits each material
    over. The file is never saved, so dropping it before export costs nothing."""
    for me in {o.data for o in objs if o.type == "MESH"}:
        for name in DATA_COLOURS & {a.name for a in me.color_attributes}:
            me.color_attributes.remove(me.color_attributes[name])


def export_gltf(objs, apply_modifiers):
    anim = not spec.get("no_anim")
    kwargs = dict(
        filepath=dest,
        export_format="GLB" if ext == ".glb" else "GLTF_SEPARATE",
        use_selection=True,
        export_apply=apply_modifiers,
        export_materials="EXPORT",
        export_animations=anim,
        export_yup=True,  # glTF is +Y up; the exporter converts from Blender's +Z up
        export_skins=True,
        export_cameras=False,
        export_lights=False,
    )
    if anim:
        kwargs["export_animation_mode"] = "ACTIONS"  # one clip per action
        kwargs["export_force_sampling"] = True
        queue_loose_actions(objs)
    if spec.get("draco"):
        kwargs["export_draco_mesh_compression_enable"] = True
    if apply_modifiers and any(o.type == "MESH" and o.data.shape_keys for o in objs):
        # the exporter can't apply modifiers and keep shape keys; keep the shape keys
        kwargs["export_apply"] = False
        print("export: shape keys present, so modifiers are exported unapplied", flush=True)
    bpy.ops.export_scene.gltf(**kwargs)


def export_fbx(objs, apply_modifiers):
    anim = not spec.get("no_anim")
    arms = [o for o in objs if o.type == "ARMATURE"]
    deform_only = all(any(b.use_deform for b in a.data.bones) for a in arms) if arms else False
    bpy.ops.export_scene.fbx(
        filepath=dest,
        use_selection=True,
        object_types={"ARMATURE", "MESH", "EMPTY"},
        use_mesh_modifiers=apply_modifiers,
        apply_scale_options="FBX_SCALE_ALL",  # bake scale into the data; the engine sees unit scale
        bake_space_transform=True,  # apply the axis conversion to the data too
        mesh_smooth_type="FACE",
        add_leaf_bones=False,
        use_armature_deform_only=deform_only,
        bake_anim=anim,
        bake_anim_use_all_actions=anim,  # one take per action
        bake_anim_use_nla_strips=False,
        bake_anim_force_startend_keying=True,
        path_mode="COPY",
        embed_textures=True,
    )


def export_obj(objs, apply_modifiers):
    if bpy.data.actions and any(anim_util.fcurves_of(a) for a in bpy.data.actions):
        print("export: OBJ is static, so animation is not exported", flush=True)
    bpy.ops.wm.obj_export(
        filepath=dest,
        export_selected_objects=True,
        apply_modifiers=apply_modifiers,
        export_animation=False,
        export_materials=True,
        export_uv=True,
        export_normals=True,
        path_mode="COPY",
    )


def reimport():
    """Open the written file in an empty scene and measure it the same way as the source."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=dest)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=dest)
    else:
        bpy.ops.wm.obj_import(filepath=dest)
    objs = [o for o in bpy.context.scene.objects]
    s = summary(objs, apply_modifiers=False)
    s["materials"] = len({sl.material.name for o in objs if o.type == "MESH" for sl in o.material_slots
                          if sl.material})
    return s


def fmt(s):
    names = f" ({', '.join(s['action_names'])})" if s["actions"] else ""
    return (f"{s['meshes']} meshes, {s['tris']} tris, {s['materials']} materials, "
            f"{s['actions']} actions{names}, {s['bones']} bones")


def size_text(path):
    n = os.path.getsize(path)
    return f"{n / 1024:.1f} KB" if n < 1 << 20 else f"{n / (1 << 20):.2f} MB"


def main():
    if ext not in (".glb", ".gltf", ".fbx", ".obj"):
        die(f"can't export to {ext}: use .glb, .gltf, .fbx or .obj")
    craft.load.source(spec)
    objs = export_set()
    drop_data_colours(objs)
    if spec.get("target") == "roblox":
        if not any(o.type == "MESH" for o in objs):
            die("nothing to export: no visible mesh objects")
        return roblox.run(spec, objs, die, size_text)
    if spec.get("target") == "web":
        if not any(o.type == "MESH" for o in objs):
            die("nothing to export: no visible mesh objects")
        return web.run(
            spec, objs, die, size_text,
            {
                "summary": summary,
                "select": select,
                "export_gltf": export_gltf,
                "reimport": reimport,
                "fmt": fmt,
            },
        )
    if not any(o.type in ("MESH", "CURVE", "SURFACE", "META", "FONT") for o in objs):
        die("nothing to export: no visible mesh, curve or text objects"
            + (f" in collection {spec['selected']!r}" if spec.get("selected") else ""))
    apply_modifiers = not spec.get("keep_modifiers")
    src = summary(objs, apply_modifiers)
    src_anim = src["actions"] if not spec.get("no_anim") and ext != ".obj" else 0
    if spec.get("draco") and ext not in (".glb", ".gltf"):
        print("export: --draco only applies to glTF, ignored", flush=True)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    select(objs)
    {".glb": export_gltf, ".gltf": export_gltf, ".fbx": export_fbx, ".obj": export_obj}[ext](objs, apply_modifiers)
    if not os.path.exists(dest):
        die(f"the exporter did not write {dest}")
    out = reimport()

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
    if src["bones"] and out["bones"] != src["bones"]:
        notes.append(f"bones {src['bones']} -> {out['bones']}")
    print(f"export: {os.path.basename(dest)} {size_text(dest)}", flush=True)
    print(f"  source:   {fmt(src)}", flush=True)
    print(f"  reimport: {fmt(out)}" + ("  (matches)" if not notes else "  (differs: " + "; ".join(notes) + ")"),
          flush=True)
    if problems:
        die("; ".join(problems))


main()
