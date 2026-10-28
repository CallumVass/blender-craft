"""Rig checks for inspect: parts that come apart, and joints that bend the wrong way.

Both pose the scene frame by frame (inside anim_util.ActionPreview) and judge what a viewer would see, whatever
built the motion: rig.ik, a hand-rolled solver baked to keys, or plain FK.

check_parts   mesh parts that touch or overlap on the action's first frame (a shoulder in its torso, a
              hand on a rifle) and later pull apart by more than a share of the model's size. Per pair of
              objects, on evaluated world-space geometry: a bounding-box prefilter, then the distance from a
              decimated set of one part's vertices to the other part's surface (0 when the surfaces cross).
              Left alone: parts that were never joined, skinned meshes (one mesh cannot come apart), hidden
              ones, ground-like names, and objects with the custom property `loose`: True (or "*") for a part that is
              meant to come apart from anything (a thrown prop, a lid that lifts off, a muzzle flash), or a string of
              names and fnmatch patterns for the parts it is meant to leave (a rifle carried at the belt and then
              raised leaves "Belt Pouch*" but its hands must stay on).
check_joints  a bone chain's middle joint (a bone whose head sits at another bone's tail, parented or not, IK
              or not) whose bend direction reverses between two frames, or that bends the other way from its
              rest bend or its usual bend (an elbow past straight), seen in the parent bone's own frame.
"""

import fnmatch
import math
import re
import time

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

import anim_util

JOIN_FRAC = 0.005     # parts closer than this share of the model's size count as touching
SEPARATE_FRAC = 0.03  # a joined pair whose gap grows by more than this share of the model's size has come apart
SAMPLE_VERTS = 64     # vertices per part tested against the other part's surface
MAX_BVH_TRIS = 6000   # a part with more triangles is thinned before its surface is built
MAX_PARTS = 300       # more meshes than this and the pair test is skipped
TIME_BUDGET = 25.0    # seconds of part checking per inspect run; actions after that are skipped (and said)
WORK_BUDGET = 4e6     # triangles x sampled frames: past this the frames are strided
MIN_FRAMES = 12
SPENT = {"s": 0.0, "skipped": []}
GROUND = re.compile(r"^(ground|floor|sweep|backdrop|shadow)", re.I)

BEND_MIN = 12.0       # degrees: a joint bent less than this has no bend direction worth following
BEND_MAX = 150.0      # ...and folded flat back on its parent has none either
BACK_MIN = 20.0       # degrees of bend the unusual way before it is reported
FLIP_DOT = -0.5       # bend axes this opposed on neighbouring frames are a flip
HINGE_SHARE = 0.6     # a joint is a hinge (has a usual way to bend) when this share of its bending goes one way
SHOW = 4


# ---------------------------------------------------------------- parts that separate


def eligible(ob):
    """A mesh part whose motion comes from its own transform or bone, not from deforming."""
    if ob.type != "MESH" or ob.hide_render or ob.hide_viewport or ob.hide_get() or ob.get("_look"):
        return False
    loose = ob.get("loose")
    if (loose and not isinstance(loose, str)) or loose == "*" or GROUND.match(ob.name):
        return False
    return not any(m.type == "ARMATURE" for m in ob.modifiers)


class Part:
    def __init__(self, ob, dg):
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        try:
            n = len(me.vertices)
            co = np.empty(n * 3, np.float32)
            me.vertices.foreach_get("co", co)
            m = np.array(ev.matrix_world)
            self.co = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3] if n else co.reshape(-1, 3)
            t = len(me.loop_triangles)
            tri = np.empty(t * 3, np.int32)
            me.loop_triangles.foreach_get("vertices", tri)
            self.tris = tri.reshape(-1, 3)
        finally:
            ev.to_mesh_clear()
        self.lo, self.hi = (self.co.min(0), self.co.max(0)) if len(self.co) else (np.zeros(3), np.zeros(3))
        step = max(1, len(self.co) // SAMPLE_VERTS)
        self.sample = self.co[::step]
        self._bvh = None

    @property
    def bvh(self):
        if self._bvh is None:
            tris = self.tris[::max(1, len(self.tris) // MAX_BVH_TRIS)]
            self._bvh = BVHTree.FromPolygons(self.co.tolist(), tris.tolist(), all_triangles=True)
        return self._bvh


def box_gap(a, b):
    """Distance between two parts' bounding boxes (0 when they overlap)."""
    return float(np.linalg.norm(np.maximum(0, np.maximum(a.lo - b.hi, b.lo - a.hi))))


def surface_gap(a, b, stop=None):
    """Smallest distance between two parts' surfaces, from sampled vertices to the other surface (0 when the
    surfaces cross). With `stop`, gives up as soon as it is found to be below it (the exact value is not needed)."""
    if a.bvh.overlap(b.bvh):
        return 0.0
    best = float("inf")
    for p, q in ((a, b), (b, a)):
        centre = (q.lo + q.hi) / 2
        order = np.argsort(np.linalg.norm(p.sample - centre, axis=1))  # nearest first: the early exit hits sooner
        for i in order:
            hit = q.bvh.find_nearest(tuple(p.sample[i]), best)
            if hit[0] is not None:
                best = hit[3]
                if stop is not None and best <= stop:
                    return best
    return best


def exempt(a, b):
    """True when either object's `loose` property (a string of names or fnmatch patterns, separated by spaces or
    commas) names the other: it is meant to come away from that one."""
    for x, y in ((a, b), (b, a)):
        val = bpy.data.objects[x].get("loose")
        if isinstance(val, str) and any(fnmatch.fnmatchcase(y, pat) for pat in re.split(r"[\s,]+", val) if pat):
            return True
    return False


def snapshot(obs, dg, only=None):
    return {o.name: Part(o, dg) for o in obs if only is None or o.name in only}


def sample_frames(act, lo, hi, tris):
    """Every frame, or a stride when the geometry is heavy; the first, the last and every key stay in."""
    frames = list(range(lo, hi + 1))
    cap = max(MIN_FRAMES, int(WORK_BUDGET / max(tris, 1)))
    if len(frames) <= cap:
        return frames
    keep = set(frames[::int(math.ceil(len(frames) / cap))]) | {lo, hi}
    keys = sorted({int(round(kp.co.x)) for _, fc in anim_util.channels(act) for kp in fc.keyframe_points})
    keep |= {k for k in keys if lo <= k <= hi}
    return sorted(keep)[:max(cap, 2 * MIN_FRAMES)] if len(keep) > 4 * cap else sorted(keep)


def check_parts(act, targets, lo, hi):
    """[{a, b, frames: [first, worst], gap_cm, percent_of_model}], worst first."""
    began = time.time()
    try:
        return parts_apart(act, lo, hi)
    finally:
        SPENT["s"] += time.time() - began


def parts_apart(act, lo, hi):
    if SPENT["s"] > TIME_BUDGET:
        SPENT["skipped"].append(act.name)
        return []
    sc = bpy.context.scene
    obs = [o for o in sc.objects if eligible(o)]
    if len(obs) < 2 or len(obs) > MAX_PARTS:
        return []
    if not any(re.search(r"location|rotation|scale|pose\.bones", fc.data_path) for _, fc in anim_util.channels(act)):
        return []
    keep_frame = sc.frame_current
    out = []
    try:
        with anim_util.ActionPreview(act):
            sc.frame_set(lo)
            dg = bpy.context.evaluated_depsgraph_get()
            first = snapshot(obs, dg)
            names = [n for n in first if len(first[n].co) >= 4 and len(first[n].tris)]
            lows = np.min([first[n].lo for n in names], axis=0)
            highs = np.max([first[n].hi for n in names], axis=0)
            size = float((highs - lows).max()) if names else 0.0
            if size <= 0:
                return []
            join, sep = JOIN_FRAC * size, SEPARATE_FRAC * size
            joined = {}  # (a, b) -> gap when joined
            for i, na in enumerate(names):
                for nb in names[i + 1:]:
                    if box_gap(first[na], first[nb]) <= join and not exempt(na, nb):
                        g = surface_gap(first[na], first[nb], stop=0.0)
                        if g <= join:
                            joined[(na, nb)] = g
            if not joined:
                return []
            in_play = {n for pair in joined for n in pair}
            tris = sum(len(first[n].tris) for n in in_play)
            worst = {}
            for f in sample_frames(act, lo, hi, tris):
                sc.frame_set(f)
                snap = snapshot(obs, bpy.context.evaluated_depsgraph_get(), in_play)
                for (na, nb), g0 in joined.items():
                    a, b = snap[na], snap[nb]
                    limit = g0 + sep
                    if box_gap(a, b) <= limit and surface_gap(a, b, stop=limit) <= limit:
                        continue
                    gap = surface_gap(a, b)
                    w = worst.setdefault((na, nb), {"a": na, "b": nb, "first": f, "gap": 0.0, "at": f})
                    if gap > w["gap"]:
                        w["gap"], w["at"] = gap, f
            for w in worst.values():
                g0 = joined[(w["a"], w["b"])]
                out.append({"a": w["a"], "b": w["b"], "frames": [w["first"], w["at"]],
                            "gap_cm": round((w["gap"]) * 100, 1), "joined_cm": round(g0 * 100, 1),
                            "percent_of_model": round((w["gap"] - g0) / size * 100)})
    finally:
        sc.frame_set(keep_frame)
    return sorted(out, key=lambda x: -x["gap_cm"])


# ---------------------------------------------------------------- joints that flip


def chains(arm):
    """[(child, parent)] bone name pairs that form a joint: the child's head sits at the parent's tail at rest
    (a connected child always does), whatever the hierarchy says."""
    bones = list(arm.data.bones)
    out = []
    for b in bones:
        if b.length < 1e-3:
            continue
        best = None
        for p in bones:
            if p is b or p.length < 1e-3:
                continue
            d = (b.head_local - p.tail_local).length
            tol = 0.15 * min(b.length, p.length) + 1e-4
            if d <= tol and (best is None or d < best[0] or (d == best[0] and p is b.parent)):
                best = (d, p)
        if best is not None:
            out.append((b.name, best[1].name))
    return out


def sample_bend(arm, joints, frames):
    """Per frame and joint: the bend (degrees between the parent's direction and the bone's) and the bend's
    axis in the parent's own frame. Arrays [frame, joint] and [frame, joint, 3]."""
    sc = bpy.context.scene
    keep = sc.frame_current
    bend = np.zeros((len(frames), len(joints)))
    axis = np.zeros((len(frames), len(joints), 3))
    try:
        for i, f in enumerate(frames):
            sc.frame_set(int(f))
            ev = arm.evaluated_get(bpy.context.evaluated_depsgraph_get())
            for j, (cn, pn) in enumerate(joints):
                m = np.array(ev.pose.bones[cn].matrix)[:3, :3]
                pm = np.array(ev.pose.bones[pn].matrix)[:3, :3]
                dc = m[:, 1] / (np.linalg.norm(m[:, 1]) or 1)
                cols = pm / (np.linalg.norm(pm, axis=0) + 1e-12)  # the parent's axes, scale removed
                dp = cols[:, 1]
                cross = np.cross(dp, dc)
                s = np.linalg.norm(cross)
                bend[i, j] = math.degrees(math.atan2(s, float(dp @ dc)))
                if s > 1e-6:
                    axis[i, j] = cols.T @ (cross / s)
    finally:
        sc.frame_set(keep)
    return bend, axis


def runs(flags, frames):
    """[(first, last)] frames of each stretch of consecutive True."""
    out, start = [], None
    for k, on in enumerate(flags):
        if on and start is None:
            start = k
        if start is not None and (not on or k == len(flags) - 1):
            end = k if on else k - 1
            out.append((int(frames[start]), int(frames[end])))
            start = None
    return out


def check_joints(act, targets, frames):
    """[{bone, parent, kind, frames, bend_deg}]: kind 'flip' lists the frames the bend reverses on, 'backward' is
    the first and last frame of a stretch bent the unusual way."""
    arms = [o for o, _ in targets if isinstance(o, bpy.types.Object) and o.type == "ARMATURE"]
    if not arms or len(frames) < 2:
        return []
    out = []
    with anim_util.ActionPreview(act):
        for arm in arms:
            joints = chains(arm)
            if not joints:
                continue
            bend, axis = sample_bend(arm, joints, frames)
            rest = {b.name: b for b in arm.data.bones}
            for j, (cn, pn) in enumerate(joints):
                label = cn if len(arms) == 1 else f"{arm.name}:{cn}"
                ok = (bend[:, j] >= BEND_MIN) & (bend[:, j] <= BEND_MAX)
                # a flip: the bend axis turns round between two neighbouring frames
                flips = [i for i in range(len(frames) - 1)
                         if ok[i] and ok[i + 1] and float(axis[i, j] @ axis[i + 1, j]) < FLIP_DOT]
                if flips:
                    out.append({"bone": label, "parent": pn, "kind": "flip",
                                "frames": [int(frames[i + 1]) for i in flips],
                                "bend_deg": round(float(max(bend[i, j] for i in flips)))})
                    continue  # a joint that flips has no usual way to bend
                # the other way: against the rest bend, or else the way it bends most of the time
                w = np.where(ok, bend[:, j], 0.0)
                if w.sum() <= 0:
                    continue
                usual = (axis[:, j] * w[:, None]).sum(0)
                share = float(np.linalg.norm(usual) / w.sum())
                rb, rp = rest[cn], rest[pn]
                r_dc = np.array(rb.tail_local - rb.head_local)
                r_dp = np.array(rp.tail_local - rp.head_local)
                r_cross = np.cross(r_dp / np.linalg.norm(r_dp), r_dc / np.linalg.norm(r_dc))
                r_bend = math.degrees(math.atan2(np.linalg.norm(r_cross), float(r_dp @ r_dc) / (np.linalg.norm(r_dp) * np.linalg.norm(r_dc))))
                if BEND_MIN <= r_bend <= BEND_MAX and np.linalg.norm(r_cross) > 1e-6:
                    pm = np.array(rp.matrix_local.to_3x3())
                    pm = pm / (np.linalg.norm(pm, axis=0) + 1e-12)
                    usual, share = pm.T @ (r_cross / np.linalg.norm(r_cross)), 1.0
                if share < HINGE_SHARE or not np.linalg.norm(usual):
                    continue
                usual = usual / np.linalg.norm(usual)
                back = (bend[:, j] >= BACK_MIN) & (bend[:, j] <= BEND_MAX) & (axis[:, j] @ usual < FLIP_DOT)
                for a, b in runs(back, frames)[:2]:
                    peak = float(bend[(np.asarray(frames) >= a) & (np.asarray(frames) <= b), j].max())
                    out.append({"bone": label, "parent": pn, "kind": "backward", "frames": [a, b],
                                "bend_deg": round(peak)})
    return out
