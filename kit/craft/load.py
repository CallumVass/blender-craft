"""Bring a command's subject into the scene: an opened .blend, an imported model, or a build script."""

import os
import runpy
import sys

import bpy

IMPORTERS = {
    ".glb": lambda p: bpy.ops.import_scene.gltf(filepath=p),
    ".gltf": lambda p: bpy.ops.import_scene.gltf(filepath=p),
    ".fbx": lambda p: bpy.ops.import_scene.fbx(filepath=p),
    ".obj": lambda p: bpy.ops.wm.obj_import(filepath=p),
    ".stl": lambda p: bpy.ops.wm.stl_import(filepath=p),
    ".ply": lambda p: bpy.ops.wm.ply_import(filepath=p),
    ".usd": lambda p: bpy.ops.wm.usd_import(filepath=p),
    ".usda": lambda p: bpy.ops.wm.usd_import(filepath=p),
    ".usdc": lambda p: bpy.ops.wm.usd_import(filepath=p),
    ".usdz": lambda p: bpy.ops.wm.usd_import(filepath=p),
}


def source(spec):
    """Load spec["source"]. A .blend is already open (the bootstrap opened it); a script is run as
    __main__, as `blender-craft run` would; a model file is imported into an empty scene."""
    src = spec.get("source") or {"kind": "blend"}
    if src["kind"] == "script":
        path = src["path"]
        sys.path.insert(0, os.path.dirname(path))
        saved = sys.argv
        sys.argv = [path]
        try:
            runpy.run_path(path, run_name="__main__")
        finally:
            sys.argv = saved
    elif src["kind"] == "import":
        bpy.ops.wm.read_factory_settings(use_empty=True)
        IMPORTERS[src["ext"]](src["path"])
    return bpy.context.scene
