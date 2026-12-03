# Export

`blender-craft export <script|.blend> --to <file>` exports, re-imports the file into an empty scene, and
prints a comparison (meshes, triangles, materials, animations, bones). It fails if a mesh or the animations
went missing. For Roblox add `--for roblox` (below).

## Where it's going

| Target | Format | Notes |
| --- | --- | --- |
| three.js, Babylon, the web, Godot | `.glb` with `--for web` | `--bake-ao` (UV1 Cycles AO), `--ktx2` (Basis + PNG preview), `--lod 0.15`, `--meshopt`, `x.meta.json` |
| Unity, Unreal | `.fbx` | scale and axes are handled by the exporter; each clip is a take |
| Roblox | `.fbx` with `--for roblox` | studs, Y up, front on -Z, one flat colour per part, `x.parts.json`; see Roblox below |
| 3D printing, CAD, other tools | `.obj` or `.stl` | static only, no materials worth keeping |
| A 2D game | sprite sheets rendered from Blender | `blender-craft sprites`, see `references/sprites.md` |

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

## Web (`--for web`)

`blender-craft export build.py --to out/prop.glb --for web [--bake-ao] [--ktx2] [--meshopt] [--lod 0.15]`
exports a glTF binary (Y-up, metres, front on `+Z` from Blender `-Y`), re-imports it to verify mesh/material/action
integrity, and writes `out/prop.meta.json` with dimensions (`size_m`, `bounds_m`), `on_ground`, per-mesh triangle and
UV stats, `actions`, and every `EMPTY` object's glTF world position under `sockets`.

- **`--bake-ao`** (with `--ao-size 512`, `--ao-samples 64`, `--ao-dist M`): smart-unwraps `UV1`, bakes Cycles ambient
  occlusion against a ground floor plane, and wires it as `occlusionTexture` (`texCoord: 1`) via `glTF Material Output`.
- **`--ktx2`**: keeps a PNG-textured `prop.preview.glb` (for `blender-craft look`) and compresses `prop.glb` textures
  via `@gltf-transform/cli` + `toktx` (UASTC for baseColor/emissive/normal, ETC1S for occlusion/metallicRoughness).
- **`--lod <ratio>`**: welds vertices and writes `prop_lod1.glb` via `gltf-transform simplify`.
- **`--meshopt`**: reorders and applies `EXT_meshopt_compression` to the exported GLB (and `_lod1.glb`), keeping the
  smaller file. Three.js loaders should register `MeshoptDecoder` and `KTX2Loader` when these flags are used.
- `blender-craft look` and `blender-craft inspect` automatically decode KTX2 / Meshopt `.glb` files in a temp copy
  when `@gltf-transform/cli` is available.

## Roblox

`blender-craft export build.py --to out/crate.fbx --for roblox` writes the FBX with Roblox's settings and a
`crate.parts.json`, re-imports the FBX with no axis conversion, and exits 1 if the size, axes or bottom are wrong.
Example: `examples/roblox_crate.py`. Uploading, loading and colouring in game: see the `roblox` skill.

- **Units.** 1 Blender unit = 1 stud, scene unit system None (the preset sets it). Model in metres as usual; the
  preset converts at 1 stud = 0.28 m (exporter `global_scale` 1/0.28 with "FBX Units Scale", baked into the
  vertices, object scale stays 1). A script that models in studs passes `--studs`: nothing is converted.
  A player is about 5 studs tall, so in metres a 1.8 m human comes in at 6.4 studs; model a character meant to
  match the default avatar about 1.4 m tall.
- **Axes and pivot.** Forward Z, Up Y, space transform baked: Blender (x, y, z) becomes Roblox (-x, z, y). The
  front (-Y) lands on Roblox -Z (LookVector), the model's left (+X) on Roblox -X. The scene origin is the pivot:
  centre the model on it in X and Y with its lowest point at z = 0.
- **Parts and colour.** One mesh per colour, one material each, named for what it is (`Crate_Body`). The
  importer may drop FBX material colours, so the game sets `MeshPart.Color` from `parts.json`: per part the
  flat colour (Base Color; emission colour for a glowing material), triangles, `glow` (set `Material = Neon`)
  and `textured`. Transparency is set in game too. Image textures on Base Color export as textures; procedural
  nodes (`vary`, `wear`, `grain`) don't, so use flat colours and put detail in geometry.
- **Pivots for Motor6D.** Every part's origin is baked to the model pivot, so parts assemble themselves. A part
  that turns (arm, lid, door) gets `obj["joint"] = (x, y, z)`, the joint in the script's units: its origin moves
  there, the geometry doesn't, and `parts.json` lists its `pivot` in studs from the model pivot.
- **Anchors.** An empty named `anchor_<name>` is not exported; `parts.json` gets `anchors.<name>` =
  `{pos, normal}` in Roblox studs from the pivot. The normal is the empty's +Z: rotate the empty to aim it.
- **Rigs.** A scene with an armature exports as a skinned rig, nothing moved: leaf bones off, animation baked, the
  bones and clip listed in `parts.json`. Roblox only moves skinned meshes with bones: parts on bones by
  `rig.attach` import as a heap of Motor6Ds from a root, so the preset skins them for you (each part weighted fully
  to its bone, joined into one mesh per material, named `<armature>_<material>`). Bone names are kept as they
  are (`upper_arm.L`). Size and the re-import check use the rest pose. Roblox takes one animation per FBX, so with several clips pass
  `--clip walk` once per clip. Checked: armature at location 0, rotation 0, scale 1, root bone at the origin,
  at most 4 influences per vertex, no unbaked constraints or IK. An avatar or R15 NPC needs Roblox's exact
  bones (`Root` > `HumanoidRootNode` > `LowerTorso` ..., 15 meshes `<Part>_Geo`, an I, A or T pose); the
  preset only checks the 15 bone names exist, and `rig.biped` is not R15. Anything else is a "Custom" rig, or
  has no skeleton: separate parts with `joint` origins, which toy-factory tweened with Motor6D.
- **Warns on:** a mesh over 20,000 triangles, several materials on one mesh, a pivot off the bottom centre,
  nodes that won't survive, default names (`Cube.001`), a bad `joint`, rig rules, a stray object animation.

**What was checked (docs read 2026-10-24).** The Importer reads `.fbx`, `.obj` and `.gltf` (`.glb` is in its
hierarchy table); FBX and glTF carry several meshes, rigs, animation, PBR textures and vertex colours; defaults
Scale Unit Studs, World Forward Front, Up Top, Set Pivot to Scene Origin and Use Imported Pivot on
([importer](https://create.roblox.com/docs/studio/importer)). Blender: Unit System None, FBX Apply Scalings =
FBX Unit Scale, Forward Z, Up Y; glTF needs no scale settings ([blender](https://create.roblox.com/docs/art/blender)).
Path Mode Copy, Embed Textures, no leaf bones, Bake Animation only with keyframes
([export-requirements](https://create.roblox.com/docs/art/modeling/export-requirements)). 20,000 triangles per
mesh, watertight, no n-gons, bones frozen, root at 0, 0, 0, at most 4 influences, no root influence, one animation
track per export ([specifications](https://create.roblox.com/docs/art/modeling/specifications)). One material per
mesh, textures to 4096, one UV set in 0-1 ([texture-specifications](https://create.roblox.com/docs/art/modeling/texture-specifications)).
Rigged meshes import as `Bone`s; R15 is for avatars; an NPC can be one rigged mesh (R1) without R15's animation
options ([rigging](https://create.roblox.com/docs/art/modeling/rigging), [R15](https://create.roblox.com/docs/avatar/character-bodies/specifications)).
From toy-factory's practice, not the docs: FBX material colours dropped, Neon for glow, the FBX unit header ignored
(so the scale is baked), part origins as Motor6D joints, prop budgets of 1-6k triangles. Checked in Studio
(2026-10-24): every part arrives #a3a2a5 Plastic, so colour from `parts.json` is needed; Neon set from code glows
in the dark and reads as flat colour in daylight; `examples/walker.py` skinned imports with all 20 bones, upright,
front on -Z, `.L` on -X, and its walk (uploaded as an Animation from the same FBX) plays and loops. Not tested: a
multi-take FBX (hence one `--clip`). glTF would import too; the
preset writes FBX only.

## Sprites for a 2D game

`blender-craft sprites` renders sprite sheets, a TexturePacker JSON atlas, a team mask and shadows for pre-rendered
isometric games: see `references/sprites.md`.
