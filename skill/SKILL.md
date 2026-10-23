---
name: blender-craft
description: >-
  Make good-looking 3D models, materials, scenes and animations in Blender from Python scripts run headless,
  and check them by rendering and looking: a contact sheet of views, clay and wireframe passes, animation
  filmstrips and onion skins, and a technical inspect. Covers modelling, materials and texturing, lighting,
  rigging, keyframe animation and loops, renders and turntables, game sprites, and glTF/GLB/FBX export for
  three.js, game engines and the web. Use when asked to model, sculpt, build, texture, light, rig, animate,
  render or export anything in Blender or 3D ("make a 3D model of…", "animate this", "make a .glb of…",
  "render sprites for…").
---

# blender-craft

`blender-craft` (on PATH; source in `~/dev/blender-craft`) runs Blender without a window. You write a Python
script that builds the thing, run it, render it, look at the pictures, and fix the script. The script is
the source of truth: re-run it rather than editing a saved `.blend` by hand, so every change is repeatable.

```sh
blender-craft doctor                          # Blender, GPU, ffmpeg
blender-craft run build.py [--save out.blend] [-- args]
blender-craft look build.py|file.blend|model.glb [--anim all] [--onion] [--video] [--engine cycles] [--scale-ref]
blender-craft inspect build.py|file           # scale, normals, n-gons, UVs, weights, actions; exit 1 on errors
blender-craft export build.py|file.blend --to out.glb|.fbx|.obj
blender-craft asset search <words> [--type textures|hdris|models];  blender-craft asset get <id>   # Poly Haven, CC0
blender-craft live build.py                   # code for the Blender MCP to run it in the open Blender
```

Scripts can `import craft`, a kit of helpers that work headless (`~/dev/blender-craft/kit/craft/`, read the
module docstrings): `scene` (reset, camera, parent, bounds), `mesh` (box, cylinder, lathe, sweep, extrude,
finish, smooth, mirror, array, boolean, displace, uv, curvature), `mat` (pbr, vary, bumps, grain, wear, glass,
emit, toon, PALETTE), `light` (studio, sun, sky, hdri, ground), `anim` (clip, key, pose, loop, wobble, bake),
`rig` (armature, biped, skin, attach, ik), `assets` (Poly Haven textures, HDRIs, models), `render` (setup,
still). `~/dev/blender-craft/examples/` has worked scripts; read the closest one before starting.

## The loop

Work in this order, and `look` after every step. Don't move on while the current step looks wrong.

1. **Pin down the subject.** What it is, its real size in metres (see `references/modelling.md`), its style
   (realistic, stylised, low-poly, toon) and where it ends up (a render, a game, the web). If the person gave a
   reference or a style, quote it in the script's docstring. For a game, ask or check the camera and poly budget.
2. **Block out** the big shapes at true size, origin at the bottom centre on z=0, front facing -Y. Plain
   grey, no detail. `look` it: the silhouette and proportions must read from the hero view alone. Most of
   "good looking" is decided here; fix proportions now, not after texturing.
3. **Form:** the medium shapes (lips, bands, panels, handles, overhangs), then `mesh.finish()` on every
   hard-surface part so edges catch light. Check the clay tile: it should look good with no materials.
4. **Materials:** `mat.pbr` with real albedo, then `vary()` on everything and `wear()` or `bumps()` where it
   fits. Image textures from Poly Haven for stone, wood, ground and fabric that must look real.
   **For a game or web export** the procedural ones (`vary`, `wear`, `grain`, `bumps`) don't survive: give
   parts their own plain colours (planks in two or three shades), put detail in geometry (grooves, rivets,
   straps), or use image textures with UVs. Decide this before modelling detail.
5. **Light and camera** if the person wants a render rather than an asset: choose a recipe from
   `references/look-and-light.md`, and set the camera's lens and angle on purpose.
6. **Small detail** last (bolts, stitching, chips, grass tufts), and only where the camera will see it.
7. **Animate** (see below), then `look --anim all --onion`.
8. **Finish:** `inspect` must report no errors, then `export` if wanted. Re-import is checked by export.

## Looking well

`look` writes `<dir>/.look/<name>/sheet.png` (hero 3/4 front-left view big, plus front, side from +X, back
3/4, high top, clay and wire) and prints the paths; `blender-craft look --help` lists every option. Things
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
`inspect` catches what the eye misses: unapplied scale, flipped normals, n-gons, missing UVs, unweighted
vertices, missing textures. Run it on the source (the script or `.blend`) before calling anything done, not
on an export: glTF splits vertices, so an imported `.glb` always shows open edges and duplicates. To check an
export, `look` it (it renders to `.look/<name>-glb/`) and compare with the source's sheet.

## Animation

- One clip per action: `anim.clip(obj, "walk", end=32)` and then `anim.key(...)`. Several clips can sit on one
  object or rig, and each exports as its own animation. Loops: key the cycle, then `anim.loop(obj)`.
- Use the principles that make motion read (`references/animation.md`): anticipation before big moves,
  overshoot and settle (`interp="BACK"`), slow in and out at extremes, offset timing between parts
  (follow-through), arcs not straight lines, holds of 4-8 frames on key poses.
- Rigid parts (robots, props, toys, low-poly units) use `rig.attach()`; deforming bodies use `rig.skin()`, which
  returns the count of unweighted vertices: it must be 0.
- `look --anim all --onion` gives a filmstrip and an onion skin per clip; `--video` also writes an mp4 for the
  person. Bake constraints and IK with `anim.bake()` before exporting.

## Live in the person's Blender (Blender MCP)

Headless is the default: it's repeatable, needs nothing open, and runs in parallel. When the `blender` MCP
server is connected and the person has Blender open (or asks to watch), also run the script there so they see
it build: `blender-craft live build.py` prints the code to pass to `execute_blender_code`. `scene.reset()` in
an open Blender only replaces its own `craft` scene, but materials reuse names, so do live runs in a new file
and ask before running in one that holds the person's work. The MCP's `get_scene_info` and viewport capture
are for working on a scene the person built by hand; judge your own work with `look`, not the viewport. The
open Blender is one shared scene, so live runs are serial; subagents use headless runs only.

## Options, when the person wants a choice

When the person asks for options or a look isn't decided, make three directions rather than one (for example
realistic, stylised chunky, low-poly flat), each as its own script, in parallel by subagents. Give each the same
brief, one direction, the path to this skill and the loop above, and its own output folder. Show the person the
three hero tiles side by side with letters and no labels, then continue with the pick.

## Delivering

Leave the person: the script (the source), `--save`d `.blend` for opening in Blender (on WSL, give the Windows
path: `wslpath -w file.blend`), the export if asked for, and the final sheet or mp4. Say what you checked and
what still looks weak. Licences: Poly Haven assets are CC0; note any you used in a `CREDITS.md` beside the asset.

## References

- `references/modelling.md`: real sizes, form rules, which technique for which shape, game budgets.
- `references/look-and-light.md`: material values, wear and texture, lighting recipes, cameras, styles.
- `references/animation.md`: timing, the principles in practice, walk and idle cycles, rigs.
- `references/export.md`: glTF/GLB, FBX for engines, sprites, three.js, checks.
- `references/bpy-5.md`: Blender 5 API changes and headless gotchas. Read it when a call fails.
