"""A hanging iron lantern with a glowing glass chimney, swinging gently on a loop.

Shows: lathe profiles for a good silhouette, a swept handle, bevels and weighted normals on hard parts,
varied and worn materials, a glow with a real light inside it, and a looping clip on a pivot.

    blender-craft look examples/lantern.py --anim all
    blender-craft export examples/lantern.py --to out/lantern.glb
"""

from craft import anim, light, mat, mesh, scene

scene.reset(fps=24, frames=(1, 48))

iron = mat.wear(mat.vary(mat.pbr("Iron", "iron", rough=0.6, metal=1.0), amount=0.3, scale=8, tint="#3a2a20"),
                edge="steel", edge_amount=0.8, dirt="#2a1e16", dirt_amount=0.7)
glass = mat.glass("Glass", "#fff1dc", rough=0.05)
flame = mat.emit("Flame", "#ffb25c", strength=25)

# Everything hangs from one pivot at the top of the handle, so swinging it swings the lantern.
pivot = scene.empty("Pivot", at=(0, 0, 0.62))

base = mesh.lathe("Base", [(0.0, 0.0), (0.11, 0.0), (0.12, 0.015), (0.105, 0.03), (0.09, 0.05),
                           (0.085, 0.06), (0.0, 0.06)], segments=48, mat=iron)
chimney = mesh.lathe("Chimney", [(0.0, 0.06), (0.075, 0.06), (0.08, 0.12), (0.078, 0.2), (0.06, 0.26),
                                 (0.0, 0.26)], segments=48, mat=glass)
cap = mesh.lathe("Cap", [(0.0, 0.255), (0.095, 0.255), (0.1, 0.27), (0.07, 0.32), (0.035, 0.35),
                         (0.03, 0.37), (0.0, 0.37)], segments=48, mat=iron)
for part in (base, cap):
    mesh.finish(part, bevel=0.003, segments=2, angle=40)
    mesh.apply(part)
    mesh.curvature(part)

# Four vertical guard bars between base and cap.
bars = []
for i, (x, y) in enumerate(((0.085, 0), (-0.085, 0), (0, 0.085), (0, -0.085))):
    bar = mesh.cylinder(f"Bar{i}", radius=0.007, depth=0.21, verts=12, at=(x, y, 0.05), mat=iron)
    bars.append(bar)

# The handle's feet sink into the cap's shoulder, so it's fixed to it rather than floating beside it.
handle = mesh.sweep("Handle", [(-0.05, 0, 0.325), (-0.062, 0, 0.42), (-0.045, 0, 0.52), (0, 0, 0.555),
                               (0.045, 0, 0.52), (0.062, 0, 0.42), (0.05, 0, 0.325)], radius=0.008, mat=iron)
ring = mesh.torus("Ring", major=0.025, minor=0.006, at=(0, 0, 0.585), mat=iron)
ring.rotation_euler = (1.5708, 0, 0)
wick = mesh.cylinder("Wick", radius=0.004, depth=0.03, verts=8, at=(0, 0, 0.06), mat=iron)
# A flame is a teardrop: wide low, pointed at the top.
fire = mesh.lathe("Fire", [(0.0, 0.085), (0.012, 0.09), (0.016, 0.105), (0.011, 0.13), (0.004, 0.15),
                           (0.0, 0.16)], segments=24, mat=flame)
fire.data.shade_smooth()

import bpy  # noqa: E402  (only for the point light inside the chimney)
lamp = bpy.data.objects.new("Glow", bpy.data.lights.new("Glow", "POINT"))
lamp.data.energy = 6
lamp.data.color = (1.0, 0.7, 0.4)
lamp.data.shadow_soft_size = 0.02
lamp.location = (0, 0, 0.12)
scene.link(lamp)

for part in (base, chimney, cap, *bars, handle, ring, wick, fire, lamp):
    scene.parent(part, pivot)

# A pendulum: keys only at the two extremes, so Bezier easing slows it there and it's fastest at the
# bottom of the arc, as a real swing is.
anim.clip(pivot, "swing")
anim.key(pivot, "rotation_euler", {1: (0, 6, 0), 25: (0, -6, 0)})
anim.loop(pivot, period=48)
