"""craft: helpers for building good-looking models and animations with bpy, headless.

Import what you need: `from craft import scene, mesh, mat, light, render, anim, rig, bake, assets, iso`.
Every helper works without a UI (no bpy.ops that need a 3D view), takes and returns real objects,
and uses metres, +Z up and -Y as the model's front, like Blender's own front view.
"""

spec = {}  # the blender-craft command's JSON spec, set by the bootstrap
CACHE = None  # blender-craft's asset cache, as Blender sees it
