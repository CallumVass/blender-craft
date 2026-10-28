"""A torso that leans while an arm, rigidly attached to its own bone in a flat hierarchy, stays upright: the
arm leaves the shoulder. Expect: inspect warns that arm_L separates from Torso."""

from craft import anim, mat, mesh, rig, scene

scene.reset(fps=24, frames=(1, 12))
grey = mat.pbr("Grey", "#aaaaaa")
arm = rig.armature("Rig", [
    ("base", (0, 0, 0), (0, 0.3, 0), None),
    ("torso", (0, 0, 0.9), (0, 0, 1.5), "base"),
    ("arm.L", (0.25, 0, 1.6), (0.25, 0, 1.25), "base"),  # flat: the arm's parent is the base, not the torso
])
rig.attach(mesh.box("Torso", (0.4, 0.2, 0.6), at=(0, 0, 0.9), mat=grey), arm, "torso")
rig.attach(mesh.box("arm_L", (0.1, 0.1, 0.35), at=(0.23, 0, 1.25), mat=grey), arm, "arm.L")
anim.clip(arm, "lean", end=12)
anim.key(arm.pose.bones["torso"], "rotation_euler", {1: (0, 0, 0), 12: (35, 0, 0)})
