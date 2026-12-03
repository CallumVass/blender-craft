# blender-craft

Lets an agent make good-looking Blender models and animations from Python, and see what it made.

An agent can't see a Blender window, and a script that runs isn't a model that looks right. blender-craft runs
Blender headless, gives scripts a kit of helpers that produce finished-looking geometry and materials, and
renders the result into pictures the agent reads: a contact sheet of views, a clay pass, a wireframe,
animation filmstrips and onion skins. Then it critiques the pictures, fixes its script, and looks again.
The `blender-craft` skill teaches that loop and the craft rules behind it.

## Install

```sh
./install.sh
```

This links `blender-craft` into `~/.local/bin` and the skill into `~/.agents/skills` (read by Pi) and
`~/.claude/skills`, then runs `doctor`. Blender comes from `$BLENDER`, `blender` on PATH, or the newest
`C:\Program Files\Blender Foundation\Blender *\blender.exe` when run from WSL. `ffmpeg` is needed for videos.

## Use

Ask for a model or an animation ("make a 3D model of a…", "animate…", "make a .glb of…") and the skill takes
over. By hand:

```sh
blender-craft run examples/lantern.py --save out/lantern.blend
blender-craft look examples/lantern.py --anim all --onion --trails --curves
blender-craft reel examples/hopper.py --to out/hopper.mp4
blender-craft inspect out/lantern.blend
blender-craft export examples/lantern.py --to out/lantern.glb --for web --bake-ao --ktx2 --meshopt --lod 0.25
blender-craft export examples/roblox_crate.py --to out/roblox_crate.fbx --for roblox   # studs, parts.json, anchors, checked
blender-craft sculpt ref.png --to out/statue.glb --height 1.2 --tris 8000             # image -> clean 3D asset (Hunyuan3D / fal)
blender-craft sprites examples/iso_soldier.py                 # isometric 2D sprite sheets, checked and previewed
blender-craft asset search brick --type textures && blender-craft asset get <id>
blender-craft live examples/lantern.py      # code for the Blender MCP to run it in the open Blender
```

| Command | What it does |
| --- | --- |
| `run` | Runs a script in Blender with `--factory-startup` and the kit on `sys.path`; tracebacks show only the script's frames |
| `look` | Studio light, auto-framed camera, five views, clay and wire passes, one `sheet.png`; per clip a filmstrip, onion skin, motion trails (`--trails`), curve plots (`--curves`) and optional mp4 |
| `inspect` | Scale, normals, n-gons, non-manifold edges, UVs, missing textures, unweighted vertices; per clip pops, Euler flips, loop seams, sliding feet, snaps (jerk), scale snaps, rigid parts that come apart (`obj["loose"]` exempts one) and joints that flip or bend backward; exits 1 on errors |
| `sprites` | Pre-rendered isometric 2D game sprites from a build script: one profile per game fixes the 2:1 camera, scale, light, ink, facings and look (`style`: `painted`, the default, or `pixel`, which repaint the render's passes in flat hue-shifted tones with coloured lines, or the plain `rendered`); units turn through 8 (or 16, 4, 1, `--mirror`) facings, each action is a clip; colour sheet, team mask, shadows, a TexturePacker JSON atlas (PixiJS, Phaser), tiles (`--tile`, `--variants N` for seamless variants); checks for cropping, ground point, sliding feet (in clips that travel), team mask; per-clip settings (`iso.clip`, `frames=keys`); preview sheets, a game-scale view with team colours and other assets beside it (`--with`), a 6x close-up (`--zoom`) and gifs; exits 1 on errors |
| `reel` | A film for a person to watch: studio sweep, a slow camera drift on the same side as look's hero, motion blur, the clip looped |
| `export` | glTF/GLB, FBX or OBJ with sane options, then re-imports the file and compares; `--for web` adds Cycles UV1 AO bake (`--bake-ao`), KTX2 textures (`--ktx2`), LOD1 (`--lod`), Meshopt (`--meshopt`), and `x.meta.json`; `--for roblox` is Roblox's FBX preset: 1 stud = 0.28 m (or `--studs`), front on -Z, flat colour per part, `x.parts.json` (size, triangles against the 20k limit, colours, glow, pivots, anchors), rig rules, one `--clip` |
| `sculpt` | Image (or raw AI mesh) to clean game-ready 3D asset: `rembg` cutout + border-matched gap cleanup, local `Hunyuan3D-2mini` or `--backend fal` across seeds, silhouette IoU ranking, watertight remesh or UV-preserving cleanup, exact scale/grounding, `--post` hooks, and automatic `look` + `inspect` |
| `asset` | Poly Haven (CC0) textures, HDRIs and models into `~/.cache/blender-craft` |
| `live` | Prints Python for the Blender MCP's `execute_blender_code`, to run the same script in the open Blender |

## Layout

| Path | What it is |
| --- | --- |
| `bin/blender-craft` | The CLI (Python, stdlib only) |
| `blender/` | What runs inside Blender: `bootstrap.py`, `look.py`, `inspect.py`, `export.py`, `web.py` (the web preset), `roblox.py` (the Roblox preset), `sculpt_clean.py` (cleanup/normalization), `reel.py`, `sprites.py`, `paint.py` (the sprite paint stage), `anim_util.py`, `rigcheck.py` (inspect's part-separation and joint-flip checks), `imgtext.py`; and `polyhaven.py`, `sculpt_host.py`, `sculpt_worker.py` (run outside) |
| `kit/craft/` | The helpers scripts import: `scene`, `mesh`, `mat`, `light`, `anim`, `rig`, `bake`, `assets`, `render`, `iso`, `load` |
| `examples/` | Worked scripts: `lantern.py` (lathe, sweep, worn metal, glass, glow, a loop), `walker.py` (biped rig, rigid parts, `rig.legs` IK feet on a steady treadmill, walk and idle clips), `hopper.py` (a gravity arc, squash and stretch, a simulated springy antenna), `iso_soldier.py` (a game-proportioned rifleman at any height and build: sized from `rig.measure`, rifle bone, IK hands, treadmill walk, shoot, team colour, `anim.bake_clips`), `iso_house.py` (a 2x2-tile building with a footprint), `iso_stall.py` (a 2x1-tile market stall: `mesh.drape` striped awning with a scalloped valance, `banner` skirt, tied `sack`s, goods on the lit counter, Team stripes), `iso_grass.py` (a seamless ground tile), `sprites.json` (a profile), `roblox_crate.py` (a Roblox prop: flat colours, a glow part, a hinge pivot, anchors) |
| `tests/` | `python3 tests/test_rig_checks.py`: inspect's rig checks on fixture scenes (caught) and the worked examples (clean); needs Blender |
| `skill/` | `SKILL.md` and `references/` (modelling, look and light, animation, export incl. Roblox, isometric sprites, Blender 5 API notes) |
