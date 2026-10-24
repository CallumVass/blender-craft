"""A small Roblox prop: a wooden crate with iron straps, a hinged lid and a glowing lamp on the front.

Shows what the Roblox preset reads: modelled in metres (the preset converts at 1 stud = 0.28 m, so this is
2.5 x 2 x 2.5 studs), separate parts with one flat colour each, a glow part (an emissive material becomes
Neon in parts.json), a lid whose origin is its hinge (`joint`, for a Motor6D or a tween), and anchor empties
(`anchor_<name>`, exported in Roblox studs relative to the pivot). Bottom centre on the origin, front -Y.

    blender-craft export examples/roblox_crate.py --to out/roblox_crate.fbx --for roblox
"""

import math

from craft import mat, mesh, scene

scene.reset(frames=(1, 1))

W, D, H, LID = 0.70, 0.70, 0.50, 0.06  # width, depth, body height, lid thickness (m)

wood = mat.pbr("Wood", "#b9803f", rough=0.8)
lid_wood = mat.pbr("LidWood", "#a06c33", rough=0.8)
iron = mat.pbr("Iron", "#33343f", rough=0.5)
lamp_glow = mat.emit("LampGlow", "#ffd23a", strength=4)

body = mesh.box("Crate_Body", size=(W, D, H), mat=wood)
mesh.finish(body, bevel=0.012, segments=2)

straps = [mesh.box("strap", size=(0.07, D + 0.02, H + 0.01), at=(x, 0, 0), mat=iron) for x in (-0.22, 0.22)]
for s in straps:
    mesh.finish(s, bevel=0.008, segments=2)
iron_part = mesh.join(straps, name="Crate_Straps")

lid = mesh.box("Crate_Lid", size=(W + 0.04, D + 0.04, LID), at=(0, 0, H), mat=lid_wood)
mesh.finish(lid, bevel=0.012, segments=2)
lid["joint"] = (0, D / 2 + 0.02, H)  # the hinge, at the back edge: Roblox turns the lid about this point

lamp = mesh.cylinder("Crate_Lamp", radius=0.055, depth=0.05, verts=12, at=(0, -D / 2, H / 2), base=False,
                     mat=lamp_glow)
lamp.rotation_euler = (math.radians(90), 0, 0)  # its axis points out of the front face (-Y)

scene.empty("anchor_lamp", at=(0, -D / 2 - 0.025, H / 2)).rotation_euler = (math.radians(90), 0, 0)
scene.empty("anchor_inside", at=(0, 0, H))  # where the contents sit; its +Z (up) is the normal
