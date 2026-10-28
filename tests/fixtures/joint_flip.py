"""An elbow whose bend jumps from one side to the other between two frames (a pole that flipped). Expect: a joint flip at f9."""

from craft import anim, mat, mesh, rig, scene

scene.reset(fps=24, frames=(1, 16))
grey = mat.pbr("Grey", "#aaaaaa")
arm = rig.armature("Rig", [
    ("base", (0, 0, 0), (0, 0.3, 0), None),
    ("upper", (0, 0, 1.4), (0, 0, 1.0), "base"),
    ("fore", (0, 0, 1.0), (0, 0, 0.6), "upper"),
])
rig.attach(mesh.box("Upper", (0.1, 0.1, 0.4), at=(0, 0, 1.0), mat=grey), arm, "upper")
rig.attach(mesh.box("Fore", (0.08, 0.08, 0.4), at=(0, 0, 0.6), mat=grey), arm, "fore")
anim.clip(arm, "bend", end=16)
anim.key(arm.pose.bones["fore"], "rotation_euler", {1: (-40, 0, 0), 8: (-40, 0, 0), 9: (40, 0, 0), 16: (40, 0, 0)}, interp="LINEAR")
