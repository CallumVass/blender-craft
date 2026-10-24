"""Isometric game sprites: one profile fixes the projection, scale, light and look for a whole game.

Pre-rendered 2D art (Commandos, Age of Empires 2, Rise of Nations) looks "out of sync" when units and
buildings are rendered with different cameras, scales or lights. So everything here comes from a
`Profile`, loaded from the game's `sprites.json` (every field optional), and every sprite rendered with the
same profile matches. `blender-craft sprites` does the rendering; the helpers below are what it, and a
build script that needs the game's scale (a 2x2-tile house), call. Stdlib only at import, so the CLI loads
profiles too.

Projection. An orthographic camera at azimuth 45, `elevation` 30 above the ground: a square tile becomes a
diamond twice as wide as it is high (the height is width * sin(elevation)), and screen x is
(x + y) / sqrt(2), up is (y - x) / sqrt(2) * sin(el) + z * cos(el). The model, not the camera, turns for each
facing, so the light stays put on screen: the sun comes from the same side of the picture in every sprite.

Scale. `tile_px` is the diamond's width and `tile_m` the metres a tile's side spans, so the camera sees
px_per_m = tile_px / (tile_m * sqrt 2) pixels per metre (30.2 at the defaults) and a vertical metre is
cos(30) of that, 26.1 px. A 1.8 m person is then 47 px tall, 0.73 of a tile's width: the 45-50 px a
classic 64 px-tile RTS unit has, big enough to read a face, a weapon and a team colour, small enough to
mass in dozens. A tile of 1.5 m makes a 2x2-tile house 3 m wide (a cottage; model it taller and chunkier
rather than bigger) and a soldier two thirds of a tile across with his rifle. Change `tile_m` and everything
rescales together; exaggerating units over buildings is done in the model (a head a fifth of the height, a
rifle 1.3x), not here, so one rule holds for every asset.

Facings. Index 0 faces the viewer (the model's front, -Y, points at the camera), then clockwise on screen: S,
SW, W, NW, N, NE, E, SE. A building or prop (`facings` 1) is not turned: its axes lie on the tile grid, its
-Y front on the lower-left face and its +X side on the lower-right.
"""

import math
from dataclasses import asdict, dataclass, field, fields

NAMES = {
    1: ["front"],
    4: ["S", "W", "N", "E"],
    8: ["S", "SW", "W", "NW", "N", "NE", "E", "SE"],
    16: ["S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW", "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE"],
}
# The paint stage (blender/paint.py) repaints a render from its passes the way an artist would. These are its
# knobs and defaults; a style preset below changes some, and the profile's `paint` changes any.
PAINT = {
    "ss": 2,  # paint at this many times the cell's size, then average down: 1 is crisp pixels
    "bands": 3,  # tones per material, 2-4: shadow, (mid,) light
    "cuts": None,  # lit amount (0..1) where each tone starts: a list of bands - 1 numbers, None for the defaults
    "soft": 0.0,  # width of the step between tones in lit amount: 0 is a crisp edge, 0.15 a painted one
    "flat": 0.75,  # pull each part's colour toward its own average: 0 keeps the render's noise, 1 is one flat colour
    "turn": -45.0,  # degrees the painted light is turned from the sun: the left face then catches light too
    "raise": -15.0,  # degrees its elevation is changed: lower lights the camera-facing faces more
    "gain": 1.2,  # brightness of all tones (the lit render has exposure and a punchy look; this stands in for them)
    "cast": 3.0,  # angle of the light casting the shadows on the model itself: small is a hard edge
    "blur": 1,  # px the model's own cast shadows are rounded by: small specks of shadow vanish
    "ambient": 0.12,  # sky light in the shade: up-facing shade is lighter than down-facing
    # the tone ramps, per step: hue turns toward `hue` by at most `shift` degrees (greys take it whole), value and
    # saturation are scaled: shade goes cooler, darker, richer, light warmer, brighter, paler
    "shadow": {"hue": 255, "shift": 24, "value": 0.58, "sat": 1.12},
    "light": {"hue": 50, "shift": 16, "value": 1.12, "sat": 0.85},
    # sel-out lines: sel 1 is the colour of the part darkened (0 is the flat outline colour), dark the value kept,
    # sat the saturation boost, heavy the extra px on the side away from the light, lit how much of the line
    # stays on the lit edge, inner how strong the lines between parts are, folds the lines on sharp creases
    "lines": {"sel": 1.0, "dark": 0.36, "sat": 1.35, "heavy": 1.0, "lit": 0.5, "inner": 0.8, "folds": 0.0},
    "ground": 0.5,  # ground tiles: how far apart their tones are, as a share of a unit's
    "floor": 0.07,  # the darkest value: nothing is pure black
    "rim": 0.6,  # a bright pixel along the silhouette toward the light
    "spec": 0.7,  # strength of the specular dots, and the glossy light they need
    "spec_cut": 0.3,
    # grain at the band edges, on the surface (never swims): ragged moves the edges, tone varies the colour a
    # little, size is px, stroke how long brush strokes run along a part; mode brush or dither
    "grain": {"ragged": 0.04, "tone": 0.03, "size": 3.0, "stroke": 2.0, "mode": "brush"},
    "snap": 1,  # 1: each pixel is one painted tone, bands and lines stay crisp; 0: pixels average what is in them
    "edge": 2.5,  # alpha crispness: 1 keeps the supersampled anti-aliasing, higher cuts it to a pixel
}
STYLES = {  # preset -> overrides of PAINT; "rendered" is not painted at all: the lit, denoised render
    "rendered": None,
    "painted": {},
    "pixel": {"ss": 1, "flat": 1.0, "ambient": 0.1, "soft": 0.0, "spec": 1.0, "rim": 0.8,
              "grain": {"ragged": 0.1, "tone": 0.0, "size": 2.0, "mode": "dither"}},
    "gouache": {"bands": 4, "snap": 1, "flat": 0.5, "ambient": 0.16, "rim": 0.4, "spec": 0.5, "gain": 1.15,
                "shadow": {"hue": 270, "shift": 38, "value": 0.6, "sat": 1.25}, "light": {"hue": 48, "shift": 24, "value": 1.1, "sat": 1.0},
                "lines": {"sel": 1.0, "dark": 0.5, "sat": 1.2, "heavy": 0.0, "lit": 0.1, "inner": 0.45, "folds": 0.0},
                "grain": {"ragged": 0.16, "tone": 0.13, "size": 3.0, "stroke": 3.0, "mode": "brush"}},
}
AZIMUTH = 45.0  # camera azimuth (as in scene.orbit_point): the camera stands at +X, -Y, looking at the origin
SNAP = 8  # cells and anchors are multiples of this many px


@dataclass
class Profile:
    """What every sprite of a game shares. Nested fields merge with their defaults, so a `sprites.json` of
    {"tile_px": 96, "sun": {"azimuth": 45}} changes just those."""

    tile_px: int = 64  # width of a tile's diamond on screen
    tile_m: float = 1.5  # metres along one side of a tile
    elevation: float = 30.0  # camera angle above the ground; 30 gives exact 2:1 diamonds
    facings: int = 8  # directions a unit turns through: 1, 4, 8 or 16
    # Where the sun is in the picture: azimuth clockwise from screen-up (0 up, 90 right, 180 down, 315 upper
    # left), elevation above the ground. Shadows fall away from it.
    sun: dict = field(default_factory=lambda: {"azimuth": 315.0, "elevation": 55.0})
    look: dict = field(default_factory=lambda: {"look": "AgX - Punchy", "exposure": 0.5})
    # Ink: lines between parts and round the silhouette. thickness in whole px; inner False keeps only the
    # outer outline (small pixel-art sprites, where inner lines fill thin limbs).
    outline: dict = field(default_factory=lambda: {"on": True, "thickness": 1.0, "color": "#1a0f08", "inner": True})
    # "rendered": the lit, denoised render with ink; "painted", "pixel", "gouache": repainted in flat hue-shifted tones
    # with coloured lines (see PAINT). `paint` changes single knobs of the style's preset: {"bands": 2}.
    style: str = "rendered"
    shadow: str = "baked"  # "baked" into the colour sheet, or "separate" in <id>.shadow.png
    shadow_opacity: float = 0.5  # how dark the shadow is where it falls (black at this alpha), baked or separate
    paint: dict = field(default_factory=dict)
    colors: int = 24  # palette size of the pixel style
    variants: int = 1  # ground tiles rendered per `--tile` (a sheet of seamless variants); `--variants N` beats this
    # Per clip name, overrides of the name-based defaults: {"shoot": {"frames": "keys", "fps": 12, "loop": false,
    # "moves": false}}. A script's `iso.clip(...)` beats these, and the command line beats both.
    clips: dict = field(default_factory=dict)

    @property
    def px_per_m(self):
        """Camera-plane pixels per metre: what the orthographic camera's scale is."""
        return self.tile_px / (self.tile_m * math.sqrt(2))

    @property
    def px_per_m_up(self):
        """Screen pixels per metre of height."""
        return self.px_per_m * math.cos(math.radians(self.elevation))

    @property
    def tile_h(self):
        """Height of a tile's diamond on screen."""
        return self.tile_px * math.sin(math.radians(self.elevation))

    @classmethod
    def from_dict(cls, data):
        known = {f.name: f for f in fields(cls)}
        bad = sorted(set(data) - set(known))
        if bad:
            raise ValueError(f"unknown profile field(s) {', '.join(bad)}; known: {', '.join(known)}")
        p = cls()
        for key, value in data.items():
            if key == "clips":  # {clip name: settings}: the names are the script's, not a fixed set
                setattr(p, key, dict(value))
                continue
            if key == "paint":  # nested knobs: checked against PAINT
                merge_paint(PAINT, value, "paint")
                setattr(p, key, value)
                continue
            if isinstance(getattr(p, key), dict):
                extra = sorted(set(value) - set(getattr(p, key)))
                if extra:
                    raise ValueError(f"unknown {key} field(s) {', '.join(extra)}; known: {', '.join(getattr(p, key))}")
                value = {**getattr(p, key), **value}
            setattr(p, key, value)
        p.check()
        return p

    def check(self):
        if self.facings not in NAMES:
            raise ValueError(f"facings must be one of {sorted(NAMES)}, not {self.facings}")
        if self.style not in STYLES:
            raise ValueError(f"style must be one of {', '.join(STYLES)}, not {self.style!r}")
        paint_settings(self)
        if self.shadow not in ("baked", "separate"):
            raise ValueError(f'shadow must be "baked" or "separate", not {self.shadow!r}')
        if isinstance(self.variants, bool) or not isinstance(self.variants, int) or not 1 <= self.variants <= 64:
            raise ValueError(f"variants must be a whole number from 1 to 64, not {self.variants!r}")
        if self.tile_px < 8 or self.tile_px % 2:
            raise ValueError("tile_px must be an even number of at least 8")
        if self.tile_m <= 0 or not 10 <= self.elevation <= 80 or not 5 <= self.sun["elevation"] <= 89:
            raise ValueError("tile_m must be above 0, elevation 10-80 and sun elevation 5-89")
        for name, settings in self.clips.items():
            check_clip(name, settings)

    def to_dict(self):
        return asdict(self)


def merge_paint(base, over, path):
    """`base` with the knobs of `over` laid on it (nested one level); a typo is a ValueError."""
    if not isinstance(over, dict):
        raise ValueError(f"{path} must be an object")
    bad = sorted(set(over) - set(base))
    if bad:
        raise ValueError(f"unknown {path} knob(s) {', '.join(bad)}; known: {', '.join(base)}")
    out = dict(base)
    for k, v in over.items():
        out[k] = merge_paint(base[k], v, f"{path}.{k}") if isinstance(base[k], dict) else v
    return out


def paint_settings(profile):
    """The paint stage's knobs for a profile: PAINT, then its style's preset, then its own `paint`, plus `ink`
    (the outline colour). None for the "rendered" style, which is not painted."""
    preset = STYLES[profile.style]
    if preset is None:
        return None
    look = merge_paint(merge_paint(PAINT, preset, f"style {profile.style}"), profile.paint, "paint")
    if look["ss"] not in (1, 2, 3, 4) or look["bands"] not in (2, 3, 4):
        raise ValueError("paint.ss must be 1-4 and paint.bands 2-4")
    if look["cuts"] is not None and len(look["cuts"]) != look["bands"] - 1:
        raise ValueError(f"paint.cuts needs {look['bands'] - 1} numbers for {look['bands']} bands")
    if look["grain"]["mode"] not in ("brush", "dither"):
        raise ValueError('paint.grain.mode must be "brush" or "dither"')
    look["ink"] = profile.outline["color"]
    return look


def load(path):
    """A Profile from a JSON file."""
    import json
    with open(path) as f:
        return Profile.from_dict(json.load(f))


def profile():
    """The profile of the running `blender-craft sprites` command (defaults under `run` and `look`), so a
    build script can size things in the game's tiles: `iso.profile().tile_m * 2` is a 2x2 house's side."""
    import craft
    return Profile.from_dict(craft.spec.get("profile") or {})


CLIP_FIELDS = ("frames", "fps", "loop", "moves")


def check_clip(name, settings):
    """Raise ValueError when a clip's settings (a profile's `clips` entry, or iso.clip's) are wrong."""
    if not isinstance(settings, dict):
        raise ValueError(f"clips.{name} must be an object with {', '.join(CLIP_FIELDS)}")
    bad = sorted(set(settings) - set(CLIP_FIELDS))
    if bad:
        raise ValueError(f"unknown clip field(s) {', '.join(bad)} for {name}; known: {', '.join(CLIP_FIELDS)}")
    frames = settings.get("frames")
    if frames is not None and frames != "keys" and not (isinstance(frames, int) and not isinstance(frames, bool) and frames >= 1):
        raise ValueError(f'clip {name}: frames must be a whole number of 1 or more, or "keys", not {frames!r}')
    fps = settings.get("fps")
    if fps is not None and (isinstance(fps, bool) or not isinstance(fps, (int, float)) or fps <= 0):
        raise ValueError(f"clip {name}: fps must be above 0, not {fps!r}")
    for flag in ("loop", "moves"):
        if settings.get(flag) is not None and not isinstance(settings[flag], bool):
            raise ValueError(f"clip {name}: {flag} must be true or false, not {settings[flag]!r}")


def clip(action, frames=None, fps=None, loop=None, moves=None):
    """How `blender-craft sprites` renders a clip, set in the build script so it travels with the clip.
    `action` is the Action or its name (call it before or after `anim.bake_clips`: the setting is kept).
    `frames`: how many sprite frames, spread evenly over the clip, or "keys" to render exactly the clip's
    keyed frames (a shoot whose poses sit on 1, 6, 11, ... would otherwise be sampled between them);
    `fps`: playback rate; `loop`: wraps (default: the clip is cyclic); `moves`: the character travels in
    this clip (walk, run...), so a planted foot must stand still at the matching game speed. Unset fields
    keep the name-based defaults (idle 4 @ 4, walk 8 @ 10 ...). The command line beats the script, the
    script beats the profile's `clips`, which beats the defaults. Stored as the action's "sprite" property."""
    import bpy
    act = bpy.data.actions.get(action) if isinstance(action, str) else action
    if act is None:
        raise ValueError(f"no action named {action!r}; the file has: {', '.join(sorted(a.name for a in bpy.data.actions)) or 'none'}")
    given = {k: v for k, v in (("frames", frames), ("fps", fps), ("loop", loop), ("moves", moves)) if v is not None}
    check_clip(act.name, given)
    act["sprite"] = {**(act["sprite"].to_dict() if "sprite" in act else {}), **given}
    return act


def mark(kind, footprint=None):
    """Say what the scene is: "unit" (turns through the facings), "building" or "prop" (one picture, axes on
    the tile grid; `footprint` is its (width in X, depth in Y) in tiles, centred on the origin) or "tile".
    `blender-craft sprites --facings 1` or `--tile` say the same from the command line."""
    import bpy
    sc = bpy.context.scene
    sc["sprite_kind"] = kind
    if footprint is not None:
        sc["sprite_footprint"] = [int(footprint[0]), int(footprint[1])]


# ---------------------------------------------------------------- facings, projection


def facing_names(profile, n=None):
    return NAMES[n or profile.facings]


def facing_angle(profile, i, n=None):
    """Degrees to turn the model about +Z for facing `i` (0 = toward the viewer, then clockwise on screen).
    One facing is not turned at all: a building's axes stay on the tile grid."""
    n = n or profile.facings
    return 0.0 if n == 1 else 45.0 - 360.0 / n * i


def mirror_of(i, n):
    """The facing that is facing `i` seen in a vertical mirror (SW <-> SE), or `i` itself for S and N."""
    return (n - i) % n


def project(profile, point):
    """(x, y) pixels, x right and y down, from the ground point, of a world point in metres."""
    x, y, z = point
    return _project_many(profile, x, y, z)


def to_light(profile):
    """Unit vector from the ground toward the sun."""
    a, e = math.radians(profile.sun["azimuth"]), math.radians(profile.sun["elevation"])
    r, u = math.sin(a), math.cos(a)  # on screen: right, up
    return (math.cos(e) * (r - u) * math.sqrt(0.5), math.cos(e) * (r + u) * math.sqrt(0.5), math.sin(e))


def corners(objects):
    """World bounding-box corners (N x 3 numpy) of the evaluated, rendering geometry among `objects`."""
    import bpy
    import numpy as np
    from mathutils import Vector
    dg = bpy.context.evaluated_depsgraph_get()
    out = []
    for o in objects:
        if o.type not in ("MESH", "CURVE", "SURFACE", "META", "FONT") or o.hide_render:
            continue
        ev = o.evaluated_get(dg)
        out += [tuple(ev.matrix_world @ Vector(c)) for c in ev.bound_box]
    return np.array(out, np.float64).reshape(-1, 3)


def cell_for(things, profile, turns=(0.0,), pad=None, symmetric=False):
    """((width, height), (anchor x, anchor y)) of a cell that holds `things` and the shadow they throw, from
    their projected extent, snapped up to 8 px. `things` is a list of objects (their bounding boxes) or an
    N x 3 array of world points in metres; `turns` are the angles (degrees about +Z) the model is shown at,
    so a unit that turns all round fits at every one. `pad` px are kept clear on every side (default: a
    sixteenth of a tile's width plus the ink). `symmetric` centres the anchor
    horizontally, which mirrored facings need. The anchor is the pixel corner the origin lands on."""
    import numpy as np
    pts = np.asarray(things, np.float64).reshape(-1, 3) if hasattr(things, "shape") else corners(things)
    if pad is None:
        pad = max(4, round(profile.tile_px / 16)) + (math.ceil(profile.outline["thickness"]) if profile.outline["on"] else 0)
    lx, ly, lz = to_light(profile)
    reach = np.array([lx, ly]) / lz  # ground distance the shadow of a point 1 m up is displaced, away from the sun
    lo = np.array([np.inf, np.inf])
    hi = -lo
    for t in turns:
        c, s = math.cos(math.radians(t)), math.sin(math.radians(t))
        x, y, z = pts[:, 0] * c - pts[:, 1] * s, pts[:, 0] * s + pts[:, 1] * c, np.maximum(pts[:, 2], 0)
        for px, py, pz in ((x, y, z), (x - reach[0] * z, y - reach[1] * z, 0 * z)):
            sx, sy = _project_many(profile, px, py, pz)
            lo = np.minimum(lo, [sx.min(), sy.min()])
            hi = np.maximum(hi, [sx.max(), sy.max()])
    lo, hi = lo - pad, hi + pad
    ay = math.ceil(-lo[1] / SNAP) * SNAP
    ch = ay + math.ceil(hi[1] / SNAP) * SNAP
    if symmetric:
        ax = math.ceil(max(-lo[0], hi[0]) / SNAP) * SNAP
        return (2 * ax, ch), (ax, ay)
    ax = math.ceil(-lo[0] / SNAP) * SNAP
    return (ax + math.ceil(hi[0] / SNAP) * SNAP, ch), (ax, ay)


def _project_many(profile, x, y, z):
    k, el = profile.px_per_m, math.radians(profile.elevation)
    return (x + y) * math.sqrt(0.5) * k, -((y - x) * math.sqrt(0.5) * math.sin(el) + z * math.cos(el)) * k


# ---------------------------------------------------------------- camera and lights


def camera(profile, cell, anchor):
    """The orthographic camera: the world origin lands on pixel corner `anchor` of a `cell` px image, and a
    metre always spans the same pixels. Made the scene camera."""
    import bpy
    from craft import scene
    old = bpy.data.objects.get("IsoCam")
    if old is not None:
        bpy.data.objects.remove(old)
    cw, ch = cell
    ax, ay = anchor
    data = bpy.data.cameras.new("IsoCam")
    data.type = "ORTHO"
    data.sensor_fit = "HORIZONTAL"
    data.ortho_scale = cw / profile.px_per_m  # metres across the frame
    data.clip_start, data.clip_end = 1.0, 400.0
    data.shift_x = (cw / 2 - ax) / cw  # shifts are in frame widths
    data.shift_y = (ay - ch / 2) / cw
    cam = bpy.data.objects.new("IsoCam", data)
    scene.link(cam)
    el, d = math.radians(profile.elevation), 100.0
    az = math.radians(AZIMUTH)
    cam.location = (d * math.cos(el) * math.sin(az), -d * math.cos(el) * math.cos(az), d * math.sin(el))
    cam.rotation_euler = (math.pi / 2 - el, 0, az)
    bpy.context.scene.camera = cam
    return cam


def _sun(name, direction_to_light, color, energy, angle, shadow=True):
    import bpy
    from mathutils import Vector
    from craft import scene
    old = bpy.data.objects.get(name)
    if old is not None:
        bpy.data.objects.remove(old)
    data = bpy.data.lights.new(name, "SUN")
    data.color, data.energy, data.angle, data.use_shadow = color, energy, math.radians(angle), shadow
    obj = bpy.data.objects.new(name, data)
    obj.rotation_euler = (-Vector(direction_to_light)).to_track_quat("-Z", "Y").to_euler()
    return scene.link(obj)


def symmetric_sun(profile):
    """True when the sun sits in the screen's vertical plane (azimuth 0 or 180): the light is then the same
    flipped left to right, so a mirrored sprite is lit exactly like a rendered one."""
    return profile.sun["azimuth"] % 180 == 0


def lights(profile):
    """The game's light, the same for every sprite: a warm key sun from `profile.sun`, a warm rim from the
    other side to edge the far silhouette (a pair, one each side, when the sun is symmetric), a weak cool
    fill from the camera that casts no shadow, and a cool sky so shadows go blue instead of grey and the
    feet are a little darker than the rest."""
    import bpy
    from mathutils import Vector
    from craft import scene
    out = [_sun("IsoKey", to_light(profile), (1.0, 0.80, 0.56), 4.2, 5)]
    if symmetric_sun(profile):  # a pair of rims, one each side: the whole rig is the same flipped
        for name, az in (("IsoRim", 60), ("IsoRimB", 300)):
            rim = Profile.from_dict({**profile.to_dict(), "sun": {"azimuth": az, "elevation": 35}})
            out.append(_sun(name, to_light(rim), (1.0, 0.86, 0.62), 1.1, 8, shadow=False))
    else:
        rim = Profile.from_dict({**profile.to_dict(), "sun": {"azimuth": (profile.sun["azimuth"] + 105) % 360, "elevation": 35}})
        out.append(_sun("IsoRim", to_light(rim), (1.0, 0.86, 0.62), 2.2, 8, shadow=False))
    old = bpy.data.objects.get("IsoFill")
    if old is not None:
        bpy.data.objects.remove(old)
    data = bpy.data.lights.new("IsoFill", "AREA")
    data.color, data.energy, data.size, data.use_shadow = (0.75, 0.84, 1.0), 60.0, 30.0, False
    fill = bpy.data.objects.new("IsoFill", data)
    fill.location = (30, -30, 25)
    scene.aim(fill, (0, 0, 0))
    out.append(scene.link(fill))
    world = bpy.data.worlds.new("IsoSky")
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value = (0.42, 0.55, 0.85, 1.0)
    bg.inputs["Strength"].default_value = 0.9
    bpy.context.scene.world = world
    return out


# ---------------------------------------------------------------- ground tiles


def tile_plane(profile, material, name="Tile"):
    """A flat square a little bigger than one tile, centred on the origin, with `material`. Rendered as a
    tile (`blender-craft sprites --tile`) only the diamond is kept."""
    from craft import mesh
    h = profile.tile_m * 0.6
    return mesh.from_data(name, [(-h, -h, 0), (h, -h, 0), (h, h, 0), (-h, h, 0)], [(0, 1, 2, 3)], mat=material)


def periodic_noise(nt, profile, scale=1.0, detail=2.0, roughness=0.5):
    """A Noise Texture node (add `Fac` or `Color` to your material) that repeats exactly every tile, along X
    and Y, in world space. Plain noise doesn't: its left edge wouldn't meet its right. This maps the position
    onto two circles (one turn per tile) and samples 4D noise there, so a ground tile of it is seamless
    when laid next to itself. `scale` is features per turn round the circle (about 6 per unit)."""
    tau = 2 * math.pi / profile.tile_m
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geo.outputs["Position"], sep.inputs[0])

    def trig(axis, op):
        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        nt.links.new(sep.outputs[axis], mul.inputs[0])
        mul.inputs[1].default_value = tau
        fn = nt.nodes.new("ShaderNodeMath")
        fn.operation = op
        nt.links.new(mul.outputs[0], fn.inputs[0])
        return fn.outputs[0]

    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(trig("X", "COSINE"), comb.inputs["X"])
    nt.links.new(trig("X", "SINE"), comb.inputs["Y"])
    nt.links.new(trig("Y", "COSINE"), comb.inputs["Z"])
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.noise_dimensions = "4D"
    noise.inputs["Scale"].default_value = scale
    noise.inputs["Detail"].default_value = detail
    noise.inputs["Roughness"].default_value = roughness
    nt.links.new(comb.outputs[0], noise.inputs["Vector"])
    nt.links.new(trig("Y", "SINE"), noise.inputs["W"])
    return noise


def tile_seed(nt):
    """The Value node (one per node tree) that `blender-craft sprites --tile --variants N` sets to 0, 1, ... N-1 for
    each tile it renders: wire anything that should differ between variants to its output."""
    for node in nt.nodes:
        if node.name.split(".")[0] == "TileSeed":
            return node
    node = nt.nodes.new("ShaderNodeValue")
    node.name = node.label = "TileSeed"
    return node


def variant_noise(nt, profile, scale=1.0, detail=2.0, roughness=0.5, amount=1.0, fade=0.5):
    """A Fac socket of noise that tiles with itself and with every other variant of the tile. Where a tile
    meets its neighbour the value is `periodic_noise`, the same for all variants, so any two tiles match. Inside
    it blends into plain noise seeded by `tile_seed`, with the same feature size, so variants differ: `amount`
    0-1 is how far (1 replaces the shared noise completely in the middle), `fade` the share of the tile's
    half-width, from each edge, over which it eases in (the slope is zero at the edge, so bumps meet too)."""
    shared = periodic_noise(nt, profile, scale, detail, roughness)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    seed = tile_seed(nt)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.noise_dimensions = "4D"
    noise.inputs["Scale"].default_value = 2 * math.pi * scale / profile.tile_m  # as many features per metre as periodic_noise has
    noise.inputs["Detail"].default_value = detail
    noise.inputs["Roughness"].default_value = roughness
    nt.links.new(geo.outputs["Position"], noise.inputs["Vector"])
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    mul.inputs[1].default_value = 17.3
    nt.links.new(seed.outputs[0], mul.inputs[0])
    nt.links.new(mul.outputs[0], noise.inputs["W"])
    # distance from the nearest tile edge, 0 at the edge and 1 in the middle, eased in over `fade`
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geo.outputs["Position"], sep.inputs[0])
    far = []
    for axis in "XY":
        m = nt.nodes.new("ShaderNodeMath")
        m.operation = "MULTIPLY"
        nt.links.new(sep.outputs[axis], m.inputs[0])
        m.inputs[1].default_value = 2 / profile.tile_m
        a = nt.nodes.new("ShaderNodeMath")
        a.operation = "ABSOLUTE"
        nt.links.new(m.outputs[0], a.inputs[0])
        far.append(a.outputs[0])
    edge = nt.nodes.new("ShaderNodeMath")
    edge.operation = "MAXIMUM"
    nt.links.new(far[0], edge.inputs[0])
    nt.links.new(far[1], edge.inputs[1])
    ease = nt.nodes.new("ShaderNodeMapRange")
    ease.interpolation_type = "SMOOTHSTEP"
    ease.inputs["Value"].default_value = 0.0
    nt.links.new(edge.outputs[0], ease.inputs["Value"])
    ease.inputs["From Min"].default_value, ease.inputs["From Max"].default_value = 1.0, 1.0 - max(fade, 0.01)
    ease.inputs["To Min"].default_value, ease.inputs["To Max"].default_value = 0.0, amount
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "FLOAT"
    nt.links.new(ease.outputs["Result"], mix.inputs["Factor"])
    nt.links.new(shared.outputs["Fac"], mix.inputs["A"])
    nt.links.new(noise.outputs["Fac"], mix.inputs["B"])
    return mix.outputs["Result"]
