"""Animation from code on Blender 5's layered actions: named clips, keys with easing, loops, noise.

A clip is an Action. Each object (or armature) can own several clips: `clip(obj, "walk")` makes and
assigns a new one, and later keys on that object go into it. Clips keep a fake user so they survive
being unassigned, and glTF/FBX exports list each one as its own animation.

Blender 5 removed Action.fcurves; `fcurves()` here reads the channelbag of the object's slot.
"""

import math

import bpy
from bpy_extras import anim_utils

ROTATIONS = ("rotation_euler", "rotation")


def clip(obj, name, start=1, end=None, loop=False):
    """Make a new action `name`, assign it to `obj`, and return it. `end` fixes the clip's frame range
    (exporters and look use it); `loop` marks it cyclic so the range wraps."""
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    ad = obj.animation_data or obj.animation_data_create()
    ad.action = act
    if end is not None:
        act.use_frame_range = True
        act.frame_start, act.frame_end = start, end
        act.use_cyclic = loop
    return act


def use(obj, action):
    """Assign an existing clip (an Action or its name) to `obj`, with the slot made for it."""
    act = bpy.data.actions[action] if isinstance(action, str) else action
    ad = obj.animation_data or obj.animation_data_create()
    ad.action = act
    slot = anim_utils.action_get_first_suitable_slot(act, obj.id_type) if act.slots else None
    if slot is not None:
        ad.action_slot = slot
    return act


def fcurves(obj):
    """The F-curves of `obj`'s current clip (empty when it has none)."""
    ad = obj.animation_data
    if not ad or not ad.action or not ad.action_slot:
        return []
    bag = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
    return list(bag.fcurves) if bag else []


def _owner(target):
    """Pose bones key on their armature object; everything else keys on itself."""
    return target.id_data if isinstance(target, bpy.types.PoseBone) else target


def key(target, path, keys, interp="BEZIER", easing="AUTO", degrees=True):
    """Key `path` on `target` (an object or pose bone) at each {frame: value}.

    Rotations are in degrees by default (`degrees=False` for radians); a pose bone keyed on rotation
    is switched to XYZ Euler first, which is what people expect to write.
    Interpolation: BEZIER (smooth, the default), LINEAR, CONSTANT (held poses, stop-motion) or a
    named ease: SINE, QUAD, CUBIC, QUART, QUINT, EXPO, CIRC, BACK (overshoot), BOUNCE, ELASTIC, with
    `easing` EASE_IN, EASE_OUT, EASE_IN_OUT or AUTO.

    A key's interpolation shapes the motion LEAVING it, up to the next key. EASE_OUT on a key = fast
    away from it, slowing into the next (a throw rising to its apex); EASE_IN = slow away, speeding up
    into the next (falling from the apex). Getting this backwards is the classic cause of a hop that
    snaps at the top. For anything airborne use `jump()`, which keys gravity's curve for you.
    `interp` may also be a dict {frame: interp} (or {frame: (interp, easing)}) to set keys one by one.
    """
    if path == "rotation":
        path = "rotation_euler"
    if path == "rotation_euler" and getattr(target, "rotation_mode", "XYZ") in ("QUATERNION", "AXIS_ANGLE"):
        target.rotation_mode = "XYZ"
    for frame in sorted(keys):
        value = keys[frame]
        if path == "rotation_euler" and degrees:
            value = tuple(math.radians(v) for v in value)
        setattr(target, path, value)
        target.keyframe_insert(path, frame=frame)
    if isinstance(interp, dict):
        for frame, how in interp.items():
            how_i, how_e = how if isinstance(how, tuple) else (how, easing)
            _set_interp(target, path, {frame}, how_i, how_e)
    else:
        _set_interp(target, path, set(keys), interp, easing)
    return target


def _set_interp(target, path, frames, interp, easing):
    owner = _owner(target)
    full = target.path_from_id(path) if isinstance(target, bpy.types.PoseBone) else path
    for fc in fcurves(owner):
        if fc.data_path != full:
            continue
        for kp in fc.keyframe_points:
            if round(kp.co.x) in frames:
                kp.interpolation = interp
                kp.easing = easing
        fc.update()


def pose(target, frame, interp="BEZIER", easing="AUTO", **paths):
    """Key several properties at one frame: pose(obj, 12, location=(0, 0, 1), rotation=(0, 0, 45))."""
    for path, value in paths.items():
        key(target, path, {frame: value}, interp, easing)
    return target


def ease(obj, interp="BEZIER", easing="AUTO", handles="AUTO_CLAMPED"):
    """Set interpolation (and Bezier handle type) on every key of `obj`'s current clip."""
    for fc in fcurves(obj):
        for kp in fc.keyframe_points:
            kp.interpolation = interp
            kp.easing = easing
            kp.handle_left_type = kp.handle_right_type = handles
        fc.update()
    return obj


def loop(obj, period=None):
    """Make `obj`'s current clip loop seamlessly: each curve gets its first key copied one `period`
    later (default: the clip's frame range) and a Cycles modifier, so playback and exports wrap
    without a hitch. Key the cycle once, from the first frame up to the frame before it repeats."""
    act = obj.animation_data.action
    start, end = act.frame_range
    if period is not None:
        end = start + period
    for fc in fcurves(obj):
        first = fc.keyframe_points[0]
        # Each curve repeats over the same period from its own first key, so offset keys (follow-through)
        # stay offset across the seam.
        seam = first.co.x + (end - start)
        if abs(fc.keyframe_points[-1].co.x - seam) > 1e-3:
            kp = fc.keyframe_points.insert(seam, first.co.y)
            kp.interpolation = first.interpolation
            kp.easing = first.easing
        if not any(m.type == "CYCLES" for m in fc.modifiers):
            fc.modifiers.new("CYCLES")
        fc.update()
    act.use_frame_range = True
    act.frame_start, act.frame_end = start, end - 1  # the last key equals the first: don't show it twice
    act.use_cyclic = True
    return act


def wobble(target, path, index=-1, strength=0.05, scale=12.0, phase=0.0):
    """Add procedural noise to a keyed curve: breathing, hovering, flicker, handheld camera.
    `scale` is frames per wiggle; `strength` in the property's units (radians for rotation)."""
    owner = _owner(target)
    full = target.path_from_id(path) if isinstance(target, bpy.types.PoseBone) else path
    hit = False
    for fc in fcurves(owner):
        if fc.data_path == full and (index < 0 or fc.array_index == index):
            m = fc.modifiers.new("NOISE")
            m.strength = strength * 2
            m.scale = scale
            m.phase = phase + fc.array_index * 7.3
            hit = True
    if not hit:
        raise ValueError(f"no keys on {full}: key it once before adding wobble")
    return target


def _action_curves(act):
    """Every F-curve of an action, across its slots."""
    out = []
    for slot in act.slots:
        bag = anim_utils.action_get_channelbag_for_slot(act, slot)
        if bag:
            out.extend(bag.fcurves)
    return out


def keyed_frames(*things):
    """The frames carrying a key, sorted: the union over actions, or over objects' current clips. A baked
    clip keeps the keys it was baked from (`craft_keys`), since baking keys every frame."""
    frames = set()
    for t in things:
        act = t if isinstance(t, bpy.types.Action) else (t.animation_data.action if t.animation_data else None)
        if act is None:
            continue
        if "craft_keys" in act:
            frames.update(act["craft_keys"])
        else:
            frames.update(round(kp.co.x, 3) for fc in _action_curves(act) for kp in fc.keyframe_points)
    return sorted(frames)


def prune(action):
    """Drop the channels of `action` that never leave their default value (baking keys every channel of every
    bone, moving or not)."""
    for slot in action.slots:
        bag = anim_utils.action_get_channelbag_for_slot(action, slot)
        for fc in list(bag.fcurves if bag else []):
            leaf = fc.data_path.split(".")[-1]  # "scale" on an object, "pose.bones[..].scale" on a bone
            default = 1.0 if leaf == "scale" or leaf == "rotation_quaternion" and fc.array_index == 0 else 0.0
            if all(abs(kp.co.y - default) < 1e-5 for kp in fc.keyframe_points):
                bag.fcurves.remove(fc)
    return action


def bake(objects, start, end, name=None, prune_flat=False, keep=False, keys=None):
    """Bake constraints, drivers and IK on `objects` into plain keys (exports and game engines only see
    keys). Returns the baked actions. `prune_flat` drops channels that never move; `keep` leaves the
    constraints on (bake several clips, then remove them); `keys` are the frames the baked clip was keyed on
    (default: those of the objects' current clips), kept as `craft_keys` for `iso.clip(frames="keys")`."""
    sc = bpy.context.scene
    keys = keyed_frames(*objects) if keys is None else keys
    opts = anim_utils.BakeOptions(only_selected=False, do_pose=True, do_object=True, do_visual_keying=True,
                                  do_constraint_clear=not keep, do_parents_clear=False, do_clean=True,
                                  do_location=True, do_rotation=True, do_scale=True, do_bbone=False,
                                  do_custom_props=False)
    out = []
    for obj in objects:
        act = anim_utils.bake_action(obj, action=None, frames=range(start, end + 1), bake_options=opts)
        if act:
            if name:
                act.name = name
            act.use_fake_user = True
            act["craft_keys"] = [k for k in keys if start <= k <= end]
            if prune_flat:
                prune(act)
            out.append(act)
    sc.frame_set(start)
    return out


def _hold(obj):
    """What a helper's pose is now, to put back with `_restore`."""
    return (tuple(obj.location), obj.rotation_mode, tuple(obj.rotation_euler), tuple(obj.rotation_quaternion), tuple(obj.scale))


def _restore(obj, held):
    ad = obj.animation_data
    if ad:
        ad.action = None
    obj.location, obj.rotation_mode, obj.rotation_euler, obj.rotation_quaternion, obj.scale = held


def bake_clips(arm, clips, helpers=()):
    """Bake several clips of a constrained rig (IK legs and arms or a tail, Stretch-To, Copy Rotation) or of a
    constrained object (Track To, Child Of, Copy Location: no armature needed) to plain keys: one action per
    clip, named as the clip, ready for the renderer, `inspect` and `export`.

    `arm` is the armature or object the clips are on. `clips` are the names of its actions. A clip's range is
    its own (a cyclic one bakes the closing frame too, then drops it); cyclic clips stay cyclic. `helpers` are
    objects the constraints follow (foot targets, pole empties: `rig.legs(...).helpers`): in each clip a helper
    plays its clip `<clip>.<helper name>` if it has one, else `rest.<helper name>`, else it stays where it is
    when this is called. Afterwards every constraint is removed from the rig and the helpers and their clips are
    deleted. The "sprite" settings of `iso.clip` carry over, and a baked clip remembers the frames it was keyed on."""
    if isinstance(clips, str):
        clips = [clips]
    helpers = list(helpers)
    held = {h: _hold(h) for h in helpers}
    done = []
    for name in clips:
        src = bpy.data.actions.get(name)
        if src is None:
            raise ValueError(f"no clip named {name}; the file has: {', '.join(sorted(a.name for a in bpy.data.actions))}")
        own = [bpy.data.actions.get(f"{name}.{h.name}") or bpy.data.actions.get(f"rest.{h.name}") for h in helpers]
        src.name = name + ".src"
        use(arm, src)
        for h, act in zip(helpers, own):
            _restore(h, held[h]) if act is None else use(h, act)
        bpy.context.view_layer.update()
        lo, hi = (int(round(v)) for v in src.frame_range)
        loop = src.use_cyclic
        keys = keyed_frames(src, *[a for a in own if a])
        baked = bake([arm], lo, hi + (1 if loop else 0), name, prune_flat=True, keep=True, keys=keys)[0]
        baked.use_frame_range = True
        baked.frame_start, baked.frame_end, baked.use_cyclic = lo, hi, loop
        for k in src.keys():
            if k not in baked and k != "craft_keys":
                v = src[k]
                baked[k] = v.to_dict() if hasattr(v, "to_dict") else v
        bpy.data.actions.remove(src)
        done.append(baked)
    for owner in [arm] + [pb for pb in arm.pose.bones] if arm.pose else [arm]:
        for c in list(owner.constraints):
            owner.constraints.remove(c)
    for h in helpers:
        for act in [a for a in bpy.data.actions if a.name.endswith("." + h.name)]:
            bpy.data.actions.remove(act)
        bpy.data.objects.remove(h)
    return done


# ---------------------------------------------------------------- the principles, as helpers


def jump(target, takeoff, land, height, path="location", index=2, base=0.0, apex=None):
    """Key a gravity arc on one channel: up from `base` at `takeoff`, to base + `height` at the apex,
    and down to `base` at `land`. Rising decelerates and falling accelerates (QUAD ease out, then in),
    so it hangs at the top and hits the ground fast: what makes a hop or a throw read as weight.
    `index` is the axis in `path` (2 = Z for objects; 1 = Y for a bone that stands up). The apex is
    midway unless given; real arcs are symmetric, cartoon ones often fall faster (apex later).
    Other channels (squash, lean) go on with key()/squash() as usual."""
    apex = apex if apex is not None else (takeoff + land) / 2
    cur = list(getattr(target, path))

    def at(v):
        out = list(cur)
        out[index] = v
        return tuple(out)
    key(target, path, {takeoff: at(base), apex: at(base + height), land: at(base)},
        interp={takeoff: ("QUAD", "EASE_OUT"), apex: ("QUAD", "EASE_IN"), land: ("BEZIER", "AUTO")})
    return target


def _curves_of(target, path=None):
    owner = _owner(target)
    if isinstance(target, bpy.types.PoseBone):
        prefix = f'pose.bones["{target.name}"].'
        want = None if path is None else prefix + path
        return [fc for fc in fcurves(owner) if fc.data_path.startswith(prefix) and (want is None or fc.data_path == want)]
    return [fc for fc in fcurves(owner) if path is None or fc.data_path == path]


def shift(target, frames, path=None):
    """Delay (or with negative `frames`, lead) every key of `target` (an object or pose bone), or only
    `path`. Overlap and follow-through: hanging and trailing parts (tails, antennas, hair, a sword's tip,
    the head on a walk) move like their parent but 2-4 frames later. Loops stay seamless."""
    for fc in _curves_of(target, path):
        for kp in fc.keyframe_points:
            kp.co.x += frames
            kp.handle_left.x += frames
            kp.handle_right.x += frames
        fc.update()
    return target


def squash(target, keys, axis="Z", interp="BEZIER"):
    """Squash and stretch that keeps volume: {frame: s} scales `axis` by s and the other two by 1/sqrt(s).
    s < 1 squashes (landing, impact), s > 1 stretches (fast motion, take-off), 1 is rest. Stylised work
    only; 0.7-1.3 reads as lively, beyond 0.5-1.6 as rubber. Put the pivot (origin) where the object
    touches, so a squash pushes down into the ground rather than shrinking towards the middle."""
    i = "XYZ".index(axis)
    out = {}
    for frame, s in keys.items():
        side = 1 / math.sqrt(s)
        out[frame] = tuple(s if j == i else side for j in range(3))
    return key(target, "scale", out, interp)


def settle(target, path, frame, value, before=None, overshoot=0.15, frames=(3, 4, 4), degrees=True):
    """Arrive at `value` on `frame` the way real things do: overshoot past it, swing back a little,
    then settle. `before` is where it comes from (default: its value at `frame`); `overshoot` is the share
    of the move to go past by; `frames` the gaps between the overshoot, the swing back and the rest."""
    cur = getattr(target, "rotation_euler" if path in ROTATIONS else path)
    start = tuple(math.degrees(v) for v in cur) if path in ROTATIONS and degrees else tuple(cur)
    start = tuple(before) if before is not None else start
    end = tuple(value)
    delta = [e - s for s, e in zip(start, end)]
    over = tuple(e + d * overshoot for e, d in zip(end, delta))
    back = tuple(e - d * overshoot * 0.35 for e, d in zip(end, delta))
    a, b, c = frames
    return key(target, path, {frame: over, frame + a: back, frame + a + b: end, frame + a + b + c: end},
               degrees=degrees)


def jiggle(arm, bones, start=None, end=None, stiffness=120.0, damping=9.0, gravity=0.0, loop=None,
           substeps=4, strength=1.0, limit=60.0, smooth=1.0):
    """Secondary motion for hanging and springy parts (tails, antennas, ears, hair, cloth flaps, a
    lantern on a hook, a feather): simulate each bone's tip as a damped spring that follows where the
    rest of the animation puts it, and key the result onto the bones' rotations.

    `bones` is a chain, parent first (["tail.1", "tail.2", "tail.3"]), or several chains as a list of
    lists. Any keys already on those bones are the target the spring follows. `stiffness` (higher =
    snappier, tighter), `damping` (higher = less wobble), `gravity` (m/s^2 downward pull, 0 = none;
    9.8 makes things droop and sway), `strength` (0-1, how much of the simulated lag to keep),
    `limit` (degrees a bone may swing away from where the animation puts it: without a limit a sudden
    move, like a take-off, can fling a part right round its joint), `smooth` (frames of Gaussian
    smoothing on the result: when the body moves farther in a frame than the part is long, a spring
    sampled once a frame twitches; about 1 frame removes that and keeps the swing).
    For a loop (default: when the clip is cyclic) the spring is run three cycles and the last one kept,
    so it joins seamlessly. Run it last, after everything else is keyed.
    """
    from mathutils import Matrix, Quaternion, Vector

    sc = bpy.context.scene
    act = arm.animation_data.action
    lo, hi = act.frame_range if start is None or end is None else (start, end)
    lo, hi = int(start or lo), int(end or hi)
    loop = act.use_cyclic if loop is None else loop
    chains = [bones] if bones and isinstance(bones[0], str) else bones
    names = [b for ch in chains for b in ch]
    pbs = arm.pose.bones
    frames = list(range(lo, hi + 1))
    fps = sc.render.fps / (sc.render.fps_base or 1)

    # 1. The target: everything as animated, read frame by frame before anything is overwritten.
    target_basis = {n: [] for n in names}
    parent_mats = {ch[0]: [] for ch in chains}
    world = []
    for f in frames:
        sc.frame_set(f)
        world.append(arm.matrix_world.copy())
        for ch in chains:
            par = pbs[ch[0]].parent
            parent_mats[ch[0]].append(par.matrix.copy() if par else Matrix.Identity(4))
        for n in names:
            target_basis[n].append(pbs[n].matrix_basis.copy())

    def rest_rel(pb):
        b = pb.bone
        return b.parent.matrix_local.inverted() @ b.matrix_local if b.parent else b.matrix_local

    # 2. Simulate: a point mass per bone tip, pulled towards the target tip, kept at bone length.
    cycles = 3 if loop else 1
    dt = 1.0 / fps / substeps
    state = {n: None for n in names}
    last = {n: None for n in names}  # the previous frame's (head, target tip), to move them smoothly
    result = {n: [None] * len(frames) for n in names}
    lim = math.radians(limit)
    soft = lim * 0.5
    for cyc in range(cycles):
        for i in range(len(frames)):
            W = world[i]
            for ch in chains:
                parent_m = parent_mats[ch[0]][i]
                for n in ch:
                    pb = pbs[n]
                    length = pb.bone.length
                    target_m = parent_m @ rest_rel(pb) @ target_basis[n][i]
                    head = W @ target_m.translation
                    tip_t = W @ (target_m @ Vector((0, length, 0)))
                    if state[n] is None:
                        state[n] = [tip_t.copy(), Vector((0, 0, 0))]
                        last[n] = (head.copy(), tip_t.copy())
                    p, v = state[n]
                    head0, tip0 = last[n]
                    for k in range(substeps):
                        # The joint and the target move through the frame, not in one jump at its end:
                        # a per-frame jump would kick the spring every frame (a jittery chain).
                        u = (k + 1) / substeps
                        h = head0.lerp(head, u)
                        t = tip0.lerp(tip_t, u)
                        # Measure the bone as it is now: it inherits squash and stretch from its parents,
                        # and holding it to its rest length would yank the tip on every squash.
                        length = (t - h).length
                        want = (t - h).normalized()
                        got = (p - h).normalized()
                        angle = got.angle(want, 0.0)
                        # Past half the limit the spring stiffens smoothly, so a part eases up to its
                        # limit instead of slamming into a wall (which shows as a corner in its curve).
                        k_eff = stiffness * (1 + 3 * max(0.0, (angle - soft) / (lim - soft)) ** 2)
                        acc = (t - p) * k_eff - v * damping + Vector((0, 0, -gravity))
                        v = v + acc * dt
                        p = p + v * dt
                        p = h + (p - h).normalized() * length
                        got = (p - h).normalized()
                        if got.angle(want, 0.0) > lim:  # a backstop only; the soft limit does the work
                            axis = want.cross(got)
                            if axis.length > 1e-9:
                                got = Quaternion(axis.normalized(), lim) @ want
                                p = h + got * length
                                v = v - got * v.dot(got)
                    state[n] = [p, v]
                    last[n] = (head.copy(), tip_t.copy())
                    # The rotation that turns the target's direction into the simulated one, in bone space.
                    local = (W @ target_m).inverted() @ p
                    lag = Vector((0, 1, 0)).rotation_difference(local.normalized())
                    lag = Quaternion().slerp(lag, strength)
                    basis = target_basis[n][i] @ lag.to_matrix().to_4x4()
                    parent_m = parent_m @ rest_rel(pb) @ basis  # the child follows this bone's new pose
                    if cyc == cycles - 1:
                        result[n][i] = basis

    # 2b. Smooth each bone's rotations over time (wrapping round for a loop), in quaternion space.
    if smooth > 0:
        radius = max(1, int(math.ceil(smooth * 3)))
        weights = [math.exp(-0.5 * (j / smooth) ** 2) for j in range(-radius, radius + 1)]
        count = len(frames)
        for n in names:
            qs = [m.to_quaternion() for m in result[n]]
            for i in range(1, count):  # one hemisphere, so averaging doesn't cancel q against -q
                if qs[i - 1].dot(qs[i]) < 0:
                    qs[i].negate()
            out = []
            for i in range(count):
                acc = [0.0, 0.0, 0.0, 0.0]
                for j, w in zip(range(-radius, radius + 1), weights):
                    k = (i + j) % count if loop else min(count - 1, max(0, i + j))
                    q = qs[k]
                    if q.dot(qs[i]) < 0:
                        q = -q
                    for c in range(4):
                        acc[c] += q[c] * w
                out.append(Quaternion(acc).normalized())
            locs = [m.to_translation() for m in result[n]]
            result[n] = [Matrix.Translation(t) @ q.to_matrix().to_4x4() for t, q in zip(locs, out)]

    # 3. Key the rotations as quaternions: a spring can swing any way, and Euler angles keyed frame by
    # frame wrap by 360 degrees somewhere (a flip). Each quaternion keeps the sign nearest the last.
    for n in names:
        pb = pbs[n]
        pb.rotation_mode = "QUATERNION"
        prev = None
        for f, basis in zip(frames, result[n]):
            q = basis.to_quaternion()
            if prev is not None and prev.dot(q) < 0:
                q.negate()
            prev = q
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f)
        if loop:  # close the seam: one period on, the pose is the first frame's again
            first = Quaternion(fc.evaluate(lo) for fc in sorted(_curves_of(pb, "rotation_quaternion"),
                                                                 key=lambda c: c.array_index))
            sign = -1.0 if prev.dot(first) < 0 else 1.0
            for fc in _curves_of(pb, "rotation_quaternion"):
                fc.keyframe_points.insert(hi + 1, fc.evaluate(lo) * sign)
                if not any(m.type == "CYCLES" for m in fc.modifiers):
                    fc.modifiers.new("CYCLES")
                fc.update()
    sc.frame_set(lo)
    return arm
