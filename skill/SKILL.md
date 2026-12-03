---
name: blender-craft
description: >-
  Make good-looking 3D models, materials, scenes and animations in Blender from Python scripts run headless,
  and check them by rendering and looking: a contact sheet of views, clay and wireframe passes, animation
  filmstrips and onion skins, and a technical inspect. Covers modelling, materials and texturing, lighting,
  rigging, keyframe animation and loops, renders and turntables, glTF/GLB/FBX export for three.js, game engines
  and the web, Roblox models (studs, FBX, per-part colours, parts.json, anchors, rigs), and pre-rendered isometric 2D sprite sheets (Commandos, Age of Empires, Rise of Nations style:
  facings, animation clips, team colour, shadows, ground tiles, a JSON atlas for PixiJS and Phaser). Use when
  asked to model, sculpt, build, texture, light, rig, animate, render or export anything in Blender or 3D
  ("make a 3D model of…", "animate this", "make a .glb of…", "a model for Roblox", "render sprites for…",
  "isometric sprites").
---

# blender-craft

`blender-craft` (on PATH; source in `~/dev/blender-craft`) runs Blender without a window. You write a Python
script that builds the thing, run it, render it, look at the pictures, and fix the script. The script is
the source of truth: re-run it rather than editing a saved `.blend` by hand, so every change is repeatable.

```sh
blender-craft doctor                          # Blender, GPU, ffmpeg
blender-craft run build.py [--save out.blend] [-- args]
blender-craft look build.py|file.blend|model.glb [--anim all] [--onion] [--trails] [--curves] [--frame N] [--scale-ref] [--az DEG]
blender-craft inspect build.py|file           # geometry, weights, and motion: pops, flips, seams, sliding feet, parts that separate
blender-craft reel build.py --to out.mp4 [--az DEG]  # a film for the person: studio, slow orbit, motion blur, looped
blender-craft export <file|script> --to out.glb|.fbx|.obj [--for roblox [--studs] [--clip NAME]] [--for web [--bake-ao] [--ktx2] [--meshopt] [--lod 0.15]]
blender-craft sculpt <image.png> --to out.glb [--height M|--max-dim M] [--tris N] [--seeds 1234,7,99] [--backend local|fal]
blender-craft sprites build.py [--profile sprites.json] [--clips a,b] [--frames N|a=keys] [--facings 8|16|1] [--mirror] [--tile [--variants N]]
                       [--zoom [clip/facing/frame]] [--with other.json] [--to dir]
                                               # isometric 2D sprite sheets: atlas JSON, team mask, shadows, checks, previews
blender-craft asset search <words> [--type textures|hdris|models];  blender-craft asset get <id>   # Poly Haven, CC0
blender-craft live build.py                   # code for the Blender MCP to run it in the open Blender
```

Scripts can `import craft`, a kit of helpers that work headless (`~/dev/blender-craft/kit/craft/`, read the
module docstrings): `scene` (reset, camera, parent, bounds, points, turn), `mesh` (box, cylinder, lathe, sweep, extrude,
loft, stone, plank, handmade, bend, twist, drape, banner, sack, finish, smooth, mirror, array, boolean, displace, uv, curvature), `mat` (pbr, vary, bumps, grain, wear, glass,
emit, toon, PALETTE), `light` (studio, sun, sky, hdri, ground, sweep_world), `anim` (clip, key, pose, loop, wobble, bake, bake_clips),
`rig` (armature, axes, biped with builds, measure, skin, attach, place, ik, stretch, legs), `bake` (unwrap_ao, Cycles ao, wire_gltf_ao), `assets` (Poly Haven textures, HDRIs, models), `render` (setup,
still), `iso` (the game's sprite profile, clip settings, tiles). `~/dev/blender-craft/examples/` has worked scripts; read the closest one before starting.

## Choose the build path

Pick the right path up front (or mix them in one script):

- **Organic / sculptural / characters / creatures / ornate props** → generate a clean isolated studio reference photo first, inspect the image, then run `blender-craft sculpt` (multi-seed IoU ranking + cleanup + `look` + `inspect`). Check **side, back, and top** tiles for depth lumps before accepting. See `references/ai-sculpt.md`.
- **Hard-surface / geometric / architectural / modular / atlas-variant props** → script in Blender with `craft` + Poly Haven textures (exact dimensions, crisp bevels, clean UVs, instancing).
- **Hybrid** (e.g. a vehicle with an organic driver, or a sculpted creature holding a crisp weapon) → `sculpt` the organic piece, script the hard-surface piece, and assemble via `--post` or `craft.load`.

## The loop

Work in this order, and `look` after every step. Don't move on while the current step looks wrong.

1. **Pin down the subject.** What it is, its real size in metres (see `references/modelling.md`), its style
   (realistic, stylised, low-poly, toon) and where it ends up (a render, a game, the web). If the person gave a
   reference or a style, quote it in the script's docstring. For a game, ask or check the camera and poly budget.
2. **Block out** the big shapes at true size, origin at the bottom centre on z=0, front facing -Y. Plain
   grey, no detail. `look` it: the silhouette and proportions must read from the hero view alone. Most of
   "good looking" is decided here; fix proportions now, not after texturing.
3. **Form:** the medium shapes (lips, bands, panels, handles, overhangs), then `mesh.handmade()` on anything that
   should look shaped by hand (a lean, a wobble; `references/modelling.md`, Hand-made shapes), cloth as `mesh.drape` / `banner`
   (sag, folds, a scalloped hem, stripes) rather than bent boxes, then `mesh.finish()` on every
   hard-surface part so edges catch light. Check the clay tile: it should look good with no materials.
4. **Materials:** `mat.pbr` with real albedo, then `vary()` on everything and `wear()` or `bumps()` where it
   fits. Image textures from Poly Haven for stone, wood, ground and fabric that must look real.
   **For a glTF/FBX/Roblox export** the procedural ones (`vary`, `wear`, `grain`, `bumps`) don't survive: give
   parts their own plain colours (planks in two or three shades), put detail in geometry (grooves, rivets,
   straps), or use image textures with UVs. Decide this before modelling detail. (Pre-rendered sprites keep
   them: the renderer is Cycles.)
5. **Light and camera** if the person wants a render rather than an asset: choose a recipe from
   `references/look-and-light.md`, and set the camera's lens and angle on purpose.
6. **Small detail** last (bolts, stitching, chips, grass tufts), and only where the camera will see it.
7. **Animate** (see below), then `look --anim all --onion`.
8. **Finish:** `inspect` must report no errors, then `export` if wanted. Re-import is checked by export.

## Looking well

`look` writes `<dir>/.look/<name>/sheet.png` (hero 3/4 front-left view big, plus front, side from +X, back
3/4, high top, clay and wire) and prints the paths; `blender-craft look --help` lists every option. The hero,
filmstrips, onion and trails look from az +40 (the model's left, +X), and `reel` starts on that same side, so
both show the same face of the model: something on the model's right (-X, a wave with the right arm) is hidden
in both. `--az -40` on either shows the right side; on `look` it turns every orbit view and the filmstrip,
onion and trail cameras by the same amount. Things
that open, unfold or move are judged posed too: `--frame N` renders the stills at that frame (a lid open, a
blade drawn). For a clip, pick the filmstrip frames that matter with `--frames 1,6,12,20` (the anticipation,
the extremes, the settle) rather than trusting even spacing. Read the sheet with the Read tool every time. Then critique it one concern at a
time, in this order, and write down what's wrong before changing code:

- **Silhouette and proportion:** would someone name it from the shadow alone? Are parts the right size
  relative to each other and to a person (`--scale-ref` adds a 1.8 m figure)?
- **Form:** are edges beveled (a bright line on every edge facing the key light)? Any faceting, pinching,
  shading artefacts or gaps between parts? Does anything float or intersect where it shouldn't?
- **Material:** does each surface read as its material at a glance (metal reflects, wood has grain, cloth
  is soft)? Is anything a flat single colour? Is anything pure black or pure white?
- **Light:** is the subject separated from the background, with a clear light side and shadow side?
- **Animation (filmstrip and onion):** clear poses at the extremes, smooth arcs, spacing that eases, no
  popping, feet that don't slide, a loop with no hitch at the seam.

Then edit the script to fix the worst problem, re-run, and look again. Edit the script, don't rewrite it.
Three to six rounds is normal. Stop when the sheet holds up at full size, not when the code runs.

EEVEE is the default (seconds per sheet once shaders compile; the first render of a run compiles them,
about 15 s). Use `--engine cycles` for a final render, glass, caustics or bounce light that EEVEE gets wrong.
`inspect` catches what the eye misses: limbs that detach or flip in a clip, unapplied scale, flipped normals, n-gons, missing UVs, unweighted
vertices, missing textures. Run it on the source (the script or `.blend`) before calling anything done, not
on an export: glTF splits vertices, so an imported `.glb` always shows open edges and duplicates. To check an
export, `look` it (it renders to `.look/<name>-glb/`) and compare with the source's sheet.

## Animation

Motion is judged like form: block the key poses, `look`, then fix spacing and timing, then add secondary
motion. Read `references/animation.md` before animating anything.

- One clip per action: `anim.clip(obj, "walk", end=32)`, then keys. Several clips can sit on one object or rig;
  each exports as its own animation. Loops: key the cycle, then `anim.loop(obj)`.
- **Poses first, few keys.** Key the extremes and the breakdowns between them, and let Bezier do the rest.
  A key's interpolation shapes the motion *leaving* it, so easing set on the wrong key makes a snap. Anything
  airborne uses `anim.jump()` (gravity's curve: slow at the top, fast at the ground).
- **Nothing big changes in one frame** except an impact. Spread squash and stretch over 2-3 frames
  (`anim.squash`), extend before take-off rather than on it, arrive with `anim.settle` (overshoot and back).
- **Secondary motion is simulated, not hand-keyed:** `anim.jiggle()` for antennas, tails, ears, hair and
  hanging things (run it last); `anim.shift()` to delay a part 2-4 frames for overlap.
- Figures of any height and build: `rig.biped(height=1.2, build="child")` (also `"dwarf"`, `"heroic"`, a dict of ratios), and size every body
  part from `rig.measure(arm)` rather than metres, so one script serves them all (`examples/iso_soldier.py`).
- Rigid parts use `rig.attach()`; deforming bodies `rig.skin()` (unweighted vertices must be 0). Prefer
  `rig.ik` / `rig.legs`, or chains parented in a real hierarchy (torso -> upper arm -> forearm), to a flat one (every
  bone under one base) with hand-rolled IK: there every shoulder and hip must be worked out from the torso's lean,
  and one miss detaches a limb. If you hand-roll IK, define the poles in the parent's frame, never as zero, and
  normalise them when blending. Planted feet need IK on the legs and foot targets, not FK rotations, or they slide: `rig.legs()` sets them up and keys a
  walk in place, and `anim.bake_clips()` bakes every clip's constraints to plain keys (`anim.bake()` for one).
- **Look at motion three ways:** `look --anim all --onion` (poses and spacing; pick the frames that matter
  with `--frames`), `--trails` (a dot per frame on the moving parts: arcs, and spacing that bunches at
  extremes and spreads in the middle), `--curves` (every channel over time: easing, overshoot, holds,
  spikes, loop seams). Then `inspect`, which flags pops, Euler flips, loop seams, sliding feet, **parts that
  separate** (touching on the clip's first frame, later apart by over 3% of the model's size: a shoulder not
  following the torso, a hand off its rifle) and **joints that flip** (an elbow or knee whose bend reverses between
  frames or goes past straight). A part meant to come apart gets `obj["loose"] = True`, or names to leave
  (`"Belt Pouch*"`). A spike or corner in a curve is what a viewer sees as choppy: fix it before showing anyone.
- **Show the person a film:** `blender-craft reel build.py --to out.mp4` (motion blur on, the clip looped,
  the camera drifting from az +40 toward the front; `--az -40` starts on the model's right). On WSL copy it to the Windows side before opening: playing straight off the WSL
  share can stutter by itself.

## Isometric sprites

For a 2D game with pre-rendered 3D art (Commandos, Age of Empires 2, Rise of Nations): build the model with the
kit, `blender-craft sprites build.py`, read `preview/clip-*.png` and `preview/game.png`, fix the script, repeat.
One `sprites.json` profile per game fixes the camera, scale, light, outline, facings and look, so every asset matches;
`style` is `painted` (the default, AoE2 / Commandos) or `pixel` (Dead Cells): repainted from the render's passes
in flat hue-shifted tones with coloured sel-out lines, a lit edge and grain, like hand-made sprites (`rendered`
keeps the plain render, which reads as CG);
units turn through 8 facings, each action is a clip, buildings and tiles render once on the tile grid, and the
command checks cropping, the ground point, feet sliding and the team mask, and prints the game speed that
matches a walk and the source frames each clip samples (`iso.clip(...)` in the script sets a clip's frames, fps
and loop; `frames="keys"` samples the keyed poses). `--zoom` writes a 6x close-up; `game.png` shows the unit in
three team colours and, with `--with other.json`, beside other assets. Read `references/sprites.md` first; `examples/iso_soldier.py`, `iso_house.py`, `iso_stall.py` (cloth: a striped awning, a skirt, sacks) and `iso_grass.py`
are the worked ones. The check loop is the sprites preview, not `look`: `preview/game.png` (1x and 2x) and
`clip-*.png`, with `--facings 1 --clips <one>` for speed (it writes to `quick/`, leaving the full sheets alone). Judge
readability at 1x: silhouette, value contrast between parts, team colour on big areas (in `game.png`'s team-colour
row: the raw sheet's `Team` grey looks cream). The -Y face is the lit one, so doors and counters go on -Y (`scene.turn`
if they ended up elsewhere). Model for the hand-made look too (irregular shapes, chunky silhouettes, a chosen colour per
part) and hold key poses (`frames="keys"`; an IK walk is keyed on every frame, so give it a count instead).

## AI sculpt

For turning reference photos (or raw generated meshes) into normalized, game-ready assets, read `references/ai-sculpt.md`. Use `blender-craft sculpt --setup` once to link the Hunyuan3D-2 runtime (or `--backend fal` with `FAL_KEY` for cloud PBR-textured meshes). Always inspect the generated `look` sheet from the side, back, and top before accepting—a high front silhouette IoU can still hide depth distortion.

## Web / three.js

For web games and Three.js, export with `--for web`:
```sh
blender-craft export build.py --to out/prop.glb --for web --bake-ao --ktx2 --meshopt --lod 0.15
```
This bakes Cycles AO onto `UV1`, compresses textures to KTX2 (keeping `prop.preview.glb` for Blender `look`), generates `prop_lod1.glb`, applies Meshopt compression, and writes `prop.meta.json` (size in metres, `on_ground`, meshes, tris, and `EMPTY` socket positions). See `references/export.md`.

## Roblox

For a Roblox game's models: build in metres as usual (or `--studs`), one mesh per colour with flat colours, bottom
centre on the origin, `obj["joint"] = (x, y, z)` on a part that turns, `anchor_<name>` empties for points the game
needs, then `blender-craft export build.py --to out/x.fbx --for roblox`. It converts at 1 stud = 0.28 m, writes
`x.parts.json` (colours, triangles per mesh against the 20,000 limit, glow parts, pivots, anchors), re-imports the
FBX and checks size, front on Roblox -Z and bottom at y 0, and warns about what Roblox will mishandle. Read the
Roblox section of `references/export.md` first; `examples/roblox_crate.py` is the worked one. Uploading, loading
and colouring in the game: the `roblox` skill.

## Live in the person's Blender (Blender MCP)

Headless is the default: it's repeatable, needs nothing open, and runs in parallel. When the `blender` MCP
server is connected and the person has Blender open (or asks to watch), also run the script there so they see
it build: `blender-craft live build.py` prints the code to pass to `execute_blender_code`. `scene.reset()` in
an open Blender only replaces its own `craft` scene, but materials reuse names, so do live runs in a new file
and ask before running in one that holds the person's work. The MCP's `get_scene_info` and viewport capture
are for working on a scene the person built by hand; judge your own work with `look`, not the viewport. The
open Blender is one shared scene, so live runs are serial; subagents use headless runs only.

## Delivering

Leave the person: the script (the source), `--save`d `.blend` for opening in Blender (on WSL, give the Windows
path: `wslpath -w file.blend`), the export if asked for, and the final sheet or mp4. Say what you checked and
what still looks weak. Licences: Poly Haven assets are CC0; note any you used in a `CREDITS.md` beside the asset.

## References

- `references/modelling.md`: real sizes, form rules, which technique for which shape, game budgets.
- `references/look-and-light.md`: material values, wear and texture, lighting recipes, cameras, styles.
- `references/animation.md`: timing, the principles in practice, walk and idle cycles, rigs.
- `references/export.md`: glTF/GLB, FBX for engines, three.js, Roblox, checks.
- `references/sprites.md`: isometric 2D sprites: profile, scale, facings, clips, shadows, tiles, atlas, loading.
- `references/bpy-5.md`: Blender 5 API changes and headless gotchas. Read it when a call fails.
