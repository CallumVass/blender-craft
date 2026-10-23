"""`blender-craft reel`: a build script as a short film for a person to watch. The studio light, a
camera that drifts slowly round the subject, the whole motion kept in frame, the longest clip looped.

Run by the CLI as a user script: argv is [script, frames folder, loops, width, height, engine].
"""

import runpy
import sys

import bpy

from craft import light, render, scene

script, folder_out, loops = sys.argv[1], sys.argv[2], int(sys.argv[3])
width, height, engine = int(sys.argv[4]), int(sys.argv[5]), sys.argv[6]
runpy.run_path(script, run_name="__main__")
sc = bpy.context.scene

# The clip to loop: the longest action, its range from the action itself.
acts = [a for a in bpy.data.actions if a.users or a.use_fake_user]
lo, hi = max((a.frame_range for a in acts), key=lambda r: r[1] - r[0]) if acts else (1, 48)
lo, hi = int(lo), int(hi)
frames = [lo + i % (hi - lo + 1) for i in range((hi - lo + 1) * loops)]
# Loop frames run on in time, so Cycles modifiers carry the clip: play frames lo .. lo + n - 1.
frames = list(range(lo, lo + len(frames)))

# Frame on the whole motion, not just the first pose.
lows, highs = [], []
for f in frames[:hi - lo + 1]:
    sc.frame_set(f)
    a, b = scene.bounds()
    lows.append(a)
    highs.append(b)
lo_v = type(lows[0])(map(min, *[tuple(v) for v in lows])) if len(lows) > 1 else lows[0]
hi_v = type(highs[0])(map(max, *[tuple(v) for v in highs])) if len(highs) > 1 else highs[0]
center = (lo_v + hi_v) / 2
radius = (hi_v - lo_v).length / 2

light.ground(size=600, z=min(0.0, lo_v.z))  # far enough that its edge is never seen
light.studio(center, radius * 1.2)
light.gradient_world(top=(0.42, 0.45, 0.5), bottom=(0.16, 0.16, 0.18))
# Back off until the whole motion fits a 16:9 frame with a margin: its height against the vertical
# field of view, its width against the horizontal one.
import math  # noqa: E402
lens, sensor, aspect, margin = 55, 36.0, width / height, 1.2
half_h = math.atan(sensor / 2 / lens / aspect)
half_w = math.atan(sensor / 2 / lens)
size = hi_v - lo_v
dist = max(size.z / 2 * margin / math.tan(half_h), max(size.x, size.y) / 2 * margin / math.tan(half_w))
dist += max(size.x, size.y) / 2
cam = scene.camera(at=scene.orbit_point(center, dist, -30, 12), target=center, lens=lens)

# A slow drift round the subject over the whole film, eased at both ends.
target = scene.empty("CamTarget", at=center)
rig = scene.empty("CamRig", at=center)
scene.parent(cam, rig)
con = cam.constraints.new("TRACK_TO")
con.target = target
from craft import anim  # noqa: E402
anim.clip(rig, "orbit")
anim.key(rig, "rotation_euler", {frames[0]: (0, 0, -10), frames[-1]: (0, 0, 30)}, interp="SINE",
         easing="EASE_IN_OUT")

render.setup(engine=engine, samples=64, size=(width, height))
render.motion_blur()
render.movie(folder_out + ".mp4", frames)
