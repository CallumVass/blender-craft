"""blender-craft sprites: a build script as engine-ready isometric sprite sheets, checked and previewed.

Runs inside Blender (via bootstrap). Runs the user's script, then renders it through one game profile
(kit/craft/iso.py): an orthographic 2:1 camera at a fixed pixels-per-metre, the ground point pinned to one
pixel, the model turned for each facing (not the camera, so the light stays put on screen), a shadow
catcher, ink lines, a team-colour mask. Writes into spec["out"]:

  <id>.png          colour sheet, one row per clip and facing
  <id>.team.png     team mask (R = team amount, A = sprite), only when a material named Team exists
  <id>.shadow.png   the shadows, when the profile says shadow "separate" (else they are baked into <id>.png)
  <id>.json         TexturePacker JSON Hash: PixiJS Spritesheet and Phaser read it as it is
  preview/clip-<clip>.png   facings x frames at 2x on a grey checker, to look at
  preview/game.png          1x and 2x on an isometric grass grid with a 1.8 m figure and one tile, the unit
                            recoloured in three team colours, and (--with) other assets' sheets beside it
  preview/zoom.png          --zoom: a key frame per facing at 6x nearest-neighbour, to judge a face or a prop
  preview/.frames-<clip>/   frames of a ring of all facings; the CLI turns them into <clip>.gif

Passes (each over every clip, frame and facing, one scene setup, persistent data): the model alone, the
shadow (model hidden from the camera, still casting; ground catcher visible), a silhouette/mask pass (Team
emits white, everything else black) and an ink pass. Styles other than "rendered" replace the model, mask and
ink passes with one render of ingredients (colour, normals, ids, the key light alone) that paint.py repaints. Ink is not Freestyle, which costs about 0.45 s of fixed
overhead per render in Blender 5.2 (a minute and a half for a soldier): every object and material gets a flat
colour, rendered at 2x, and a line is drawn wherever the colour changes, which includes the silhouette. An
object with the custom property ink = False draws no lines (a muzzle flash). A frame is the model over its shadow when shadows are baked.
Mirrored facings (--mirror) reuse the flipped colour and mask of the opposite facing but get their own
shadow, since a flipped shadow would fall the wrong way.

Reports errors, warnings and notes like inspect to the console and to spec["report"] (JSON).
"""

import json
import math
import os
import shutil
import struct
import tempfile
import time
import warnings
import zlib
from contextlib import nullcontext

import bpy
import numpy as np

import anim_util
import craft
import craft.load
import craft.render
import craft.scene
import paint
from craft import iso, mat, mesh
from imgtext import label, text_at, text_width

warnings.filterwarnings("ignore", category=DeprecationWarning)
T0 = time.time()
spec = craft.spec
GEOM = {"MESH", "CURVE", "SURFACE", "META", "FONT"}
SAMPLES = 24  # few samples plus the denoiser: renders only need to look the same, not match byte for byte
MASK_SAMPLES = 6  # the mask is flat emission: it only needs edge anti-aliasing
SHEET_MAX_W = 2048  # sheets wrap to rows no wider than this
INK_WILD = 4095  # the ID colour of objects that draw no ink
INK_ALPHA = 0.85  # how dark painted ink is where a line is full
INK_SS = 2  # painted ink is drawn at this many times the size and averaged down: anti-aliased lines
ALPHA_FLOOR = 8  # alpha at or below this is render noise (soft shadow haze): made fully transparent
EDGE_ALPHA = 24  # a frame touches its border when EDGE_PIXELS pixels along one side are above this
EDGE_PIXELS = 3
MASK_SLACK = 128  # a mask pixel this much more opaque than the colour pixel is a miss
MASK_MISS = 0.1  # misses allowed, as a share of a frame's mask pixels (the denoiser thins fine parts)
DIP = 0.02  # m: a part this far below the ground is cut by it
STAND = 0.015  # m: the lowest point stays within this of the ground in a standing clip
PLANT_HEIGHT = 0.02  # m: within this of its lowest height over the clip, a foot is planted
SLIDE_WARN, SLIDE_ERR = 1.0, 2.0  # px per frame a planted foot may slide once the game moves at the stride
SMALL_FACING = 0.6  # a facing whose silhouette is under this share of the median is hard to read
MOVING = ("walk", "run", "march", "trot", "gallop")  # a clip with one of these in its name travels (iso.clip moves=)
TEAM_COLOURS = [("RED", (0.85, 0.16, 0.13)), ("BLUE", (0.18, 0.40, 0.95)), ("YELLOW", (0.95, 0.80, 0.14))]
ZOOM = 6
# clip name contains -> (frames, fps), when --frames / --fps / iso.clip / the profile don't say
CLIP_DEFAULTS = [("idle", 4, 4), ("walk", 8, 10), ("run", 8, 12), ("attack", 6, 10), ("shoot", 6, 10),
                 ("fire", 6, 10), ("death", 6, 8), ("die", 6, 8), ("hit", 4, 10)]
errors, warns, notes = [], [], []
TEAM_PARTS = []
SUB = [""]  # the folder under --to a narrowed run writes to
UNIT = [False]  # the model is a unit: a single facing still faces the viewer (a quick run), a prop's stays on the grid


def say(*a):
    print("sprites:", *a, flush=True)


# ---------------------------------------------------------------- the model and its clips


def tidy_scene(prof):
    """Strip lights and cameras the script made (the profile lights the sprite) and hang every top-level
    object under one empty at the origin, which turns for each facing."""
    gone = [o for o in bpy.data.objects if o.type in ("LIGHT", "CAMERA")]
    for o in gone:
        bpy.data.objects.remove(o)
    if gone:
        notes.append(f"removed {len(gone)} light/camera object(s) the script made: the profile lights and frames the sprite")
    turn = bpy.data.objects.new("IsoTurn", None)
    bpy.context.scene.collection.objects.link(turn)
    for o in bpy.context.scene.objects:
        if o.parent is None and o is not turn:
            o.parent = turn
    return turn


def has_team():
    return any(m.users and m.name.split(".")[0] == "Team" for m in bpy.data.materials)


def keys_ok(v):
    return v if v == "keys" else int(v)


def check_team_material():
    """The team formula multiplies the sprite by the team colour, so the Team material must be a light, nearly
    neutral grey: a red or dark one goes muddy under any team colour."""
    for m in bpy.data.materials:
        if not m.users or m.name.split(".")[0] != "Team" or not m.use_nodes:
            continue
        bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is None or bsdf.inputs["Base Color"].is_linked:
            return
        rgb = [max(0.0, v) ** (1 / 2.2) for v in bsdf.inputs["Base Color"].default_value[:3]]  # about sRGB
        hi, lo = max(rgb), min(rgb)
        if hi < 0.6 or (hi - lo) / max(hi, 1e-6) > 0.3:
            warns.append(f"material {m.name} is #{''.join(f'{round(c * 255):02x}' for c in rgb)}: the team colour multiplies it "
                         "(sprite * team colour), so a dark or saturated base turns muddy: make it a light grey such as #e0e0e0")
        return


def parse_map(value, cast=int):
    """--frames 8 -> 8; --frames walk=8,idle=4 -> {"walk": 8, "idle": 4}; None stays None."""
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    if "=" in str(value):
        return {k: cast(v) for k, v in (p.split("=") for p in str(value).split(","))}
    return cast(value)


def lookup(setting, name, default):
    if isinstance(setting, dict):
        return setting.get(name, default)
    return default if setting is None else setting


def pick_frames(lo, hi, cyclic, count=None, every=None):
    """Source frames to render: `count` spread evenly (a loop never repeats its first frame at the end), or
    every `every`-th frame. Sprites use few frames: walk 8, idle 4, attack 6."""
    span = hi - lo + 1
    if every:
        out = [float(f) for f in range(lo, hi + 1, every)]
        if not cyclic and hi - out[-1] >= every / 2:
            out.append(float(hi))
        return out
    count = max(1, min(count, span))
    if cyclic or count == 1:
        return [round(lo + span * i / count, 3) for i in range(count)]
    return [round(lo + (hi - lo) * i / (count - 1), 3) for i in range(count)]


def keyed_frames(act, lo, hi):
    """Frames carrying a key inside [lo, hi]: what a clip's author posed. A baked clip remembers the frames it
    was baked from (craft_keys), since baking keys every frame."""
    if "craft_keys" in act:
        keys = {float(k) for k in act["craft_keys"]}
    else:
        keys = {round(kp.co.x, 3) for fc in anim_util.fcurves_of(act) for kp in fc.keyframe_points}
    return sorted(k for k in keys if lo <= k <= hi)


def plan_clips(kind, prof):
    """([{name, action, frames, fps, loop, moves, keys, where}], [the same for the clips left out]) from the
    actions (or one still clip). Each setting comes from the command line, else the script's iso.clip, else the
    profile's `clips`, else the defaults. `--clips` picks and orders the first list; the second is what a
    narrowed run still measures, so its cell and ground point match the full sheet's."""
    sc = bpy.context.scene
    acts = [a for a in bpy.data.actions if anim_util.fcurves_of(a) and (a.users or a.use_fake_user)]
    want = spec.get("clips")
    by_name = {a.name: a for a in acts}
    if want:
        missing = [n for n in want if n not in by_name]
        if missing:
            raise SystemExit(f"no action named {', '.join(missing)}; the script has: {', '.join(sorted(by_name)) or 'none'}")
    acts.sort(key=lambda a: a.name)
    if kind == "tile" or not acts:
        return [{"name": "idle", "action": None, "frames": [float(sc.frame_current)], "fps": 1, "loop": True,
                 "moves": False, "keys": [], "where": {}}], []
    frames_s, every_s, fps_s = (parse_map(spec.get(k), keys_ok) for k in ("frames", "every", "fps"))
    clips = []
    for act in acts:
        lo, hi = (int(round(v)) for v in act.frame_range)
        cyclic = bool(act.use_cyclic or anim_util.has_cycles(act))
        script = act["sprite"].to_dict() if "sprite" in act else {}
        game = prof.clips.get(act.name, {})

        def pick(key, cli=None):
            for where, value in (("command line", cli), ("script", script.get(key)), ("profile", game.get(key))):
                if value is not None:
                    return value, where
            return None, "default"

        default = next(((n, f) for key, n, f in CLIP_DEFAULTS if key in act.name.lower()), (8, 8))
        where = {}
        every = None
        cli_frames, cli_every = lookup(frames_s, act.name, None), lookup(every_s, act.name, None)
        if cli_frames is None and cli_every:
            every, where["frames"] = cli_every, "command line"
            count = None
        else:
            count, where["frames"] = pick("frames", cli_frames)
            if count is None:
                count = default[0]
        fps, where["fps"] = pick("fps", lookup(fps_s, act.name, None))
        fps = default[1] if fps is None else fps
        loop, where["loop"] = pick("loop")
        loop = cyclic if loop is None else loop
        moves, where["moves"] = pick("moves")
        moves = any(w in act.name.lower() for w in MOVING) if moves is None else moves
        keys = keyed_frames(act, lo, hi)
        if count == "keys":
            span = hi - lo + 1
            if not keys or (len(keys) > 12 and len(keys) > 0.8 * span):
                if not want or act.name in want:
                    why = ("no keys" if not keys else
                           f"{len(keys)} of its {span} frames keyed, so no poses stand out (an IK walk from rig.legs keys the "
                           "feet on nearly every frame, and keys a frame or two off for follow-through add more)")
                    warns.append(f"{act.name}: frames=keys found {why}: using {default[0]} evenly spaced frames instead. "
                                 "A count that lands on the body's key poses holds them: frames=8 for a 24-frame walk keyed every "
                                 "3 frames (the 'samples source frames' line shows where it lands)")
                count = default[0]
            else:
                frames = [float(k) for k in keys]
        if count != "keys":
            frames = pick_frames(lo, hi, loop, count, every)
        clips.append({"name": act.name, "action": act, "frames": frames, "fps": fps, "loop": loop, "moves": moves,
                      "range": (lo, hi), "keys": keys, "where": where})
        if not want or act.name in want:  # a clip left out has nothing to say about itself
            miss_keys(clips[-1])
    if not want:
        return clips, []
    return [next(c for c in clips if c["name"] == n) for n in want], [c for c in clips if c["name"] not in want]


def miss_keys(clip):
    """Warn when a clip that plays once is sampled between its keyed poses: the poses never reach the sprite."""
    keys = clip["keys"]
    if clip["loop"] or len(keys) < 3:
        return
    hit = [k for k in keys if any(abs(k - f) < 0.5 for f in clip["frames"])]
    if 2 * len(hit) < len(keys):
        warns.append(f"{clip['name']}: its {len(clip['frames'])} sprite frames ({fmt_frames(clip['frames'])}) land on only "
                     f"{len(hit)} of its {len(keys)} keyed frames ({fmt_frames(keys)}): most keyed poses are skipped. "
                     f"Use iso.clip('{clip['name']}', frames='keys') or --frames {clip['name']}=keys, or key on the sampled frames")


def fmt_frames(frames, limit=12):
    text = " ".join(f"{f:g}" for f in frames[:limit])
    return text + (" ..." if len(frames) > limit else "")


def pose_clip(clip):
    return anim_util.ActionPreview(clip["action"]) if clip["action"] else nullcontext()


def set_frame(f):
    sc = bpy.context.scene
    sc.frame_set(int(math.floor(f)), subframe=f - math.floor(f))


def lowest_part(frame, clip):
    """Name of the object with the lowest vertex at `frame` of `clip`, and how low (m)."""
    best = (None, 1e9)
    with pose_clip(clip):
        set_frame(frame)
        for inst in bpy.context.evaluated_depsgraph_get().object_instances:
            ob = inst.object
            if ob.type not in GEOM or ob.original.hide_render:
                continue
            me = ob.to_mesh()
            if me is not None and len(me.vertices):
                co = np.empty(len(me.vertices) * 3, np.float32)
                me.vertices.foreach_get("co", co)
                m = np.array(inst.matrix_world)
                z = float((co.reshape(-1, 3) @ m[2, :3] + m[2, 3]).min())
                if z < best[1]:
                    best = (ob.original.name, z)
            ob.to_mesh_clear()
    return best


def rest_hint(part):
    """What to add to a dip error when `part` is below the ground with every rig at rest too: it is misplaced, not
    animated, and the usual cause is placing it from a bone-parented part's .location."""
    arms = [o.data for o in bpy.data.objects if o.type == "ARMATURE"]
    held = [(a, a.pose_position) for a in arms]
    for a in arms:
        a.pose_position = "REST"
    try:
        low = lowest_part(bpy.context.scene.frame_current, {"action": None})
        ob = bpy.data.objects.get(part)
        at_rest = ob is not None and low[0] == part and low[1] < -DIP
    finally:
        for a, mode in held:
            a.pose_position = mode
    if not at_rest:
        return ""
    return (f". {part} is also below the ground with the rig at rest, so it is misplaced, not animated: a part placed from "
            "a bone-parented part's .location after rig.attach is in the bone's frame, not the world's. Put it where you "
            "want it with rig.place(part, at=(x, y, z)) (world metres), or give rig.attach `at=`")


def analyse(clips, prof, model_filter):
    """Pose every sampled frame once: the geometry (for the cell), the lowest point, where the feet are."""
    all_pts = []
    for clip in clips:
        act = clip["action"]
        feet = []
        if act:
            tracks = anim_util.candidate_tracks(act, anim_util.action_targets(act))
            feet = [t for t in tracks if anim_util.is_foot(t)]
        low, touch, pos = [], [], []
        with pose_clip(clip):
            for f in clip["frames"]:
                set_frame(f)
                pts = craft.scene.points(skip=model_filter, cap=2500)
                all_pts.append(pts)
                z = pts[:, 2].min() if len(pts) else 0.0
                low.append(float(z))
                near = pts[pts[:, 2] < z + 0.02]
                touch.append(near[:, :2].mean(0) if len(near) else np.zeros(2))
                dg = bpy.context.evaluated_depsgraph_get()
                pos.append([tuple(t.world(dg)) for t in feet])
        clip["lowest"] = np.array(low)
        clip["touch"] = np.array(touch)
        clip["feet"] = np.array(pos, np.float64).reshape(len(clip["frames"]), len(feet), 3)
        clip["foot_names"] = [t.label for t in feet]
        clip["standing"] = bool(np.abs(clip["lowest"]).max() < STAND
                                and np.ptp(clip["touch"], axis=0).max() < 0.06 and len(clip["frames"]) > 1)
    return np.concatenate(all_pts)


# ---------------------------------------------------------------- render setup


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def setup_render(prof, cell, anchor, tmp):
    """One scene setup for every frame: Cycles on the GPU, transparent film, few samples and the denoiser."""
    sc = bpy.context.scene
    cw, ch = cell
    r, cy = sc.render, sc.cycles
    r.engine = "CYCLES"
    gpu = craft.render.gpu()
    cy.device = "GPU" if gpu else "CPU"
    say("render device:", gpu or "CPU")
    cy.samples = SAMPLES
    cy.use_adaptive_sampling = False
    cy.seed, cy.use_animated_seed = 0, False
    cy.use_denoising = True
    cy.denoiser = "OPENIMAGEDENOISE"
    cy.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    cy.filter_width = 1.5
    cy.max_bounces, cy.diffuse_bounces, cy.glossy_bounces = 3, 2, 2
    cy.transmission_bounces = cy.volume_bounces = 0
    cy.transparent_max_bounces = 8
    cy.use_light_tree = False
    r.use_persistent_data = True
    r.dither_intensity = 0.0
    r.film_transparent = True
    r.resolution_x, r.resolution_y, r.resolution_percentage = cw, ch, 100
    r.image_settings.file_format, r.image_settings.color_mode, r.image_settings.color_depth = "PNG", "RGBA", "8"
    vs = sc.view_settings
    vs.view_transform = "AgX"
    try:
        vs.look = prof.look["look"]
    except TypeError as e:
        raise SystemExit(f"profile look {prof.look['look']!r} is not a Blender look: {str(e)[-200:]}")
    vs.exposure = prof.look["exposure"]
    sc.display_settings.display_device = "sRGB"
    iso.camera(prof, cell, anchor)
    iso.lights(prof)
    ground = mesh.box("IsoGround", (80, 80, 0.02), at=(0, 0, -0.02), mat=mat.pbr("IsoGround", (0.5, 0.5, 0.5), rough=1.0))
    ground.is_shadow_catcher = True
    return ground


def render_to_array(path):
    """Render the current frame to `path` and read it back as uint8 RGBA, top row first."""
    sc = bpy.context.scene
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    return read_rgba(path)


def read_rgba(path):
    """A PNG as uint8 RGBA, top row first, exactly as stored (no colour management, no premultiplying)."""
    img = bpy.data.images.load(path)
    img.colorspace_settings.name = "Non-Color"
    img.alpha_mode = "CHANNEL_PACKED"
    w, h = img.size
    buf = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(buf)
    bpy.data.images.remove(img)
    return np.rint(buf.reshape(h, w, 4)[::-1] * 255.0).astype(np.uint8)


def run_pass(tag, clips, turn, prof, nf, ids, tmp, render=render_to_array, ext="png"):
    """Render `ids` (facing indices) of every frame of every clip. Returns {(clip, frame, facing): what `render`
    makes of the file it is given: an array}."""
    out = {}
    path = os.path.join(tmp, f"{tag}.{ext}")
    for ci, clip in enumerate(clips):
        with pose_clip(clip):
            for fi, f in enumerate(clip["frames"]):
                set_frame(f)
                for k in ids:
                    turn.rotation_euler.z = math.radians(iso.facing_angle(prof, k, nf, UNIT[0]))
                    out[(ci, fi, k)] = render(path)
    return out


def swap_for_mask(objs):
    """Team surfaces emit white, everything else emits black (a pass without lighting or colour management)."""
    made = {}
    for name, v in (("white", 1.0), ("black", 0.0)):
        m = bpy.data.materials.new("mask_" + name)
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Color"].default_value = (v, v, v, 1.0)
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
        made[name] = m
    for o in objs:
        if o.type not in GEOM:
            continue
        if not o.material_slots:
            o.data.materials.append(made["black"])
        for slot in o.material_slots:
            slot.material = made["white" if slot.material and slot.material.name.split(".")[0] == "Team" else "black"]


def swap_for_ids(objs):
    """Every (object, material slot) emits its own flat colour; objects with ink = False emit magenta, which
    makes no lines. Colours are 16 levels a channel, so 4095 parts, and survive 8 bit PNG exactly."""
    cache = {}

    def flat(code):
        if code not in cache:
            m = bpy.data.materials.new(f"id_{code}")
            m.use_nodes = True
            nt = m.node_tree
            nt.nodes.clear()
            em = nt.nodes.new("ShaderNodeEmission")
            em.inputs["Color"].default_value = (*(((code >> sh) & 15) / 15 for sh in (8, 4, 0)), 1.0)
            out = nt.nodes.new("ShaderNodeOutputMaterial")
            nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
            cache[code] = m
        return cache[code]

    n = 0
    for o in objs:
        if o.type not in GEOM:
            continue
        if not o.material_slots:
            o.data.materials.append(flat(1))
        for slot in o.material_slots:
            if o.get("ink") is not None and not o["ink"]:
                slot.material = flat(INK_WILD)
            else:
                n = n % 4093 + 1
                slot.material = flat(n if n != INK_WILD else n + 1)
    return n


def ink_coverage(ids, ss, thickness, inner=True):
    """How much ink each final pixel gets, 0..1 (cell size), from an ID render `ss` times larger: a line
    wherever the part changes between neighbouring pixels (the background is a part), `thickness` px wide.
    `inner` False keeps only the silhouette."""
    a = ids[:, :, 3] >= 128
    q = np.rint(ids[:, :, :3].astype(np.float32) / 17).astype(np.int32)
    key = np.where(a, (q[:, :, 0] << 8 | q[:, :, 1] << 4 | q[:, :, 2]) + 1, 0)
    wild = key == INK_WILD + 1
    line = np.zeros(key.shape, bool)
    for sl_a, sl_b in (((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
                       ((slice(1, None), slice(None)), (slice(None, -1), slice(None)))):
        d = (key[sl_a] != key[sl_b]) & ~wild[sl_a] & ~wild[sl_b]
        if not inner:
            d &= (key[sl_a] == 0) | (key[sl_b] == 0)
        line[sl_a] |= d
        line[sl_b] |= d
    for _ in range(max(0, round(thickness) - 1)):
        grown = line.copy()
        grown[1:] |= line[:-1]
        grown[:-1] |= line[1:]
        grown[:, 1:] |= line[:, :-1]
        grown[:, :-1] |= line[:, 1:]
        line = grown
    h, w = line.shape[0] // ss, line.shape[1] // ss
    return line.reshape(h, ss, w, ss).mean(axis=(1, 3))


# ---------------------------------------------------------------- pixels


def write_png(path, arr):
    """Minimal deterministic PNG encoder: RGBA 8-bit, 'Up' filter, zlib level 9, no metadata."""
    h, w, _ = arr.shape
    rows = arr.reshape(h, w * 4).astype(np.int16)
    filt = np.empty((h, w * 4 + 1), np.uint8)
    filt[:, 0] = 2
    filt[0, 0] = 0
    filt[0, 1:] = rows[0]
    filt[1:, 1:] = ((rows[1:] - rows[:-1]) & 0xFF).astype(np.uint8)

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(filt.tobytes(), 9)) + chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(png)


def clear_noise(arr):
    """Alpha at the noise floor becomes nothing, and nothing carries no colour (it compresses well)."""
    arr[arr[:, :, 3] <= ALPHA_FLOOR] = 0
    return arr


def edge_ramp(h, w, feather):
    """0 on the cell border, rising to 1 `feather` px in."""
    d = np.minimum(np.minimum(np.arange(h)[:, None], h - 1 - np.arange(h)[:, None]),
                   np.minimum(np.arange(w)[None, :], w - 1 - np.arange(w)[None, :]))
    return np.clip(d / feather, 0.0, 1.0)


def over(top, bottom):
    """Straight-alpha RGBA uint8 `top` over `bottom`."""
    ta, ba = top[:, :, 3:] / 255.0, bottom[:, :, 3:] / 255.0
    a = ta + ba * (1 - ta)
    rgb = (top[:, :, :3] * ta + bottom[:, :, :3] * ba * (1 - ta)) / np.maximum(a, 1e-6)
    return np.concatenate([rgb, a * 255], axis=2).round().astype(np.uint8)


def median_cut(colors, counts, n):
    """A palette of up to `n` colours (uint8 rows) from distinct `colors` weighted by `counts`. The weight is
    the square root of the count, so a small area of a rare hue (skin, a beret) still gets its own colour."""
    counts = np.sqrt(counts)
    boxes = [np.arange(len(colors))]
    while len(boxes) < n:
        score = [(colors[b].max(0) - colors[b].min(0)).max() * counts[b].sum() if len(b) > 1 else -1 for b in boxes]
        i = int(np.argmax(score))
        if score[i] <= 0:
            break
        b = boxes.pop(i)
        axis = int(np.argmax(colors[b].max(0) - colors[b].min(0)))
        b = b[np.argsort(colors[b][:, axis], kind="stable")]
        cut = int(np.searchsorted(np.cumsum(counts[b]), counts[b].sum() / 2)) + 1
        cut = min(max(cut, 1), len(b) - 1)
        boxes += [b[:cut], b[cut:]]
    return np.array([np.average(colors[b], axis=0, weights=counts[b]) for b in boxes]).round().astype(np.uint8)


def quantise(frames, n):
    """Map the opaque pixels of every frame (RGBA uint8 arrays) onto one shared palette of `n` colours."""
    px = np.concatenate([f[f[:, :, 3] > 0][:, :3] for f in frames])
    colors, counts = np.unique(px, axis=0, return_counts=True)
    pal = median_cut(colors.astype(np.float64), counts, n)
    out = []
    for f in frames:
        f = f.copy()
        m = f[:, :, 3] > 0
        rgb = f[m][:, :3].astype(np.int32)
        f[m, :3] = pal[((rgb[:, None, :] - pal[None].astype(np.int32)) ** 2).sum(-1).argmin(1)]
        out.append(f)
    return out, pal


def flip(arr):
    return arr[:, ::-1].copy()


# ---------------------------------------------------------------- frames to sheets


def assemble(prof, clips, nf, ids, mirror, passes, cell, pixel, hard_shadow=False):
    """Final per-frame arrays from the raw passes: colour (with or without baked shadow), shadow, team,
    and the silhouette used by the checks. Keys are (clip, frame, facing)."""
    cw, ch = cell
    colour, shadow, team, sil, raw = {}, {}, {}, {}, {}
    uniq = {k: k for k in ids}
    if mirror:
        for k in range(nf):
            if k not in uniq:
                uniq[k] = iso.mirror_of(k, nf)  # rendered as the opposite facing, flipped
    feather = max(6, prof.tile_px // 8)
    ramp = edge_ramp(ch, cw, feather)[:, :, None]
    keys = [(ci, fi, k) for ci, c in enumerate(clips) for fi in range(len(c["frames"])) for k in range(nf)]
    for key in keys:
        ci, fi, k = key
        src = (ci, fi, uniq[k])
        flipped = uniq[k] != k
        c, m = passes["color"][src], passes["mask"][src]
        c, m = (flip(c), flip(m)) if flipped else (c, m)
        s = passes["shadow"][key].copy()
        raw[key] = (c[:, :, 3].copy(), m[:, :, 3].copy(), s[:, :, 3].copy())
        cov = None
        if "ink" in passes:
            cov = ink_coverage(passes["ink"][src], INK_SS, prof.outline["thickness"], prof.outline["inner"])
            cov = cov[:, ::-1] if flipped else cov
        # shadow: black, as strong as the profile says, faded out toward the border (sky haze reaches it)
        sa = s[:, :, 3] / 255.0 * ramp[:, :, 0] * prof.shadow_opacity
        if hard_shadow:
            sa = np.where(sa > 0.12, prof.shadow_opacity, 0.0)
        s = np.zeros((ch, cw, 4), np.uint8)
        s[:, :, 3] = np.rint(sa * 255)
        shadow[key] = clear_noise(s)
        # the silhouette pass is exact where the denoiser thins fine parts of the colour pass: fill them in
        c = c.copy()
        gap = m[:, :, 3].astype(int) - c[:, :, 3] > 64
        c[gap, 3] = m[gap, 3]
        if pixel:
            c[:, :, 3] = np.where(c[:, :, 3] >= 128, 255, 0)
        clear_noise(c)
        if cov is not None:
            ink_layer = np.zeros_like(c)
            ink_layer[:, :, :3] = hex_rgb(prof.outline["color"])
            ink_layer[:, :, 3] = np.rint(cov * INK_ALPHA * 255)
            c = over(ink_layer, c)
        colour[key] = c
        sil[key] = m[:, :, 3] >= 128
        t = m.copy()
        t[:, :, 3] = c[:, :, 3]
        t[t[:, :, 3] == 0] = 0
        if pixel:
            t[:, :, :3] = np.where(t[:, :, :3] >= 128, 255, 0)
        team[key] = t
    pal = None
    if pixel:
        order = list(colour)
        q, pal = quantise([colour[k] for k in order], prof.colors)
        colour = dict(zip(order, q))
    if prof.shadow == "baked":
        colour = {k: over(v, shadow[k]) for k, v in colour.items()}
    return colour, shadow, team, sil, raw, pal


def layout(n_strips, lengths, cell):
    """Place strips of frames (one per clip and facing) in rows of a sheet. Returns ({(strip, i): (x, y)}, (w, h))."""
    cw, ch = cell
    cols = max(1, min(max(lengths), SHEET_MAX_W // cw))
    pos, row = {}, 0
    for s in range(n_strips):
        for i in range(lengths[s]):
            pos[(s, i)] = ((i % cols) * cw, (row + i // cols) * ch)
        row += math.ceil(lengths[s] / cols)
    return pos, (cols * cw, row * ch)


def pack(frames, pos, size, cell):
    """frames: {(strip, i): array}."""
    cw, ch = cell
    sheet = np.zeros((size[1], size[0], 4), np.uint8)
    for key, arr in frames.items():
        x, y = pos[key]
        sheet[y:y + ch, x:x + cw] = arr
    return sheet


# ---------------------------------------------------------------- checks


def side_hits(alpha):
    sides = {"top": alpha[0], "bottom": alpha[-1], "left": alpha[:, 0], "right": alpha[:, -1]}
    return [n for n, v in sides.items() if (v > EDGE_ALPHA).sum() >= EDGE_PIXELS]


def find_team_parts():
    """Names of the objects with a Team material slot (found before the passes swap the materials)."""
    return sorted({o.name for o in bpy.data.objects if o.type in GEOM
                   and any(s.material and s.material.name.split(".")[0] == "Team" for s in o.material_slots)})


def parts_at_edge(prof, clip, fi, k, nf, sides, cell, anchor):
    """Names of the parts whose bounds reach the cell border on `sides` in one frame and facing: the likely
    cause of a cropped sprite (projected from the posed bounding boxes, a few px of slack)."""
    cw, ch = cell
    t = math.radians(iso.facing_angle(prof, k, nf, UNIT[0]))
    hits = []
    with pose_clip(clip):
        set_frame(clip["frames"][fi])
        for o in bpy.data.objects:
            if o.type not in GEOM or o.name.startswith("Iso") or o.hide_render:
                continue
            c = iso.corners([o])
            if not len(c):
                continue
            x, y = c[:, 0] * math.cos(t) - c[:, 1] * math.sin(t), c[:, 0] * math.sin(t) + c[:, 1] * math.cos(t)
            sx, sy = iso.project(prof, (x, y, np.maximum(c[:, 2], 0)))
            sx, sy = sx + anchor[0], sy + anchor[1]
            reach = {"left": sx.min() <= 3, "right": sx.max() >= cw - 3, "top": sy.min() <= 3, "bottom": sy.max() >= ch - 3}
            if any(reach[s] for s in sides):
                hits.append(o.name)
    return hits


def run_checks(prof, clips, nf, names, raw, sil, has_mask, cell, anchor):
    slide_notes = []
    # a frame touches its cell border (cropped)
    crop, crop_shadow = {}, {}
    for (ci, fi, k), (ca, ma, sa) in raw.items():
        hit = sorted(set(side_hits(ca)) | set(side_hits(ma)))
        if hit:
            crop.setdefault((ci, tuple(hit)), []).append((fi, k))
        if (sa > 96).any() and side_hits(np.where(sa > 96, sa, 0).astype(np.uint8)):
            crop_shadow.setdefault(ci, []).append(f"{names[k]} f{fi}")
    for (ci, hit), where in crop.items():
        shown = ", ".join(f"{names[k]} f{fi}" for fi, k in where[:3]) + ("..." if len(where) > 3 else "")
        parts = parts_at_edge(prof, clips[ci], *where[0], nf, hit, cell, anchor)
        errors.append(f"{clips[ci]['name']}: {len(where)} frame(s) touch the cell border at {'/'.join(hit)} ({shown})"
                      + (f", reached by {', '.join(parts[:4])}" if parts else "") + ": the sprite is cropped, enlarge the cell")
    for ci, where in crop_shadow.items():
        warns.append(f"{clips[ci]['name']}: the shadow reaches the cell border in {len(where)} frame(s) "
                     f"({', '.join(where[:3])}): it is cut off")
    # a part dips below the ground
    for clip in clips:
        low = float(clip["lowest"].min())
        if low < -DIP:
            fr = clip["frames"][int(clip["lowest"].argmin())]
            part = lowest_part(fr, clip)[0]
            errors.append(f"{clip['name']}: {part} dips {-low * 100:.1f} cm below the ground at frame {fr:g}: "
                          "the ground hides it and the sprite looks cut off at the feet" + rest_hint(part))
    # the ground point drifts in a standing clip
    for ci, clip in enumerate(clips):
        if not clip["standing"]:
            continue
        for k in range(nf):
            rows = []
            for fi in range(len(clip["frames"])):
                s = sil[(ci, fi, k)]
                rows.append(int(np.nonzero(s.any(1))[0].max()) if s.any() else -1)
            if min(rows) >= 0 and max(rows) - min(rows) > 1:
                low = lowest_part(clip["frames"][int(clip["lowest"].argmin())], clip)[0]
                errors.append(f"{clip['name']}/{names[k]}: the lowest pixel row moves {max(rows) - min(rows)} px between "
                              f"frames (rows {min(rows)}-{max(rows)}) though the feet stay on the ground: the ground "
                              f"point drifts (lowest part: {low})")
                break
    # mask pixels outside the colour sprite, and no Team pixels
    if has_mask:
        outside = [(key, int(((ma.astype(int) - ca) > MASK_SLACK).sum()), int((ma > 128).sum()))
                   for key, (ca, ma, sa) in raw.items()]
        bad = [(key, n) for key, n, m in outside if n > MASK_MISS * max(1, m)]
        if bad:
            (ci, fi, k), n = bad[0]
            errors.append(f"team mask of {clips[ci]['name']}/{names[k]} f{fi} has {n} pixels outside the colour sprite "
                          f"({len(bad)} frame(s) in all; Team parts: {', '.join(TEAM_PARTS[:5])})")
        if not any(m for _, _, m in outside):
            errors.append(f"a material named Team exists but no Team pixels were rendered: it is on a part the camera never sees "
                          f"({', '.join(TEAM_PARTS[:5]) or 'no object uses it'})")
    # a facing much smaller than the others
    if nf > 1:
        for ci, clip in enumerate(clips):
            area = np.array([np.mean([sil[(ci, fi, k)].sum() for fi in range(len(clip["frames"]))]) for k in range(nf)])
            med = float(np.median(area))
            small = [f"{names[k]} ({area[k] / med:.0%})" for k in range(nf) if area[k] < SMALL_FACING * med]
            if med and small:
                warns.append(f"{clip['name']}: silhouette much smaller than the median from {', '.join(small)}: "
                             "probably hard to read from that side")
    # a planted foot slides. In a clip that travels the game moves the character at the stride, so only the slide
    # left over counts, and the speed is reported; in any other clip the character stays put and a foot that
    # moves while planted is at most a note (a stance step does that on purpose).
    stride = {}
    planted_rule = f"planted = within {PLANT_HEIGHT * 100:g} cm of its lowest point in the clip"
    for clip in clips:
        feet = clip["feet"]
        if feet.shape[1] == 0 or feet.shape[0] < 3:
            continue
        worst, steps = (0.0, None, None, None), []
        n = feet.shape[0]
        for j in range(feet.shape[1]):
            p = feet[:, j]
            planted = p[:, 2] - p[:, 2].min() < PLANT_HEIGHT
            idx = [(i, (i + 1) % n) for i in range(n if clip["loop"] else n - 1)]
            pairs = [(a, b) for a, b in idx if planted[a] and planted[b]]
            if not pairs:
                continue
            d = np.array([p[b, :2] - p[a, :2] for a, b in pairs])
            if clip["moves"]:
                v = d.mean(0)  # the game moves the character this far per frame: the foot then stands still
                steps.append(float(np.linalg.norm(v)))
                d = d - v
            for k in range(nf):
                t = math.radians(iso.facing_angle(prof, k, nf, UNIT[0]))
                x, y = d[:, 0] * math.cos(t) - d[:, 1] * math.sin(t), d[:, 0] * math.sin(t) + d[:, 1] * math.cos(t)
                sx, sy = iso.project(prof, (x, y, 0 * x))
                m = int(np.hypot(sx, sy).argmax())
                if np.hypot(sx, sy)[m] > worst[0]:
                    worst = (float(np.hypot(sx, sy)[m]), clip["foot_names"][j], names[k], clip["frames"][pairs[m][0]])
        if clip["moves"] and steps:
            speed = float(np.mean(steps)) * clip["fps"]
            if speed > 0.1:
                n_f = len(clip["frames"])
                stride[clip["name"]] = speed
                slide_notes.append(f"{clip['name']}: move the character at {speed:.2f} m/s ({speed / prof.tile_m:.2f} tiles/s) so the "
                                   f"planted feet stand still: stride {speed * n_f / clip['fps']:.2f} m x {clip['fps']:g} fps / {n_f} frames")
        px, foot, face, at = worst
        if foot is None:
            continue
        if clip["moves"]:
            msg = (f"{clip['name']}: {foot} slides up to {px:.1f} px per frame facing {face} (from frame {at:g}) while planted, "
                   f"even when the game moves at the stride ({planted_rule})")
            if px > SLIDE_ERR:
                errors.append(msg + ": the foot moves unevenly, so no game speed fits")
            elif px > SLIDE_WARN:
                warns.append(msg)
        elif px > SLIDE_WARN:
            notes.append(f"{clip['name']}: {foot} moves {px:.1f} px per frame facing {face} (from frame {at:g}) while planted "
                         f"({planted_rule}). Fine for a stance step; a foot that should stay put is skating. "
                         f"This clip doesn't travel: name it walk/run or iso.clip(..., moves=True) if it should")
    notes.extend(slide_notes)
    return stride


# ---------------------------------------------------------------- preview images


def checker(h, w, size=8):
    y, x = np.mgrid[0:h, 0:w]
    return np.where(((x // size + y // size) % 2)[..., None] == 0, 0.42, 0.50).astype(np.float32) * np.ones(3, np.float32)


def blend(canvas, sprite, x, y):
    """Straight-alpha RGBA uint8 `sprite` drawn on a float RGB `canvas` with its top-left at (x, y), clipped."""
    h, w = sprite.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(canvas.shape[1], x + w), min(canvas.shape[0], y + h)
    if x1 <= x0 or y1 <= y0:
        return
    s = sprite[y0 - y:y1 - y, x0 - x:x1 - x]
    a = s[:, :, 3:] / 255.0
    canvas[y0:y1, x0:x1] = canvas[y0:y1, x0:x1] * (1 - a) + s[:, :, :3] / 255.0 * a


def up(img, n):
    return np.kron(img, np.ones((n, n, 1), img.dtype)) if img.ndim == 3 else np.kron(img, np.ones((n, n), img.dtype))


def to_rgba(canvas):
    out = np.empty((*canvas.shape[:2], 4), np.uint8)
    out[:, :, :3] = np.rint(np.clip(canvas, 0, 1) * 255)
    out[:, :, 3] = 255
    return out


def clip_sheet(prof, clip, ci, nf, names, colour, cell, anchor, mirrored):
    """facings (rows) x frames (columns) at 2x nearest-neighbour on a grey checker, labelled."""
    cw, ch = cell
    n = len(clip["frames"])
    z = 2
    left, top = 8 + 6 * 2 * 4, 40
    img = np.zeros((top + nf * ch * z, left + n * cw * z, 3), np.float32) + 0.2
    for k in range(nf):
        for fi in range(n):
            x, y = left + fi * cw * z, top + k * ch * z
            img[y:y + ch * z, x:x + cw * z] = checker(ch * z, cw * z)
            blend(img, up(colour[(ci, fi, k)], z), x, y)
            ay = y + anchor[1] * z
            img[ay:ay + 1, x:x + 6] = (1, 0.2, 0.2)  # ticks at the ground point's row, on both borders
            img[ay:ay + 1, x + cw * z - 6:x + cw * z] = (1, 0.2, 0.2)
        text_at(img, names[k] + ("*" if k in mirrored else ""), 4, top + k * ch * z + 4, 2)
    for fi in range(n):
        text_at(img, f"f{fi}", left + fi * cw * z + 4, 22, 2)
    text_at(img, f"{clip['name']}  {n} frames @ {clip['fps']:g} fps" + ("  loop" if clip["loop"] else "")
            + ("  * = mirrored" if mirrored else ""), 6, 4, 2, (0.8, 0.9, 1.0))
    return to_rgba(img)


def draw_grass(canvas, prof, origin, frac=(0.0, 0.0)):
    """Isometric grass tiles over all of `canvas`, drawn with the profile's projection. Tile corners sit at
    integer + `frac` tile units from the ground point `origin` (px)."""
    h, w = canvas.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    sx, sup = x + 0.5 - origin[0], -(y + 0.5 - origin[1])
    a, b = 2 * sx / prof.tile_px, 2 * sup / prof.tile_h
    u, v = (a - b) / 2 - frac[0], (a + b) / 2 - frac[1]
    iu, iv = np.floor(u), np.floor(v)
    rng = np.sin(iu * 12.9898 + iv * 78.233) * 43758.5453
    tone = (rng - np.floor(rng)) * 0.05
    base = np.where(((iu + iv) % 2 == 0)[..., None], np.array([0.30, 0.50, 0.20]), np.array([0.27, 0.46, 0.18]))
    canvas[:] = base + tone[..., None]
    fu, fv = u - iu, v - iv
    line = (np.minimum(fu, 1 - fu) * prof.tile_px / 2 < 0.7) | (np.minimum(fv, 1 - fv) * prof.tile_px / 2 < 0.7)
    canvas[line] *= 0.82


def diamond(canvas, prof, centre, tiles, color, alpha=1.0):
    """Outline of a footprint of tiles = (w, d) centred on ground point `centre` (px)."""
    pts = []
    for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        px, py = iso.project(prof, (sx * tiles[0] * prof.tile_m / 2, sy * tiles[1] * prof.tile_m / 2, 0))
        pts.append((centre[0] + px, centre[1] + py))
    for a, b in zip(pts, pts[1:] + pts[:1]):
        n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1]))) + 1
        xs, ys = np.linspace(a[0], b[0], n).astype(int), np.linspace(a[1], b[1], n).astype(int)
        ok = (xs >= 0) & (xs < canvas.shape[1]) & (ys >= 0) & (ys < canvas.shape[0])
        canvas[ys[ok], xs[ok]] = canvas[ys[ok], xs[ok]] * (1 - alpha) + np.array(color) * alpha


def person(canvas, prof, ground, color=(1.0, 1.0, 1.0)):
    """A 1.8 m figure outline standing at ground point `ground` (px), to the game's scale."""
    k, up_k = prof.px_per_m, prof.px_per_m_up
    m = np.zeros(canvas.shape[:2], bool)
    y, x = np.mgrid[0:canvas.shape[0], 0:canvas.shape[1]]
    dx, dy = x + 0.5 - ground[0], ground[1] - (y + 0.5)  # px right and up from the feet

    def rect(x0, x1, z0, z1):
        return (dx >= x0 * k) & (dx <= x1 * k) & (dy >= z0 * up_k) & (dy <= z1 * up_k)

    m |= rect(-0.23, 0.23, 0.85, 1.5)  # torso
    m |= rect(-0.34, -0.23, 0.85, 1.45) | rect(0.23, 0.34, 0.85, 1.45)  # arms
    m |= rect(-0.2, -0.02, 0.0, 0.85) | rect(0.02, 0.2, 0.0, 0.85)  # legs
    m |= rect(-0.05, 0.05, 1.5, 1.6)  # neck
    m |= ((dx / (0.11 * k)) ** 2 + ((dy - 1.69 * up_k) / (0.11 * up_k)) ** 2) <= 1  # head, top at 1.8
    edge = m & ~(np.roll(m, 1, 0) & np.roll(m, -1, 0) & np.roll(m, 1, 1) & np.roll(m, -1, 1))
    canvas[m] = canvas[m] * 0.7 + np.array(color) * 0.3
    canvas[edge] = color


def stage(prof, sprites, anchor, cell, footprint, slot, free_slots=2):
    """The 1x game view: sprites (RGBA uint8) standing on grass at the game's scale, a 1.8 m figure outline
    and one tile marked beside them. Returns a float RGB image."""
    cw, ch = cell
    n = len(sprites)
    margin, text = 12, 14
    ground_y = max(anchor[1], int(1.9 * prof.px_per_m_up)) + text + margin
    below = prof.tile_h * (1 + (sum(footprint) / 4 if footprint else 0))
    height = int(ground_y + max(ch - anchor[1], below) + prof.tile_h + margin)
    width = margin * 2 + slot * (n + free_slots)
    canvas = np.zeros((height, width, 3), np.float32)
    odd = footprint is None or footprint[0] % 2 or footprint[1] % 2
    draw_grass(canvas, prof, (margin + slot / 2, ground_y), (0.5 if odd else 0.0,) * 2)
    for i, s in enumerate(sprites):
        gx = margin + slot * (i + 0.5)
        blend(canvas, s, int(gx - anchor[0]), int(ground_y - anchor[1]))
        if footprint is not None:
            diamond(canvas, prof, (gx, ground_y), footprint, (1, 1, 1), 0.7)
    gx = margin + slot * (n + 0.5)
    person(canvas, prof, (gx, ground_y))
    text_at(canvas, "1.8 M", gx - text_width("1.8 M", 1) / 2, ground_y - 1.95 * prof.px_per_m_up - 10, 1, (1, 1, 1))
    tx = margin + slot * (n + 1.5)
    diamond(canvas, prof, (tx, ground_y), (1, 1), (1, 0.9, 0.3))
    text_at(canvas, "1 TILE", tx - text_width("1 TILE", 1) / 2, ground_y - prof.tile_h / 2 - 10, 1, (1, 0.9, 0.3))
    return canvas


def recolour(sprite, mask, team):
    """The game's team-colour formula, `mix(sprite, sprite * team, mask.r)`, on straight-alpha RGBA uint8
    arrays: the sprite sheet cell, its team sheet cell, and a team colour (0..1 RGB)."""
    m = mask[:, :, :1] / 255.0
    out = sprite.copy()
    rgb = sprite[:, :, :3] / 255.0
    out[:, :, :3] = np.rint(np.clip(rgb * (1 - m) + rgb * np.array(team) * m, 0, 1) * 255)
    return out


def strip(prof, sprites, anchor, cell, slot, labels=None, shadows=None):
    """A strip of grass with `sprites` (RGBA uint8, each over its `shadows` entry when given) standing on it,
    one `slot` px apart, labelled above. Returns a float RGB image."""
    cw, ch = cell
    margin, text = 12, 14
    ground_y = anchor[1] + text + margin
    height = int(ground_y + (ch - anchor[1]) + margin)
    canvas = np.zeros((height, margin * 2 + slot * len(sprites), 3), np.float32)
    draw_grass(canvas, prof, (margin + slot / 2, ground_y), (0.5, 0.5))
    for i, spr in enumerate(sprites):
        gx = margin + slot * (i + 0.5)
        if shadows is not None:
            spr = over(spr, shadows[i])
        blend(canvas, spr, int(gx - anchor[0]), int(ground_y - anchor[1]))
        if labels:
            text_at(canvas, labels[i], gx - text_width(labels[i], 1) / 2, 6, 1, (1, 1, 1))
    return canvas


def team_row(prof, sheet, team, shadow, ci, nf, anchor, cell, slot):
    """The unit in each team colour, at the facing that turns to the camera and the one that turns away."""
    ks = sorted({0, nf // 2})
    sprites, labels, shadows = [], [], []
    for name, col in TEAM_COLOURS:
        for k in ks:
            sprites.append(recolour(sheet[(ci, 0, k)], team[(ci, 0, k)], col))
            shadows.append(shadow[(ci, 0, k)])
            labels.append(name if k == ks[0] else "")
    return strip(prof, sprites, anchor, cell, slot, labels, shadows if prof.shadow == "separate" else None)


def load_asset(path, prof):
    """Another asset's sheets, from its JSON: what `--with` places in the game view. None (and a warning)
    when it is not a sprite sheet this command wrote."""
    try:
        with open(path) as fh:
            data = json.load(fh)
        meta, craft_meta = data["meta"], data["meta"]["craft"]
    except (OSError, ValueError, KeyError):
        warns.append(f"--with {path}: not a blender-craft sprite JSON, left out")
        return None
    if craft_meta["kind"] == "tile":
        warns.append(f"--with {path}: a ground tile, left out")
        return None
    here = os.path.dirname(path)
    files = craft_meta.get("files") or {}

    def sheet(name):
        full = os.path.join(here, name) if name else None
        return read_rgba(full) if full and os.path.exists(full) else None

    clips = craft_meta["clips"]
    clip = "idle" if "idle" in clips else next((n for n, c in clips.items() if c.get("standing")), next(iter(clips)))
    sheets = [sheet(meta["image"]), sheet(files.get("team")), sheet(files.get("shadow"))]

    def cell(facing):
        """(colour, team, shadow) of the first frame of the clip at facing index `facing`, cut from the sheets."""
        face = craft_meta["facings"][facing]
        fr = data["frames"][f"{clip}/0" if craft_meta["kind"] != "unit" else f"{clip}/{face}/0"]["frame"]
        box = (slice(fr["y"], fr["y"] + fr["h"]), slice(fr["x"], fr["x"] + fr["w"]))
        return tuple(None if sh is None else sh[box] for sh in sheets)

    for key, want in (("tile_px", prof.tile_px), ("tile_m", prof.tile_m), ("elevation", prof.elevation)):
        if craft_meta.get(key) != want:
            warns.append(f"--with {path}: rendered with {key} {craft_meta.get(key)}, this profile has {want}: "
                         "the sizes in the scene don't match what the game would show")
    return {"meta": craft_meta, "cell": cell}


def scene_view(prof, things):
    """Everything in one game view, from `scene_things`: shadows first, then sprites sorted by ground y (a
    building by the bottom corner of its footprint), as an engine draws them. Team-coloured in turn.
    Returns a float RGB image."""
    placed = []
    for t in things:
        gx, gy = iso.project(prof, (*t["world"], 0.0))
        sort_y = gy + (t["footprint_h"] / 2 if t["footprint_h"] else 0)
        colour, team, shadow = t["cell"]
        if team is not None:
            colour = recolour(colour, team, TEAM_COLOURS[t["team"] % len(TEAM_COLOURS)][1])
        placed.append((sort_y, gx - t["anchor"][0], gy - t["anchor"][1], colour, shadow))
    x0 = min(p[1] for p in placed) - 12
    y0 = min(p[2] for p in placed) - 12
    x1 = max(p[1] + p[3].shape[1] for p in placed) + 12
    y1 = max(p[2] + p[3].shape[0] for p in placed) + 12
    canvas = np.zeros((int(y1 - y0), int(x1 - x0), 3), np.float32)
    draw_grass(canvas, prof, (-x0, -y0), (0.0 if things[0]["footprint_h"] else 0.5,) * 2)
    for sort_y, x, y, colour, shadow in sorted(placed, key=lambda p: p[0]):
        if shadow is not None:
            blend(canvas, shadow, int(round(x - x0)), int(round(y - y0)))
    for sort_y, x, y, colour, shadow in sorted(placed, key=lambda p: p[0]):
        blend(canvas, colour, int(round(x - x0)), int(round(y - y0)))
    return canvas


def scene_things(prof, own, others):
    """Place this asset and the --with assets (dicts of load_asset's shape): buildings in a row, then each unit
    asset in a ring round them, every facing standing in the direction it faces."""
    assets = [own] + others
    buildings = [a for a in assets if a["meta"].get("footprint_tiles")]
    units = [a for a in assets if not a["meta"].get("footprint_tiles")]
    things, x = [], 0.0
    for i, a in enumerate(buildings):
        fw, fd = a["meta"]["footprint_tiles"]
        cx = x + fw * prof.tile_m / 2
        x += (fw + 0.5) * prof.tile_m
        things.append({"cell": a["cell"](0), "anchor": (a["meta"]["anchor_px"]["x"], a["meta"]["anchor_px"]["y"]),
                       "world": (cx, 0.0), "footprint_h": a["meta"]["footprint_px"]["h"], "team": i})
    half = x / 2
    for t in things:
        t["world"] = (t["world"][0] - half, 0.0)
    reach = max([a["meta"]["footprint_tiles"][0] * prof.tile_m / 2 for a in buildings] + [0.0]) + half
    for j, a in enumerate(units):
        nf = len(a["meta"]["facings"])
        radius = reach + (1.1 + 0.9 * j) * prof.tile_m + (0.06 * nf * prof.tile_m)
        for k in range(nf):
            ang = math.radians(iso.facing_angle(prof, k, nf, a["meta"]["kind"] == "unit"))
            things.append({"cell": a["cell"](k), "anchor": (a["meta"]["anchor_px"]["x"], a["meta"]["anchor_px"]["y"]),
                           "world": (radius * math.sin(ang), -radius * math.cos(ang)), "footprint_h": None, "team": k})
    return things


def stack(parts, width):
    """Captioned images (caption, float RGB) one under another, each padded to `width`."""
    out = []
    for cap, img in parts:
        bar = np.zeros((20, width, 3), np.float32) + 0.12
        text_at(bar, cap, 6, 6, 1, (1, 1, 1))
        pad = np.zeros((img.shape[0], width - img.shape[1], 3), np.float32) + 0.12
        out += [bar, np.concatenate([img, pad], axis=1)]
    return np.concatenate(out, axis=0)


def game_view(prof, kind, clips, nf, names, colour, cell, anchor, footprint, extra=()):
    """1x on top of 2x, each a field of grass with the sprites on it, as the player sees them. `extra` are more
    captioned 1x images (the team-colour row, the scene) shown in both."""
    ci = next((i for i, c in enumerate(clips) if c["standing"]), 0)
    sprites = [colour[(ci, 0, k)] for k in range(nf)]
    slot = prof.tile_px if kind == "unit" else max(prof.tile_px, cell[0])
    one = stage(prof, sprites, anchor, cell, footprint if kind == "building" else None, slot)
    first = (f"{clips[ci]['name']}, {prof.tile_px} px tile = {prof.tile_m:g} m, 1.8 m = {1.8 * prof.px_per_m_up:.0f} px", one)
    parts = [first] + list(extra)
    width = max(img.shape[1] for _, img in parts)
    one_x = stack([("1X: " + cap, img) for cap, img in parts], width)
    two = stack([("2X: " + cap, np.kron(img, np.ones((2, 2, 1), np.float32))) for cap, img in parts], width * 2)
    top = np.concatenate([one_x, np.zeros((one_x.shape[0], width * 2 - width, 3), np.float32) + 0.12], axis=1)
    return to_rgba(np.concatenate([top, two], axis=0))


def parse_zoom(value, clips, names):
    """--zoom -> [(clip index, frame or None, facing or None)] for the default pick; --zoom shoot/SW/3 (clip/facing/
    frame, the names in the JSON; trailing parts may be left off, several separated by commas) for those. None
    stands for 'the key frame' or 'every facing'. A bad name is an error before anything renders."""
    if not value:
        return None
    if value is True:
        ci = next((i for i, c in enumerate(clips) if c["name"] != "idle"), 0)
        return [(ci, None, None)]
    out = []
    for item in str(value).split(","):
        bits = item.strip("/").split("/")
        ci = next((i for i, c in enumerate(clips) if c["name"] == bits[0]), None)
        if ci is None:
            raise SystemExit(f"--zoom {item}: no clip {bits[0]}; the clips are {', '.join(c['name'] for c in clips)}")
        k = None
        if len(bits) > 1:
            lower = [n.lower() for n in names]
            if bits[1].lower() not in lower:
                raise SystemExit(f"--zoom {item}: no facing {bits[1]}; the facings are {', '.join(names)}")
            k = lower.index(bits[1].lower())
        fi = None
        if len(bits) > 2:
            if not bits[2].isdigit() or int(bits[2]) >= len(clips[ci]["frames"]):
                raise SystemExit(f"--zoom {item}: frame {bits[2]} is not one of {clips[ci]['name']}'s {len(clips[ci]['frames'])} frames (0-{len(clips[ci]['frames']) - 1})")
            fi = int(bits[2])
        out.append((ci, fi, k))
    return out


def key_frame(clips, ci, nf, sil):
    """The sprite frame of a clip that differs most from its first: the pose worth a close look."""
    n = len(clips[ci]["frames"])
    if n == 1:
        return 0
    diff = [sum(int((sil[(ci, fi, k)] ^ sil[(ci, 0, k)]).sum()) for k in range(nf)) for fi in range(n)]
    return int(np.argmax(diff))


def zoom_view(prof, picks, clips, nf, names, colour, sil, anchor):
    """Frames at 6x nearest-neighbour, cropped to the sprite, on the game's grass: a key frame per facing, or
    the picked ones. Faces and held props are a few pixels at 1x; this is where to judge them."""
    cells = []
    for ci, fi, k in picks:
        fi = key_frame(clips, ci, nf, sil) if fi is None else fi
        for kk in range(nf) if k is None else [k]:
            cells.append((ci, fi, kk))
    rows = [np.nonzero(sil[c].any(1))[0] for c in cells]
    cols = [np.nonzero(sil[c].any(0))[0] for c in cells]
    top, bottom = min(r.min() for r in rows if len(r)) - 4, max(r.max() for r in rows if len(r)) + 5
    left, right = min(c.min() for c in cols if len(c)) - 4, max(c.max() for c in cols if len(c)) + 5
    top, left = max(top, 0), max(left, 0)
    w, h = right - left, bottom - top
    z = ZOOM if w * ZOOM <= 900 else max(2, 900 // w)
    per_row = min(len(cells), 4)
    label_h = 20
    tile_w, tile_h = w * z, h * z + label_h
    n_rows = math.ceil(len(cells) / per_row)
    img = np.zeros((n_rows * tile_h, per_row * tile_w, 3), np.float32) + 0.12
    for i, (ci, fi, k) in enumerate(cells):
        x, y = (i % per_row) * tile_w, (i // per_row) * tile_h
        grass = np.zeros((h, w, 3), np.float32)
        draw_grass(grass, prof, (anchor[0] - left, anchor[1] - top), (0.5, 0.5))
        blend(grass, colour[(ci, fi, k)][top:bottom, left:right], 0, 0)
        img[y + label_h:y + tile_h, x:x + tile_w] = np.kron(grass, np.ones((z, z, 1), np.float32))
        text_at(img, f"{clips[ci]['name']}/{names[k]}/{fi}  {z}X", x + 6, y + 6, 1, (0.8, 0.9, 1.0))
    return to_rgba(img)


def ring_frames(prof, clip, ci, nf, colour, anchor, cell, out_dir):
    """Frames of a ring of all facings animating on the grid, each standing a step away from the centre in
    the direction it faces, at 2x. Written as PNGs for the CLI to turn into a GIF."""
    os.makedirs(out_dir, exist_ok=True)
    radius = (0.9 + 0.06 * nf) * prof.tile_m
    spots = []
    for k in range(nf):
        a = math.radians(iso.facing_angle(prof, k, nf, UNIT[0]))
        spots.append((k, iso.project(prof, (radius * math.sin(a), -radius * math.cos(a), 0))))
    cw, ch = cell
    xs = [s[0] for _, s in spots]
    ys = [s[1] for _, s in spots]
    w = int(max(xs) - min(xs)) + cw + 24
    h = int(max(ys) - min(ys)) + ch + 24
    ox, oy = w / 2, 12 + anchor[1] - min(ys)
    n = len(clip["frames"])
    hold = [n - 1] * (int(clip["fps"] // 2) if not clip["loop"] else 0)
    paths = []
    for j, fi in enumerate(list(range(n)) + hold):
        canvas = np.zeros((h, w, 3), np.float32)
        draw_grass(canvas, prof, (ox, oy), (0.5, 0.5))
        for k, (sx, sy) in sorted(spots, key=lambda t: t[1][1]):
            blend(canvas, colour[(ci, fi, k)], int(round(ox + sx - anchor[0])), int(round(oy + sy - anchor[1])))
        text_at(canvas, f"{clip['name']} f{fi}", 4, 4, 1, (1, 1, 1))
        path = os.path.join(out_dir, f"{j:03d}.png")
        write_png(path, to_rgba(up(canvas, 2)))
        paths.append(path)
    return paths


# ---------------------------------------------------------------- the JSON index


def dump_json(path, data):
    """TexturePacker JSON Hash, one frame per line so diffs read."""
    items = ",\n".join(f"{json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}" for k, v in data["frames"].items())
    anims = ",\n".join(f"{json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}" for k, v in data["animations"].items())
    text = '{\n"frames": {\n%s\n},\n"animations": {\n%s\n},\n"meta": %s\n}\n' % (
        items, anims, json.dumps(data["meta"], indent=1))
    with open(path, "w", newline="\n") as fh:
        fh.write(text)


# ---------------------------------------------------------------- main


def footprint_of(pts, prof, marked):
    if marked:
        return list(marked)
    ext = pts[:, :2].max(0) - pts[:, :2].min(0)
    fp = [max(1, math.ceil(e / prof.tile_m - 0.15)) for e in ext]
    notes.append(f"footprint {fp[0]}x{fp[1]} tiles inferred from the model's {ext[0]:.2f} x {ext[1]:.2f} m; "
                 "iso.mark('building', footprint=(w, d)) sets it")
    return fp


def laydown(tiles, cols, rows):
    """The tiles (a list of variants) laid out at random on the isometric lattice: odd rows shifted half a tile,
    each row half a tile's height down. Returns the RGBA canvas and the number of the cell each pixel came
    from (-1: none)."""
    ch, cw = tiles[0].shape[:2]
    canvas = np.zeros(((rows + 1) * ch // 2, cols * cw + cw // 2, 4), np.uint8)
    ids = -np.ones(canvas.shape[:2], int)
    pick = np.random.default_rng(7).integers(len(tiles), size=(rows, cols))
    on = tiles[0][:, :, 3] > 0
    for r in range(rows):
        for c in range(cols):
            x, y = c * cw + (cw // 2 if r % 2 else 0), r * (ch // 2)
            canvas[y:y + ch, x:x + cw][on] = tiles[pick[r, c]][on]
            ids[y:y + ch, x:x + cw][on] = r * cols + c
    return canvas, ids


def tile_main(prof, out, name):
    """A ground material through the game camera, kept as the tile's diamond: 2:1, seamless when laid out."""
    tmp = tempfile.mkdtemp(prefix="craft-sprites-")
    cell = (prof.tile_px, int(round(prof.tile_h)))
    anchor = (cell[0] // 2, cell[1] // 2)
    prof_flat = iso.Profile.from_dict({**prof.to_dict(), "outline": {**prof.outline, "on": False}})
    ground = setup_render(prof_flat, cell, anchor, tmp)
    ground.hide_render = True
    n = int(spec.get("variants") or prof.variants)
    seeds = [nd for m in bpy.data.materials if m.use_nodes for nd in m.node_tree.nodes if nd.name.split(".")[0] == "TileSeed"]
    if n > 1 and not seeds:
        warns.append(f"--variants {n}: no material uses iso.tile_seed (iso.variant_noise), so the {n} tiles come out identical")
    t = time.time()
    look = iso.paint_settings(prof)
    arrs = []
    for v in range(n):
        for nd in seeds:
            nd.outputs[0].default_value = v  # the variant's seed
        if look:
            with paint.ingredients(prof, look):
                arrs.append(paint.render_tile(os.path.join(tmp, "tile.exr"), prof, look, cell))
        else:
            arrs.append(render_to_array(os.path.join(tmp, "tile.png")))
    shutil.rmtree(tmp, ignore_errors=True)
    cw, ch = cell
    render_s = time.time() - t
    y, x = np.mgrid[0:ch, 0:cw]
    inside = (np.abs(x + 0.5 - cw / 2) / (cw / 2) + np.abs(y + 0.5 - ch / 2) / (ch / 2)) < 1  # never exactly on an edge: tiles meet with no gap or overlap
    for arr in arrs:
        arr[:, :, 3] = np.where(inside, 255, 0)
        arr[~inside] = 0
    if prof.style == "pixel":
        arrs, _ = quantise(arrs, prof.colors)
    os.makedirs(os.path.join(out, "preview"), exist_ok=True)
    pos, size = layout(1, [n], cell)
    write_png(os.path.join(out, name + ".png"), pack({(0, i): a for i, a in enumerate(arrs)}, pos, size, cell))
    # seams: colour jumps between neighbouring pixels of different tiles, against those inside one tile
    canvas, ids = laydown(arrs, 8, 14)
    rgb = canvas[:, :, :3].astype(int)
    same, cross = [], []
    for d, i in ((np.abs(np.diff(rgb, axis=1)).sum(-1), (ids[:, :-1], ids[:, 1:])),
                 (np.abs(np.diff(rgb, axis=0)).sum(-1), (ids[:-1], ids[1:]))):
        both = (i[0] >= 0) & (i[1] >= 0)
        same.append(d[both & (i[0] == i[1])])
        cross.append(d[both & (i[0] != i[1])])
    same, cross = np.concatenate(same), np.concatenate(cross)
    say(f"tile seams: mean colour step {same.mean():.1f} inside a tile, {cross.mean():.1f} across tile edges"
        + (f" (a random mix of {n} variants)" if n > 1 else ""))
    if cross.mean() > 2 * same.mean() + 4:
        warns.append(f"tile: pixels across tile edges differ {cross.mean():.1f} on average against {same.mean():.1f} inside a tile: "
                     "the tile shows seams (use iso.periodic_noise, or iso.variant_noise for variants, for anything that varies across the ground)")
    canvas = canvas[ch // 2:-(ch // 2), cw // 2:-(cw // 2)]  # the part where every pixel has a tile
    view = np.zeros((canvas.shape[0] + 24, canvas.shape[1] + 16, 3), np.float32) + 0.15
    blend(view, canvas, 8, 20)
    text_at(view, "TILE LAID OUT AT 1X, THEN 2X" if n == 1 else f"{n} VARIANTS IN A RANDOM MIX AT 1X, THEN 2X", 8, 6, 1, (1, 1, 1))
    big = np.zeros((canvas.shape[0] * 2 + 16, canvas.shape[1] * 2 + 16, 3), np.float32) + 0.15
    blend(big, up(canvas, 2), 8, 8)
    pad = np.zeros((view.shape[0], big.shape[1] - view.shape[1], 3), np.float32) + 0.15
    write_png(os.path.join(out, "preview", "tile.png"),
              to_rgba(np.concatenate([np.concatenate([view, pad], axis=1), big], axis=0)))
    frames, names = {}, [f"tile/{i}" for i in range(n)] if n > 1 else ["tile"]
    for i, fname in enumerate(names):
        x, y = pos[(0, i)]
        frames[fname] = {"frame": {"x": x, "y": y, "w": cw, "h": ch}, "rotated": False, "trimmed": False,
                         "spriteSourceSize": {"x": 0, "y": 0, "w": cw, "h": ch}, "sourceSize": {"w": cw, "h": ch},
                         "anchor": {"x": 0.5, "y": 0.5}}
    meta = {"app": "blender-craft", "version": "1", "image": name + ".png", "format": "RGBA8888",
            "size": {"w": size[0], "h": size[1]}, "scale": "1",
            "craft": {"kind": "tile", "tile_px": prof.tile_px, "tile_m": prof.tile_m, "px_per_m": round(prof.px_per_m, 4),
                      "style": prof.style, "variants": n, "profile": prof.to_dict()}}
    dump_json(os.path.join(out, name + ".json"), {"frames": frames, "animations": {"tile": names} if n > 1 else {}, "meta": meta})
    say(f"{name}: {n} tile(s) {cw}x{ch}, render {render_s:.1f}s, total {time.time() - T0:.1f}s")
    return {"files": [name + ".png", name + ".json", "preview/tile.png"], "gifs": []}


def main():
    prof = iso.Profile.from_dict(spec.get("profile") or {})
    out = spec["out"]
    name = spec["name"]
    craft.load.source(spec)
    sc = bpy.context.scene
    marked = sc.get("sprite_kind")
    kind = "tile" if spec.get("tile") else marked or "unit"
    full = prof.facings  # the game's facings: a quick run of one unit renders fewer, in the same cell
    nf = spec.get("facings") or (1 if kind in ("building", "prop", "tile") else full)
    if kind == "unit" and nf == 1:
        rigged = any(o.type == "ARMATURE" for o in bpy.data.objects)
        if full > 1 and (marked == "unit" or rigged):  # a quick run of a unit: still a unit, one facing of its sheet
            notes.append("--facings 1 on a unit: renders its first facing (S) in the cell and ground point of the full sheet"
                         + ("" if marked else " (it has an armature; iso.mark('building') or iso.mark('prop') makes it a static piece)"))
        else:
            kind = "prop"
    if kind in ("building", "prop") and nf != 1:
        warns.append(f"the script marked this a {kind} but --facings {nf} turns it: rendering it as a unit")
        kind = "unit"
    UNIT[0] = kind == "unit"
    all_clips = [a for a in bpy.data.actions if anim_util.fcurves_of(a) and (a.users or a.use_fake_user)]
    narrowed = kind == "unit" and (nf < full or bool(spec.get("clips")) and len(spec["clips"]) < len(all_clips))
    if narrowed:  # a quick run must not overwrite the full sheets beside it
        out = os.path.join(out, "quick")
        spec["out_label"] = (spec.get("out_label") or out).rstrip("/\\") + "/quick"
        notes.append(f"narrowed run (--facings {nf}" + (f", --clips {','.join(spec['clips'])}" if spec.get("clips") else "")
                     + f"): written to {spec['out_label']}, so the full sheets in its parent folder stay. Run without them for the real output")
    os.makedirs(os.path.join(out, "preview"), exist_ok=True)
    SUB[0] = "quick" if narrowed else ""
    prof.facings = full if kind == "unit" and nf == 1 else nf
    mirror = bool(spec.get("mirror")) and nf > 1
    if spec.get("mirror") and nf == 1:
        notes.append("--mirror ignored: one facing")
    names = ["S"] if kind == "unit" and nf == 1 else iso.facing_names(prof, nf)
    say(f"scale {prof.px_per_m:.1f} px/m ({prof.px_per_m_up:.1f} up): a 1.8 m person is {1.8 * prof.px_per_m_up:.0f} px tall, "
        f"a tile {prof.tile_px}x{prof.tile_h:g} px")
    turn = tidy_scene(prof)
    if kind == "tile":
        info = tile_main(prof, out, name)
        return finish(info, kind, name, out)
    if mirror:
        warns.append("--mirror flips 5 facings into 8: it only suits symmetric models (a rifle in the right hand ends up "
                     "in the left); the light is made symmetric so the flip is exact, and shadows are rendered, not flipped")
        if not iso.symmetric_sun(prof):  # a flipped sprite is only lit right under a light that is the same flipped
            asked = prof.sun["azimuth"]
            prof.sun = {**prof.sun, "azimuth": 0.0}
            notes.append(f"--mirror overrides the profile's sun azimuth {asked:g} with 0 (straight up-screen): a light that is not "
                         "symmetric about the screen's vertical axis would light the flipped facings from the wrong side. Set "
                         '"sun": {"azimuth": 0} in the profile to light every asset of the game the same way')
        say(f"mirror: light symmetric about the screen's vertical axis (sun azimuth {prof.sun['azimuth']:g}, a rim each side)")
    clips, left_out = plan_clips(kind, prof)
    picks = parse_zoom(spec.get("zoom"), clips, names)
    others = [a for a in (load_asset(p, prof) for p in spec.get("with") or []) if a]
    pts = analyse(clips + left_out, prof, lambda o: False)  # a narrowed run still fits the cell to every clip
    turns = [iso.facing_angle(prof, k, nf, UNIT[0]) for k in range(nf)]
    if kind == "unit" and nf == 1:  # a quick run keeps the cell and ground point of the full sheet
        turns = [iso.facing_angle(prof, k, full) for k in range(full)]
    cell, anchor = iso.cell_for(pts, prof, turns=turns, symmetric=kind == "unit")
    footprint = footprint_of(pts, prof, sc.get("sprite_footprint")) if kind == "building" else None
    if footprint:
        over_m = [(float(pts[:, i].max() - pts[:, i].min()) - footprint[i] * prof.tile_m) for i in (0, 1)]
        if max(over_m) > 0.5 * prof.tile_m:
            warns.append(f"the model is {max(over_m):.2f} m wider than its {footprint[0]}x{footprint[1]} tile footprint")
    cw, ch = cell
    say(f"{kind} '{name}': {nf} facing(s){' (5 rendered + mirrored)' if mirror else ''}, cell {cw}x{ch}, ground point {anchor}")
    for c in clips:
        if c["action"] is not None:
            say(f"clip {c['name']}: {len(c['frames'])} frames @ {c['fps']:g} fps{', loop' if c['loop'] else ''}"
                f"{', moves' if c['moves'] else ''}, samples source frames {fmt_frames(c['frames'])}"
                f" (frames: {c['where']['frames']}, fps: {c['where']['fps']}); keyed on {fmt_frames(c['keys'])}")
    pixel = prof.style == "pixel"  # one shared palette
    look = iso.paint_settings(prof)  # None: the style is "rendered"
    with_team = has_team()
    TEAM_PARTS[:] = find_team_parts()
    if with_team:
        check_team_material()
    tmp = tempfile.mkdtemp(prefix="craft-sprites-")
    objs = [o for o in bpy.data.objects if o.type in GEOM and o is not None]
    ground = setup_render(prof, cell, anchor, tmp)
    sc = bpy.context.scene
    ids = list(range(nf // 2 + 1)) if mirror else list(range(nf))
    total = sum(len(c["frames"]) for c in clips)
    passes, times = {}, {"setup": time.time() - T0}
    try:
        t = time.time()
        ground.visible_camera = False  # the colour pass is the model alone; the ground only bounces light
        if look:
            sizes = paint.assign_ids(objs)
            paint.add_aovs()
            with paint.ingredients(prof, look):
                painted = run_pass("paint", clips, turn, prof, nf, ids, tmp, ext="exr",
                                   render=lambda path: paint.render_frame(path, prof, look, sizes, cell))
            passes["color"], passes["mask"] = ({k: v[i] for k, v in painted.items()} for i in (0, 1))
        else:
            with paint.turned_key(prof):  # lit like the painted styles, the shadow below still falls from the sun
                passes["color"] = run_pass("color", clips, turn, prof, nf, ids, tmp)
        times["paint" if look else "colour"] = time.time() - t
        t = time.time()
        ground.visible_camera = True
        sc.cycles.samples = 16
        for o in objs:
            if o is not ground:
                o.visible_camera = False  # hidden from the camera, still casting the shadow
        ground.is_shadow_catcher = True
        passes["shadow"] = run_pass("shadow", clips, turn, prof, nf, list(range(nf)), tmp)
        times["shadow"] = time.time() - t
        for o in objs:
            o.visible_camera = True
        ground.visible_camera = False
        if not look:  # the painted styles read the team mask and the ids from their own render
            t = time.time()
            sc.view_settings.view_transform, sc.view_settings.look, sc.view_settings.exposure = "Raw", "None", 0.0
            sc.cycles.samples = MASK_SAMPLES
            sc.cycles.use_denoising = False
            swap_for_mask(objs)
            passes["mask"] = run_pass("mask", clips, turn, prof, nf, ids, tmp)
            times["mask"] = time.time() - t
            if prof.outline["on"]:
                t = time.time()
                sc.render.resolution_percentage = 100 * INK_SS
                sc.cycles.samples = 1
                sc.cycles.filter_width = 0.01  # one sample a pixel: parts meet in a hard edge, no blended colours
                swap_for_ids(objs)
                passes["ink"] = run_pass("ink", clips, turn, prof, nf, ids, tmp)
                times["ink"] = time.time() - t
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    t = time.time()
    colour, shadow, team, sil, raw, pal = assemble(prof, clips, nf, ids, mirror, passes, cell, pixel, bool(look and look['snap']))
    mirrored = {k for k in range(nf) if mirror and k not in ids}
    strips = [(ci, k) for ci in range(len(clips)) for k in range(nf)]
    lengths = [len(clips[ci]["frames"]) for ci, k in strips]
    pos, size = layout(len(strips), lengths, cell)

    def sheet_of(frames):
        return pack({(s, i): frames[(ci, i, k)] for s, (ci, k) in enumerate(strips) for i in range(lengths[s])}, pos, size, cell)

    os.makedirs(out, exist_ok=True)
    files = [name + ".png"]
    write_png(os.path.join(out, name + ".png"), sheet_of(colour))
    if with_team:
        write_png(os.path.join(out, name + ".team.png"), sheet_of(team))
        files.append(name + ".team.png")
    if prof.shadow == "separate":
        write_png(os.path.join(out, name + ".shadow.png"), sheet_of(shadow))
        files.append(name + ".shadow.png")
    stride = run_checks(prof, clips, nf, names, raw, sil, with_team, cell, anchor)
    frames_json, animations = {}, {}
    ax, ay = anchor
    for s, (ci, k) in enumerate(strips):
        clip = clips[ci]
        labels = []
        for i in range(lengths[s]):
            fname = f"{clip['name']}/{i}" if kind != "unit" else f"{clip['name']}/{names[k]}/{i}"
            x, y = pos[(s, i)]
            frames_json[fname] = {"frame": {"x": x, "y": y, "w": cw, "h": ch}, "rotated": False, "trimmed": False,
                                  "spriteSourceSize": {"x": 0, "y": 0, "w": cw, "h": ch}, "sourceSize": {"w": cw, "h": ch},
                                  "anchor": {"x": round(ax / cw, 5), "y": round(ay / ch, 5)}}
            labels.append(fname)
        animations[clip["name"] if kind != "unit" else f"{clip['name']}/{names[k]}"] = labels
    meta_clips = {}
    for c in clips:
        meta_clips[c["name"]] = {"frames": len(c["frames"]), "fps": c["fps"], "loop": c["loop"],
                                 "source_frames": c["frames"], "standing": c["standing"], "moves": c["moves"]}
        if c["name"] in stride:
            meta_clips[c["name"]]["speed_m_s"] = round(stride[c["name"]], 3)
            meta_clips[c["name"]]["speed_tiles_s"] = round(stride[c["name"]] / prof.tile_m, 3)
    craft_meta = {"id": name, "kind": kind, "facings": names, "mirrored": [names[k] for k in sorted(mirrored)],
                  "tile_px": prof.tile_px, "tile_m": prof.tile_m, "px_per_m": round(prof.px_per_m, 4),
                  "px_per_m_up": round(prof.px_per_m_up, 4), "elevation": prof.elevation,
                  "cell": {"w": cw, "h": ch}, "anchor_px": {"x": ax, "y": ay}, "clips": meta_clips,
                  "shadow": prof.shadow, "style": prof.style,
                  "files": {"team": name + ".team.png" if with_team else None,
                            "shadow": name + ".shadow.png" if prof.shadow == "separate" else None},
                  "profile": prof.to_dict()}
    if footprint:
        craft_meta["footprint_tiles"] = footprint
        craft_meta["footprint_px"] = {"w": round(prof.tile_px * (footprint[0] + footprint[1]) / 2),
                                      "h": round(prof.tile_h * (footprint[0] + footprint[1]) / 2)}
    meta = {"app": "blender-craft", "version": "1", "image": name + ".png", "format": "RGBA8888",
            "size": {"w": size[0], "h": size[1]}, "scale": "1", "craft": craft_meta}
    dump_json(os.path.join(out, name + ".json"), {"frames": frames_json, "animations": animations, "meta": meta})
    files.append(name + ".json")
    # previews: the agent's (stills) and the person's (rings for the gifs)
    pv = os.path.join(out, "preview")
    sheet_colour = colour
    if prof.shadow == "separate":  # the previews show what the game draws: the sprite over its shadow
        colour = {k: over(v, shadow[k]) for k, v in colour.items()}
    gifs = []
    for ci, clip in enumerate(clips):
        write_png(os.path.join(pv, f"clip-{clip['name']}.png"), clip_sheet(prof, clip, ci, nf, names, colour, cell, anchor, mirrored))
        files.append(f"preview/clip-{clip['name']}.png")
        if nf > 1 and len(clip["frames"]) > 1:
            d = os.path.join(pv, f".frames-{clip['name']}")
            ring_frames(prof, clip, ci, nf, colour, anchor, cell, d)
            gifs.append({"clip": clip["name"], "frames": d, "fps": clip["fps"], "gif": os.path.join(pv, clip["name"] + ".gif")})
    ci = next((i for i, c in enumerate(clips) if c["standing"]), 0)
    extra = []
    slot = prof.tile_px if kind == "unit" else max(prof.tile_px, cell[0])
    if with_team:
        extra.append(("team colours: sheet times colour where the mask is red",
                      team_row(prof, sheet_colour, team, shadow, ci, nf, anchor, cell, slot)))
    else:
        notes.append("no material named Team, so no team-colour row in game.png")
    if others:
        own = {"meta": craft_meta, "cell": lambda k: (sheet_colour[(ci, 0, k)], team[(ci, 0, k)] if with_team else None,
                                                       shadow[(ci, 0, k)] if prof.shadow == "separate" else None)}
        things = scene_things(prof, own, others)
        who = " + ".join([name] + [a["meta"]["id"] for a in others])
        extra.append((f"scene: {who}, shadows first then sprites by ground y; teams cycle red, blue, yellow",
                      scene_view(prof, things)))
    write_png(os.path.join(pv, "game.png"), game_view(prof, kind, clips, nf, names, colour, cell, anchor, footprint, extra))
    files.append("preview/game.png")
    if picks:
        write_png(os.path.join(pv, "zoom.png"), zoom_view(prof, picks, clips, nf, names, colour, sil, anchor))
        files.append("preview/zoom.png")
    times["pack and previews"] = time.time() - t
    say("timings: " + ", ".join(f"{k} {v:.1f}s" for k, v in times.items()) + f"; {total * nf} frames, total {time.time() - T0:.1f}s")
    return finish({"files": files, "gifs": gifs}, kind, name, out)


def finish(info, kind, name, out):
    lines = [f"sprites: {name} ({kind}) -> {spec.get('out_label') or out}"]
    for title, items in (("ERRORS", errors), ("warnings", warns), ("notes", notes)):
        if items:
            lines.append(f"{title} ({len(items)}):")
            lines += [f"  - {m}" for m in items]
    if not errors and not warns:
        lines.append("no errors or warnings")
    print("\n".join(lines), flush=True)
    with open(spec["report"], "w") as f:
        json.dump({"errors": errors, "warnings": warns, "notes": notes, "files": info["files"], "gifs": info["gifs"],
                   "sub": SUB[0],
                   "text": "\n".join(lines)}, f, indent=1)


main()
