# Modelling

## Real sizes (metres)

Model at true size even for stylised work, then exaggerate on purpose. Wrong scale breaks lighting, bevels,
physics and every export.

| Thing | Size |
| --- | --- |
| Adult person | 1.7–1.8 tall, shoulders 0.45 wide, head 0.23 tall (about 1/7.5 of height) |
| Stylised hero / chibi | 6–7 heads tall / 2–3 heads tall |
| Child (6 years) / dwarf | 1.15 tall, head about 1/6 (1/4 stylised), legs 45% of height / 1.3-1.5 tall, broad, legs 40%: `rig.biped(build="child" / "dwarf")` |
| Door | 0.9 × 2.1, frame 0.1 deep |
| Ceiling | 2.4–2.7 per storey; a house storey with floor ≈ 3 |
| Table / desk | 0.75 high; chair seat 0.45, chair back 0.9 |
| Kitchen counter | 0.9 high, 0.6 deep |
| Bed | 1.4–1.6 × 2.0 (double), 0.5 high |
| Step | 0.18 rise, 0.28 tread |
| Mug | 0.08 Ø, 0.095 high; wine bottle 0.075 Ø, 0.30 high |
| Sword (arming) | 0.9–1.0 long, blade 0.05 wide; dagger 0.3–0.4 |
| Barrel | 0.6 Ø, 0.9 high; crate 0.5–0.8 cube |
| Car | 4.5 × 1.8 × 1.5; wheel 0.65 Ø |
| Tree | trunk 0.3–0.6 Ø, 6–20 tall |
| Lantern (hand) | 0.12–0.2 Ø, 0.3–0.4 high |

## Form rules

- **Silhouette first.** The outline carries recognition. Give it variety: a big mass, medium masses, small
  details (roughly 60/30/10 by area), and avoid equal sizes and even spacing.
- **No perfect primitives.** A plain cylinder reads as a placeholder. Profile it (`mesh.lathe`): lips at
  openings, a foot at the bottom, a bulge or taper, a step where two parts meet.
- **Bevel every hard edge.** Real edges are rounded; the bright highlight on an edge is most of what makes a
  render look made rather than generated. `mesh.finish(obj, bevel=...)`: 1–3 mm on real-scale props, 2–5% of
  the part's size on stylised and game props.
- **Thickness.** Nothing real is paper-thin: walls, cloth, leaves, panels get `mesh.solidify()`.
- **Break regularity** on handmade and natural things: `mesh.handmade()` on every part (see Hand-made shapes), `mesh.jitter()` on boards, stones and bricks; random
  small rotations and scale (±3–8%) on repeated parts; `mesh.displace()` on rocks and ground.
- **Stylised means exaggerated, not simplified.** Push proportions (chunky, oversized hands, heavy tops,
  thick timbers about twice true thickness), keep the bevels, and keep material variation.
- **Contact.** Things that rest on something touch it: no floating, no intersecting into the ground unless
  buried on purpose. The lowest point sits on z=0.
- **Seen faces.** Put the detail where the camera looks. A game prop seen from one angle needs little on its
  back.

## Hand-made shapes

Boxes, capsules and spheres read as programmer art even when beveled and textured. Order for every part:
**build, `handmade`, turn or place it, `finish`** (handmade works in the part's own axes, z up, and its bottom
stays put).

| Helper | Use |
| --- | --- |
| `mesh.handmade(obj, amount, seed)` | any built part: slices flat faces, adds a wobble along the normals (about 2% of the part's size at 1), a slight lean, uneven taper and unmatched corners. 0.3-0.6 for characters and small parts, 1 for walls and props, 1.5-2.5 for rough stone. A `seed` per part, so no two match |
| `mesh.loft(name, a, b, [(t, w, d, roundness)])` | limbs with a calf or thigh, a torso wider at the chest than the waist, a flaring hem, a boot, a head: a capped tube through cross-sections (0 = rounded box, 1 = ellipse). Overlap the ends into the neighbour so no bubble joint shows |
| `mesh.stone`, `mesh.plank` | footings, walls, steps; timbers, fences, floors, doors: each its own `seed` and size, laid with joints that don't line up |
| `mesh.bend`, `mesh.twist` | a sagging ridge or roof (-6 to -12 degrees on Y, every part of the roof alike), a slouched pack or hat (15-35 on X), a warped board (twist 2-6) |
| `mesh.finish(..., uneven=0.5)` | bevels of different widths along each edge: worn unevenly |
| `mesh.drape(name, corners, sag=, folds=, hem=, stripes=)` | cloth over four points: an awning, canopy, tarp, tent fly, stall roof. It sags between its supports, folds softly and has thickness; `hem` makes the free edge a valance (`"scallop"`, `"points"`, `"ragged"`, `"straight"`), `stripes=([mat_a, mat_b], 8)` stripes it (material slots of one mesh: fine for renders and sprites; Roblox wants one material per mesh, so split by material there) |
| `mesh.banner(name, a, b, length, hem=, swing=)` | cloth hung from a bar: a banner, flag, curtain; hems `"swallow"`, `"pennant"`, `"scallop"`... |
| `mesh.sack(name, size, seed, tie=)` | a filled grain sack: flat base, creased sides, a gathered neck tied with a short rope (`tie` material, own slot) and a floppy ruffle above it; each `seed` its own lean and flop |

Cloth is `drape` and `banner`, not bent boxes (`examples/iso_stall.py`: awning, valance, skirt and sacks). Make folds and hem teeth wide (a fold every half metre, a scallop every 0.2-0.4 m;
`folds` 0.05-0.1 m reads at game scale), and put the sag where the supports are: corners on rails or posts, `edge=0` when a
rail holds an edge straight. Fine ripples and ragged teeth under about 5 cm come out as speckle in the painted sprite style.

Lean, sag and bulge are worth more than wobble: a wavering silhouette and wavering band edges read, noise does
not (the painted sprite style turns shading into flat bands, so too much wobble gives speckled bands). Check at
the final size.

Where uneven rows end on an exposed edge (shingle rows at a gable, boards at a fence end), cover the ends with a
trim piece (a bargeboard, a cap rail), as a builder would: a ragged step there reads as broken, not hand-made.

## Which technique

| Shape | Use |
| --- | --- |
| Turned or round things: vases, bottles, columns, wheels, lamp parts, chess pieces | `mesh.lathe` with a real profile (radius 0 at both ends is a closed profile: a capsule, a dome) |
| Tubes along a path: handles, pipes, cables, ropes, horns, branches, tentacles | `mesh.sweep` (with `taper`) |
| Flat outlines with depth: signs, blades, gears, logos, cut-outs, floor plans | `mesh.extrude` |
| Boxy hard-surface: furniture, buildings, crates, machines | `mesh.box` parts (`taper=0.85` for a battered tower or plinth), `finish`, `boolean` for cuts |
| Soft organic: creatures, cushions, fruit, characters | a low cage + `mesh.smooth` (subdivision) and creases |
| Rocks, terrain, lumps | `mesh.ico` (3–4 subdivisions) + `mesh.displace` |
| Repeats: fences, stairs, chains, tiles, shingles | `mesh.array`, or a loop placing jittered copies |
| Symmetric: faces, vehicles, characters | model +X half, `mesh.mirror` |

Booleans: keep cutters closed, give them a little overlap past the surface, and bevel after the cut (the kit
orders the modifiers for you). Apply modifiers (`mesh.apply`) before `curvature()` and `uv()`; `mesh.join`
applies them itself.

## Topology that will move

Deforming meshes (skinned characters, cloth) need even quads, edge loops around joints (3 loops at elbows and
knees), no n-gons and no long thin triangles. Rigid parts don't care: anything mechanical is better as separate
parts on `rig.attach`.

## Budgets

| Use | Triangles |
| --- | --- |
| Web / three.js prop | 1k–10k; hero model up to 50k |
| Mobile game prop / character | 300–3k / 3k–10k |
| PC game prop / character | 2k–20k / 20k–80k |
| Roblox prop / character | 1k-6k / 3k-5k (toy-factory's); Roblox's limit is 20k per mesh |
| Pre-rendered sprite or still | no limit that matters; keep it under a few million |

For Roblox, scale is in studs (1 stud = 0.28 m, a player about 5 studs) and a part that turns has its origin at
the joint: see `references/export.md`. `inspect` reports triangles per object and in total. Bevel segments and subdivision levels are where budgets
go; lower them first.
