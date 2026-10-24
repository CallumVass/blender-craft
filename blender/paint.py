"""The paint stage of `blender-craft sprites`: repaint a render the way an artist would, from its passes.

A hand-made sprite (Commandos, Age of Empires 2, Dead Cells) is not a lit surface photographed: each material
has two to four flat tones whose hue shifts (shadows cooler, lights warmer), a clear step between them, lines
that are a darker version of the colour beside them (heavier on the side away from the light), a bright edge
on the lit side, a few specular dots, and a little grain where one tone meets the next. This module builds
that from one Cycles render per frame, read from a multilayer EXR:

  Diffuse Color, Normal, Position, Object/Material Index, Diffuse Direct (the key light alone, so its
  cast shadows are in it), Glossy Direct and Color, Alpha, and two AOVs: `orco` (generated coordinates, which
  stay on the surface as parts move, so the grain doesn't swim) and `team` (1 on Team materials).

Everything is numpy and deterministic: the same pass in gives the same pixels out, for every frame and facing.
Settings are `iso.paint_settings(profile)`: a style preset (`painted`, `pixel`) plus the profile's
`paint` overrides. Painting happens at `ss` times the cell's size, then averages down with a crisp alpha.
"""

import math
import struct
import zlib
from contextlib import contextmanager

import bpy
import numpy as np
from mathutils import Vector

from craft import iso

KEY_STRENGTH = 4.0  # Cycles' diffuse-direct pass of a sun of strength S on a surface facing it is S / 4
PASSES = ("use_pass_diffuse_color", "use_pass_diffuse_direct", "use_pass_glossy_direct", "use_pass_glossy_color",
          "use_pass_normal", "use_pass_position", "use_pass_object_index", "use_pass_material_index")
WILD = 99999  # object index of parts that draw no lines (obj["ink"] = False)
AOVS = (("orco", "COLOR"), ("team", "VALUE"))
BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], np.float32) / 16.0
CUTS = {2: [0.25], 3: [0.12, 0.34], 4: [0.08, 0.20, 0.38]}  # where each tone starts, in lit amount 0..1
TONES = {2: [-0.8, 0.35], 3: [-1.0, -0.4, 0.4], 4: [-1.0, -0.5, -0.05, 0.45]}  # shadow (-) to light (+) steps of the ramp


# ---------------------------------------------------------------- scene: ids, AOVs, the ingredients render


def assign_ids(objs):
    """Give every geometry object a pass index (parts draw lines between them) and every material one, and return
    an array that maps an object index to its size in metres, for the grain. Objects with ink = False are WILD:
    no line against anything."""
    sizes = {}
    n = 0
    for o in sorted(objs, key=lambda o: o.name):
        if o.type not in ("MESH", "CURVE", "SURFACE", "META", "FONT") or o.name.startswith("IsoGround"):
            continue
        if o.get("ink") is not None and not o["ink"]:
            o.pass_index = WILD
            continue
        n += 1
        o.pass_index = n
        sizes[n] = np.maximum(np.array(o.dimensions, np.float32), 0.02)
    for i, m in enumerate(sorted(bpy.data.materials, key=lambda m: m.name)):
        m.pass_index = i % 255 + 1
    table = np.ones((n + 1, 3), np.float32)
    for k, v in sizes.items():
        table[k] = v
    return table


def add_aovs():
    """Every material writes its generated coordinates and its Team-ness to the AOVs, once."""
    vl = bpy.context.view_layer
    for name, kind in AOVS:
        if name not in vl.aovs:
            aov = vl.aovs.add()
            aov.name, aov.type = name, kind
    for m in bpy.data.materials:
        nt = m.node_tree
        if nt is None or "craft_aov" in nt.nodes:
            continue
        coords = nt.nodes.new("ShaderNodeTexCoord")
        out = nt.nodes.new("ShaderNodeOutputAOV")
        out.name, out.aov_name = "craft_aov", "orco"
        nt.links.new(coords.outputs["Generated"], out.inputs["Color"])
        team = nt.nodes.new("ShaderNodeValue")
        team.outputs[0].default_value = 1.0 if m.name.split(".")[0] == "Team" else 0.0
        out2 = nt.nodes.new("ShaderNodeOutputAOV")
        out2.aov_name = "team"
        nt.links.new(team.outputs[0], out2.inputs["Value"])


@contextmanager
def ingredients(prof, look, samples=8):
    """Set Cycles up to write the passes: the key light alone (from the toon direction, hard-edged), no sky,
    no denoiser, one sample position per pixel, multilayer EXR at `ss` times the cell. Puts everything back."""
    sc = bpy.context.scene
    r, cy, vl = sc.render, sc.cycles, bpy.context.view_layer
    objs = {n: bpy.data.objects.get(n) for n in ("IsoKey", "IsoRim", "IsoFill")}
    world = sc.world.node_tree.nodes["Background"].inputs["Strength"]
    keep = {"rot": objs["IsoKey"].rotation_euler.copy(), "key": (objs["IsoKey"].data.energy, objs["IsoKey"].data.angle),
            "rim": objs["IsoRim"].data.energy, "fill": objs["IsoFill"].data.energy, "world": world.default_value,
            "cy": (cy.samples, cy.use_denoising, cy.filter_width, cy.max_bounces, cy.diffuse_bounces, cy.glossy_bounces),
            "res": r.resolution_percentage, "view": (sc.view_settings.view_transform, sc.view_settings.look, sc.view_settings.exposure),
            "flags": [getattr(vl, p) for p in PASSES]}
    d = toon_light(prof, look)
    objs["IsoKey"].rotation_euler = (-Vector(d)).to_track_quat("-Z", "Y").to_euler()
    objs["IsoKey"].data.energy, objs["IsoKey"].data.angle = KEY_STRENGTH, math.radians(look["cast"])
    objs["IsoRim"].data.energy = objs["IsoFill"].data.energy = 0.0
    world.default_value = 0.0
    cy.samples, cy.use_denoising, cy.filter_width = samples, False, 0.01
    cy.max_bounces = cy.diffuse_bounces = cy.glossy_bounces = 0
    r.resolution_percentage = 100 * look["ss"]
    sc.view_settings.view_transform, sc.view_settings.look, sc.view_settings.exposure = "Standard", "None", 0.0
    for p in PASSES:
        setattr(vl, p, True)
    r.image_settings.media_type = "MULTI_LAYER_IMAGE"
    r.image_settings.file_format = "OPEN_EXR_MULTILAYER"
    r.image_settings.color_depth, r.image_settings.exr_codec = "16", "ZIP"
    try:
        yield
    finally:
        for p, v in zip(PASSES, keep["flags"]):
            setattr(vl, p, v)
        r.image_settings.media_type = "IMAGE"
        r.image_settings.file_format, r.image_settings.color_mode, r.image_settings.color_depth = "PNG", "RGBA", "8"
        objs["IsoKey"].rotation_euler = keep["rot"]
        objs["IsoKey"].data.energy, objs["IsoKey"].data.angle = keep["key"]
        objs["IsoRim"].data.energy, objs["IsoFill"].data.energy = keep["rim"], keep["fill"]
        world.default_value = keep["world"]
        cy.samples, cy.use_denoising, cy.filter_width, cy.max_bounces, cy.diffuse_bounces, cy.glossy_bounces = keep["cy"]
        r.resolution_percentage = keep["res"]
        sc.view_settings.view_transform, sc.view_settings.look, sc.view_settings.exposure = keep["view"]


def toon_light(prof, look):
    """Unit vector from the ground toward the painted light: the profile's sun turned `turn` degrees and raised
    by `raise`, so the camera-facing left face is lit as well as the top (a sun exactly upper-left leaves it edge-on).
    A symmetric sun (straight up- or down-screen, as `--mirror` needs) is not turned, or the flip would be lit wrong."""
    turn = 0.0 if iso.symmetric_sun(prof) else look["turn"]
    sun = {"azimuth": (prof.sun["azimuth"] + turn) % 360, "elevation": min(max(prof.sun["elevation"] + look["raise"], 5), 89)}
    return iso.to_light(iso.Profile.from_dict({**prof.to_dict(), "sun": sun}))


@contextmanager
def turned_key(prof):
    """For the `rendered` style: the key sun turned like the painted light (`PAINT` turn and raise), so the
    camera-facing -Y face is lit too. A symmetric sun (`--mirror`) is not turned. Puts the sun back."""
    key = bpy.data.objects["IsoKey"]
    keep = key.rotation_euler.copy()
    d = toon_light(prof, iso.PAINT)
    key.rotation_euler = (-Vector(d)).to_track_quat("-Z", "Y").to_euler()
    try:
        yield
    finally:
        key.rotation_euler = keep


# ---------------------------------------------------------------- reading a multilayer EXR


def read_exr(path):
    """{part name: {channel: (h, w) float32}} of a scanline OpenEXR (multipart or not; NONE, ZIPS or ZIP)."""
    with open(path, "rb") as f:
        buf = f.read()
    if buf[:4] != b"\x76\x2f\x31\x01":
        raise ValueError(f"{path} is not an OpenEXR file")
    multi = bool(struct.unpack("<I", buf[4:8])[0] & 0x1000)
    pos, parts = 8, []
    while buf[pos] != 0:
        attrs = {}
        while buf[pos] != 0:
            end = buf.index(b"\0", pos)
            name, pos = buf[pos:end].decode(), end + 1
            end = buf.index(b"\0", pos)
            pos = end + 1  # the attribute's type name: not needed
            size = struct.unpack("<i", buf[pos:pos + 4])[0]
            attrs[name] = buf[pos + 4:pos + 4 + size]
            pos += 4 + size
        pos += 1
        parts.append(attrs)
        if not multi:
            break
    pos += 1
    tables = []
    for a in parts:
        x0, y0, x1, y1 = struct.unpack("<4i", a["dataWindow"])
        comp = a["compression"][0]
        if comp not in (0, 2, 3):
            raise ValueError(f"EXR compression {comp} is not supported (NONE, ZIPS, ZIP are)")
        lines = 16 if comp == 3 else 1
        n = struct.unpack("<i", a["chunkCount"])[0] if "chunkCount" in a else (y1 - y0 + lines) // lines
        tables.append(struct.unpack(f"<{n}Q", buf[pos:pos + 8 * n]))
        pos += 8 * n
    out = {}
    for a, table in zip(parts, tables):
        x0, y0, x1, y1 = struct.unpack("<4i", a["dataWindow"])
        w, h = x1 - x0 + 1, y1 - y0 + 1
        comp = a["compression"][0]
        chans, ch, p = [], a["channels"], 0
        while ch[p] != 0:
            end = ch.index(b"\0", p)
            name, p = ch[p:end].decode(), end + 1
            chans.append((name, struct.unpack("<i", ch[p:p + 4])[0]))
            p += 16
        chans.sort()
        sizes = [2 if t == 1 else 4 for _, t in chans]
        row = w * sum(sizes)
        arrs = {n: np.zeros((h, w), np.float32) for n, _ in chans}
        for off in table:
            p = off + (4 if multi else 0)
            y, size = struct.unpack("<ii", buf[p:p + 8])
            data = np.frombuffer(buf, np.uint8, size, p + 8)
            if comp != 0:  # undo zlib, the delta predictor and the even/odd byte split
                raw = np.frombuffer(zlib.decompress(data.tobytes()), np.uint8)
                delta = raw.astype(np.int32)
                delta[1:] -= 128
                raw = (np.cumsum(delta) & 0xFF).astype(np.uint8)
                half = (len(raw) + 1) // 2
                data = np.empty(len(raw), np.uint8)
                data[0::2], data[1::2] = raw[:half], raw[half:]
            n = len(data) // row
            lines = data[:n * row].reshape(n, row)
            q = 0
            for (name, t), sz in zip(chans, sizes):
                arrs[name][y - y0:y - y0 + n] = np.ascontiguousarray(lines[:, q:q + w * sz]).view(np.float16 if t == 1 else np.float32)
                q += w * sz
        out[a["name"].rstrip(b"\0").decode()] = arrs
    return out


def get(exr, part, order="RGBAXYZV"):
    """A pass as (h, w, channels): the channels of `ViewLayer.<part>` in R G B A X Y Z V order."""
    chans = exr["ViewLayer." + part]
    keys = sorted(chans, key=lambda c: order.index(c.rsplit(".", 1)[1][0]) if c.rsplit(".", 1)[1][0] in order else 99)
    return np.stack([chans[k] for k in keys], -1)


# ---------------------------------------------------------------- colour


def srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def luma(c):
    return c[..., 0] * 0.2126 + c[..., 1] * 0.7152 + c[..., 2] * 0.0722


def hsv(c):
    mx, mn = c.max(-1), c.min(-1)
    d = mx - mn
    h = np.zeros_like(mx)
    nz = d > 1e-6
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    h = np.where(nz & (mx == r), ((g - b) / np.where(nz, d, 1)) % 6, h)
    h = np.where(nz & (mx == g) & (mx != r), (b - r) / np.where(nz, d, 1) + 2, h)
    h = np.where(nz & (mx == b) & (mx != g) & (mx != r), (r - g) / np.where(nz, d, 1) + 4, h)
    return np.stack([h / 6, np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0), mx], -1)


def rgb_of(h, s, v):
    h = (h % 1.0) * 6
    i = np.floor(h)
    f = h - i
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    i = (i % 6).astype(int)
    pick = lambda *cs: np.choose(i, cs)
    return np.stack([pick(v, q, p, p, t, v), pick(t, v, v, q, p, p), pick(p, p, t, v, v, q)], -1)


def pure(hue):
    """The fully saturated colour of a hue in degrees."""
    return rgb_of(np.float32(hue / 360), np.float32(1), np.float32(1))


def turn_to(c, hue, shift, k, tint=0.0):
    """`c` with its hue turned toward `hue` (degrees) by at most `shift` degrees times `k`; greys, which have no hue,
    take the target hue with a trace of saturation `tint` instead. Returns h, s, v."""
    h, s, v = np.moveaxis(hsv(np.clip(c, 0, 1)), -1, 0)
    dh = (hue / 360 - h + 0.5) % 1.0 - 0.5
    grey = np.clip(1 - s / 0.2, 0, 1)
    h = h + np.clip(dh, -shift * k / 360, shift * k / 360) * (1 - grey) + dh * grey
    return h, np.maximum(s, tint * k * grey), v


def ramp(c, k, spec):
    """The colour `c` a step `k` along its ramp: k < 0 toward the shadow side, k > 0 toward the light. Each step
    turns the hue toward the spec's hue (shadows cooler, lights warmer), scales the value (darker, lighter) and
    the saturation (shadows richer, lights paler)."""
    s = spec["shadow"] if k < 0 else spec["light"]
    k = abs(k)
    h, sat, v = turn_to(c, s["hue"], s["shift"], k, 0.12)
    v = np.clip(v * (1 + (s["value"] - 1) * k), 0, 1)
    sat = np.clip(sat * (1 + (s["sat"] - 1) * k), 0, 1)
    return rgb_of(h, sat, v)


def ink_of(c, look):
    """The sel-out line colour for local colour `c`: darker and more saturated, its hue turned toward the shadow's."""
    ln, sh = look["lines"], look["shadow"]
    h, s, v = turn_to(c, sh["hue"], sh["shift"] * 1.5, 1.0, 0.15)
    sel = rgb_of(h, np.clip(s * ln["sat"], 0, 1), v * ln["dark"])
    flat = np.array(hex_rgb(look["ink"]), np.float32) / 255.0
    return flat + (sel - flat) * ln["sel"]


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# ---------------------------------------------------------------- grain


def hash3(ix, iy, iz, seed):
    n = (ix * 374761393 + iy * 668265263 + iz * 2147483647 + seed * 1274126177) & 0x7FFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0x7FFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFF).astype(np.float32) / 65535.0


def value_noise(p, seed):
    """Smooth 3D value noise at points `p` (..., 3), 0..1."""
    i = np.floor(p).astype(np.int64)
    f = (p - i).astype(np.float32)
    f = f * f * (3 - 2 * f)
    out = 0
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                w = (f[..., 0] if dx else 1 - f[..., 0]) * (f[..., 1] if dy else 1 - f[..., 1]) * (f[..., 2] if dz else 1 - f[..., 2])
                out = out + w * hash3(i[..., 0] + dx, i[..., 1] + dy, i[..., 2] + dz, seed)
    return out


def surface_grain(look, prof, orco, pid, sizes):
    """(ragged, tone), 0..1 each, anchored to the surface: noise over the part's own coordinates in metres, so
    it moves with the part and never swims on screen. `brush` is noise stretched along the part's Z (strokes
    down limbs and walls), `dither` an ordered pattern one pixel big."""
    g = look["grain"]
    p = (orco - 0.5) * sizes[np.minimum(pid, len(sizes) - 1)]  # metres from the part's centre
    step = max(g["size"], 0.3) / prof.px_per_m  # metres per grain
    p = p / step + (pid * 0.61803 % 1.0)[..., None] * np.array([37.0, 53.0, 71.0], np.float32)
    if g["mode"] == "dither":
        c = np.floor(p).astype(np.int64)
        ragged = BAYER[(c[..., 0] + 2 * c[..., 2]) & 3, (c[..., 1] + 2 * c[..., 2]) & 3]
        return ragged, hash3(c[..., 0], c[..., 1], c[..., 2], 7)
    stretch = np.array([1.0, 1.0, 1.0 / max(g["stroke"], 0.2)], np.float32)
    return value_noise(p * stretch, 1) * 0.65 + value_noise(p * stretch * 2.3, 2) * 0.35, value_noise(p * 1.7, 3)


# ---------------------------------------------------------------- image helpers


def roll(a, dx, dy):
    """out[y, x] = a[y - dy, x - dx] (the cell has padding all round, so the wrap-around is empty)."""
    return np.roll(np.roll(a, dy, 0), dx, 1)


NEIGHBOURS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def dilate(mask, n):
    for _ in range(n):
        mask = mask | roll(mask, 1, 0) | roll(mask, -1, 0) | roll(mask, 0, 1) | roll(mask, 0, -1)
    return mask


def spread(vals, have, steps):
    """Fill `steps` rings beyond `have` with the average of the neighbours that have a value."""
    vals, have = vals * have[..., None], have.copy()
    for _ in range(steps):
        acc, cnt = 0, 0
        for dx, dy in NEIGHBOURS:
            acc = acc + roll(vals, dx, dy)
            cnt = cnt + roll(have, dx, dy)
        new = ~have & (cnt > 0)
        vals = np.where(new[..., None], acc / np.maximum(cnt, 1)[..., None], vals)
        have = have | new
    return vals, have


def smooth_step(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


# ---------------------------------------------------------------- the painter


def screen_light(prof):
    """The light's direction on screen as (x right, y down), unit: it comes from the sun's azimuth."""
    a = math.radians(prof.sun["azimuth"])
    return math.sin(a), -math.cos(a)


def view_dir(prof):
    """Unit vector the camera looks along: the farther a point, the larger its dot with it."""
    el, az = math.radians(prof.elevation), math.radians(iso.AZIMUTH)
    return np.array([-math.cos(el) * math.sin(az), math.cos(el) * math.cos(az), -math.sin(el)], np.float32)


def toward(mask, dirs=NEIGHBOURS):
    """Sum of the offsets from each pixel to its neighbours inside `mask`: the direction of the nearest of it."""
    ox = sum(roll(mask, -dx, -dy) * dx for dx, dy in dirs).astype(np.float32)
    oy = sum(roll(mask, -dx, -dy) * dy for dx, dy in dirs).astype(np.float32)
    return ox, oy


def lighting(look, prof, N, dd):
    """(lit amount 0..1, n.l): the toon light's lambert times the key's cast shadow, read from its own pass."""
    ndl = N @ np.array(toon_light(prof, look), np.float32)
    seen = np.clip(dd / np.maximum(ndl, 0.08) / (KEY_STRENGTH / 4), 0, 1)
    seen = np.where(ndl > 0.08, seen, 1.0)
    for _ in range(look["blur"] * look["ss"]):  # a painter shades big shadows: blur away the specks, then cut
        seen = (np.roll(seen, 1, 0) + 2 * seen + np.roll(seen, -1, 0)) / 4
        seen = (np.roll(seen, 1, 1) + 2 * seen + np.roll(seen, -1, 1)) / 4
    shadow = smooth_step((seen - 0.5) * 3 + 0.5)
    return np.clip(ndl, 0, 1) * shadow + look["ambient"] * (0.5 + 0.5 * np.clip(N[..., 2], -1, 1)), ndl


def flatten(albedo, part, A, amount):
    """Each part's colour pulled toward its own average: the render's noise and bumps left only as far as
    `amount` leaves them (a painter picks one local colour, then shades it)."""
    _, inv = np.unique(part[A], return_inverse=True)
    cnt = np.bincount(inv).astype(np.float32)
    mean = np.stack([np.bincount(inv, albedo[A][:, c]) / cnt for c in range(3)], -1)
    flat = np.zeros_like(albedo)
    flat[A] = mean[inv]
    return albedo + (flat - albedo) * amount


def bands(look, albedo, lit):
    """The colour of each pixel: the ramp tone its lit amount falls in (a soft step if `soft`)."""
    n = look["bands"]
    albedo = albedo * np.minimum(1.0, 0.8 / np.maximum(albedo.max(-1), 1e-3))[..., None] * look["gain"]  # whites leave room for a light tone
    tones = [ramp(albedo, k, look) if k else albedo for k in TONES[n]]
    colour = tones[0]
    for cut, nxt in zip(look["cuts"] or CUTS[n], tones[1:]):
        w = smooth_step((lit - cut) / look["soft"] + 0.5) if look["soft"] > 0 else (lit >= cut).astype(np.float32)
        colour = colour + (nxt - colour) * w[..., None]
    return colour


def inner_lines(look, prof, A, key, part, depth, N, ndl, ss):
    """Pixels that take a line: where two parts meet, the farther one (so the near part keeps its whole shape),
    and, with `folds`, the darker side of a sharp crease inside a part."""
    line, fold = np.zeros(A.shape, bool), np.zeros(A.shape, bool)
    wild = key >= WILD
    for dx, dy in NEIGHBOURS:
        other, od, oa = roll(part, dx, dy), roll(depth, dx, dy), roll(A, dx, dy)
        far = (depth > od) | ((depth == od) & (part > other))
        line |= A & oa & (part != other) & far & ~wild & ~roll(wild, dx, dy)
        fold |= A & oa & (part == other) & ((N * roll(N, dx, dy)).sum(-1) < 0.55) & (ndl < roll(ndl, dx, dy))
    w = max(1, round(prof.outline["thickness"] * ss))
    return dilate(line, w - 1) & A, dilate(fold, w - 1) & A & ~line


def paint_frame(exr, prof, look, sizes, cell):
    """One frame's passes (an EXR) as (colour RGBA uint8, team RGBA uint8): the cell's size, painted."""
    ss, out = look["ss"], prof.outline
    t = max(0.0, out["thickness"]) if out["on"] else 0.0
    A = get(exr, "Combined")[..., 3] > 0.5
    albedo = srgb(get(exr, "Diffuse Color")[..., :3])
    N, P = get(exr, "Normal")[..., :3], get(exr, "Position")[..., :3]
    key = np.rint(get(exr, "Object Index")[..., 0]).astype(np.int64)
    part = np.where(A, key * 256 + np.rint(get(exr, "Material Index")[..., 0]).astype(np.int64), 0)
    orco, team = get(exr, "orco")[..., :3], get(exr, "team")[..., 0]
    gl = luma(get(exr, "Glossy Direct")[..., :3] * get(exr, "Glossy Color")[..., :3])
    lit, ndl = lighting(look, prof, N, luma(get(exr, "Diffuse Direct")[..., :3]))
    ragged, tone = surface_grain(look, prof, orco, np.where(key >= WILD, 0, key), sizes)
    lit = lit + look["grain"]["ragged"] * (ragged - 0.5) * 2
    if look["flat"] > 0:
        albedo = flatten(albedo, part, A, look["flat"])
    albedo = albedo * (1 + look["grain"]["tone"] * (tone - 0.5)[..., None] * 2)
    colour = bands(look, albedo, lit)
    pop = (gl > look["spec_cut"]) & A  # specular pops: the glossy light, cut to a crisp dot
    colour = np.where(pop[..., None], colour + (np.array([1.0, 0.96, 0.82], np.float32) - colour) * look["spec"], colour)
    ink = ink_of(albedo, look)
    lx, ly = screen_light(prof)
    empty = ~A
    ox, oy = toward(empty)  # at an edge pixel: toward the outside
    face = (ox * lx + oy * ly) / np.maximum(np.hypot(ox, oy), 1e-6)  # +1: the edge faces the light
    if look["rim"] > 0:  # a bright pixel along the silhouette that faces the light, where the surface is lit
        edge = A & dilate(empty, 1)
        f, have = spread(face[..., None], edge, ss - 1)
        rim = have & A & (f[..., 0] > 0.35) & (lit > 0.3)
        glow = np.clip(ramp(albedo, 1.3, look) + 0.1, 0, 1)
        colour = np.where(rim[..., None], colour + (glow - colour) * look["rim"], colour)
    if out["on"] and out["inner"] and look["lines"]["inner"] > 0:
        line, fold = inner_lines(look, prof, A, key, part, P @ view_dir(prof), N, ndl, ss)
        colour = np.where(line[..., None], colour + (ink - colour) * look["lines"]["inner"], colour)
        colour = np.where(fold[..., None], colour + (ink - colour) * look["lines"]["folds"], colour)
    A2 = A
    if t > 0:  # the outline lies outside the silhouette, in the colour of what it touches, heavier away from the light
        r, extra = max(1, round(t * ss)), round(look["lines"]["heavy"] * ss)
        ring = dilate(A, r) & ~A
        sx, sy = -int(np.sign(lx) * (abs(lx) > 0.38)), -int(np.sign(ly) * (abs(ly) > 0.38))
        heavy = np.zeros(A.shape, bool)
        for d in range(1, extra + 1):
            heavy |= roll(ring, sx * d, sy * d)
        heavy &= ~A & ~ring
        both, _ = spread(np.concatenate([albedo, ink, face[..., None]], -1), A, r + extra + 1)
        lit_edge = ring & (both[..., 6] > 0.35)  # the outline on the edge toward the light is lighter
        edge_col = np.where(lit_edge[..., None], both[..., :3] + (both[..., 3:6] - both[..., :3]) * look["lines"]["lit"], both[..., 3:6])
        colour = np.where((ring | heavy)[..., None], edge_col, colour)
        A2 = A | ring | heavy
    floor = look["floor"] * (0.55 + 0.45 * pure(look["shadow"]["hue"]))  # nothing is pure black: the darkest is a deep shade hue
    return pack(np.maximum(colour, floor), A2, team, A, ss, look, cell)


def pack(colour, A2, team, A, ss, look, cell):
    """Average the painted frame down by `ss` and cut its alpha crisp: partial coverage is pushed to 0 or 1
    within about a pixel, so no halo is left."""
    cw, ch = cell

    def down(x):
        return x.reshape(ch, ss, cw, ss, *x.shape[2:]).mean(axis=(1, 3))

    a = down(A2.astype(np.float32))
    rgb = down(colour * A2[..., None]) / np.maximum(a[..., None], 1e-6)
    if look["snap"] and ss > 1:  # each pixel keeps one of the tones painted in it (the one nearest their average)
        blocks = colour.reshape(ch, ss, cw, ss, 3).transpose(0, 2, 1, 3, 4).reshape(ch, cw, ss * ss, 3)
        cov = A2.reshape(ch, ss, cw, ss).transpose(0, 2, 1, 3).reshape(ch, cw, ss * ss)
        dist = ((blocks - rgb[:, :, None]) ** 2).sum(-1) + (1 - cov) * 10
        rgb = np.take_along_axis(blocks, dist.argmin(-1)[..., None, None], 2)[:, :, 0]
    tm = down(team * A) / np.maximum(down(A.astype(np.float32)), 1e-6)
    a = np.clip((a - 0.5) * look["edge"] + 0.5, 0, 1) if ss > 1 else (a > 0.5).astype(np.float32)
    img = np.zeros((ch, cw, 4), np.uint8)
    img[..., :3] = np.rint(np.clip(rgb, 0, 1) * 255)
    img[..., 3] = np.rint(a * 255)
    mask = np.zeros((ch, cw, 4), np.uint8)
    mask[..., :3] = np.rint(np.clip(tm, 0, 1) * 255)[..., None]
    mask[..., 3] = img[..., 3]
    img[a == 0] = mask[a == 0] = 0
    return img, mask


def render_exr(path):
    """Render the current frame to a multilayer EXR at `path` and read its passes."""
    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    return read_exr(path)


def render_frame(path, prof, look, sizes, cell):
    """Render the current frame and paint it: (colour, team) as `paint_frame`."""
    return paint_frame(render_exr(path), prof, look, sizes, cell)


def tile_frame(exr, prof, look, cell):
    """A ground tile painted: its colour variation, softened to patches, cut into `bands` flat tones of the ramp of
    its average colour (the steps `ground` wide), ragged by an ordered dither on the tile's own pixel grid, which
    repeats, so the tiles still meet."""
    cw, ch = cell
    ss = look["ss"]
    A = get(exr, "Combined")[..., 3] > 0.5
    albedo = srgb(get(exr, "Diffuse Color")[..., :3])
    mean = albedo[A].mean(0)
    base = (albedo + (mean - albedo) * look["flat"]) * look["gain"]
    l = luma(albedo)
    for _ in range(2 * ss):  # tufts are noise at this size: keep the patches
        l = (np.roll(l, 1, 0) + 2 * l + np.roll(l, -1, 0)) / 4
        l = (np.roll(l, 1, 1) + 2 * l + np.roll(l, -1, 1)) / 4
    z = np.clip((l - l[A].mean()) / (2 * l[A].std() + 1e-4), -1, 1)
    y, x = np.mgrid[0:ch * ss, 0:cw * ss]
    z = z + min(look["grain"]["ragged"], 0.1) * 1.5 * (BAYER[(y // ss) & 3, (x // ss) & 3] - 0.5)
    n = look["bands"]
    idx = np.clip(np.floor((z + 1) / 2 * n), 0, n - 1).astype(int)
    top = TONES[n][-1]  # the brightest ground tone is a unit's light tone: the ground is lit
    ks = [(k - top) * look["ground"] + top for k in TONES[n]]
    colour = np.choose(idx[..., None], [ramp(base, k, look) for k in ks])
    img, _ = pack(colour, A, np.zeros(A.shape, np.float32), A, ss, look, cell)
    return img


def render_tile(path, prof, look, cell):
    return tile_frame(render_exr(path), prof, look, cell)
