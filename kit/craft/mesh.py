"""Meshes from code, without the 3D view: primitives, lathes, sweeps and extrusions, then a finish.

Every builder returns a linked object whose origin is where `at` puts it. `base=True` (the default for
things that stand on something) puts the origin at the bottom centre, so z=0 is the ground. Raw
primitives look like programmer art; call `finish()` on hard-surface parts so their edges catch light, and
`handmade()` before it on anything that should look shaped by hand (a lean, a wobble, uneven corners). Cloth
(`drape`, `banner`) and sacks (`sack`) are built, folded and given thickness for you.
"""

import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector, noise

from . import scene


def _obj(name, bm, at, coll, mat):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.location = at
    scene.link(obj, coll)
    if mat is not None:
        assign(obj, mat)
    return obj


def assign(obj, mat, faces=None):
    """Give `obj` material `mat`: on every face, or only on `faces` (indices), added as a new slot."""
    mats = obj.data.materials
    if faces is None and len(mats) <= 1:
        if mats:
            mats[0] = mat
        else:
            mats.append(mat)
        return obj
    if mat.name not in [m.name for m in mats if m]:
        mats.append(mat)
    index = [m.name if m else None for m in mats].index(mat.name)
    for i in faces if faces is not None else range(len(obj.data.polygons)):
        obj.data.polygons[i].material_index = index
    return obj


def box(name, size=(1, 1, 1), at=(0, 0, 0), base=True, mat=None, coll=None, taper=1.0):
    """A box of `size` (width, depth, height). `taper` is the top face's scale against the bottom one (1 =
    straight, 0.8 = a battered tower or plinth, narrower at the top); `size` is then the bottom's width and depth."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    sx, sy, sz = size
    bmesh.ops.scale(bm, vec=(sx, sy, sz), verts=bm.verts)
    for v in bm.verts:
        k = 1 + (taper - 1) * (v.co.z / sz + 0.5)  # 1 at the bottom, `taper` at the top
        v.co.x, v.co.y = v.co.x * k, v.co.y * k
    if base:
        bmesh.ops.translate(bm, vec=(0, 0, sz / 2), verts=bm.verts)
    return _obj(name, bm, at, coll, mat)


def cylinder(name, radius=0.5, depth=1.0, verts=32, at=(0, 0, 0), base=True, radius_top=None, cap=True,
             mat=None, coll=None):
    """A cylinder, or a cone/frustum when `radius_top` differs."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=cap, segments=verts, radius1=radius,
                          radius2=radius if radius_top is None else radius_top, depth=depth)
    if base:
        bmesh.ops.translate(bm, vec=(0, 0, depth / 2), verts=bm.verts)
    return _obj(name, bm, at, coll, mat)


def sphere(name, radius=0.5, segments=32, rings=16, at=(0, 0, 0), base=False, mat=None, coll=None):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segments, v_segments=rings, radius=radius)
    if base:
        bmesh.ops.translate(bm, vec=(0, 0, radius), verts=bm.verts)
    return _obj(name, bm, at, coll, mat)


def blob(name, size=(0.5, 0.5, 0.5), at=(0, 0, 0), base=True, taper=0.0, detail=4, mat=None, coll=None):
    """A soft rounded body with no poles: a subdivided cube pushed out to an ellipsoid of `size` (full
    width, depth, height). The start for creatures, heads, fruit, cushions, pebbles and anything that
    will be smoothed: lathes and UV spheres pinch at their poles under subdivision, this doesn't.
    `taper` > 0 makes it wider at the bottom and narrower at the top (an egg or a pear, 0.2-0.4);
    `detail` is the cuts per cube edge."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=detail, use_grid_fill=True)
    sx, sy, sz = (d / 2 for d in size)
    for v in bm.verts:
        n = v.co.normalized()
        width = 1.0 - taper * n.z  # z in -1..1: wider below, narrower above
        v.co = Vector((n.x * sx * width, n.y * sy * width, n.z * sz))
        if base:
            v.co.z += sz
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    obj = _obj(name, bm, at, coll, mat)
    obj.data.shade_smooth()
    return obj


def ico(name, radius=0.5, subdivisions=2, at=(0, 0, 0), mat=None, coll=None):
    """An icosphere: the start for rocks (with `displace`) and anything lumpy."""
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdivisions, radius=radius)
    return _obj(name, bm, at, coll, mat)


def torus(name, major=0.5, minor=0.1, segments=48, sides=16, at=(0, 0, 0), mat=None, coll=None):
    bm = bmesh.new()
    ring = []
    for i in range(segments):
        a = 2 * math.pi * i / segments
        row = []
        for j in range(sides):
            b = 2 * math.pi * j / sides
            r = major + minor * math.cos(b)
            row.append(bm.verts.new((r * math.cos(a), r * math.sin(a), minor * math.sin(b))))
        ring.append(row)
    for i in range(segments):
        for j in range(sides):
            a, b = ring[i], ring[(i + 1) % segments]
            bm.faces.new((a[j], b[j], b[(j + 1) % sides], a[(j + 1) % sides]))
    return _obj(name, bm, at, coll, mat)


def lathe(name, profile, segments=32, at=(0, 0, 0), mat=None, coll=None, close=True):
    """Spin a profile of (radius, z) points round +Z: vases, bottles, columns, lamp shades, wheels.

    List the points bottom to top. A point at radius 0 closes that end, so a closed profile (radius 0 at
    both ends: a capsule, a dome on a stem, a spindle) makes a sealed solid. An open end gets a flat cap
    (`close=False` leaves it open: a bowl, a pipe). A good silhouette comes from the profile, so give it
    lips, bulges and steps rather than a straight line.
    """
    bm = bmesh.new()
    rings = []
    points = []
    for r, z in profile:  # coincident points would leave loose and doubled vertices
        r = 0.0 if r <= 1e-6 else r
        if not points or abs(points[-1][0] - r) > 1e-6 or abs(points[-1][1] - z) > 1e-6:
            points.append((r, z))
    for r, z in points:
        if r <= 1e-6:
            rings.append([bm.verts.new((0, 0, z))])
            continue
        rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / segments),
                                    r * math.sin(2 * math.pi * i / segments), z)) for i in range(segments)])
    for lower, upper in zip(rings, rings[1:]):
        for i in range(segments):
            j = (i + 1) % segments
            if len(lower) == 1 and len(upper) == 1:
                continue
            if len(lower) == 1:
                bm.faces.new((lower[0], upper[i], upper[j]))
            elif len(upper) == 1:
                bm.faces.new((lower[i], lower[j], upper[0]))
            else:
                bm.faces.new((lower[i], lower[j], upper[j], upper[i]))
    if close:
        for ring, flip in ((rings[0], True), (rings[-1], False)):
            if len(ring) > 2:
                bm.faces.new(list(reversed(ring)) if flip else ring)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _obj(name, bm, at, coll, mat)


def extrude(name, outline, depth, at=(0, 0, 0), mat=None, coll=None, axis="Z"):
    """Extrude a closed 2D outline [(x, y), ...] by `depth` along `axis`, centred on that axis for X and Y:
    'Z' (outline on the ground, extruded up), 'Y' (outline seen from the front, x right and y up: signs,
    blades, gears), 'X' (outline seen from the side, given as (y, z): arched lids, rockers)."""
    bm = bmesh.new()
    bottom = [bm.verts.new((x, y, 0)) for x, y in outline]
    face = bm.faces.new(bottom)
    bmesh.ops.recalc_face_normals(bm, faces=[face])
    if face.normal.z > 0:
        face.normal_flip()
    ext = bmesh.ops.extrude_face_region(bm, geom=[face])
    top = [v for v in ext["geom"] if isinstance(v, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=(0, 0, depth), verts=top)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if axis == "Y":
        bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=Matrix.Rotation(math.radians(90), 3, "X"))
        bmesh.ops.translate(bm, vec=(0, depth / 2, 0), verts=bm.verts)
    elif axis == "X":
        # Outline (u, v) becomes (y, z); extruded along +X, then centred.
        for v in bm.verts:
            u, w, d = v.co
            v.co = (d - depth / 2, u, w)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _obj(name, bm, at, coll, mat)


def sweep(name, points, radius=0.05, profile_sides=12, smooth=True, at=(0, 0, 0), mat=None, coll=None,
          taper=None, closed=False):
    """A tube through a path of points: handles, ropes, pipes, cables, horns, branches.

    `taper` is a list of radius multipliers along the path (start to end), for horns and branches.
    Built from a curve with a bevel, then turned into a mesh so it finishes and exports like any other.
    """
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = radius
    cu.bevel_resolution = max(1, profile_sides // 4 - 1)
    cu.use_fill_caps = not closed
    # A Bezier spline with auto handles passes through every point (NURBS would only pass near them).
    if smooth:
        sp = cu.splines.new("BEZIER")
        sp.bezier_points.add(len(points) - 1)
        for i, p in enumerate(points):
            bp = sp.bezier_points[i]
            bp.co = p
            bp.handle_left_type = bp.handle_right_type = "AUTO"
            bp.radius = taper[i] if taper else 1.0
    else:
        sp = cu.splines.new("POLY")
        sp.points.add(len(points) - 1)
        for i, p in enumerate(points):
            sp.points[i].co = (*p, 1.0)
            sp.points[i].radius = taper[i] if taper else 1.0
    sp.use_cyclic_u = closed
    sp.resolution_u = 12
    tmp = bpy.data.objects.new(name + "_curve", cu)
    scene.link(tmp)
    deps = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(tmp.evaluated_get(deps))
    bpy.data.objects.remove(tmp)
    bpy.data.curves.remove(cu)
    me.name = name
    # The curve's caps come out as separate faces: weld them on and point every face outwards.
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.location = at
    scene.link(obj, coll)
    me.shade_smooth()
    if mat is not None:
        assign(obj, mat)
    return obj


def from_data(name, verts, faces, at=(0, 0, 0), mat=None, coll=None):
    """A mesh from vertex positions and faces (lists of vertex indices)."""
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], [tuple(f) for f in faces])
    me.validate()
    obj = bpy.data.objects.new(name, me)
    obj.location = at
    scene.link(obj, coll)
    if mat is not None:
        assign(obj, mat)
    return obj


# ---------------------------------------------------------------- finishing


def finish(obj, bevel=0.02, segments=3, angle=35, weighted=True, profile=0.5, uneven=0.0, seed=0):
    """Make a hard-surface part read as real: bevel the sharp edges so they catch light, smooth the
    shading by angle, and weight the normals so flat faces stay flat.

    `bevel` is in metres (an edge on a real object is rarely sharper than a few millimetres; stylised
    and game props read better with 2-5% of the part's size). It's capped at 30% of the part's
    thinnest side, so thin plates and straps don't fold over. `angle` is the edge angle in degrees
    above which an edge is beveled and kept sharp. `uneven` (0..1, 0.3-0.6 for worn or hand-cut things)
    gives every beveled edge a random share of the bevel, between 1 - uneven and 1 of it, so edges look
    worn unevenly (`seed` picks which).
    """
    apply_scale(obj)
    me = obj.data
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(angle))
    # A bevel wider than about a third of the thinnest side folds over itself (zero-area faces).
    thinnest = min(d for d in obj.dimensions if d > 1e-6) if any(d > 1e-6 for d in obj.dimensions) else 0
    bevel = min(bevel, thinnest * 0.3) if thinnest else bevel
    if bevel > 0:
        b = obj.modifiers.new("Bevel", "BEVEL")
        b.width = bevel
        b.segments = segments
        b.limit_method = "ANGLE"
        b.angle_limit = math.radians(angle)
        b.profile = profile
        b.miter_outer = "MITER_ARC"
        b.harden_normals = True
        b.use_clamp_overlap = True
        if uneven > 0:
            _uneven_weights(me, angle, min(uneven, 1.0), seed)
            b.limit_method = "WEIGHT"
    if weighted:
        w = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
        w.keep_sharp = True
        w.weight = 50
    return obj


def _uneven_weights(me, angle, uneven, seed):
    """Bevel weights: 0 on edges flatter than `angle`, a random 1 - uneven .. 1 on the sharper ones."""
    rnd = random.Random(seed)
    bm = bmesh.new()
    bm.from_mesh(me)
    limit = math.radians(angle)
    weights = [rnd.uniform(1.0 - uneven, 1.0) if len(e.link_faces) == 2 and e.calc_face_angle(0.0) > limit
               else 0.0 for e in bm.edges]
    bm.free()
    attr = me.attributes.get("bevel_weight_edge") or me.attributes.new("bevel_weight_edge", "FLOAT", "EDGE")
    attr.data.foreach_set("value", weights)


def smooth(obj, levels=2, crease_edges=None, angle=None):
    """Subdivision surface for organic or soft shapes. Keep the cage low-poly; crease chosen edges
    (indices) to hold them tight, or set `angle` to crease every edge sharper than it."""
    me = obj.data
    me.shade_smooth()
    if crease_edges or angle:
        attr = me.attributes.get("crease_edge") or me.attributes.new("crease_edge", "FLOAT", "EDGE")
        bm = bmesh.new()
        bm.from_mesh(me)
        sharp = set(crease_edges or [])
        if angle:
            for e in bm.edges:
                if len(e.link_faces) == 2 and e.calc_face_angle(0) > math.radians(angle):
                    sharp.add(e.index)
        bm.free()
        for i in sharp:
            attr.data[i].value = 1.0
    s = obj.modifiers.new("Subdivision", "SUBSURF")
    s.levels = levels
    s.render_levels = levels
    return obj


def mirror(obj, axis="X", merge=0.001):
    """Mirror modifier: model one half, get both. Model the +X half with its centre seam at x=0."""
    m = obj.modifiers.new("Mirror", "MIRROR")
    m.use_axis = [a in axis for a in "XYZ"]
    m.use_clip = True
    m.merge_threshold = merge
    return obj


def array(obj, count, offset=(1, 0, 0), relative=True):
    """Array modifier: `count` copies, each `offset` apart (a multiple of the part's size if `relative`)."""
    a = obj.modifiers.new("Array", "ARRAY")
    a.count = count
    a.use_relative_offset = relative
    a.use_constant_offset = not relative
    if relative:
        a.relative_offset_displace = offset
    else:
        a.constant_offset_displace = offset
    return obj


def solidify(obj, thickness=0.02, offset=-1, even=True):
    """Give a surface (cloth, a leaf, a shell, a panel) a real thickness so it isn't paper-thin. `even` keeps the
    thickness the same round bends; turn it off for cloth with sharp hem teeth, where it can blow a corner up."""
    s = obj.modifiers.new("Solidify", "SOLIDIFY")
    s.thickness = thickness
    s.offset = offset
    s.use_even_offset = even
    return obj


def boolean(obj, cutter, operation="DIFFERENCE", hide=True):
    """Cut `cutter` from `obj` (or UNION/INTERSECT). The cutter is hidden from renders but kept, so
    the cut stays live; `apply()` makes it permanent. Use exact booleans on closed meshes only."""
    b = obj.modifiers.new("Boolean", "BOOLEAN")
    b.object = cutter
    b.operation = operation
    b.solver = "EXACT"
    if hide:
        cutter.hide_render = True
        cutter.display_type = "WIRE"
    # Put the cut before bevel and weighted normals, so its edges are beveled too.
    while obj.modifiers.find(b.name) > 0 and obj.modifiers[obj.modifiers.find(b.name) - 1].type in (
            "BEVEL", "WEIGHTED_NORMAL"):
        obj.modifiers.move(obj.modifiers.find(b.name), obj.modifiers.find(b.name) - 1)
    return obj


def apply(obj, remove_cutters=True):
    """Apply every modifier: the evaluated mesh becomes the object's own mesh. Boolean cutters that
    nothing else uses are deleted (with `remove_cutters`), so none is left lying in the scene."""
    cutters = [m.object for m in obj.modifiers if m.type == "BOOLEAN" and m.object] if remove_cutters else []
    deps = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(obj.evaluated_get(deps), preserve_all_data_layers=True,
                                         depsgraph=deps)
    old = obj.data
    obj.modifiers.clear()
    obj.data = me
    if old.users == 0:
        bpy.data.meshes.remove(old)
    for cutter in cutters:
        still_used = any(m.type == "BOOLEAN" and m.object == cutter for o in bpy.data.objects for m in o.modifiers)
        if not still_used:
            bpy.data.objects.remove(cutter)
    return obj


def apply_scale(obj):
    """Bake the object's scale into its mesh, so bevels, modifiers and exports see true sizes."""
    if obj.type != "MESH" or tuple(obj.scale) == (1.0, 1.0, 1.0):
        return obj
    obj.data.transform(Matrix.Diagonal((*obj.scale, 1.0)))
    obj.scale = (1, 1, 1)
    return obj


def join(objects, name=None):
    """Join meshes into the first one, keeping where each sits (object transforms are handled) and their
    materials. Every object's modifiers are applied first (`apply()`, cutters removed), so bevels and
    mirrors survive. For web and game assets, join static parts that share a material: every separate
    mesh is a draw call."""
    for obj in objects:
        if obj.modifiers:
            apply(obj)
    target = objects[0]
    with bpy.context.temp_override(active_object=target, selected_editable_objects=objects,
                                   selected_objects=objects):
        bpy.ops.object.join()
    if name:
        target.name = name
        target.data.name = name
    return target


def displace(obj, strength=0.1, scale=0.6, detail=4, seed=0):
    """Push vertices along their normals by fractal noise: rocks, terrain, dents, organic wobble.
    Needs enough vertices to show (an `ico` at 3-4 subdivisions, or `smooth` first). Applied at once."""
    me = obj.data
    off = Vector((seed * 17.3, seed * 5.1, seed * 9.7))
    for v in me.vertices:
        n = noise.fractal(v.co / scale + off, 0.5, 2.0, detail)
        v.co += v.normal * n * strength
    me.update()
    return obj


def jitter(obj, amount=0.005, seed=0):
    """Nudge every vertex a little at random, so stacked boards, stones and bricks don't look machined."""
    rnd = random.Random(seed)
    for v in obj.data.vertices:
        v.co += Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1))) * amount
    obj.data.update()
    return obj


# ---------------------------------------------------------------- hand-made shapes
#
# Perfect boxes, capsules and spheres read as programmer art. These helpers bend a machined part off its
# axes the way a modeller's hand would: a lean, a sag, a lumpy surface, corners that don't match. Everything
# is seeded and deterministic, in metres, and scales to the part's own size.


def _cut(bm, axis, cell):
    """Slice `bm` with planes across local `axis` (0, 1, 2) wherever its vertices are more than `cell` apart,
    so a flat or long part has enough vertices to bend."""
    levels = sorted({round(v.co[axis], 5) for v in bm.verts})
    planes = []
    for lo, hi in zip(levels, levels[1:]):
        n = min(14, round((hi - lo) / cell) - 1)
        planes += [lo + (hi - lo) * (i + 1) / (n + 1) for i in range(n)]
    normal = Vector((0.0, 0.0, 0.0))
    normal[axis] = 1.0
    for p in planes:
        centre = Vector((0.0, 0.0, 0.0))
        centre[axis] = p
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=1e-6,
                               plane_co=centre, plane_no=normal)


def _smooth01(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def _hand(bm, amount, seed, pin=True, lean=1.0):
    """Machined to hand-made, in place on a bmesh, all scaled to the part's own size (see `handmade`)."""
    if amount <= 0 or not bm.verts:
        return
    rnd = random.Random(seed)
    lo = Vector([min(v.co[i] for v in bm.verts) for i in range(3)])
    hi = Vector([max(v.co[i] for v in bm.verts) for i in range(3)])
    dims = hi - lo
    gm = max((max(dims.x, 1e-3) * max(dims.y, 1e-3) * max(dims.z, 1e-3)) ** (1 / 3), 1e-3)  # the part's size
    longest = max(dims)
    height = max(dims.z, 1e-6)
    # Corners (three sharp edges meet) get a nudge of their own, so no two match. A corner of a box or a
    # stone has a long sharp edge; the shoulder or cap of a loft, lathe or blob is only many short ones, and
    # nudging those one by one bites notches out of a smooth surface.
    corner = bm.verts.layers.int.new("hm_corner")
    limit = math.radians(40)
    for v in bm.verts:
        sharp = [e.calc_length() for e in v.link_edges if len(e.link_faces) == 2 and e.calc_face_angle(0.0) > limit]
        v[corner] = 1 if len(sharp) >= 3 and max(sharp) >= 0.07 * longest else 0
    for axis in range(3):
        _cut(bm, axis, longest / 7)
    bm.normal_update()
    # A low-frequency wobble along the normals, at most about 2% of the part's size.
    wave = 0.7 * max(gm, 0.5 * longest)
    off = Vector((rnd.uniform(0, 100), rnd.uniform(0, 100), rnd.uniform(0, 100)))
    wob = [noise.noise(v.co / wave + off) + 0.5 * noise.noise(v.co * 2.3 / wave + off * 1.7) for v in bm.verts]
    peak = max((abs(w) for w in wob), default=1.0) or 1.0
    amp = 0.02 * gm * amount
    for v, w in zip(bm.verts, wob):
        d = v.normal * (w / peak * amp)
        if v[corner]:  # each axis by its own share of the part's size: a thin plate's ends still shift
            d += Vector([rnd.uniform(-1, 1) * 0.015 * amount * (0.5 * gm + 0.5 * dims[i]) for i in range(3)])
        if pin:  # the bottom stays flat on its level: no floating, no sinking
            d.z *= _smooth01((v.co.z - lo.z) / (0.15 * height))
        v.co += d
    # A slight lean (a shear that grows with height) and an uneven taper, about the bottom centre.
    cx, cy = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2
    heading = rnd.uniform(0, 2 * math.pi)
    tilt = lean * amount * rnd.uniform(0.01, 0.022)
    lx, ly = math.cos(heading) * tilt, math.sin(heading) * tilt
    # the taper shifts a face's edge by k times half its width, over the part's height: on a long thin
    # board that shears its ends apart, so it shrinks with how flat the part is
    kx, ky = (amount * rnd.uniform(-0.07, 0.07) * min(1.0, height / max(dims[i], 1e-6)) for i in range(2))
    for v in bm.verts:
        up = v.co.z - lo.z
        t = up / height
        v.co.x = cx + (v.co.x - cx) * (1 + kx * t) + lx * up
        v.co.y = cy + (v.co.y - cy) * (1 + ky * t) + ly * up
    if pin:
        low = min(v.co.z for v in bm.verts)
        if abs(low - lo.z) > 1e-6:
            for v in bm.verts:
                v.co.z += lo.z - low
    bm.verts.layers.int.remove(corner)


def handmade(obj, amount=1.0, seed=0):
    """Take a built part from machined to hand-made: call it after building the part and before `finish()`,
    and before turning or placing it (it works in the part's own axes, z up). It slices flat faces so
    they can bend, then adds a low-frequency wobble along the normals (about 2% of the part's size at
    amount 1), a slight lean and uneven taper, and a nudge to every corner so no two match. The bottom
    stays on its level (a footing doesn't float or sink) and the size stays within a few percent, so
    layouts hold. `amount` 0.3-0.6 for small parts and characters, 1 for walls and props, 1.5-2.5 for
    rough stone, 0 changes nothing. Different `seed`s give each copy its own wobble."""
    if amount <= 0:
        return obj
    apply_scale(obj)
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    _hand(bm, amount, seed)
    bm.to_mesh(me)
    bm.free()
    me.update()
    return obj


def _deform(obj, method, degrees, axis):
    apply_scale(obj)
    i = "XYZ".index(axis.upper())
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    extent = max(v.co[i] for v in bm.verts) - min(v.co[i] for v in bm.verts)
    if extent > 1e-6:
        _cut(bm, i, extent / 14)  # a part with few vertices along the axis would only kink
    bm.to_mesh(me)
    bm.free()
    mod = obj.modifiers.new(method.title(), "SIMPLE_DEFORM")
    mod.deform_method = method
    mod.angle = math.radians(degrees)
    mod.deform_axis = axis.upper()
    with bpy.context.temp_override(object=obj, active_object=obj, selected_objects=[obj],
                                   selected_editable_objects=[obj]):
        bpy.ops.object.modifier_apply(modifier=mod.name)
    bm = bmesh.new()  # slicing and deforming a handmade part can leave faces pointing in
    bm.from_mesh(obj.data)
    if all(len(e.link_faces) == 2 for e in bm.edges):  # "outward" only means something on a closed mesh
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return obj


def bend(obj, degrees, axis="Z"):
    """Bend a part along `axis` by `degrees` in total, applied at once: a sagging ridge, a bowed plank, a
    slouched pack, a drooping branch. It bends about the object's origin, which stays put: with the origin
    at the middle both ends curve the same way (X and Y: a positive angle droops the ends, a negative one
    lifts them; Z: a positive angle curves them toward -X), with it at one end the far end swings. 3-12
    degrees reads as a sag, 20+ as a curve. Slices the part along the axis first if it has few vertices."""
    return _deform(obj, "BEND", degrees, axis)


def twist(obj, degrees, axis="Z"):
    """Twist a part about `axis` by `degrees` from end to end, applied at once: a wrung rope, a warped
    board (2-6 degrees), a spiral column. Turns about the object's origin; slices along the axis first."""
    return _deform(obj, "TWIST", degrees, axis)


def _frame(a, b, hint, hint_is):
    """Right-handed axes (x, y, z) with z along a -> b. `hint` is the wanted x ("side") or y ("normal"), made
    square to z; a hint along the line falls back to another axis."""
    z = (Vector(b) - Vector(a)).normalized()
    h = Vector(hint)
    h -= z * h.dot(z)
    if h.length < 1e-4:
        h = Vector((0, 1, 0)) if abs(z.y) < 0.9 else Vector((1, 0, 0))
        h -= z * h.dot(z)
    h.normalize()
    return (h, z.cross(h), z) if hint_is == "side" else (h.cross(z), h, z)


def _turn(obj, axes):
    obj.rotation_euler = Matrix((axes[0], axes[1], axes[2])).transposed().to_euler()
    return obj


def _interp(ts, vals, t):
    """Monotone cubic through (ts, vals): a smooth profile that never overshoots its sections."""
    if len(ts) == 1:
        return vals[0]
    t = max(ts[0], min(ts[-1], t))
    k = max(i for i in range(len(ts) - 1) if ts[i] <= t) if t < ts[-1] else len(ts) - 2
    slopes = [(vals[i + 1] - vals[i]) / max(ts[i + 1] - ts[i], 1e-9) for i in range(len(ts) - 1)]
    m = []
    for i in range(len(ts)):
        if i in (0, len(ts) - 1):
            m.append(slopes[0] if i == 0 else slopes[-1])
        elif slopes[i - 1] * slopes[i] <= 0:
            m.append(0.0)
        else:
            m.append((slopes[i - 1] + slopes[i]) / 2)
    for i, s in enumerate(slopes):  # Fritsch-Carlson: keep each span monotone
        if abs(s) < 1e-12:
            m[i] = m[i + 1] = 0.0
        else:
            p, q = m[i] / s, m[i + 1] / s
            if p * p + q * q > 9:
                f = 3 / math.sqrt(p * p + q * q)
                m[i], m[i + 1] = f * p * s, f * q * s
    h = ts[k + 1] - ts[k]
    u = (t - ts[k]) / h
    return ((2 * u ** 3 - 3 * u ** 2 + 1) * vals[k] + (u ** 3 - 2 * u ** 2 + u) * h * m[k]
            + (-2 * u ** 3 + 3 * u ** 2) * vals[k + 1] + (u ** 3 - u ** 2) * h * m[k + 1])


def loft(name, a, b, sections, segments=16, mat=None, coll=None, side=(1, 0, 0)):
    """A closed, capped tube from point `a` to point `b` through cross-sections [(t, width, depth,
    roundness), ...]: `t` runs 0..1 along the line, width and depth are full sizes in metres, and roundness
    0 is a rounded box, 1 an ellipse. For chunky limbs with a calf or thigh bulge, a torso wider at the
    chest than the waist, a jacket flaring at the hem, a boot: more shape than a capsule, no bubble joints
    when the ends overlap the next part. The ends are rounded off inside the span, so the tube reaches
    exactly a and b, and the first and last section are the full size just inside them. `side` is the
    direction the width runs (made square to the line); the object's origin is `a`. Smooth-shaded."""
    a, b = Vector(a), Vector(b)
    length = (b - a).length
    secs = sorted(sections)
    ts, ws, ds, rs = ([s[i] for s in secs] for i in range(4))
    caps = []
    for w, d in ((ws[0], ds[0]), (ws[-1], ds[-1])):
        caps.append(0.55 * min(w, d) / 2)
    if caps[0] + caps[1] > 0.6 * length:
        caps = [c * 0.6 * length / (caps[0] + caps[1]) for c in caps]
    z0, z1 = caps[0], length - caps[1]
    bm = bmesh.new()

    def ring(z, w, d, r, scale=1.0):
        n = 2 + 4 * (1 - max(0.0, min(1.0, r)))
        out = []
        for i in range(segments):
            th = 2 * math.pi * i / segments
            c, s = math.cos(th), math.sin(th)
            x = w / 2 * math.copysign(abs(c) ** (2 / n), c)
            y = d / 2 * math.copysign(abs(s) ** (2 / n), s)
            out.append(bm.verts.new((x * scale, y * scale, z)))
        return out

    rings = []
    angles = (30, 60, 80)  # the dome: rings stepping in from the first section to the tip
    for ang in reversed(angles):
        rings.append(ring(caps[0] * (1 - math.sin(math.radians(ang))), ws[0], ds[0], rs[0], math.cos(math.radians(ang))))
    samples = sorted({ts[0] + (ts[-1] - ts[0]) * i / (4 * (len(ts) - 1)) for i in range(4 * (len(ts) - 1) + 1)} | set(ts))
    for t in samples:
        u = (t - ts[0]) / max(ts[-1] - ts[0], 1e-9)
        rings.append(ring(z0 + u * (z1 - z0), _interp(ts, ws, t), _interp(ts, ds, t), _interp(ts, rs, t)))
    for ang in angles:
        rings.append(ring(z1 + caps[1] * math.sin(math.radians(ang)), ws[-1], ds[-1], rs[-1], math.cos(math.radians(ang))))
    tip0, tip1 = bm.verts.new((0, 0, 0)), bm.verts.new((0, 0, length))
    for lower, upper in zip(rings, rings[1:]):
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((lower[i], lower[j], upper[j], upper[i]))
    for i in range(segments):
        j = (i + 1) % segments
        bm.faces.new((rings[0][j], rings[0][i], tip0))
        bm.faces.new((rings[-1][i], rings[-1][j], tip1))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    obj = _obj(name, bm, a, coll, mat)
    obj.data.shade_smooth()
    return _turn(obj, _frame(a, b, side, "side"))


def stone(name, size=(0.5, 0.4, 0.3), at=(0, 0, 0), seed=0, mat=None, coll=None, base=True):
    """An irregular stone block of `size` (width, depth, height): chamfered edges, corners that don't match,
    a top that leans in, a wobbling surface. For footings, walls, steps, plinths and cairns: make each stone
    its own object with its own `seed` and a different size, and lay them with joints and courses that don't
    line up. Shaded smooth with the chamfers kept sharp, so it needs no `finish()`. Origin at the bottom centre
    (`base`), whose underside stays flat."""
    rnd = random.Random(seed)
    sx, sy, sz = size
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        top = v.co.z > 0
        v.co = Vector((v.co.x * sx * (1 - (0.06 if top else 0.0)) * rnd.uniform(0.92, 1.08),
                       v.co.y * sy * (1 - (0.06 if top else 0.0)) * rnd.uniform(0.92, 1.08),
                       v.co.z * sz * (rnd.uniform(0.9, 1.06) if top else 1.0)))
    chamfer = 0.1 * min(size) * rnd.uniform(0.7, 1.3)
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=chamfer, offset_type="OFFSET", segments=1, affect="EDGES")
    _hand(bm, 1.3, seed + 1)
    if base:
        bmesh.ops.translate(bm, vec=(0, 0, -min(v.co.z for v in bm.verts)), verts=bm.verts)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    obj = _obj(name, bm, at, coll, mat)
    obj.data.shade_smooth()
    obj.data.set_sharp_from_angle(angle=math.radians(38))
    return obj


def plank(name, a, b, width=0.15, thick=0.04, seed=0, mat=None, coll=None, normal=None):
    """A board or timber from point `a` to point `b`, `width` across and `thick` through: a slight bow, ends
    sawn a little off square, one corner chipped (as much as on a 15 cm board at most), a wobbling surface.
    For timber frames, fences, floors, doors, shelves, beams and rafters (give each its own `seed`). `normal` is the way the board's face points (its
    thickness runs along it): default up for a board that lies down, -Y for an upright one. The origin is
    the middle of the board. Call `finish()` after, as for any hard part (with `uneven` for chips and wear)."""
    a, b = Vector(a), Vector(b)
    length = (b - a).length
    if normal is None:
        normal = (0, 0, 1) if abs((b - a).normalized().z) < 0.9 else (0, -1, 0)
    rnd = random.Random(seed)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * width, v.co.y * thick, v.co.z * length))
    _cut(bm, 2, max(length / 8, 0.05))
    end = rnd.choice((-1, 1))
    corner = (rnd.choice((-1, 1)), rnd.choice((-1, 1)))
    cut = [(rnd.uniform(-0.25, 0.25), rnd.uniform(-0.3, 0.3)) for _ in range(2)]  # each end's slant, across and through
    bow, bow_w = length * rnd.uniform(0.008, 0.02) * rnd.choice((-1, 1)), length * rnd.uniform(0.0, 0.006) * rnd.choice((-1, 1))
    grow = rnd.uniform(-0.04, 0.04)
    chip = min(width, 0.15)  # a chip is a bite out of a board's edge: wide boards get no bigger one than a 15 cm board
    for v in bm.verts:
        x, y, z = v.co
        at_end = abs(abs(z) - length / 2) < 1e-6
        if at_end:  # sawn a little off square
            sgn = 1 if z > 0 else -1
            slant = cut[0 if sgn < 0 else 1]
            z += sgn * (x * slant[0] + y * slant[1]) * 0.5
            if sgn == end and abs(x) > width * 0.45 and abs(y) > thick * 0.45 and (x > 0, y > 0) == (corner[0] > 0, corner[1] > 0):
                z -= sgn * chip * rnd.uniform(0.2, 0.45)  # the chipped corner
                x -= math.copysign(chip * 0.15, x)
        arch = 1 - (2 * z / length) ** 2
        x = x * (1 + grow * 2 * z / length) + bow_w * arch
        y += bow * arch
        v.co = Vector((x, y, z))
    _hand(bm, 0.6, seed + 1, pin=False, lean=0.0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    obj = _obj(name, bm, (a + b) / 2, coll, mat)
    return _turn(obj, _frame(a, b, normal, "normal"))


# ---------------------------------------------------------------- cloth
#
# A sheet is a grid of points whose positions a function gives; `_sheet` turns it into a smooth, thick mesh with
# stripes as material slots. Folds and hems are low-frequency on purpose: the painted sprite style turns shading into
# flat bands, and fine ripples or a fine ragged edge come out as speckle.

HEMS = ("straight", "scallop", "points", "ragged", "swallow", "pennant")


def _s(x):
    """0 at both ends, 1 in the middle (a parabola): how much a line pinned at its ends has sagged."""
    return 4 * x * (1 - x)


def _waves(width, seed):
    """A smooth 0..1 -> about -1..1 function of the position across the cloth: a few wide soft folds (one per half
    metre or so, never narrower), each its own size and spacing."""
    rnd = random.Random(seed)
    n = max(2.0, width / 0.55)
    parts = [(n * rnd.uniform(0.85, 1.2), rnd.uniform(0, 2 * math.pi), 1.0),
             (n * rnd.uniform(0.4, 0.6), rnd.uniform(0, 2 * math.pi), 0.6)]
    total = sum(a for _, _, a in parts)
    return lambda u: sum(a * math.sin(2 * math.pi * f * u + p) for f, p, a in parts) / total


def _hem_profile(kind, cells, seed):
    """How far down a hem reaches at `u` across the cloth, 0 (the notch) to 1 (the tip), for `cells` repeats."""
    rnd = random.Random(seed + 7)
    teeth = [rnd.uniform(0.35, 1.0) for _ in range(cells)]

    def f(u):
        k = min(int(u * cells), cells - 1)
        x = u * cells - k
        tri = 1 - abs(2 * x - 1)
        if kind == "scallop":
            return math.sqrt(max(0.0, 1 - (2 * x - 1) ** 2))
        if kind in ("points", "pennant"):
            return tri
        if kind == "swallow":
            return abs(2 * x - 1) ** 1.5
        if kind == "ragged":
            return teeth[k] * (0.45 + 0.55 * tri)
        return 1.0
    return f


def _columns(width, stripes, hem, hem_width):
    """(hem cells, columns) across a sheet `width` wide: a whole number of hem cells and of stripes, with enough
    columns per cell to draw its curve, so stripe edges and notches fall on grid lines."""
    if hem in ("scallop", "points", "ragged"):
        cells = max(1, round(width / stripes / hem_width)) * stripes if stripes > 1 else max(1, round(width / hem_width))
    else:
        cells = 1  # one fork or point, or a straight edge
    unit = cells * stripes // math.gcd(cells, stripes)
    per = max(6 if hem and hem != "straight" else 1, math.ceil(width / 0.07 / unit))
    return cells, unit * per


def _sheet(name, cols, rows, point, toward, stripes, thick, mat, coll, at):
    """A (cols x rows) grid mesh through `point(i, j)` (i across, j down), its front (the normals) toward the direction
    `toward`, `thick` of real thickness behind it, smooth-shaded with the rim kept sharp and `stripes` (materials,
    count) as material slots, one stripe per `cols // count` columns."""
    bm = bmesh.new()
    grid = [[bm.verts.new(point(i, j) - at) for i in range(cols + 1)] for j in range(rows + 1)]
    faces = []
    for j in range(rows):
        for i in range(cols):
            faces.append(bm.faces.new((grid[j][i], grid[j][i + 1], grid[j + 1][i + 1], grid[j + 1][i])))
    bm.normal_update()
    if sum(f.normal.dot(toward) * f.calc_area() for f in faces) < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    if stripes:
        mats, count = stripes
        for i, f in enumerate(faces):
            f.material_index = (i % cols) * count // cols % len(mats)
    obj = _obj(name, bm, at, coll, None)
    if stripes:
        for m in stripes[0]:
            obj.data.materials.append(m)
    elif mat is not None:
        assign(obj, mat)
    if thick > 0:
        solidify(obj, thick, even=False)  # even thickness blows up at the hem's sharp notches
        apply(obj)
    obj.data.shade_smooth()
    obj.data.set_sharp_from_angle(angle=math.radians(50))
    return obj


def drape(name, corners, sag=0.15, folds=0.05, hem=None, seed=0, thick=0.02, mat=None, coll=None, stripes=None,
          hem_depth=0.25, hem_width=0.2, edge=0.3):
    """A sheet of cloth over four points, sagging between them under gravity, with soft folds and a real thickness:
    an awning or canopy on posts, a tarp, a tent fly, a market-stall roof. `corners` are four points in order round
    the sheet (a, b, c, d); the hem is the free edge c-d, hanging down from it.

    `sag` is how far the middle drops (m; negative billows up, like a sail), `edge` the share of it the edges droop
    by between the corners (0 for edges held straight by rails), `folds` the depth of the soft folds that run from
    the supports to the hem (m; 0.03-0.08 reads at game scale; one a half-metre, so they stay wide).
    `hem` shapes the free edge as a valance of `hem_depth` m: "straight", "scallop" (rounded flaps about `hem_width`
    wide), "points", "ragged" (uneven teeth); `None` leaves the cloth to end at c-d.
    `stripes` = (materials, count) paints `count` stripes across the sheet (a-b) from the materials in turn, as
    material slots of one mesh: right for Blender renders and sprites (a stripe is as wide as a scallop, so they
    line up). Roblox wants one material per mesh: split the mesh by material there. `seed` varies the folds;
    `thick` m is the cloth's thickness. A banner pinned to a bar is `banner`."""
    a, b, c, d = (Vector(p) for p in corners)
    width, length = ((b - a).length + (c - d).length) / 2, ((d - a).length + (c - b).length) / 2
    centre = (a + b + c + d) / 4
    count = stripes[1] if stripes else 1
    if hem not in (None, *HEMS):
        raise ValueError(f"hem {hem!r}: one of {HEMS} or None")
    cells, cols = _columns(width, count, hem, hem_width)
    rows_sheet = max(8, math.ceil(length / 0.07))
    rows_hem = max(5, math.ceil(hem_depth / 0.06)) if hem else 0
    normal = (b - a).cross(d - a).normalized()
    if normal.z < 0:
        normal = -normal
    wave, reach = _waves(width, seed), _hem_profile(hem or "straight", cells, seed)
    ridge = lambda u: wave(u) * min(1.0, u / 0.07, (1 - u) / 0.07) ** 0.5

    def on_sheet(u, v):
        p = (a + (b - a) * u).lerp(d + (c - d) * u, v)
        p.z -= sag * (_s(u) * _s(v) + edge * (_s(u) * (1 - _s(v)) + _s(v) * (1 - _s(u))))
        grow = _smooth01(v / 0.4)  # held on the rail at v = 0, free to fold toward the hem
        return p + normal * (folds * ridge(u) * grow)

    def point(i, j):
        u = i / cols
        if j <= rows_sheet:
            return on_sheet(u, j / rows_sheet)
        edge_p, back = on_sheet(u, 1.0), on_sheet(u, 1 - 1 / rows_sheet)
        out = (edge_p - back).normalized()
        low = hem_depth * (0.3 + 0.7 * reach(u) if hem in ("scallop", "points", "ragged") else reach(u) if hem in ("swallow", "pennant") else 1.0)
        t = (j - rows_sheet) / rows_hem
        pos, step = edge_p, low / rows_hem
        for k in range(j - rows_sheet):  # curl from the cloth's slope to straight down, in `step`s
            w = _smooth01(((k + 0.5) / rows_hem) * low / (0.45 * hem_depth))
            pos = pos + ((1 - w) * out + w * Vector((0, 0, -1))).normalized() * step
        side = Vector((out.x, out.y, 0))
        side = side.normalized() if side.length > 1e-6 else Vector((0, 0, 0))
        return pos + side * (folds * ridge(u) * (0.6 + 0.4 * t))

    return _sheet(name, cols, rows_sheet + rows_hem, point, Vector((0, 0, 1)), stripes, thick, mat, coll, centre)


def banner(name, a, b, length, folds=0.04, swing=4.0, hem="straight", hem_depth=0.3, seed=0, thick=0.015, mat=None,
           coll=None, stripes=None):
    """Cloth hung from a bar between points `a` and `b` (its top edge) down `length` m: a banner, flag, curtain, hanging
    sign cloth, pennant. It hangs with soft folds and a little swing: the bottom lags out of the plane by `swing`
    degrees (positive toward the side the cloth faces). Face it so `a` is on the viewer's left: the front then looks
    toward -Y for a bar along +X. `hem` cuts the bottom: "straight", "swallow" (forked tail), "pennant" (a point), "scallop",
    "points", "ragged", each reaching up by `hem_depth` m at its notches. `stripes`, `folds` and `seed` are as
    in `drape`. The bar itself is yours to model, a little above the top edge."""
    a, b = Vector(a), Vector(b)
    width = (b - a).length
    side = (b - a).normalized()
    front = Vector((0, 0, -1)).cross(side).normalized()  # the face that looks at the viewer
    if hem not in HEMS:
        raise ValueError(f"hem {hem!r}: one of {HEMS}")
    count = stripes[1] if stripes else 1
    cells, cols = _columns(width, count, hem, 0.25)
    rows = max(10, math.ceil(length / 0.07))
    wave, reach = _waves(width, seed), _hem_profile(hem, cells, seed)
    sway = math.radians(swing)

    def point(i, j):
        u, v = i / cols, j / rows
        shortest = 1 - hem_depth / length * (1 - reach(u)) if hem != "straight" else 1.0
        y = v * length * shortest  # how far down this column's cloth reaches
        s = y / length  # the hang turns from straight down at the bar to `swing` degrees out at the bottom
        drop, out = y * (1 - sway ** 2 * s * s / 6), sway * y * s / 2
        fold = folds * wave(u) * min(1.0, u / 0.06, (1 - u) / 0.06) ** 0.5 * _smooth01(y / (0.3 * length))
        return a + (b - a) * u + Vector((0, 0, -drop)) + front * (out + fold)

    return _sheet(name, cols, rows, point, front, stripes, thick, mat, coll, (a + b) / 2)


def sack(name, size=(0.4, 0.3, 0.55), seed=0, mat=None, coll=None, at=(0, 0, 0), tie=None):
    """A filled grain or flour sack standing on its base: a soft, slumped bag, flat-bottomed and widest low,
    creased down its sides toward a gathered neck that a short rope ties (a second material slot, `tie`, a
    rope colour by default), with a floppy ruffle sticking up above the tie. `size` is its width, depth and
    height including the ruffle; origin at the bottom centre. Each `seed` gives its own lean, creases and flop.
    Wide folds read at game scale; it needs no `finish()`."""
    from . import mat as _mat
    w, d, h = size
    rnd = random.Random(seed)
    segs = 32
    k1, k2 = rnd.choice((5, 6, 7)), rnd.choice((9, 10, 11))  # folds round the body
    p1, p2, belly = (rnd.uniform(0, 6.283) for _ in range(3))
    flop = rnd.uniform(0, 6.283)  # the way the ruffle falls
    lean = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1))).normalized() * rnd.uniform(0.06, 0.12) * w
    lobes, lp = rnd.choice((4, 5, 6)), rnd.uniform(0, 6.283)
    # (height / h, radius / half size, squareness, crease depth): the bulk is low, the cloth is gathered above
    rows = [(0.0, 0.80, 3.4, 0.0), (0.025, 0.93, 3.0, 0.04), (0.13, 1.0, 2.7, 0.14), (0.30, 0.99, 2.5, 0.30),
            (0.45, 0.88, 2.3, 0.5), (0.57, 0.66, 2.1, 0.65), (0.66, 0.40, 2.0, 0.65), (0.725, 0.22, 2.0, 0.4),
            (0.775, 0.15, 2.0, 0.12), (0.81, 0.16, 2.0, 0.0), (0.85, 0.32, 2.0, 0.05), (0.91, 0.52, 2.0, 0.0),
            (0.965, 0.66, 2.0, 0.0), (0.95, 0.62, 2.0, 0.0), (0.90, 0.36, 2.0, 0.0)]  # the last three: the ruffle's lip, then in
    ruffle_from = 10  # rows from here are the ruffle: lobed, and flopped
    bm = bmesh.new()
    rings = []
    for n, (zt, rt, sq, depth) in enumerate(rows):
        zt_ = zt * h
        f = max(0.0, zt) ** 2
        cx, cy = lean.x * f, lean.y * f
        ring = []
        for i in range(segs):
            th = 2 * math.pi * i / segs
            c, sn = math.cos(th), math.sin(th)
            crease = 0.7 * abs(math.sin(k1 * th / 2 + p1 + 0.5 * zt)) + 0.3 * abs(math.sin(k2 * th / 2 + p2))
            r = rt * (1 - depth * (crease - 0.45)) * (1 + 0.07 * math.cos(th - belly) * (1 - zt))
            z = zt_
            if n >= ruffle_from:
                lobe = math.cos(lobes * th + lp)
                r *= 1 + 0.06 * lobe * (n - ruffle_from) / 2
                z += 0.05 * h * lobe * (n - ruffle_from) / 2 - 0.10 * h * max(0.0, math.cos(th - flop)) * (n - ruffle_from) / 2
                shift = 0.16 * w * (n - ruffle_from + 1) / 5
                px, py = cx + shift * math.cos(flop), cy + shift * math.sin(flop)
            else:
                px, py = cx, cy
            e = 2 / sq
            ring.append(bm.verts.new((px + r * w / 2 * math.copysign(abs(c) ** e, c),
                                      py + r * d / 2 * math.copysign(abs(sn) ** e, sn), z)))
        rings.append(ring)
    for lower, upper in zip(rings, rings[1:]):
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((lower[i], lower[j], upper[j], upper[i]))
    base = bm.verts.new((0, 0, 0))
    mid = bm.verts.new((lean.x * 0.8 + 0.1 * w * math.cos(flop), lean.y * 0.8 + 0.1 * w * math.sin(flop), 0.86 * h))
    for i in range(segs):
        j = (i + 1) % segs
        bm.faces.new((rings[0][j], rings[0][i], base))
        bm.faces.new((rings[-1][i], rings[-1][j], mid))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    obj = _obj(name, bm, at, coll, mat)
    obj.data.shade_smooth()
    # the tie: a turn of rope round the neck, a knot and two short ends
    ox, oy = at[0], at[1]
    zt = 0.79 * h + at[2]
    nx, ny = lean.x * 0.79 ** 2, lean.y * 0.79 ** 2
    rope = tie or _mat.pbr("SackTie", "#6b4e2a", rough=0.9)
    r = 0.16 * min(w, d) / 2 + 0.012
    ka = rnd.uniform(0, 6.283)  # where the knot is
    ux, uy = math.cos(ka), math.sin(ka)
    kx, ky = ox + nx + r * ux, oy + ny + r * uy
    parts = [torus(name + "Tie", major=r, minor=0.016, segments=20, sides=8, at=(ox + nx, oy + ny, zt), mat=rope),
             blob(name + "Knot", size=(0.055, 0.055, 0.05), at=(kx, ky, zt), base=False, detail=2, mat=rope)]
    for sg in (-1, 1):
        parts.append(sweep(name + "End", [(kx, ky, zt), (kx + 0.035 * ux - sg * 0.02 * uy, ky + 0.035 * uy + sg * 0.02 * ux, zt - 0.03),
                                          (kx + 0.06 * ux - sg * 0.05 * uy, ky + 0.06 * uy + sg * 0.05 * ux, zt - 0.08)],
                           radius=0.011, profile_sides=6, mat=rope))
    for part in parts:
        part.data.shade_smooth()
    obj = join([obj, *parts], name)
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0002)
    bm.to_mesh(obj.data)
    bm.free()
    return obj


def uv(obj, angle=66, margin=0.02):
    """Unwrap with smart UV project (needed for image textures in exports: glTF and FBX have no box
    projection). Apply modifiers you want unwrapped first."""
    with bpy.context.temp_override(active_object=obj, object=obj, selected_objects=[obj],
                                   selected_editable_objects=[obj]):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(angle), island_margin=margin)
        bpy.ops.object.mode_set(mode="OBJECT")
    return obj


def curvature(obj, name="curvature", smooth_steps=4):
    """Store where `obj` has sharp convex edges and where it has creases, for `mat.wear()`: red is
    edge-ness and green crease-ness, both 0 on flat or gently curved surface (so an object without the
    attribute gets no wear and no dirt). Works in EEVEE, unlike Pointiness. Call after `apply()` if the
    bevel should count.

    Each vertex's convexity is compared with its neighbourhood's (a high-pass), so a whole curved
    surface isn't mistaken for an edge, only places that bend more sharply than around them.
    """
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    raw = []
    for v in bm.verts:
        if not v.link_edges:
            raw.append(0.0)
            continue
        acc = sum(-(e.other_vert(v).co - v.co).normalized().dot(v.normal) for e in v.link_edges)
        raw.append(acc / len(v.link_edges))
    neighbours = [[e.other_vert(v).index for e in v.link_edges] for v in bm.verts]
    bm.free()
    smooth = list(raw)
    for _ in range(smooth_steps):
        smooth = [(smooth[i] + sum(smooth[j] for j in nb)) / (1 + len(nb)) if nb else smooth[i]
                  for i, nb in enumerate(neighbours)]
    high = [r - s for r, s in zip(raw, smooth)]
    spread = sorted(abs(h) for h in high)[int(len(high) * 0.98)] if high else 1.0
    spread = spread or 1.0
    attr = me.color_attributes.get(name) or me.color_attributes.new(name, "FLOAT_COLOR", "POINT")
    for i, h in enumerate(high):
        x = max(-1.0, min(1.0, h / spread))
        attr.data[i].color = (max(0.0, x), max(0.0, -x), 0.0, 1.0)
    return obj
