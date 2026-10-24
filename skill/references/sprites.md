# Isometric sprites

Pre-rendered 3D shown as 2D sprites in a 2:1 isometric game (Commandos, Age of Empires 2, Rise of Nations).
You build the model with the kit, run one command, and get engine-ready sheets:

```sh
blender-craft sprites examples/iso_soldier.py              # a unit: 8 facings, every action is a clip
blender-craft sprites examples/iso_house.py                # a building: iso.mark(...) in the script, one picture
blender-craft sprites examples/iso_stall.py                # a building with cloth: awning, valance, skirt, sacks
blender-craft sprites examples/iso_stall.py                # a building with cloth: awning, valance, skirt, sacks
blender-craft sprites examples/iso_grass.py --tile         # a ground tile
```

It writes `sprites/<id>/` beside the script (or `--to dir`): the sheets, a JSON atlas and `preview/`. **Read
`preview/clip-<clip>.png` and `preview/game.png` every time**, fix the script, run again. It exits 1 on errors,
so run it until it is clean. `blender-craft sprites --help` lists every option.

**The check loop for sprites** is these previews, not `look` (which judges shape in 3D, from views the game never
shows): `preview/game.png` at 1x and 2x first, `clip-<clip>.png` for the poses. **Iterate fast** with `--facings 1
--clips walk`: one clip from one side in a few seconds, as the first facing (S) of the full sheet with the same cell
and ground point (a rigged model or one marked `iso.mark("unit")` stays a unit; mark a static piece `building` or
`prop`). A narrowed run of a unit (`--clips` a subset, `--facings` fewer than the profile's) writes to `quick/` under the output
folder, so it never overwrites the full sheets beside it; do the full 8 facings once the pose reads.

## One profile per game

Art looks "out of sync" when units and buildings were rendered with different cameras, scales or lights. So
every asset of a game is rendered with one `sprites.json`, decided once and kept with the game:

| Field | Default | Meaning |
| --- | --- | --- |
| `tile_px`, `tile_m` | 64, 1.5 | width of a tile's diamond in px, and metres along a tile's side |
| `elevation` | 30 | camera angle; 30 gives exact 2:1 diamonds |
| `facings` | 8 | directions a unit turns through (1, 4, 8, 16) |
| `sun` | azimuth 315, elevation 55 | where the light is in the picture: 0 up, 90 right, 315 upper left |
| `look` | `AgX - Punchy`, exposure 0.5 | colour management |
| `outline` | on, 1 px, `#1a0f08`, `inner` true | ink between parts and round the silhouette (the painted styles draw it in the part's own darkened colour) |
| `style` | `painted` | the look: `painted`, `pixel` or `rendered`, see Looks |
| `paint` | none | knobs that change the style's preset, see Looks |
| `shadow` | `baked` | or `separate`; `shadow_opacity` 0.5 |
| `variants` | 1 | tiles per `--tile` render, see Tiles |
| `colors` | 24 | palette size of the `pixel` style |
| `clips` | none | per clip name `{frames, fps, loop, moves}`, see Frames and fps |

`--profile file.json`, else `./sprites.json` if it exists, else the defaults; the command prints which. Fields
nest-merge with the defaults, and a typo is an error. A build script reads it with `iso.profile()` (a 2x2 house
is `2 * iso.profile().tile_m` wide), so its size follows the game's scale. Never set a scale per asset.

## Projection, and why the model turns

The camera is orthographic at azimuth 45, `elevation` 30, so a square tile is a diamond twice as wide as
high. Screen x is (x + y) / sqrt 2, and up is (y - x) / sqrt 2 * sin(el) + z * cos(el). **The model's origin
(0, 0, 0) is the ground point** and always lands on one pixel (`anchor_px` in the JSON), so every frame of every
clip shares it: put the origin at the centre of the feet, or of a building's footprint.

Facings turn the **model**, not the camera, so the light stays put on screen: the sun is in the picture, and
every sprite is lit from the upper left. Turn the camera instead and each facing is lit from a different side,
which no game can hide. Index 0 faces the viewer (the model's front, -Y, points at the camera), then clockwise
on screen: S, SW, W, NW, N, NE, E, SE (16: S, SSW, SW, ...). `iso.facing_angle(profile, i)` is the turn.

**Which face is lit.** Of the two faces the camera sees, the -Y face (screen lower-left) is lit and the +X face
(lower-right) is in shade; up-facing surfaces catch the most. That is the default sun (azimuth 315). The sun itself sits at -X, behind the
model, so every style lights the model from the sun turned 45 degrees toward the camera (`paint.turn`, and the same turn in `rendered`);
shadows still fall from the sun. A symmetric sun (azimuth 0, `--mirror`) is not turned. Put doors, counters, windows and the interesting side of a
building on -Y. If they ended up elsewhere, end the script with `scene.turn(-90)` (+X to -Y), `turn(90)` (-X to -Y) or
`turn(180)` (+Y to -Y).

## Scale

`px_per_m = tile_px / (tile_m * sqrt 2)` = 30.2: a 1.8 m person is **47 px** tall at the defaults, a vertical
metre is 26 px, one pixel is about 3.5 cm. Nothing below that exists: a button or an eye is one pixel or none.
`game.png` shows the figure outline and one tile to the same scale.

- **Units are exaggerated**, buildings are not: a head about a fifth of the height, hands and boots chunky,
  weapons 1.3x. At 47 px true proportions read as a stick figure.
- **Buildings are true-ish but chunky:** timbers about twice their thickness, a steep roof, doors and windows
  larger than life. A 2x2-tile house is 3 m wide: a cottage; make it tall rather than wide.

## Readable at small sizes

Judge the 1x row of `game.png` first, 2x second. In order:

- **Silhouette:** would you know it from the shadow? A rifle sticking out says "soldier" and which way he faces.
- **Value contrast:** neighbouring parts differ in lightness, not only hue: light jacket, darker trousers,
  near-black boots, a pale pack. Grey-green on green grass vanishes.
- **Team colour on the biggest area the camera sees** (a beret from above, a banner, an awning): material named
  exactly `Team`. Small armbands are not enough alone. In the sheet and `clip-*.png` the `Team` grey is light and reads
  as cream or white: judge the team colour in `game.png`'s team-colour row, which shows the stripes in red, blue and yellow.
- **Rim and ink:** the profile adds a warm rim light and an ink line wherever one part (object or material
  slot) meets another or the background. So split parts into separate objects or materials where you want a
  line; a joined single-material mesh has none inside. `obj["ink"] = False` makes an object draw no lines (a
  muzzle flash, smoke).
- **Detail:** geometry under about 4 cm is noise. Put the budget in big forms.
- **Faces are a few pixels at 1x.** Sell a unit by silhouette, colour masses and its prop, not by the face: a
  warm skin tone (`#d9a174`, not pale), no dark eye blobs on it (they read as holes; leave the eyes out or a
  single pixel-sized darker dot), a hood or hat that catches the light. Judge faces and held props in `--zoom`.
- **Thin props vanish under 1 px:** a bowstring, spear shaft or antenna must be about 1.5-2 px wide at 1x,
  about 5-6 cm, thicker than real. Set `ink = False` on one that the outline would fill.
- **Edge-on props read as sticks:** a bow or spear seen along its length in the S and N facings is a vertical
  line. Angle it (a spear tilted forward, a bow canted) so every facing shows some of its shape.
- **Procedural materials are fine here.** `vary`, `bumps` and `wear` render through Cycles into the sprite;
  only glTF/FBX export loses them. Use them for stone, cloth and wood, within the detail limit above.

## Make it look made by hand

The paint stage can only repaint what the model gives it. Perfect primitives, dead-straight edges and even
bevels say "program" however the tones are drawn.

- **Irregular shapes:** `mesh.handmade(obj, 0.5)` on every part (a lean, a wobble, unmatched corners), `mesh.loft` for limbs, torsos and boots, `mesh.stone` and `plank` for walls and timbers, `mesh.bend` for a sagging roof or slouched pack (see `modelling.md`; `examples/iso_soldier.py` and `iso_house.py`); `mesh.jitter(obj, 0.01)` on boxes, cylinders and stones; slight bends and taper on
  limbs and posts; stones of different sizes and heights; spheres scaled a little unevenly (`mesh.blob`); a roof
  that sags, a hood that droops, a hat tilted. Symmetry is for machines: shift the weight, cant the head.
- **Cloth** (awnings, tarps, banners, tents) is `mesh.drape` / `mesh.banner`: it sags, folds softly and has a scalloped or ragged hem,
  with `stripes=` as material slots, and its wide folds survive the painted bands (see `modelling.md`; `examples/iso_stall.py` has an awning, a skirt and sacks). Other figures than the 1.8 m adult
  (a child, a dwarf) are `rig.biped(build=...)` sized with `rig.measure`, not a scaled adult: `iso_soldier.py` at the top.
  At 47 px an adult, builds read by silhouette and kit, not proportions: give a child, dwarf or giant a telling prop or shape (a beard, a
  smaller or bigger weapon, a hunch, a wide stance) and compare them side by side with `sprites --with`.
- **Chunky, exaggerated silhouettes:** bigger hands, boots and heads than real, a thick bow, overhangs and
  steps that stick out. The silhouette is most of what a sprite says at 47 px.
- **Colour-designed materials:** choose a local colour for every part, not a default grey: 6-8 colours for a
  unit, neighbours differing in value, one saturated accent, the team colour on the biggest area. The painted
  styles shade each part in its own ramp, so a good local colour is the whole design (`flat` 1 keeps exactly it).
- **Lines come from parts:** split a model into separate objects where a painter would draw a line (belt, cuff,
  collar, stone blocks); the painted styles draw them in the part's own dark colour. Skip texture detail under
  4 cm: it is flattened or becomes noise.

## Frames and fps

| Action | Frames | fps |
| --- | --- | --- |
| idle | 4 | 4 |
| walk | 8 | 10 |
| run | 8 | 12 |
| attack, shoot | 6 | 10 |
| death | 6-8 | 8 |
| hit | 4 | 10 |

Each action in the script is a clip, rendered over its frame range. The command prints the source frames
each one samples:

```
clip shoot: 6 frames @ 10 fps, samples source frames 1 8 15 22 29 36 (frames: default, fps: default); keyed on 1 6 11 16 21 26 31 36
```

Settings come from, in order of strength: the command line, the script, the profile, the defaults by name.

- **Script:** `iso.clip("shoot", frames="keys", fps=12, loop=False, moves=False)` (the action or its name; call it
  before or after `anim.bake_clips`). Every field is optional. It travels with the clip.
- **Profile:** `"clips": {"shoot": {"frames": 8, "fps": 12}}` in `sprites.json`.
- **Command line:** `--frames 8` or `--frames walk=8,idle=4,shoot=keys`; `--every 3` takes every third source
  frame; `--fps walk=10`.

`frames` is a count spread evenly (a loop never repeats its first frame at the end) or `"keys"`: exactly the
frames the clip has keys on. A clip that plays once and is sampled between its keyed poses warns, with the keys
it skipped: a shoot keyed on 1, 6, 11 ... sampled six times over 36 frames hits 1 and 36 only. `keys` is for
those; for a loop use a count. `keys` is for a clip you keyed by hand: it falls back to the default count, with a
warning, when nearly every frame is keyed, which an IK walk does (`rig.legs(...).walk` keys the feet on nearly every
frame), and keys a frame or two off their pose for follow-through (a head lagging the chest, `anim.shift`) add keyed
frames of their own under `keys`, so a pose is held for fewer frames than you expect. The unit's cycle plays in `frames / fps` seconds, so a 24-frame walk at 8 frames
and 10 fps takes 0.8 s, not 1 s.

## Hold the key poses

Hand animation holds strong poses and snaps between them: an even sample of smooth motion is another sign of
a render. Key the extremes, `iso.clip(name, frames="keys", fps=...)`, and play them **on twos**: each pose is
held for two ticks of a 12-15 fps game clock, so the clip's `fps` is 6-8 (a walk of 8 keyed poses at 6-8
fps, a shoot of 6 at 6). Add a smear or an anticipation pose in the clip rather than more in-betweens.

**Held poses from an IK walk:** the clip's `keyed on` line lists the feet's keys (nearly every frame), so `frames="keys"`
cannot pick the poses out. Sample the body's own key poses with a count instead: a 24-frame walk whose hips, chest and arms
are keyed every third frame (1, 4, 7 ... 22, as `walker.py` and `iso_soldier.py` do) gives exactly those 8 poses at
`iso.clip("walk", frames=8, fps=6)` (8 is also walk's default count); `samples source frames` shows where it lands. The printed game
speed follows `fps` (stride x fps / frames), so set `fps` to the speed you want.

## Poses that read on every frame

There are no in-betweens and no motion blur: each sprite frame is a pose on its own. So

- Key the extremes **on frames that get sampled**: a shoot clip of 26 frames at 6 sprite frames is sampled at
  1, 6, 11, 16, 21, 26, so key the recoil on 16, or set `frames="keys"` and sample wherever you keyed.
- Exaggerate. An idle that moves 1 cm is a still image; 3-5 px of sway, a weight shift or a rifle dip reads.
- Arms and weapon out from the torso, so the pose is visible from the back and from the sides too.
- A one-frame effect (muzzle flash) is fine: it sits on one sampled frame.

## Walking in place

A walk clip must be a **treadmill**: the planted foot moves backward at one steady speed, the body stays at the
origin, and the game moves the character forward. `rig.legs(arm).walk("walk")` keys it (IK foot targets, as
`examples/walker.py` and `iso_soldier.py` do). `sprites` follows the foot bones and prints the speed that makes the
planted foot stand still:

```
walk: move the character at 1.26 m/s (0.84 tiles/s) so the planted feet stand still:
      stride 1.01 m x 10 fps / 8 frames
```

speed = stride x fps / frames. Move the unit at that speed (or change fps to match the speed you want: fps =
speed x frames / stride). If the planted foot still slides more than 1 px a frame at that speed it warns, and
more than 2 px it is an error: the foot moves unevenly, so no game speed fits. The speed is also in the JSON
(`meta.craft.clips.walk.speed_m_s`, `speed_tiles_s`).

Only clips that travel get this: named walk, run, march, trot or gallop, or `iso.clip(name, moves=True)`. In
any other clip (shoot, idle, a stance step) the character stays put, so a planted foot that moves is at most a
note, and there is no speed. A foot is **planted** when it is within 2 cm of its lowest point in the clip. The
messages name the foot, the facing and the frame.

## Shadows

The shadow catcher uses the profile's sun, and the cell is sized to hold the shadow's reach.

- `baked`: the shadow is in the colour sheet. Simplest, and right on flat ground.
- `separate`: `<id>.shadow.png`, black at `shadow_opacity`, drawn **under** every sprite. Games want this: a
  baked shadow of one unit is painted over the unit next to it, a building's shadow over the units behind
  it, and shadows can't follow slopes, water or fog of war.

## Mirroring

`--mirror` renders S, SW, W, NW, N and flips them for NE, E, SE: 5 renders instead of 8. It only suits
symmetric models: a rifle in the right hand ends up in the left. The old games' trick keeps the light right: a
light that is the same flipped lights a flipped sprite exactly as a rendered one. So with `--mirror` the key sun
goes straight up-screen (azimuth 0) and the rim becomes a pair, one each side (the fill and sky already are
symmetric). A profile whose sun is at another azimuth is overridden, and the command says so; azimuth 0 or 180
are kept. A game that mirrors should set `"sun": {"azimuth": 0}` in its profile, so every asset is lit alike and
shadows fall straight down-screen. Shadows are rendered for every facing, not flipped. The command warns every time.

## Buildings and footprints

`iso.mark("building", footprint=(2, 2))` in the script (or `--facings 1`) renders once, not turned: the axes lie
on the tile grid, the -Y front on the lower-left face, the +X side on the lower-right. The footprint (tiles in X
and Y) is centred on the origin, so **the anchor is the footprint's centre**; `meta.craft.footprint_tiles` and
`footprint_px` carry it. Keep the walls inside the footprint. The command measures the whole model (X and Y extent, both sides
added) against the footprint and warns only when it is more than half a tile wider (0.75 m at the defaults): an awning,
eaves or goods sticking out less than that are not flagged, so check the footprint diamond in `game.png` yourself. Don't add a ground, lights or a camera: the profile has them (the script's are removed).

Painter's sort: draw things in order of ground y. A unit's y is its anchor's. A building covers several rows,
so sort it by the bottom corner of its footprint, `anchor_y + footprint_px.h / 2`: a unit whose ground y is
above that is behind it.

## Tiles

`--tile` renders a ground material through the same camera and keeps the diamond: `tile_px` x `tile_px / 2`,
cut with a hard mask that never falls on a pixel edge, so tiles meet with no gap or overlap. It must repeat:
colour from **world-space** coordinates that are periodic every `tile_m`. `iso.periodic_noise(nt, profile,
scale)` is a Noise Texture node that is; plain noise isn't, and shows seams. `iso.tile_plane` makes the plane.
The command lays the tile out and compares the colour step across tile edges with the step inside a tile.

**One tile repeats visibly** every `tile_m` (1.5 m by default). `--variants N` (or the profile's `variants`)
renders N tiles into one sheet, frames `tile/0` .. `tile/N-1` (animation `tile`), that differ by seed and still
meet each other on every edge, so the game picks one at random per cell. The material gets that from
`iso.variant_noise(nt, profile, scale, detail, roughness)`, a Fac socket that is the periodic noise at the tile's
edges (the same for every variant, with zero slope there) and blends into plain noise seeded by the variant
inside (`amount` and `fade` say how far and how wide). Use it for everything that varies across the ground,
ramps and bump height alike; the command warns when no material uses it. `preview/tile.png` lays out a random
mix at 1x and 2x: look for a pattern that repeats.

## Looks: rendered, or painted by the paint stage

A lit render reads as CG: smooth gradients to black, one even outline, soft anti-aliased edges, no highlight dot,
perfect shapes, evenly spaced motion. Hand-made sprites use two to four flat tones per material whose hue
shifts (shadow cooler and richer, light warmer), a clear step between them, lines that are a darker version of
the colour beside them (heavier away from the light, light or gone toward it), a bright edge on the lit side, a
few specular dots, a little grain where tones meet, and crisp edges. `style` picks the look; every sprite of a
game uses the same one.

| `style` | What it is |
| --- | --- |
| `painted` (default) | 3 flat hue-shifted tones, sel-out lines, lit-edge pixel, specular dots, brush grain, one-pixel anti-aliasing: the AoE2 / Commandos target |
| `pixel` | Dead Cells: painted at 1x, no anti-aliasing, dithered tone edges, hard shadows, one `colors`-colour palette (24) shared by the asset. Use a smaller tile (32-48 px) and simpler models for it |
| `rendered` | the lit, denoised, anti-aliased render with ink: smooth and physically based, so it reads as a 3D render |

The painted styles replace the model, mask and ink renders with one Cycles render per frame that writes a
multilayer EXR (colour, normals, part ids, the key light alone, glossy, and the Team material as an AOV).
`blender/paint.py` repaints it in numpy: deterministic, the same on every frame and facing, and the grain is
anchored to each part's own coordinates so it moves with the part and never swims. Ground tiles (`--tile`) get
the same tones, so ground and units match. The team mask comes from the same pass, so the recolour formula below
works unchanged: shade steps show through the `Team` grey (keep it light), and the outline stays dark.

`"paint": {...}` in the profile changes single knobs of the style (nested knobs merge; a typo is an error):

| Knob | Meaning |
| --- | --- |
| `bands` 3, `cuts`, `soft` 0 | tones per material (2-4), where each starts in lit amount 0..1, and the width of the step (0 crisp, 0.15 painted) |
| `shadow`, `light` | the ramps: `hue` degrees the tone turns toward (255 blue-violet, 50 warm yellow), by at most `shift` degrees, with `value` and `sat` multipliers |
| `flat` 0.75 | pull each part toward its own average colour: 1 is one local colour per part, 0 keeps `vary` and `bumps` noise |
| `turn` -45, `raise` -15, `cast` 3, `blur` 1, `ambient` 0.12 | the painted light is the sun turned and raised by these degrees (so the camera-facing left face is lit too); angle and rounding of the model's own cast shadows; shade lift from the sky |
| `gain` 1.2 | brightness of every tone (the lit render has exposure and a punchy look; this stands in for them) |
| `lines` | `sel` 1 coloured sel-out (0 flat outline colour), `dark` 0.36, `sat` 1.35, `heavy` extra px away from the light, `lit` share of the line kept toward the light, `inner` strength between parts, `folds` on sharp creases. `outline.on/thickness/inner` still switch them |
| `rim` 0.6, `spec` 0.7, `spec_cut` 0.3 | the lit-edge pixel; specular dots and the glossy light they need |
| `grain` | `ragged` moves tone edges, `tone` varies colour, `size` px, `stroke` length of brush strokes, `mode` brush or dither |
| `ss` 2, `snap` 1, `edge` 2.5, `ground` 0.5, `floor` 0.07 | paint at this many times the size and average down; 1: each pixel keeps one painted tone (crisp, and hard shadows), 0 averages them; alpha crispness; tone spread of ground tiles; darkest value |

## Loading it

`<id>.json` is TexturePacker JSON Hash: `frames` named `walk/SW/3` (clip/facing/index; a building's are
`idle/0`), each with `frame`, `sourceSize` and a normalised `anchor` (the ground point), `animations` mapping
`walk/SW` to its frames, and `meta` with `image`, `size`, `scale` and a `craft` block (fps and loop per clip,
facings, `tile_px`, `px_per_m`, footprint, the team and shadow sheet names). Frames are the whole cell, untrimmed,
so the anchor is the same in every one.

PixiJS v8 (the anchor comes from the JSON):

```js
const sheet = await Assets.load('soldier.json');           // loads soldier.png beside it
const unit = new AnimatedSprite(sheet.animations['walk/SW']);
unit.animationSpeed = 10 / 60;                              // fps / 60
unit.play();
unit.position.set(x, y);                                    // the ground point, in px
world.sortableChildren = true; unit.zIndex = y;             // painter's sort
```

Phaser 3:

```js
this.load.atlas('soldier', 'soldier.png', 'soldier.json');  // in preload
this.anims.create({ key: 'walk-SW', frameRate: 10, repeat: -1,
  frames: this.anims.generateFrameNames('soldier', { prefix: 'walk/SW/', start: 0, end: 7 }) });
this.add.sprite(x, y, 'soldier').play('walk-SW').setDepth(y);   // origin is the anchor
```

The team sheet (`<id>.team.png`) has the same cells: its red channel is the team amount (alpha is the sprite).
In a shader, `colour = mix(sprite, sprite * teamColour, mask.r)`. The shadow sheet likewise: draw it first.
That multiplies, so **the `Team` material must be a light, nearly neutral grey** (`#e6e6e6`): a red one turns a
blue team nearly black. The command warns about a dark or saturated one, and `game.png` shows the unit in red,
blue and yellow with exactly this formula.

## Previews

- `preview/clip-<clip>.png`: facings x frames at 2x. `preview/game.png`: the unit at 1x and 2x on grass with a
  1.8 m figure and a tile, then the team-colour row.
- `--zoom`: `preview/zoom.png`, one key frame per facing (of the first clip that isn't idle) cropped at 6x
  nearest-neighbour. `--zoom shoot/SW/3` (clip/facing/frame as in the JSON, trailing parts optional, commas for
  several) picks the frames. Look at faces and held props here.
- `--with sprites/tower/tower.json` (repeatable) adds a scene to `game.png`: other assets' sheets in the same
  view, buildings in a row and every unit round them, shadows first, then sprites sorted by ground y (a building
  by its footprint's bottom corner), teams cycling. Render the others first, with the same profile; a different
  tile size warns.

## Checklist

- [ ] `sprites.json` exists and every asset used it (the command printed its path).
- [ ] The model's origin is the ground point; nothing dips below z = 0; front is -Y.
- [ ] Silhouette reads at 1x in `game.png`; neighbouring parts differ in value; `Team` is light grey on a big area
      and the three team colours in `game.png` look right; faces and props checked in `--zoom`.
- [ ] Every clip's frames show a clear pose change; the printed source frames hit the keys (or `frames="keys"`).
- [ ] Walk is a treadmill; the printed game speed is what the game uses.
- [ ] No errors (cropped frame, ground point drifts, a part dips, bad team mask, sliding foot) and the warnings
      are understood.
- [ ] Facing sheet rows look like one character from every side (backpack at the back, rifle on the same hand).
- [ ] Buildings: footprint marked, anchor at its centre, walls inside it, sorted by the footprint's bottom corner.
- [ ] Shadows `separate` if the game has anything but flat grass (the example profile uses it); `--mirror` only for
      symmetric models.
