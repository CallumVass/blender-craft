"""A round little creature that hops on the spot, with a springy antenna: a 30-frame loop.

Shows the principles as helpers: anticipation (a crouch before the jump), squash and stretch that keeps
volume (anim.squash), slow-in at the top of the arc, a hard landing with a squash and a settle, and
follow-through on the antenna from a spring simulation (anim.jiggle) rather than hand keys.

    blender-craft look examples/hopper.py --anim all --onion --frames 1,6,9,15,21,23,27
"""

from craft import anim, mat, mesh, rig, scene

scene.reset(fps=24, frames=(1, 30))

skin = mat.vary(mat.pbr("Skin", "#5fb36a", rough=0.45, subsurface=0.1, coat=0.2), amount=0.12, scale=4)
belly = mat.pbr("Belly", "#d9e7a8", rough=0.5)
dark = mat.pbr("Eye", "#14110f", rough=0.15, coat=1.0)
shine = mat.emit("Shine", "#ffffff", strength=3)
bulb = mat.emit("Bulb", "#ffcf5a", strength=6)

# The rig: a root on the ground, the body bone standing on it (its Y points up, so its scale Y is the
# squash axis), and a three-bone antenna on top of the head.
H = 0.5
bones = [
    ("root", (0, 0, 0), (0, 0.2, 0), None, False),
    ("body", (0, 0, 0), (0, 0, H), "root"),
    ("antenna.1", (0, 0.02, H * 0.95), (0, 0.03, H * 1.15), "body"),
    ("antenna.2", (0, 0.03, H * 1.15), (0, 0.06, H * 1.33), "antenna.1"),
    ("antenna.3", (0, 0.06, H * 1.33), (0, 0.1, H * 1.48), "antenna.2"),
]
arm = rig.armature("Hopper", bones)

# The body: a soft egg (a pole-free blob, so smoothing it leaves no pinch), wider at the bottom, on z=0 (the body bone's head, so it squashes down
# into the ground instead of towards its middle).
body = mesh.blob("Body", (0.48, 0.44, H), taper=0.25, mat=skin)
mesh.smooth(body, levels=2)
tummy = mesh.sphere("Belly", radius=0.15, at=(0, -0.12, 0.17), mat=belly)
tummy.scale = (1.0, 0.45, 1.05)
mesh.apply_scale(tummy)
tummy.data.shade_smooth()
parts = [body, tummy]
for side in (-1, 1):
    eye = mesh.sphere(f"Eye{side}", radius=0.045, at=(side * 0.08, -0.19, 0.34), mat=dark)
    glint = mesh.sphere(f"Glint{side}", radius=0.012, at=(side * 0.08 - 0.012, -0.232, 0.36), mat=shine)
    foot = mesh.sphere(f"Foot{side}", radius=0.07, at=(side * 0.12, -0.05, 0.03), mat=skin)
    foot.scale = (1.0, 1.4, 0.55)
    mesh.apply_scale(foot)
    for p in (eye, glint, foot):
        p.data.shade_smooth()
    parts += [eye, glint, foot]
for p in parts:
    rig.attach(p, arm, "body")

# Antenna: a thin tapering stalk per bone and a glowing bulb on the tip.
for i, r in ((1, 0.014), (2, 0.011), (3, 0.009)):
    b = arm.data.bones[f"antenna.{i}"]
    seg = mesh.sweep(f"Stalk{i}", [b.head_local, b.tail_local], radius=r, smooth=False, mat=skin)
    rig.attach(seg, arm, f"antenna.{i}")
    if i > 1:  # a knuckle at each joint, so bending segments read as one stalk
        knuckle = mesh.sphere(f"Knuckle{i}", radius=r * 1.05, segments=12, rings=8, at=b.head_local, mat=skin)
        knuckle.data.shade_smooth()
        rig.attach(knuckle, arm, f"antenna.{i}")
tip = mesh.sphere("Bulb", radius=0.03, at=arm.data.bones["antenna.3"].tail_local, mat=bulb)
tip.data.shade_smooth()
rig.attach(tip, arm, "antenna.3")

# ---- the hop: anticipation, take-off, hang time, landing, settle.
pb = arm.pose.bones
anim.clip(arm, "hop", end=30)
# The body bone stands up, so its local Y is world up. Frames: 1 rest, 6 crouch, 9 take-off,
# 15 top of the arc, 21 touch-down, 23 deepest squash, 27 settle back, 31 = 1 again.
anim.key(pb["body"], "location", {1: (0, 0, 0), 7: (0, 0, 0), 22: (0, 0, 0)})
# Airborne from 9 to 21: decelerating up to the apex at 15, accelerating down (gravity's curve).
anim.jump(pb["body"], takeoff=9, land=21, height=0.42, index=1)
# Squash and stretch change over two or three frames, never in one jump, and peak where the force is:
# deepest crouch just before take-off, longest stretch just after, a stretch falling into the impact.
# The push-off stretch starts on the ground (legs extend before the feet leave), so the take-off isn't
# a stretch and a full-speed rise in the same frame.
anim.squash(pb["body"], {1: 1.0, 5: 0.8, 7: 0.72, 8: 0.9, 9: 1.12, 10: 1.2, 13: 1.06, 15: 0.98, 18: 1.05,
                         20: 1.12, 21: 1.0, 23: 0.74, 26: 1.06, 28: 0.98}, axis="Y")
# Lean back into the crouch, forward out of it, and tip back on landing.
anim.key(pb["body"], "rotation_euler", {1: (0, 0, 0), 7: (-6, 0, 0), 11: (5, 0, 0), 16: (0, 0, 0),
                                        23: (-4, 0, 0), 27: (1, 0, 0)})
anim.loop(arm, period=30)

# Follow-through: the antenna is simulated, not keyed by hand. Gravity makes it droop and lag.
anim.jiggle(arm, ["antenna.1", "antenna.2", "antenna.3"], stiffness=150, damping=12, gravity=1.5, smooth=2.0)
