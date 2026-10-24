# Materials, light and camera

## Material values

| Material | Colour | Roughness | Metal | Extra |
| --- | --- | --- | --- | --- |
| Painted wood / plastic | the paint | 0.4–0.6 | 0 | `vary` 0.1, `wear` edges to the wood colour |
| Raw wood | `oak`, `pine`, `dark_wood` | 0.5–0.75 | 0 | `grain`, `vary` 0.2 |
| Varnished wood | as raw | 0.3 | 0 | `coat=0.6` |
| Iron, worn | `iron` | 0.5–0.7 | 1 | `vary` 0.3 with a rust-brown `tint`, `wear` edges to `steel`, dirt in creases |
| Steel, brushed | `steel` | 0.3 | 1 | `bumps` fine, stretched |
| Gold / brass / copper | `gold`, `brass`, `copper` | 0.2–0.35 | 1 | slight `vary` |
| Stone | `stone` | 0.7–0.9 | 0 | Poly Haven texture, or `vary` + `bumps` |
| Cloth | the dye | 0.8–1.0 | 0 | `sheen=0.5`, `bumps` weave |
| Leather | `leather` | 0.5–0.7 | 0 | `vary`, `bumps` fine, `wear` |
| Skin | `skin` | 0.45 | 0 | `subsurface=0.15` |
| Glass | near white | 0.0–0.05 | 0 | `mat.glass()` |
| Rubber / tyres | `rubber` | 0.8 | 0 | `bumps` fine |

- Emission clips to white under AgX. `mat.emit` strength about 1–2 for a screen, eyes or LEDs that must keep
  their colour; 4+ for a flame or bulb, a light source (pair it with a real light).
- Albedo stays within about 0.03–0.85 (linear). Pure black and white kill the light.
- Metal is 0 or 1. A metal's colour is its reflectance: 0.3–0.6 even for dark iron, higher for silver and
  gold. Dark, old metal comes from roughness, a dirt tint and creases, never a near-black colour (that reads
  as black plastic).
- **Never one flat colour.** `vary()` on everything; `wear()` on anything handled or old (call
  `mesh.curvature(obj)` on each object first, after `mesh.apply`).
- Real texture beats noise for stone, brick, ground, bark, fabric and plaster:
  `blender-craft asset search brick --type textures`, `asset get <id>`, then `assets.texture(id, scale=1.5)`.
  Box projection needs no UVs (renders only). For export, `mesh.uv(obj)` and `projection="uv"`.
- Exports (glTF/FBX) keep plain Principled values and image textures only. Procedural `vary`, `wear` and
  `grain` don't survive: for a game or web asset either keep to `pbr()` values per part (a stylised look) or
  use image textures with UVs.

## Lighting recipes

| Recipe | Setup | For |
| --- | --- | --- |
| Product / studio | `light.studio(center, radius)` + `light.sweep_world()` + `light.fit_sweep(light.sweep_ground(), lo, hi)` | assets, props, characters: a soft grey sweep with no horizon line, what `look` and `reel` use |
| Daylight | `light.sky(elevation=35)` (sky + sun) | outdoor scenes, buildings, vehicles |
| Golden hour | `light.sky(elevation=8, sun_energy=3)`, warm, long shadows | moody exteriors |
| HDRI | `assets.hdri("<id>")` (studio_small_*, forest, sunset ids from `asset search`) | realistic reflections; metals and glass need something to reflect |
| Night interior | `mat.emit` sources + small point/area lights + `light.world_color` very dark blue | lanterns, candles, screens |
| Game sprite (isometric) | one sun from screen upper-left, cool sky fill, ortho camera at 30° elevation | 2D game art: `blender-craft sprites` sets all of it from the game's profile (`references/sprites.md`) |

- Key light 3–4× the fill. A rim light from behind separates the subject from a dark background.
- Warm key with cool fill (or the other way) reads better than two whites.
- Colour management: AgX with a contrast look (the kit's default `AgX - Medium High Contrast`; `Punchy` for
  stylised). Don't use Standard: highlights clip.

## Camera

- 50–85 mm for objects (less distortion, more flattering), 35 mm for rooms and scenes, 24 mm and wider only for
  drama. Orthographic for sprites, icons and technical views.
- The hero angle is 3/4 from the front, a little above eye level for props; at eye level or slightly below for
  characters and buildings (it makes them feel big).
- Fill the frame: the subject takes 60–80% of it. Leave the most room on the side it faces.

## Styles

- **Realistic:** true sizes, small bevels, image textures, HDRI or sky, Cycles for the final.
- **Stylised (hand-painted / chunky):** exaggerated proportions, big bevels, saturated but not pure colours,
  `vary` with a tint, AgX Punchy, warm key and cool shadow. An ink line suits game art (`sprites` draws one
  between parts).
- **Low-poly flat:** few faces, flat shading (`me.shade_flat()` rather than `finish`), one colour per face
  group, no textures, strong sun.
- **Toon:** `mat.toon()` (EEVEE only), smooth shapes, Freestyle outline.
