# Export

`blender-craft export <script|.blend> --to <file>` exports, re-imports the file into an empty scene, and
prints a comparison (meshes, triangles, materials, animations, bones). It fails if a mesh or the animations
went missing.

## Where it's going

| Target | Format | Notes |
| --- | --- | --- |
| three.js, Babylon, the web, Godot | `.glb` | one file, textures inside; `--draco` shrinks meshes (the loader needs the Draco decoder) |
| Unity, Unreal | `.fbx` | scale and axes are handled by the exporter; each clip is a take |
| 3D printing, CAD, other tools | `.obj` or `.stl` | static only, no materials worth keeping |
| A 2D game | sprite sheets rendered from Blender | see below |

## What survives glTF and FBX

- Principled BSDF values (colour, roughness, metallic, emission, alpha, transmission in glTF) and image
  textures connected straight to it (with a Normal Map node for normals). Procedural noise, `vary`, `wear`,
  `grain` and box projection don't. Bake them to images, or keep the asset to plain values per part.
- Modifiers are applied on export (bevels, mirrors, arrays, subdivision). Their triangles count against the
  budget.
- Object, bone and shape-key animation. Constraints, drivers and IK don't: `anim.bake()` first.
- Every mesh is triangulated. Flat shading and UV seams split vertices.
- Lights and cameras are exported only if asked; game and web scenes set their own.

## Checks before handing over

- Draw calls: every separate mesh is one. Join static parts that share a material (`mesh.join`, which applies
  modifiers first), and keep apart only what moves on its own (a lid on its pivot, a wheel). A prop of 60 meshes
  is heavy for the web; aim for a handful.
- `inspect` on the source (not the export: glTF splits vertices, so an imported file always looks open):
  no errors; scale applied (1, 1, 1); origin at the bottom centre for props; front facing -Y. The glTF
  exporter turns Blender's -Y into +Z, so in three.js the model faces +Z: towards a default camera.
- Triangle count fits the budget (`references/modelling.md`).
- `look out.glb` renders the exported file itself: compare with the source sheet.
- Names: meshes, materials and clips named for what they are (`Barrel`, `Iron`, `walk`), not `Cube.003`.

## Sprites for a 2D game

Render from an orthographic camera at the game's angle (isometric 2:1 is 30° elevation, 45° azimuth), with a
transparent film, a fixed pixel scale per world unit, and the model's ground point always on the same pixel.
Render each facing (8 directions: rotate the model, not the camera, so the light stays put) and each animation
frame, then pack the frames into a sheet with a JSON index. A team-colour mask is a second pass with every
material overridden: emission white on the team-coloured parts, black elsewhere. Strata's
`~/dev/strata/tools/sprites/render.py` does all of this and is the reference implementation.
