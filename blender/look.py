"""blender-craft look: render the subject so an agent can SEE it.

Runs inside Blender (via bootstrap). Loads the subject, lights it like a small studio, frames it from
its own bounding box, and writes into spec["out"]:

  hero.png front.png side.png back.png top.png   the views asked for (spec["views"])
  clay.png                                        hero view with every material replaced by matte grey
  wire.png                                        hero view with the mesh edges drawn over the shading
  sheet.png                                       all of them on one contact sheet, each tile labelled
  anim-<action>.png onion-<action>.png frames-<action>/0001.png ...   with spec["anim"]
  trail-<action>.png      with spec["trails"]: hero view at the clip's middle frame, a dot per frame per tracked point
  curves-<action>.png     with spec["curves"]: small multiples of every animated channel, evaluated per frame
  look.json                                       files, tile order, bounds, frame ranges, fps, timings

Camera conventions (the model's front is -Y, +Z up, azimuth 0 = looking at the front, positive
azimuth moves the camera toward +X, the model's left side):
  hero  az +40, el 22   front-left 3/4, slightly above (like Blender's default camera side)
  front az 0,   el 4
  side  az +90, el 4    from +X, the model's left side (Blender's "Right" view)
  back  az -140, el 22  back-right 3/4 (-X is the model's right)
  top   az +40, el 60   high oblique, not straight down
The light rig is placed relative to each camera, so every view is lit from its own front-left.
"""

import json
import warnings
import math
import os
import shutil
import time

import bpy
import numpy as np
from mathutils import Vector

import anim_util
import craft
import craft.load
import craft.render

T0 = time.time()
warnings.filterwarnings("ignore", category=DeprecationWarning)  # use_nodes is deprecated in 5.x but still the way
spec = craft.spec
OUT = spec["out"]

VIEWS = {  # name -> (azimuth, elevation) in degrees
    "hero": (40, 22),
    "front": (0, 4),
    "side": (90, 4),
    "back": (-140, 22),
    "top": (40, 60),
}
GEOM = {"MESH", "CURVE", "SURFACE", "META", "FONT"}
ASPECT = 4 / 3
LENS = 50.0
SENSOR = 36.0
FILL = 0.8  # how much of the frame the subject should fill
SHEET_W = 2000
LOOK_COLLECTION = "_look"


def say(*a):
    print("look:", *a, flush=True)


# ---------------------------------------------------------------- numpy image helpers


def load_rgb(path):
    """A PNG as a top-down float32 HxWx3 array (Blender stores rows bottom-up)."""
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(buf)
    bpy.data.images.remove(img)
    return buf.reshape(h, w, 4)[::-1, :, :3].copy()


def save_rgb(arr, path):
    """Write a top-down HxWx3 float array as a PNG through a Blender image."""
    h, w = arr.shape[:2]
    rgba = np.ones((h, w, 4), np.float32)
    rgba[..., :3] = np.clip(arr, 0, 1)[::-1]
    img = bpy.data.images.new("_look_out", w, h, alpha=False)
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def _resize_axis(img, n_out, axis):
    """Box-average down (exact area average per output pixel) or linearly interpolate up, along one axis."""
    n_in = img.shape[axis]
    if n_out == n_in:
        return img
    if n_out < n_in:
        edges = np.round(np.linspace(0, n_in, n_out + 1)).astype(int)
        sums = np.add.reduceat(img, edges[:-1], axis=axis)
        shape = [1, 1, 1]
        shape[axis] = n_out
        return (sums / np.diff(edges).reshape(shape)).astype(np.float32)
    pos = np.clip((np.arange(n_out) + 0.5) * n_in / n_out - 0.5, 0, n_in - 1)
    i0 = np.floor(pos).astype(int)
    i1 = np.minimum(i0 + 1, n_in - 1)
    t = (pos - i0).astype(np.float32)
    shape = [1, 1, 1]
    shape[axis] = n_out
    t = t.reshape(shape)
    return (np.take(img, i0, axis=axis) * (1 - t) + np.take(img, i1, axis=axis) * t).astype(np.float32)


def resize(img, w, h):
    """Resample an HxWx3 float array to w x h (numpy only; matrix and einsum versions took seconds)."""
    return _resize_axis(_resize_axis(img, h, 0), w, 1)


# 5x7 bitmap font for tile labels: rows joined by "|", "#" is ink
_FONT_SRC = """
A .###.|#...#|#...#|#####|#...#|#...#|#...#
B ####.|#...#|#...#|####.|#...#|#...#|####.
C .####|#....|#....|#....|#....|#....|.####
D ####.|#...#|#...#|#...#|#...#|#...#|####.
E #####|#....|#....|####.|#....|#....|#####
F #####|#....|#....|####.|#....|#....|#....
G .####|#....|#....|#..##|#...#|#...#|.####
H #...#|#...#|#...#|#####|#...#|#...#|#...#
I #####|..#..|..#..|..#..|..#..|..#..|#####
J ....#|....#|....#|....#|....#|#...#|.###.
K #...#|#..#.|#.#..|##...|#.#..|#..#.|#...#
L #....|#....|#....|#....|#....|#....|#####
M #...#|##.##|#.#.#|#.#.#|#...#|#...#|#...#
N #...#|##..#|#.#.#|#..##|#...#|#...#|#...#
O .###.|#...#|#...#|#...#|#...#|#...#|.###.
P ####.|#...#|#...#|####.|#....|#....|#....
Q .###.|#...#|#...#|#...#|#.#.#|#..#.|.##.#
R ####.|#...#|#...#|####.|#.#..|#..#.|#...#
S .####|#....|#....|.###.|....#|....#|####.
T #####|..#..|..#..|..#..|..#..|..#..|..#..
U #...#|#...#|#...#|#...#|#...#|#...#|.###.
V #...#|#...#|#...#|#...#|#...#|.#.#.|..#..
W #...#|#...#|#...#|#.#.#|#.#.#|##.##|#...#
X #...#|#...#|.#.#.|..#..|.#.#.|#...#|#...#
Y #...#|#...#|.#.#.|..#..|..#..|..#..|..#..
Z #####|....#|...#.|..#..|.#...|#....|#####
0 .###.|#...#|#..##|#.#.#|##..#|#...#|.###.
1 ..#..|.##..|..#..|..#..|..#..|..#..|.###.
2 .###.|#...#|....#|...#.|..#..|.#...|#####
3 ####.|....#|....#|.###.|....#|....#|####.
4 ...#.|..##.|.#.#.|#..#.|#####|...#.|...#.
5 #####|#....|####.|....#|....#|#...#|.###.
6 .###.|#....|#....|####.|#...#|#...#|.###.
7 #####|....#|...#.|..#..|.#...|.#...|.#...
8 .###.|#...#|#...#|.###.|#...#|#...#|.###.
9 .###.|#...#|#...#|.####|....#|....#|.###.
- .....|.....|.....|#####|.....|.....|.....
_ .....|.....|.....|.....|.....|.....|#####
. .....|.....|.....|.....|.....|..#..|..#..
: .....|..#..|..#..|.....|..#..|..#..|.....
/ ....#|....#|...#.|..#..|.#...|#....|#....
[ .###.|.#...|.#...|.#...|.#...|.#...|.###.
] .###.|...#.|...#.|...#.|...#.|...#.|.###.
( ..#..|.#...|#....|#....|#....|.#...|..#..
) ..#..|...#.|....#|....#|....#|...#.|..#..
, .....|.....|.....|.....|..#..|..#..|.#...
+ .....|..#..|..#..|#####|..#..|..#..|.....
> #....|.#...|..#..|...#.|..#..|.#...|#....
< ....#|...#.|..#..|.#...|..#..|...#.|....#
= .....|.....|#####|.....|#####|.....|.....
"""
FONT = {line[0]: np.array([[c == "#" for c in row] for row in line[2:].split("|")])
        for line in _FONT_SRC.strip().splitlines()}


def label(img, text, scale=2):
    """Stamp text (white on a dark strip) at the top-left of img, in place."""
    text = text.upper()
    pad = 3 * scale
    w = len(text) * 6 * scale + pad * 2 - scale
    h = 7 * scale + pad * 2
    img[:h, :w] = img[:h, :w] * 0.25
    for i, ch in enumerate(text):
        g = FONT.get(ch)
        if g is None:
            continue
        glyph = np.kron(g, np.ones((scale, scale), bool))
        x0, y0 = pad + i * 6 * scale, pad
        region = img[y0:y0 + glyph.shape[0], x0:x0 + glyph.shape[1]]
        region[glyph] = 1.0


def text_at(img, text, x, y, scale=2, color=(1.0, 1.0, 1.0)):
    """Draw text (uppercased) with its top-left at (x, y), clipped to img, in place."""
    h, w = img.shape[:2]
    for i, ch in enumerate(text.upper()):
        g = FONT.get(ch)
        if g is None:
            continue
        glyph = np.kron(g, np.ones((scale, scale), bool))
        x0, y0 = int(x) + i * 6 * scale, int(y)
        gh, gw = glyph.shape
        if x0 < 0 or y0 < 0 or x0 + gw > w or y0 + gh > h:
            continue
        img[y0:y0 + gh, x0:x0 + gw][glyph] = color


def text_width(text, scale=2):
    return len(text) * 6 * scale - scale


def fit_text(text, max_px, scale=2):
    """Shorten from the left with '..' so the text fits in max_px."""
    room = max(3, (max_px + scale) // (6 * scale))
    return text if len(text) <= room else ".." + text[-(room - 2):]


# ---------------------------------------------------------------- drawing on images (numpy, anti-aliased)


def _paint(img, x0, y0, x1, y1, cov, color):
    x0, y0 = max(0, x0), max(0, y0)
    cov = cov[:y1 - y0, :x1 - x0, None] if cov.ndim == 2 else cov
    img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1 - cov) + np.array(color, np.float32) * cov


def disc(img, x, y, r, color, alpha=1.0):
    h, w = img.shape[:2]
    x0, x1 = max(0, int(math.floor(x - r - 1))), min(w, int(math.ceil(x + r + 2)))
    y0, y1 = max(0, int(math.floor(y - r - 1))), min(h, int(math.ceil(y + r + 2)))
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1]
    cov = np.clip(r + 0.5 - np.hypot(xx + 0.5 - x, yy + 0.5 - y), 0, 1) * alpha
    _paint(img, x0, y0, x1, y1, cov, color)


def ring(img, x, y, r, width, color, alpha=1.0):
    h, w = img.shape[:2]
    x0, x1 = max(0, int(math.floor(x - r - width))), min(w, int(math.ceil(x + r + width + 1)))
    y0, y1 = max(0, int(math.floor(y - r - width))), min(h, int(math.ceil(y + r + width + 1)))
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1]
    d = np.abs(np.hypot(xx + 0.5 - x, yy + 0.5 - y) - r)
    _paint(img, x0, y0, x1, y1, np.clip(width / 2 + 0.5 - d, 0, 1) * alpha, color)


def segment(img, p0, p1, width, color, alpha=1.0):
    h, w = img.shape[:2]
    pad = width / 2 + 2
    x0, x1 = max(0, int(math.floor(min(p0[0], p1[0]) - pad))), min(w, int(math.ceil(max(p0[0], p1[0]) + pad)))
    y0, y1 = max(0, int(math.floor(min(p0[1], p1[1]) - pad))), min(h, int(math.ceil(max(p0[1], p1[1]) + pad)))
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1]
    px, py = xx + 0.5 - p0[0], yy + 0.5 - p0[1]
    vx, vy = p1[0] - p0[0], p1[1] - p0[1]
    t = np.clip((px * vx + py * vy) / max(vx * vx + vy * vy, 1e-9), 0, 1)
    d = np.hypot(px - t * vx, py - t * vy)
    _paint(img, x0, y0, x1, y1, np.clip(width / 2 + 0.5 - d, 0, 1) * alpha, color)


def polyline(img, pts, width, color, alpha=1.0):
    for a, b in zip(pts[:-1], pts[1:]):
        segment(img, a, b, width, color, alpha)


def rect(img, x0, y0, x1, y1, color, alpha=1.0):
    x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(img.shape[1], int(x1)), min(img.shape[0], int(y1))
    if x1 > x0 and y1 > y0:
        img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1 - alpha) + np.array(color, np.float32) * alpha


# ---------------------------------------------------------------- scene geometry


def is_look(ob):
    return bool(ob.get("_look"))


def world_points(dg, include_ref=True, cap=6000):
    """World-space points of every visible mesh/curve/text object as the depsgraph evaluates it
    (so modifiers and armature deformation count), thinned to about `cap` per object."""
    chunks = []
    for inst in dg.object_instances:
        ob = inst.object
        orig = ob.original
        if ob.type not in GEOM or orig.hide_render or (is_look(orig) and not (include_ref and orig.get("_ref"))):
            continue
        me = ob.to_mesh()
        if me is not None and len(me.vertices):
            co = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            if len(co) > cap:
                step = len(co) // cap + 1
                extra = np.stack([co.min(0), co.max(0)])  # keep the extremes after thinning
                co = np.concatenate([co[::step], extra])
            m = np.array(inst.matrix_world)
            chunks.append(co @ m[:3, :3].T + m[:3, 3])
        ob.to_mesh_clear()
    return np.concatenate(chunks) if chunks else np.zeros((0, 3), np.float32)


def evaluated_points(include_ref=True):
    return world_points(bpy.context.evaluated_depsgraph_get(), include_ref)


def sample_points(frames, include_ref=True):
    """Union of the points over several frames, so animation can't leave the frame."""
    sc = bpy.context.scene
    keep = sc.frame_current
    pts = []
    for f in frames:
        sc.frame_set(int(f))
        pts.append(evaluated_points(include_ref))
    sc.frame_set(keep)
    return np.concatenate(pts)


def look_collection():
    col = bpy.data.collections.get(LOOK_COLLECTION)
    if col is None:
        col = bpy.data.collections.new(LOOK_COLLECTION)
        bpy.context.scene.collection.children.link(col)
    return col


def tag(ob, ref=False):
    ob["_look"] = True
    if ref:
        ob["_ref"] = True
    if ob.name not in look_collection().objects:
        look_collection().objects.link(ob)
    for c in list(ob.users_collection):
        if c is not look_collection():
            c.objects.unlink(ob)
    return ob


def principled(name, color, rough=0.8):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Roughness"].default_value = rough
    m.diffuse_color = (*color, 1)
    return m


HORIZON = (0.76, 0.76, 0.77)  # the studio sky at the horizon; the far ground fades into it


def ground_material():
    """Neutral grey floor that fades into the sky colour far from the subject, so no horizon line shows."""
    m = principled("_look_ground", (0.45, 0.45, 0.45), 0.9)
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    out = nt.nodes["Material Output"]
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    dist = nt.nodes.new("ShaderNodeVectorMath")
    dist.operation = "DISTANCE"
    flat = nt.nodes.new("ShaderNodeVectorMath")  # distance along the floor only: drop z first
    flat.operation = "MULTIPLY"
    flat.inputs[1].default_value = (1, 1, 0)
    fade = nt.nodes.new("ShaderNodeMapRange")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs[0].default_value = (*HORIZON, 1)
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(geo.outputs["Position"], flat.inputs[0])
    nt.links.new(flat.outputs[0], dist.inputs[0])
    nt.links.new(dist.outputs["Value"], fade.inputs["Value"])
    nt.links.new(fade.outputs[0], mix.inputs[0])
    nt.links.new(bsdf.outputs[0], mix.inputs[1])
    nt.links.new(em.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs[0])
    return m, {"dist": dist, "fade": fade}


def add_scale_ref():
    """A grey 1.8 m stand-in (capsule body + sphere head), feet at its origin; Studio.set_stage places it."""
    import bmesh
    mat = principled("_look_ref", (0.45, 0.45, 0.47), 0.7)
    body, head = bmesh.new(), bmesh.new()
    r, top = 0.17, 1.57
    bmesh.ops.create_uvsphere(body, u_segments=24, v_segments=17, radius=r)
    for v in body.verts:  # stretch the sphere into a capsule: halves pulled apart
        v.co.z += (top - r) if v.co.z > 0 else r
    bmesh.ops.create_uvsphere(head, u_segments=24, v_segments=14, radius=0.115)
    for v in head.verts:
        v.co.z += 1.685
    objs = []
    for name, bm in (("_look_ref_body", body), ("_look_ref_head", head)):
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me)
        bm.free()
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        me.materials.append(mat)
        ob = tag(bpy.data.objects.new(name, me), ref=True)
        objs.append(ob)
    return objs


def make_world(hdri):
    """Soft light-grey gradient (or an HDRI) as the studio sky."""
    w = bpy.data.worlds.new("_look_world")
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    nt.links.new(bg.outputs[0], out.inputs[0])
    if hdri:
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(hdri, check_existing=True)
        nt.links.new(env.outputs[0], bg.inputs[0])
        bg.inputs[1].default_value = 1.0
        return w
    coord = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    nt.links.new(coord.outputs["Generated"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], ramp.inputs[0])
    cr = ramp.color_ramp
    cr.elements[0].position, cr.elements[0].color = 0.35, (*HORIZON, 1)  # below the horizon
    cr.elements[1].position, cr.elements[1].color = 1.0, (0.92, 0.93, 0.95, 1)  # zenith
    mid = cr.elements.new(0.5)
    mid.color = (*HORIZON, 1)  # horizon
    nt.links.new(ramp.outputs[0], bg.inputs[0])
    bg.inputs[1].default_value = 1.0
    return w


def resolve_hdri(value):
    """A path to an .hdr/.exr, or the id of one fetched with `blender-craft asset get`."""
    if not value:
        return None
    if os.path.isfile(value):
        return value
    folder = os.path.join(craft.CACHE, "polyhaven", value)
    meta = os.path.join(folder, "asset.json")
    if os.path.isfile(meta):
        with open(meta) as f:
            name = json.load(f).get("files", {}).get("hdri")
        if name and os.path.isfile(os.path.join(folder, name)):
            return os.path.join(folder, name)
    raise SystemExit(f"look: --hdri {value}: not a file, and not an HDRI in the asset cache")


class Studio:
    """Camera and the three-light rig. The rig is placed relative to the camera for each view."""

    def __init__(self, own_lights, own_camera, center, diag, hdri):
        sc = bpy.context.scene
        self.own_lights, self.own_camera = own_lights, own_camera
        self.center, self.diag = Vector(center), diag
        self.lights = {}
        self.ground = self.ground_nodes = None
        self.refs = []
        if not own_camera:
            cam = bpy.data.cameras.new("_look_cam")
            cam.lens, cam.sensor_width, cam.sensor_fit = LENS, SENSOR, "HORIZONTAL"
            self.cam = tag(bpy.data.objects.new("_look_cam", cam))
            sc.camera = self.cam
        elif sc.camera is None:
            raise SystemExit("look: --own-camera, but the scene has no camera")
        else:
            self.cam = sc.camera
        if own_lights:
            return
        for ob in sc.objects:
            if ob.type == "LIGHT" and not is_look(ob):
                ob.hide_render = True
        sc.world = make_world(hdri)
        # (energy relative to key, colour, size relative to distance)
        for name, rel, color, size in (("key", 1.0, (1.0, 0.97, 0.93), 0.9),
                                       ("fill", 0.3, (0.9, 0.94, 1.0), 1.0),
                                       ("rim", 0.9, (1.0, 1.0, 1.0), 0.6)):
            light = bpy.data.lights.new("_look_" + name, "AREA")
            light.color, light.shape = color, "SQUARE"
            self.lights[name] = (tag(bpy.data.objects.new("_look_" + name, light)), rel, size)
        self.hdri = bool(hdri)
        mat, self.ground_nodes = ground_material()
        me = bpy.data.meshes.new("_look_ground")
        me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
        me.materials.append(mat)
        self.ground = tag(bpy.data.objects.new("_look_ground", me))

    def set_stage(self, lo, hi):
        """Size the studio to the subject's bounds: lights' distance, floor at its lowest point, its fade,
        the scale figure beside it. Called again per animation, whose extent differs from the first frame's."""
        center = (lo + hi) / 2
        diag = float(np.linalg.norm(hi - lo)) or 1.0
        floor_z = float(lo[2])
        self.center, self.diag = Vector(center), diag
        for ob in self.refs:
            ob.location = (float(hi[0]) + 0.35 + 0.17, float(center[1]), floor_z)
        if self.ground is None:
            return
        s = diag * 40
        for v, (dx, dy) in zip(self.ground.data.vertices, ((-1, -1), (1, -1), (1, 1), (-1, 1))):
            v.co = (center[0] + dx * s, center[1] + dy * s, 0)
        self.ground.location.z = floor_z
        self.ground_nodes["dist"].inputs[1].default_value = (center[0], center[1], 0.0)
        self.ground_nodes["fade"].inputs["From Min"].default_value = diag * 1.5
        self.ground_nodes["fade"].inputs["From Max"].default_value = diag * 5

    def place_lights(self, cam_dir):
        """Key front-left-high of the camera, fill from its right, rim from behind the subject."""
        if self.own_lights:
            return
        d = Vector((cam_dir.x, cam_dir.y, 0)).normalized()  # horizontal direction toward the camera
        right = d.cross(Vector((0, 0, 1))).normalized() * -1  # camera's right as it looks at the subject
        R = self.diag * 2.4
        dirs = {"key": d * 0.75 - right * 0.6 + Vector((0, 0, 0.75)),
                "fill": d * 0.7 + right * 0.9 + Vector((0, 0, 0.15)),
                "rim": -d * 0.8 - right * 0.3 + Vector((0, 0, 0.6))}
        base = 10.0 * R * R * (0.4 if self.hdri else 1.0)
        for name, (ob, rel, size) in self.lights.items():
            v = dirs[name].normalized()
            ob.location = self.center + v * R
            ob.rotation_euler = (-v).to_track_quat("-Z", "Y").to_euler()
            ob.data.energy = base * rel
            ob.data.size = R * size

    def point_camera(self, points, az, el):
        """Aim at the points from (az, el) and back off until they fill FILL of the frame, centred."""
        a, e = math.radians(az), math.radians(el)
        d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))  # target -> camera
        fwd = -d
        right = fwd.cross(Vector((0, 0, 1))).normalized()
        upv = right.cross(fwd).normalized()
        P = points.astype(np.float64)
        dn, rn, un = np.array(d), np.array(right), np.array(upv)
        kx = 2 * LENS / SENSOR
        ky = kx * ASPECT
        target = (P.min(0) + P.max(0)) / 2
        for _ in range(5):
            rel = P - target
            x, y, dz = rel @ rn, rel @ un, rel @ dn
            D = max((kx * np.abs(x) / FILL + dz).max(), (ky * np.abs(y) / FILL + dz).max(), 1e-3)
            depth = D - dz
            nx, ny = kx * x / depth, ky * y / depth
            target = target + rn * (nx.max() + nx.min()) / 2 * D / kx + un * (ny.max() + ny.min()) / 2 * D / ky
        cam = self.cam
        cam.location = Vector(target) + d * D
        cam.rotation_euler = fwd.to_track_quat("-Z", "Y").to_euler()
        cam.data.clip_start, cam.data.clip_end = D * 0.02, D * 200
        self.place_lights(d)


# ---------------------------------------------------------------- rendering


def render(path, w, h):
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = w, h
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    return path


def hide_subject(hidden):
    """Hide everything that is not studio (restore with show)."""
    for ob in bpy.context.scene.objects:
        if not is_look(ob) and ob.type not in ("LIGHT", "CAMERA") and not ob.hide_render:
            ob.hide_render = True
            hidden.append(ob)


def show(hidden):
    for ob in hidden:
        ob.hide_render = False
    hidden.clear()


def add_wire(dg, thickness):
    """Wireframe copies of the evaluated meshes (in world space, so thickness is in metres)."""
    mat = bpy.data.materials.new("_look_wire")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs[0].default_value = (0.02, 0.02, 0.03, 1)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(em.outputs[0], out.inputs[0])
    made = []
    for inst in dg.object_instances:
        ob = inst.object
        orig = ob.original
        if ob.type not in GEOM or orig.hide_render or is_look(orig):
            continue
        me = bpy.data.meshes.new_from_object(ob, depsgraph=dg)
        if not len(me.polygons):
            bpy.data.meshes.remove(me)
            continue
        me.transform(inst.matrix_world)
        me.materials.clear()
        me.materials.append(mat)
        w = tag(bpy.data.objects.new("_look_wire", me))
        mod = w.modifiers.new("wire", "WIREFRAME")
        mod.thickness, mod.use_replace, mod.use_even_offset, mod.use_boundary = thickness, True, True, True
        mod.offset = 0.0
        mod.material_offset = 0
        made.append(w)
    return made


def clay_material():
    return principled("_look_clay", (0.4, 0.4, 0.4), 0.85)


# ---------------------------------------------------------------- animation


def skip_studio(ob):
    return is_look(ob)


def ActionPreview(action):
    return anim_util.ActionPreview(action, skip_studio)


def pick_actions(which):
    """Actions to preview: [(name, action or None, first, last)]. None = the scene as it is."""
    sc = bpy.context.scene
    if which == "scene":
        return [("scene", None, sc.frame_start, sc.frame_end)]
    pool = [a for a in bpy.data.actions if anim_util.fcurves_of(a)]
    if which != "all":
        match = [a for a in pool if a.name == which] or [a for a in pool if a.name.lower() == which.lower()]
        if not match:
            names = ", ".join(a.name for a in pool) or "none"
            raise SystemExit(f"look: no action named {which!r}; actions: {names}")
        pool = match
    out = []
    for a in pool:
        lo, hi = a.frame_range
        out.append((a.name, a, int(round(lo)), int(round(hi))))
    return out


def safe(name):
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in name)


def blend_onion(frames, bg):
    """Frames over each other, earlier ones fainter; pixels that match the empty background stay clear."""
    out = bg.copy()
    n = len(frames)
    for i, img in enumerate(frames):
        diff = np.abs(img - bg).sum(2, keepdims=True)
        alpha = np.clip(diff * 6.0, 0, 1)
        strength = 0.15 + 0.85 * ((i / (n - 1)) ** 1.3 if n > 1 else 1.0)
        out = out * (1 - alpha * strength) + img * (alpha * strength)
    return out


def filmstrip(tiles, size_w):
    """Grid of (label, image) tiles at up to SHEET_W wide, 4 per row."""
    n = len(tiles)
    rows = math.ceil(n / 4)
    cols = math.ceil(n / rows)  # 7 frames -> 4x2, 5 -> 3x2: as few empty slots as possible
    tw = min(SHEET_W // cols, size_w)
    th = int(round(tw / ASPECT))
    sheet = np.empty((rows * th, cols * tw, 3), np.float32)
    sheet[:] = HORIZON  # an unused slot looks like empty studio, not a failed render
    for i, (text, img) in enumerate(tiles):
        r, c = divmod(i, cols)
        tile = resize(img, tw, th).copy()
        label(tile, text, 2 if tw >= 400 else 1)
        sheet[r * th:(r + 1) * th, c * tw:(c + 1) * tw] = tile
    return sheet


PALETTE = [(1.0, 0.25, 0.25), (0.15, 0.55, 1.0), (0.1, 0.8, 0.3), (1.0, 0.65, 0.0), (0.75, 0.3, 0.95),
           (0.0, 0.8, 0.85), (1.0, 0.2, 0.65), (0.6, 0.45, 0.1), (0.95, 0.9, 0.1), (0.35, 0.35, 0.95)]
MAX_TRAILS = len(PALETTE)
MIN_TRAVEL = 0.01  # m: a point that moves less than this over the clip isn't worth a trail


def pick_trail_tracks(cands, pos, override):
    """Choose which candidate points get a trail: [index]. `override` is a list of object names or
    Armature:bone (or a bare bone name)."""
    lengths = anim_util.path_lengths(pos)
    if override:
        chosen = []
        for tok in override:
            hit = [j for j, t in enumerate(cands)
                   if (t.bone is not None and tok in (f"{t.ob.name}:{t.bone}", t.bone))
                   or (t.bone is None and tok in (t.ob.name, t.label))]
            if not hit:
                names = ", ".join(t.label if t.bone is None else f"{t.ob.name}:{t.bone}" for t in cands[:40])
                raise SystemExit(f"look: --track {tok!r}: nothing animated by that name; have: {names}")
            hit = [hit[0]] if len(hit) > 1 and cands[hit[0]].bone is None else hit[:1]
            chosen.append(hit[0])
        return chosen
    chosen, by_obj = [], {}
    for j, t in enumerate(cands):
        if t.bone is None:
            by_obj.setdefault(t.ob.name, []).append(j)
    for js in by_obj.values():  # an object's origin; its tip when the origin stays put (a pivot that swings)
        for j in js:
            if lengths[j] >= MIN_TRAVEL:
                chosen.append(j)
                break
    bones = [j for j, t in enumerate(cands) if t.bone is not None]
    hits = [j for j in bones if anim_util.TRAIL_BONES.search(cands[j].bone) and lengths[j] >= MIN_TRAVEL]
    if not hits:
        deform = [j for j in bones if cands[j].ob.data.bones[cands[j].bone].use_deform] or bones
        hits = sorted((j for j in deform if lengths[j] >= MIN_TRAVEL), key=lambda j: -lengths[j])[:6]
    chosen += hits
    if len(chosen) > MAX_TRAILS:
        keep = set(sorted(chosen, key=lambda j: -lengths[j])[:MAX_TRAILS])
        chosen = [j for j in chosen if j in keep]
    return chosen


def trail_name(t):
    return t.label


def make_trail(studio, name, action, targets, lo, hi, w, h, files, info):
    """trail-<clip>.png: the hero view at the clip's middle frame with a dot per frame for each tracked point."""
    from bpy_extras.object_utils import world_to_camera_view
    sc = bpy.context.scene
    cands = anim_util.candidate_tracks(action, targets)
    frames = list(range(lo, hi + 1))
    pos = anim_util.sample_tracks(cands, frames)
    override = [s.strip() for s in (spec.get("track") or "").split(",") if s.strip()]
    chosen = pick_trail_tracks(cands, pos, override)
    if not chosen:
        say(f"action {name}: nothing moves enough for a trail")
        return
    mid = lo + (hi - lo) // 2
    sc.frame_set(mid)
    bpy.context.view_layer.update()
    img = load_rgb(render(os.path.join(OUT, "_tmp", "trail.png"), w, h))
    img = img * 0.8 + 0.2 * 0.85  # wash the render out a little so the trails stand out
    cam = studio.cam
    r = max(2.5, w / 400)
    layers = []
    for k, j in enumerate(chosen):
        pts = []
        for i in range(len(frames)):
            co = world_to_camera_view(sc, cam, Vector(pos[i, j]))
            pts.append((co.x * w, (1 - co.y) * h) if co.z > 0 else None)
        layers.append((PALETTE[k], pts))
    dark = (0.05, 0.05, 0.08)
    for color, pts in layers:  # lines under the dots, dark outline then colour
        runs = [(a, b) for a, b in zip(pts[:-1], pts[1:]) if a and b]
        for a, b in runs:
            segment(img, a, b, r * 0.9 + 2.5, dark, 0.55)
        for a, b in runs:
            segment(img, a, b, r * 0.9, color, 0.9)
    for color, pts in layers:
        for i, p in enumerate(pts):
            if p is None or i == 0:
                continue
            disc(img, p[0], p[1], r + 1.6, dark, 0.8)
            disc(img, p[0], p[1], r, color)
    for color, pts in layers:  # the first frame: a big dot with a white ring
        if pts and pts[0]:
            disc(img, pts[0][0], pts[0][1], r * 1.9 + 1.5, dark, 0.8)
            disc(img, pts[0][0], pts[0][1], r * 1.9, color)
            ring(img, pts[0][0], pts[0][1], r * 1.9 + 0.5, 2.0, (1, 1, 1))
    label(img, f"trail {name} f{lo}-{hi}  shown f{mid}  1 dot per frame, ringed dot = f{lo}", 2)
    y = 44
    scale = 2
    names = [fit_text(trail_name(cands[j]), 34 * 12, scale) for j in chosen]
    rect(img, 6, y - 6, 6 + 28 + max(text_width(n, scale) for n in names) + 14, y - 6 + 22 * len(names) + 6,
         (0.1, 0.1, 0.12), 0.7)
    for k, n in enumerate(names):
        disc(img, 24, y + 7 + k * 22, 7, PALETTE[k])
        text_at(img, n, 40, y + k * 22, scale)
    fn = f"trail-{safe(name)}.png"
    save_rgb(img, os.path.join(OUT, fn))
    files[f"trail-{safe(name)}"] = fn
    info.setdefault("trails", {})[name] = [trail_name(cands[j]) for j in chosen]
    say(f"action {name}: trail of {len(chosen)} points ({', '.join(info['trails'][name])})")


AXIS_COLORS = [(1.0, 0.45, 0.4), (0.5, 0.9, 0.45), (0.45, 0.65, 1.0), (0.95, 0.85, 0.4)]
TICK_STEPS = (1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 30, 48, 60, 100, 200, 500)
MAX_PANELS = 24


def fmt(v):
    s = f"{0.0 if abs(v) < 1e-3 else v:.3g}"
    return "0" if s in ("-0", "0") else s


def draw_panel(img, x0, y0, pw, ph, title, unit, frames, vals, keys, color, cyclic, f0, f1):
    """One small multiple: the curve sampled per frame, its keys, the frame ticks, min/max printed."""
    rect(img, x0 + 2, y0 + 2, x0 + pw - 2, y0 + ph - 2, (0.2, 0.2, 0.23))
    text_at(img, fit_text(title, pw - 16), x0 + 8, y0 + 7, 2)
    vmin = min(float(vals.min()), min((v for _, v in keys), default=1e9))
    vmax = max(float(vals.max()), max((v for _, v in keys), default=-1e9))
    text_at(img, f"min {fmt(vmin)} max {fmt(vmax)} {unit}".strip(), x0 + 8, y0 + 27, 2, (0.75, 0.75, 0.8))
    px0, px1 = x0 + 12, x0 + pw - 12
    py0, py1 = y0 + 50, y0 + ph - 30
    rect(img, px0 - 4, py0 - 4, px1 + 4, py1 + 4, (0.13, 0.13, 0.15))
    pad = (vmax - vmin) * 0.08 or 1.0
    lo_v, hi_v = vmin - pad, vmax + pad
    span = max(f1 - f0, 1)

    def X(f):
        return px0 + (f - f0) / span * (px1 - px0)

    def Y(v):
        return py1 - (v - lo_v) / (hi_v - lo_v) * (py1 - py0)

    if lo_v < 0 < hi_v:
        rect(img, px0 - 4, Y(0), px1 + 4, Y(0) + 1, (0.4, 0.4, 0.45))
    if cyclic:  # dashed line at the starting value: the loop should come back to it
        yv = Y(vals[0])
        for xs in range(int(px0), int(px1), 10):
            rect(img, xs, yv, min(xs + 5, px1), yv + 1, (0.85, 0.85, 0.5), 0.8)
    step = next((s for s in TICK_STEPS if (f1 - f0) / s <= 12), TICK_STEPS[-1])
    per_px = (px1 - px0) / span
    for f in range(int(f0), int(f1) + 1):
        major = (f - f0) % step == 0 or f == f1
        if per_px >= 3 or major:
            rect(img, X(f), py1 + 4, X(f) + 1, py1 + (11 if major else 7), (0.65, 0.65, 0.7) if major else (0.4, 0.4, 0.45))
    last = int(f1 - 1) if cyclic else int(f1)
    for f in sorted({int(f0), last} | set(range(int(f0), last + 1, step))):
        t = str(f)
        near_end = min(abs(f - f0), abs(f - last)) * per_px < 2.2 * 12 * len(str(last))
        if f in (f0, last) or (per_px * step >= 30 and not near_end):
            tx = min(max(X(f) - text_width(t) / 2, x0 + 4), x0 + pw - 4 - text_width(t))
            text_at(img, t, tx, py1 + 13, 2, (0.75, 0.75, 0.8))
    pts = [(X(f), Y(v)) for f, v in zip(frames, vals)]
    n_main = len(pts) - (1 if cyclic else 0)
    polyline(img, pts[:n_main], 2.0, color)
    if cyclic:
        polyline(img, pts[n_main - 1:], 2.0, (1.0, 0.6, 0.2))
        ring(img, pts[-1][0], pts[-1][1], 4.5, 1.8, (1.0, 0.6, 0.2))
    for f, v in keys:
        if f0 <= f <= f1:
            disc(img, X(f), Y(v), 4.5, (0.05, 0.05, 0.08))
            disc(img, X(f), Y(v), 3.2, (1, 1, 1))


def make_curves(name, action, lo, hi, files, info):
    """curves-<clip>.png: small multiples of every animated channel, biggest range first."""
    chans = anim_util.channels(action)
    fcs = [fc for _, fc in chans]
    owners = {slot.identifier for slot, _ in chans if slot is not None}
    cyclic = bool(action.use_cyclic or anim_util.has_cycles(action))
    frames = np.arange(lo, hi + (2 if cyclic else 1))
    items, static = [], 0
    quats = {}  # a quaternion's four components mean nothing alone: one panel, degrees from the first frame
    for slot, fc in chans:
        group = anim_util.quat_key(slot, fc)
        if group is not None:
            quats.setdefault(group, {})[fc.array_index] = fc
    for (ident, bone, prop), comps in quats.items():
        ang = anim_util.degrees_from_first(comps, frames)
        rng = float(ang.max() - ang.min())
        if rng < 0.01:
            static += 1
            continue
        kf = sorted({round(kp.co.x) for fc in comps.values() for kp in fc.keyframe_points
                     if frames[0] <= kp.co.x <= frames[-1]})
        at_keys = anim_util.degrees_from_first(comps, [frames[0]] + kf)[1:] if kf else []
        label = (f"{ident[2:]}:" if len(owners) > 1 and ident else "") + (f"{bone}." if bone else "") + prop
        items.append({"score": rng, "label": label, "unit": f"DEG FROM F{lo}", "vals": ang, "idx": 0,
                      "keys": list(zip(kf, at_keys))})
    for slot, fc in chans:
        if anim_util.quat_key(slot, fc) is not None:
            continue
        mult, unit = anim_util.display_unit(fc.data_path)
        vals = anim_util.eval_curve(fc, frames) * mult
        rng = float(vals.max() - vals.min())
        score = rng if unit else rng * 100  # degrees, centimetres and percent compare; other units scaled to match
        if score < 0.01:
            static += 1
            continue
        owner = slot.identifier[2:] if slot is not None and len(owners) > 1 else None
        keys = [(kp.co.x, kp.co.y * mult) for kp in fc.keyframe_points]
        items.append({"score": score, "label": anim_util.channel_label(fc, fcs, owner), "unit": unit,
                      "vals": vals, "keys": keys, "idx": fc.array_index})
    top = sorted(range(len(items)), key=lambda i: -items[i]["score"])[:MAX_PANELS]
    shown = [items[i] for i in sorted(top)]
    omitted = len(items) - len(shown)
    if not shown:
        say(f"action {name}: no channel changes, no curves image")
        return
    cols = min(len(shown), 4)
    rows = math.ceil(len(shown) / cols)
    pw, ph, head = 400, 200, 62
    canvas = np.full((head + rows * ph, max(cols * pw, 1300), 3), 0.12, np.float32)  # wide enough for the header
    text_at(canvas, f"curves {name}  f{lo}-{hi}  {len(shown)} of {len(items)} changing channels shown"
            + (f", {omitted} omitted (smallest range)" if omitted else "")
            + (f", {static} static skipped" if static else ""), 8, 8, 2)
    text_at(canvas, "rotation in deg, location in cm, white dot = key. "
            + (f"cyclic: dashed = value at f{lo}; orange (f{hi}-f{hi + 1}) should end on it" if cyclic else
               "x axis = frames"), 8, 34, 2, (0.75, 0.75, 0.8))
    f1 = hi + 1 if cyclic else hi
    for i, it in enumerate(shown):
        r, c = divmod(i, cols)
        draw_panel(canvas, c * pw, head + r * ph, pw, ph, it["label"], it["unit"], frames, it["vals"], it["keys"],
                   AXIS_COLORS[it["idx"] % 4], cyclic, lo, f1)
    fn = f"curves-{safe(name)}.png"
    save_rgb(canvas, os.path.join(OUT, fn))
    files[f"curves-{safe(name)}"] = fn
    info.setdefault("curves", {})[name] = {"shown": len(shown), "changing": len(items), "omitted": omitted,
                                           "static": static, "labels": [it["label"] for it in shown]}
    say(f"action {name}: curves of {len(shown)}/{len(items)} channels" + (f" ({omitted} omitted)" if omitted else ""))


def animate(studio, actions, size, files, info):
    """Filmstrip, onion skin and (with video) every frame, for each action."""
    sc = bpy.context.scene
    nframes = spec.get("frames") or 8
    aw = max(2, (size // 2) // 2 * 2)  # animation work size: half the stills, even for ffmpeg
    ah = max(2, int(round(aw / ASPECT)) // 2 * 2)
    fps = sc.render.fps / (sc.render.fps_base or 1)
    info["fps"] = fps
    az, el = VIEWS["hero"]
    tmp = os.path.join(OUT, "_tmp")
    os.makedirs(tmp, exist_ok=True)
    for name, action, lo, hi in actions:
        key = safe(name)
        if spec.get("curves") and action is not None:
            make_curves(name, action, lo, hi, files, info)
        preview = ActionPreview(action) if action is not None else None
        if preview is not None and not preview.targets:
            say(f"action {name}: nothing to apply it to, skipped")
            continue
        if preview is not None:
            preview.__enter__()
        try:
            total = list(range(lo, hi + 1)) or [lo]
            if isinstance(nframes, list):  # frames asked for by number, e.g. the poses that matter
                picks = sorted({int(f) for f in nframes if lo <= f <= hi}) or [int(lo)]
            else:
                picks = sorted({int(round(f)) for f in np.linspace(lo, hi, min(nframes, len(total)))})
            count = len(nframes) if isinstance(nframes, list) else nframes
            fit_frames = sorted({int(round(f)) for f in np.linspace(lo, hi, min(len(total), max(count, 12)))})
            body = sample_points(fit_frames, False)
            studio.set_stage(body.min(0), body.max(0))  # floor at the action's lowest point
            pts = sample_points(fit_frames) if studio.refs else body
            studio.point_camera(pts, az, el)
            if spec.get("trails") and action is not None:
                bpy.context.view_layer.update()
                make_trail(studio, name, action, preview.targets, lo, hi, size, int(round(size / ASPECT)), files, info)
            video = spec.get("video")
            todo = total if video else picks
            kept = {}
            vdir = os.path.join(OUT, f"frames-{key}")
            if video:
                shutil.rmtree(vdir, ignore_errors=True)
                os.makedirs(vdir)
            for i, f in enumerate(todo):
                sc.frame_set(f)
                p = os.path.join(vdir, f"{i + 1:04d}.png") if video else os.path.join(tmp, "f.png")
                render(p, aw, ah)
                if f in picks:
                    kept[f] = load_rgb(p)
            hidden = []
            if spec.get("onion"):
                sc.frame_set(picks[0])
                hide_subject(hidden)
                bg = load_rgb(render(os.path.join(tmp, "bg.png"), aw, ah))
                show(hidden)
            strip = filmstrip([(f"f{f}", kept[f]) for f in picks], aw)
            fn = f"anim-{key}.png"
            save_rgb(strip, os.path.join(OUT, fn))
            files[f"anim-{key}"] = fn
            if spec.get("onion"):
                onion = blend_onion([kept[f] for f in picks], bg)
                label(onion, f"{name} f{picks[0]}-{picks[-1]}")
                fn = f"onion-{key}.png"
                save_rgb(onion, os.path.join(OUT, fn))
                files[f"onion-{key}"] = fn
            if video:
                files[f"frames-{key}"] = f"frames-{key}/"
            info.setdefault("actions", {})[name] = {"frames": [lo, hi], "sampled": picks,
                                                      "rendered_frames": len(todo) if video else 0,
                                                      "bounds_min": [round(float(v), 4) for v in pts.min(0)],
                                                      "bounds_max": [round(float(v), 4) for v in pts.max(0)]}
            say(f"action {name}: frames {lo}-{hi}, filmstrip of {len(picks)}"
                + (f", {len(todo)} video frames" if video else ""))
        finally:
            if preview is not None:
                preview.__exit__()
    shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- sheet


def build_sheet(tiles, bg=0.12):
    """Hero big on the left, the rest in a 2-wide grid on the right. tiles: [(name, image)]."""
    hero_w = 1200
    cell_w = (SHEET_W - hero_w) // 2
    cell_h = int(round(cell_w / ASPECT))
    height = int(round(hero_w / ASPECT)) if len(tiles) > 1 else int(round(hero_w / ASPECT))
    sheet = np.full((height, SHEET_W if len(tiles) > 1 else hero_w, 3), bg, np.float32)
    layout = []

    def put(name, img, x, y, w, h):
        tile = resize(img, w - 4, h - 4).copy()
        label(tile, name, 2 if w >= 600 else 1)
        sheet[y + 2:y + h - 2, x + 2:x + w - 2] = tile
        layout.append({"name": name, "x": x, "y": y, "w": w, "h": h})

    put(tiles[0][0], tiles[0][1], 0, 0, hero_w, height)
    for i, (name, img) in enumerate(tiles[1:]):
        r, c = divmod(i, 2)
        put(name, img, hero_w + c * cell_w, r * cell_h, cell_w, cell_h)
    return sheet, layout


# ---------------------------------------------------------------- main


def clean_out():
    """Remove what an earlier look left in the folder, so nothing stale sits beside the new files."""
    for name in os.listdir(OUT):
        path = os.path.join(OUT, name)
        if os.path.isdir(path) and name.startswith(("frames-", "_tmp")):
            shutil.rmtree(path, ignore_errors=True)
        elif os.path.isfile(path) and (name in ("look.json", "sheet.png", "clay.png", "wire.png")
                                       or name.split(".")[0] in VIEWS or name.startswith(("anim-", "onion-", "trail-", "curves-"))):
            os.remove(path)


def main():
    sc = craft.load.source(spec)
    sc = bpy.context.scene
    size = spec.get("size") or 1600
    if isinstance(size, (list, tuple)):
        size = size[0]
    size = int(size)
    w, h = size, int(round(size / ASPECT))
    craft.render.setup(sc, engine=spec.get("engine") or "eevee", samples=spec.get("samples"), size=(w, h))
    os.makedirs(OUT, exist_ok=True)
    clean_out()
    files, info = {}, {}

    # `collection`: show only that one (plus lights/cameras, which are handled separately)
    if spec.get("collection"):
        col = bpy.data.collections.get(spec["collection"])
        if col is None:
            raise SystemExit(f"look: no collection named {spec['collection']!r}; have: "
                             + ", ".join(c.name for c in bpy.data.collections))
        keep = set(col.all_objects)
        for ob in sc.objects:
            if ob not in keep and ob.type not in ("LIGHT", "CAMERA"):
                ob.hide_render = True
                ob.hide_viewport = True
        bpy.context.view_layer.update()

    if spec.get("frame") is not None:
        sc.frame_set(int(spec["frame"]))

    pts = evaluated_points(include_ref=False)
    if not len(pts):
        raise SystemExit("look: nothing to look at: no visible mesh, curve or text objects")
    lo, hi = pts.min(0), pts.max(0)
    center, diag = (lo + hi) / 2, float(np.linalg.norm(hi - lo)) or 1.0

    own_lights, own_camera = bool(spec.get("own_lights")), bool(spec.get("own_camera"))
    hdri = None if own_lights else resolve_hdri(spec.get("hdri"))
    studio = Studio(own_lights, own_camera, center, diag, hdri)

    if spec.get("scale_ref"):
        studio.refs = add_scale_ref()
    studio.set_stage(lo, hi)
    bpy.context.view_layer.update()

    # views; with the scene's own camera there is just the one
    names = [v.strip() for v in (spec.get("views") or "hero").split(",") if v.strip()]
    for v in names:
        if v not in VIEWS:
            raise SystemExit(f"look: unknown view {v!r}; views: {', '.join(VIEWS)}")
    if own_camera:
        names = ["camera"]
    elif "hero" not in names and (spec.get("clay", True) or spec.get("wire", True)):
        names = ["hero"] + names  # clay and wire are hero-view renders, so hero must exist
    fit_pts = evaluated_points(include_ref=True)

    actions = pick_actions(spec["anim"]) if spec.get("anim") else []  # fail on a bad name before rendering
    t_render = time.time()
    tiles = []
    for v in names:
        if not own_camera:
            studio.point_camera(fit_pts, *VIEWS[v])
        path = render(os.path.join(OUT, v + ".png"), w, h)
        files[v] = v + ".png"
        tiles.append((v, load_rgb(path)))
        say("rendered", v)

    hero_name = names[0] if own_camera else "hero"
    if not own_camera:
        studio.point_camera(fit_pts, *VIEWS["hero"])

    if spec.get("clay", True):
        sc.view_layers[0].material_override = clay_material()
        tiles.append(("clay", load_rgb(render(os.path.join(OUT, "clay.png"), w, h))))
        sc.view_layers[0].material_override = None
        files["clay"] = "clay.png"
        say("rendered clay")

    if spec.get("wire", True):
        span = float(np.linalg.norm(fit_pts.max(0) - fit_pts.min(0)))
        thickness = span / (w * FILL) * 1.3  # about 1.3 px wide at the render size
        wires = add_wire(bpy.context.evaluated_depsgraph_get(), thickness)
        tiles.append(("wire", load_rgb(render(os.path.join(OUT, "wire.png"), w, h))))
        files["wire"] = "wire.png"
        for ob in wires:
            bpy.data.objects.remove(ob)
        say("rendered wire")

    sheet, layout = build_sheet(tiles)
    save_rgb(sheet, os.path.join(OUT, "sheet.png"))
    files["sheet"] = "sheet.png"

    if spec.get("anim"):
        if not actions:
            say("no animation found (no actions with keyframes)")
        else:
            animate(studio, actions, size, files, info)

    now = time.time()
    meta = {
        "files": files,
        "views": [t[0] for t in tiles],
        "tiles": layout,
        "sheet_size": [int(sheet.shape[1]), int(sheet.shape[0])],
        "hero_view": hero_name,
        "bounds": {"min": [round(float(v), 4) for v in lo], "max": [round(float(v), 4) for v in hi],
                   "size": [round(float(v), 4) for v in (hi - lo)], "frame": sc.frame_current},
        "engine": sc.render.engine,
        "fps": info.get("fps", sc.render.fps / (sc.render.fps_base or 1)),
        "frame_ranges": {k: v["frames"] for k, v in info.get("actions", {}).items()},
        "actions": info.get("actions", {}),
        "trails": info.get("trails", {}),
        "curves": info.get("curves", {}),
        "scene_frame_range": [sc.frame_start, sc.frame_end],
        "render_size": [w, h],
        "render_seconds": round(now - t_render, 1),
        "total_seconds": round(now - T0, 1),
    }
    with open(os.path.join(OUT, "look.json"), "w") as f:
        json.dump(meta, f, indent=1)
    say(f"done in {meta['total_seconds']}s (render {meta['render_seconds']}s)")


main()
