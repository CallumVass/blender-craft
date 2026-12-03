# AI Sculpting (Image to 3D)

Use `blender-craft sculpt` for **any** organic, sculptural, character, creature, or ornate prop asset whose shape is faster and richer to sculpt from a studio reference photo than to build from primitives. For crisp hard-surface props, architecture, modular grids, or exact-dimension parts, script in Blender with `craft` instead (or combine both with `--post`).

## Setup (once)

```sh
blender-craft sculpt --setup --from ~/dev/toy-soldiers-art/gen3d   # links an existing Hunyuan3D-2 runtime
blender-craft doctor                                               # verifies sculpt, toktx, gltf-transform
```

For full PBR-textured AI meshes (when 8 GB VRAM is not enough for local texture synthesis), export `FAL_KEY` and pass `--backend fal`.

## 1. Make a clean reference picture first

Generate a single isolated studio photo (using your image tool) and **inspect the image before running 3D generation**. Fix a bad picture here; 3D generation will never invent what the picture hid or fused.

Prompt template (adapt to the asset):

> Studio product photo of ONE single [subject, materials, key features, exact part counts], [pose or orientation]. Three-quarter front view slightly from above, whole object fully in frame with generous empty space around all edges. [Thin parts like handles, horns, wings, straps, or weapons] held clearly separated from the body so nothing merges. Solid flat contrasting studio background [e.g. plain neutral light grey, or dark slate for pale/white subjects], soft even studio lighting, no cast shadow on the background, no other objects, no text.

Checklist before proceeding:
- Whole subject uncropped, margin on every side.
- Clean contrast against a uniform backdrop (don't put a light-grey stone statue on a light-grey backdrop; pick a darker backdrop so `rembg` and interior gap cleanup keep every hole crisp).
- Thin parts and limbs don't overlap the silhouette needlessly.

## 2. Generate, rank, and normalize

```sh
blender-craft sculpt ref.png --to out/asset.glb \
  --height 1.8 --tris 10000 --seeds 1234,7,99
```

What this runs automatically:
1. **Cutout & mask:** `rembg` (`isnet-general-use`) + border-matched gap cleanup (strips enclosed backdrop pockets without eating neutral grey/metallic assets) → square RGBA + 512 px mask.
2. **Multi-seed 3D generation:** local `Hunyuan3D-2mini` across `--seeds` (shape-only, ~5 GB VRAM) or `--backend fal` (textured PBR GLB).
3. **Silhouette IoU ranking:** sweeps camera angles on every seed against the reference mask and picks the highest IoU (warns below `--min-iou 0.72`; `--strict-iou` fails).
4. **Cleanup & normalization:**
   - **Untextured (auto `--remesh`):** scales to target metres (`--height`, `--width`, `--depth`, or `--max-dim`), voxel-remeshes into a watertight shell (dropping stray islands unless `--keep-parts`), smooths, decimates to `--tris`, smart-unwraps `UV0`, grounds bottom at `z = 0`, centres XY at `(0, 0)`, front `-Y`, Z-up.
   - **Textured (auto `--no-remesh`):** drops loose vertices and tiny debris, preserves UVs and textures while decimating with UV-seam delimiting.
5. **Verify:** automatically runs `look` and `inspect` on the cleaned result.

## 3. Look closely at all angles (especially side, back, top)

A single 2D reference image cannot constrain depth: an asset can score IoU 0.85 from the front while hiding a flattened back or a lump sticking toward the camera. Always read `out/.look/asset-glb/sheet.png`:
- Check **side**, **back**, and **top** tiles (and clay/wire) for depth lumps, melted thin parts, or fused gaps.
- If a seed has a hidden lump or broken silhouette, re-run with another seed (`--seeds 2025,42`) or regenerate the reference picture at a clearer 3/4 angle.
- For flat-bottomed props/statues, pass `--level-base`. To turn the asset so front faces `-Y`, pass `--yaw DEG`.

## 4. Refine, add sockets, or mix with scripted parts (`--post`)

Pass `--post hook.py` (or import the cleaned `.glb`/`.blend` in a regular `craft` script) to:
- Swap or layer Poly Haven / procedural materials onto the unwrapped sculpt.
- Add named `EMPTY` sockets (`muzzle`, `grip`, `anchor_handle`) — `--for web` records every empty in `.meta.json`, and `--for roblox` reads `anchor_*`.
- Combine an organic sculpted part with crisp scripted hard-surface geometry (wheels, blades, frames, bases).

From there, the cleaned asset works with every downstream command:
- `blender-craft export asset.blend --to web/asset.glb --for web --bake-ao --ktx2 --meshopt --lod 0.15`
- `blender-craft export asset.blend --to rbx/asset.fbx --for roblox`
- `blender-craft sprites asset.blend`
