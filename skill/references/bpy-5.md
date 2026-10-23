# Blender 5 API notes and headless gotchas

Checked against Blender 5.2.1. When unsure, ask Blender itself in a two-line script (`dir()`,
`bl_rna.properties['x'].enum_items`) rather than trusting memory: many older recipes online are wrong now.

## Changed or removed

| Old (≤ 4.x) | Now |
| --- | --- |
| `action.fcurves`, `action.groups` | `bpy_extras.anim_utils.action_get_channelbag_for_slot(action, slot).fcurves` (`craft.anim.fcurves(obj)`) |
| actions bound to one ID | an action has `slots`; `obj.animation_data.action_slot` says which one plays |
| `mesh.use_auto_smooth`, `auto_smooth_angle` | `mesh.shade_smooth()` + `mesh.set_sharp_from_angle(angle=rad)` (or the Smooth by Angle modifier) |
| `calc_normals_split()` | `mesh.corner_normals` (read-only) |
| `context.copy()` override dicts | `with bpy.context.temp_override(active_object=..., selected_objects=[...]):` |
| `BLENDER_EEVEE_NEXT` (4.2–4.5) | `BLENDER_EEVEE` |
| `material.use_nodes = True`, `world.use_nodes` | node trees exist by default; the flag is deprecated |
| `material.blend_method` | `material.surface_render_method` (`DITHERED` or `BLENDED`) |
| Principled `Subsurface`, `Specular`, `Emission`, `Transmission`, `Clearcoat` | `Subsurface Weight`, `Specular IOR Level`, `Emission Color` + `Emission Strength`, `Transmission Weight`, `Coat Weight` |
| `ShaderNodeMixRGB` | `ShaderNodeMix` with `data_type = "RGBA"`; sockets `Factor`, `A`, `B`, output `Result` |
| Sky type `NISHITA` | `MULTIPLE_SCATTERING` or `SINGLE_SCATTERING` |
| Geometry Nodes modifier inputs `mod["Input_2"]` | `mod.properties.inputs.<id>.value` (5.2) |

## Headless

- `blender-craft run` already passes `-b --factory-startup --python-exit-code 1`. Start scripts with
  `scene.reset()`: factory startup still contains a cube, light and camera.
- Prefer the data API and bmesh to `bpy.ops`. Operators that need a selection or mode run inside
  `bpy.context.temp_override(...)`; `mode_set`, `parent_set(type='ARMATURE_AUTO')`, `uv.smart_project` and
  `object.join` all work headless that way (the kit does it for you).
- Selection and active object: `obj.select_set(True)`, `bpy.context.view_layer.objects.active = obj`.
- Evaluated data (after modifiers and rigs): `obj.evaluated_get(bpy.context.evaluated_depsgraph_get())`. Call
  `bpy.context.view_layer.update()` after changing transforms and before reading `matrix_world`.
- Apply scale before bevels and exports (`mesh.apply_scale`), or bevels come out uneven.
- EEVEE compiles shaders on the first render of each run (about 15 s), then renders in about a second.
  Cycles on the GPU (OptiX here) is slower per frame but has no compile wait.
- Blender here is the Windows build run from WSL: paths it sees are `\\wsl.localhost\...`. The CLI converts
  its arguments; inside a script, build paths from `__file__` or from arguments, not hard-coded `/home/...`.
- Rendering is not deterministic to the byte (denoiser, GPU). Compare images by eye or with a tolerance.
