"""Meshes from code, without the 3D view: primitives, lathes, sweeps and extrusions, then a finish.

Every builder returns a linked object whose origin is where `at` puts it. `base=True` (the default for
things that stand on something) puts the origin at the bottom centre, so z=0 is the ground. Raw
primitives look like programmer art; call `finish()` on hard-surface parts so their edges catch light.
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


def finish(obj, bevel=0.02, segments=3, angle=35, weighted=True, profile=0.5):
    """Make a hard-surface part read as real: bevel the sharp edges so they catch light, smooth the
    shading by angle, and weight the normals so flat faces stay flat.

    `bevel` is in metres (an edge on a real object is rarely sharper than a few millimetres; stylised
    and game props read better with 2-5% of the part's size). It's capped at 30% of the part's
    thinnest side, so thin plates and straps don't fold over. `angle` is the edge angle in degrees
    above which an edge is beveled and kept sharp.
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
    if weighted:
        w = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
        w.keep_sharp = True
        w.weight = 50
    return obj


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


def solidify(obj, thickness=0.02, offset=-1):
    """Give a surface (cloth, a leaf, a shell, a panel) a real thickness so it isn't paper-thin."""
    s = obj.modifiers.new("Solidify", "SOLIDIFY")
    s.thickness = thickness
    s.offset = offset
    s.use_even_offset = True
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
