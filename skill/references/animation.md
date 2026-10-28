# Animation

## Timing at 24 fps

| Motion | Frames |
| --- | --- |
| Walk cycle (two steps) | 24–32 (one step 12–16); a brisk walk 24, a heavy one 32+ |
| Run cycle | 12–18 |
| Idle / breathing | 48–96, small amplitude (chest 1–2°, 0.5–1 cm) |
| Blink | 3–5 |
| Wave | hand above the shoulder near head height (reads from any side); forearm ±30–40°, 2–3 swings of 6–8 frames, hand lagging the forearm 1–2 frames |
| Head turn | 8–14 |
| Punch / sword swing | anticipation 6–10, strike 2–4, follow-through 6–10, recover 8–12 |
| Jump | crouch 6, take-off 3, airtime from height, land 2, settle 6 |
| Door / lid opening | 12–24 with a little overshoot |
| Pendulum swing (0.3 m) | about 26 for a full back-and-forth; period ≈ 2π√(L/9.8) s |

For games, 30 fps is also common; set `scene.reset(fps=...)` to match the engine.

## The principles in practice

- **Keys at the extremes, Bezier between** gives slow-in and slow-out for free. A pendulum: key only the two
  ends. Linear only for constant motion (wheels, conveyors, a loop's spin).
- **Anticipation:** a small move the other way before any big move (crouch before a jump, wind-up before a
  throw). 20–30% of the main move's size.
- **Overshoot and settle:** go past the target and come back. `interp="BACK"` on the arriving key, or a key a
  few frames after at the true value.
- **Follow-through and overlap:** parts that hang (tails, hair, cloth, antennas, a lantern on a hook) lag the
  body by 2–4 frames. Offset their keys rather than keying everything on the same frame.
- **Arcs:** limbs and heads move on arcs. Rotate about a pivot (parent to an empty at the joint) instead of
  sliding locations; check the onion skin.
- **Holds:** a pose that matters is held 4–8 frames (a moving hold drifts slightly so it isn't dead).
- **Squash and stretch:** stylised only. Keep volume: scale z by s and x, y by 1/√s. Squash the body or torso
  bone only. A head that shouldn't distort goes on its own bone (a child of the body) with
  `arm.data.bones["head"].inherit_scale = "NONE"` (the values: FULL, FIX_SHEAR, ALIGNED, AVERAGE, NONE,
  NONE_LEGACY): it rides the squashing body and keeps the face's shape. The glTF exporter compensates, so a
  `.glb` matches.
- **Secondary motion:** `anim.wobble()` for hovering, flicker, breathing on top of keys.

Mixed interpolation on one channel (SINE on one key, BEZIER on the next: what `anim.jump()` leaves) is fine:
glTF and FBX exports sample every frame anyway, so it plays the same. Key few poses and let Bezier do the rest.

## Smooth, not choppy

What reads as "choppy" is almost always one of these, and each shows in `look --curves` or `inspect`:

| Cause | How it shows | Fix |
| --- | --- | --- |
| Easing on the wrong key (a key's interpolation shapes the motion *after* it) | constant-speed rise, then a snap at the top | `anim.jump()` for arcs; `interp={frame: ("QUAD", "EASE_OUT")}` on the key you leave |
| A big change in one frame (squash 1.0 -> 1.25, a pose that teleports) | a vertical step in a curve; `inspect` pop | spread it over 2-3 frames; start the stretch before the take-off |
| Two things peaking on the same frame (stretch and full-speed lift-off) | a spike on whatever hangs off it | offset them a frame or two |
| Hand-keyed secondary motion every frame | zig-zag curves | `anim.jiggle()` with its defaults (soft limit, smoothing) |
| A spring flung round its joint | a part spinning 360°; Euler flip in `inspect` | `jiggle(limit=...)`, more damping |
| Euler angles wrapping | a 360° jump in a rotation curve | quaternions for free rotation, or keep keyed angles continuous |
| A loop that shows its seam frame twice | a hitch once per loop | `anim.loop()` (the closing key sits one period on and isn't played) |
| Fast motion at 24 fps with no blur | strobing in the film | `reel` turns motion blur on (or `render.motion_blur()`) |
| FK legs on a walk | feet skating in the trails; `inspect` foot slide | IK legs with foot targets that stay planted |

Handles: Blender's default `AUTO_CLAMPED` never overshoots between keys, which is what you want almost always;
`VECTOR` makes corners (use only for a hard impact). Keep 24 fps and add in-betweens or blur rather than
raising the frame rate. Smoothing filters flatten deliberate peaks, so they're for simulated or baked curves,
not hand-keyed ones.

## Loops

Key the cycle from frame 1 to the frame before it repeats, then `anim.loop(obj, period=N)` copies the first key
to frame 1+N and adds a Cycles modifier to every curve. Check the seam in `look --anim --onion`: the first and
last frames of the filmstrip should be one step apart, not the same pose twice.

## Rigs

- **Rigid parts** (`rig.attach(part, arm, bone)`): robots, mechs, armour, wooden toys, low-poly game units,
  vehicles. Fast, exact, exports cleanly (Roblox drops bone parenting, so `export --for roblox` turns them into skinning). Prefer it whenever the design allows. **After `attach`, the part's
  `.location` and `.rotation_euler` are no longer world values**: they are in the bone's frame, from its tail
  (a part at 1 m up on a bone ending at 1.5 m reads y = -0.5). Place it before attaching, with
  `rig.attach(part, arm, bone, at=(x, y, z), rot=(rx, ry, rz))`, or after with `rig.place(part, at=, rot=)`
  (world metres and degrees, rig at rest), and animate the bone, never the part.
- **Skinned** (`rig.skin(mesh, arm)`): one continuous body. Auto weights need a single closed mesh with bones
  inside it; the return value is the count of unweighted vertices and must be 0. Join loose parts or attach
  them rigidly instead.
- `rig.biped(height, build=)` gives a humanoid skeleton facing -Y with `.L/.R` names (`hips`, `spine`, `chest`, `neck`,
  `head`, `shoulder`, `upper_arm`, `forearm`, `hand`, `thigh`, `shin`, `foot`). Bone rotations from
  `anim.key(arm.pose.bones["thigh.L"], "rotation_euler", {...})` are in the bone's own axes: positive X swings a
  thigh or upper arm backward and bends the knee; negative X brings a limb forward; positive X on the spine
  leans forward. `hips`, `spine`, `chest`, `neck` and `head` all point up, so their local Y is world up and local X
  is the model's left: `location` (0, z, 0) on `hips` is a vertical bob (only `hips` takes `location`; the others are
  connected to their parent, so it does nothing on them). `rig.axes(arm, bone)` prints any bone's frame.
- **Any height and build.** `build=` is `"adult"` (the default, exactly the 1.8 m skeleton scaled), `"child"` (height 1.1-1.3: head over a
  quarter of it, short legs, short arms), `"dwarf"` (about 1.4: short legs, broad torso, big head and hands) or `"heroic"` (long
  legs, broad shoulders), or a dict of ratios (fractions of height; `rig.BUILDS["adult"]` lists them) laid over a preset:
  `build={"build": "child", "head_size": 0.3}`. For 2D sprites, builds read by silhouette and kit more than proportions (`references/sprites.md`). Bone names and hierarchy never change, so `rig.legs`, clips and exporters work on
  every build. Don't hardcode a 1.8 m figure's metres into the parts: `m = rig.measure(arm)` (or `rig.measure(height=, build=)`
  before the rig exists, to place extra bones) gives the height, head, shoulder and hip width, chest and pelvis sizes, each limb
  segment's `length` and suggested `thick`ness, hand and boot sizes, and heights (`m.z.hip`, `m.z.neck`...). Thicknesses and
  the head are game proportions at `chunky=1` (head a fifth of an adult's height); `chunky=0.7` is closer to true. For a prop or
  pose written once in adult metres (a rifle's grip, an elbow pole), `m.fit((x, y, z))` gives the same spot on this figure, and
  `m.s` (height / 1.8) scales bobs and prop sizes. `rig.legs` sizes its stride and lift to the legs. `examples/iso_soldier.py` is
  built this way: set `H, BUILD` at its top.
- **Custom bones** (`rig.armature`): a bone's local Y runs along it, head to tail; X and Z turn round that
  (an optional 6th tuple item is its roll in degrees). For a vertical bone, rotating about local Z swings it in
  the frontal plane (an arm out to the side), X swings it front to back. Mirrored limbs negate, and a bone that
  points down has its X, Z flipped from one that points up. Don't guess: `rig.axes(arm, "arm.R")` returns which
  world direction each local axis points at rest, and prints where positive X and Z swing the tip.
- **Keep limbs in a hierarchy.** Parent each bone to the one above (torso, upper arm, forearm, hand) and let
  `rig.ik` / `rig.legs` bend them. A flat rig (every bone a child of one `base`, poses solved in Python and baked)
  leaves each shoulder and hip to be recomputed from the torso's lean, and a miss detaches the limb. If you must
  hand-roll a two-bone solve: put the shoulder and hip in the torso's frame, define each pole in the parent
  bone's frame (never zero, and normalise after blending rather than lerping between opposite poles), clamp the
  target to the reach so a hand stays on what it holds, and run `inspect`.
- `inspect` checks rigs frame by frame. **Parts separate**: meshes that touch on the clip's first frame and later
  sit more than 3% of the model's size apart (it names the pair and frame; skinned, hidden and ground-like parts
  are skipped). A part meant to come apart (a thrown prop, a lid that lifts off, a muzzle flash) takes
  `obj["loose"] = True`; one that leaves only some neighbours (a rifle raised from the belt) takes their names or
  patterns, `obj["loose"] = "Belt Pouch*"`. **Joints flip**: a bone whose head sits on another's tail (parented
  or not, IK or baked) whose bend reverses between frames, or bends against its usual way (an elbow past
  straight); it names the bone and frame.
- IK for planted feet and hands: `rig.ik(arm, "shin.L", target, chain=2)`; `target` and `pole` are objects or bone
  names of the rig (`rig.ik(arm, "forearm.L", "grip.L", pole="elbow.L")`). The elbow or knee points exactly at
  the pole (the pole angle is worked out from the rig, whatever the bones' roll), so the pole decides the pose:
  for an elbow, behind and a little out from where the elbow should be and below the shoulder (a pole up by the
  head gives a chicken wing); for a knee, in front. Check a clip's extreme frames in `look --anim <clip>`: an arm
  through the face or bent backwards is a pole in the wrong place. Bake before export (below).
- **Props get bones of their own** (a bow, a rifle, a lantern): extra bones in `rig.biped(extra=...)` that point
  +Y (`head` at the pivot, `tail` = head + (0, 0.1, 0)) and have `root` as parent. Root is never posed, so such a
  bone's axes are the world's (`rig.axes` confirms) and its keys are world metres and degrees: `location`
  (0, 0.2, 0) moves the prop 20 cm along Y from where it was built, `rotation` (30, 0, 0) tilts it 30 degrees
  about X. Parts that are parts of the prop `rig.attach` to it; a hand follows by IK onto a grip bone that is a
  child of the prop, so the arm follows the prop and the prop never has to follow the arm. Children of a prop
  bone (a bow's limbs, the nock) key in the prop's frame.
- **An extra bone under a posed bone** (a weapon under `chest`): its keys are in its own rest axes, not its parent's
  (`rig.axes` prints them: a bone built pointing up has the chest's axes, one pointing +Y has the world's), and the
  parent's pose carries them. With the chest leaned 30 degrees, `location` (0, 0.1, 0) on the weapon moves it 10 cm
  along the leaned chest's up, not world up. Key it relative to the parent's motion, or parent it to `root` and key
  world metres, as for a prop.
- **Stretch-To** works and bakes: `rig.stretch(arm, "string.U", "nock")` makes a bone stretch along its Y
  toward another bone (bow strings, ropes, bands); build the part as a thin 1 m object attached to it.
  `anim.bake` / `anim.bake_clips` bake it with the IK.
- **IK legs and a treadmill walk:** `legs = rig.legs(arm, toe=(y, z))` makes foot targets and knee poles and puts IK
  on both shins; `legs.walk("walk")` keys a loop of planted feet at one steady speed, `legs.key(clip, frame,
  side, at=(x, y), lift=, yaw=, pitch=)` keys any other foot pose (a stance step in an attack clip; keys of
  different clips never mix). Key the body, arms and props yourself with `anim.clip(arm, name)`. Then
  `anim.bake_clips(arm, ["walk", "idle", "shoot"], helpers=legs.helpers)` bakes every clip (a clip's range is its
  own, cyclic ones stay cyclic) and removes the IK and targets: `examples/iso_soldier.py` and `walker.py`.
- **Any other rig or object:** `bake_clips(obj, clips, helpers=[target, pole])` is not tied to bipeds: a tail with IK
  (`rig.ik(arm, "t3", target, chain=4, pole=pole)`), Stretch-To, or a plain object with Track To / Copy Location and
  no armature. Each helper's clip is named `<clip>.<helper name>`; a clip without one leaves it where it was.

## A walk cycle (biped, 24 frames)

| Frame | Pose | Thigh L / R (X°) | Shin L / R (X°) | Hips height (1.8 m figure; times `m.s` for others) |
| --- | --- | --- | --- | --- |
| 1 | contact: L heel forward | -25 / 20 | 5 / 10 | -0.07 (spread legs reach less far down) |
| 4 | down: weight on L | -15 / 5 | 20 / 40 | -0.05 |
| 7 | passing: R swings past | 0 / -10 | 5 / 60 | about 0 (standing leg straight) |
| 10 | up: L pushes off | 15 / -20 | 10 / 30 | -0.03 (L heel lifts) |
| 13 | contact: R heel forward | 20 / -25 | 10 / 5 | -0.07 |
| 13–24 | mirror of 1–12 | | | |

Scale the heights with the figure, then check the side view: the planted foot must touch z=0 on every
key, or the walk floats. Arms swing opposite the legs (upper arm ±15–20°, forearm bent 10–25° more on the back swing), the chest
counter-rotates a few degrees in z, and the hips roll a little towards the standing leg. A walk in place for a
game: keep the root still; the engine moves the character. Feet slide if the stride doesn't match the game's
move speed: stride length per cycle = speed × cycle seconds.

## Export clips

Roblox takes one animation per FBX: `export --for roblox --clip walk`, once per clip (`references/export.md`).

Each `anim.clip` is one animation in glTF and one take in FBX. Name clips what the game expects (`idle`, `walk`,
`attack`, `death`). `blender-craft export` re-imports and fails if animations went missing.
