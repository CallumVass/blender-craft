"""`blender-craft reel`: a build script as a short film for a person to watch. The studio light on a soft grey
sweep, a camera that drifts slowly round the subject, the whole motion kept in frame, the longest clip looped.

The camera starts at azimuth `az` (default +40, look's hero side: the model's left, +X) and eases toward the
front, so the side a wave or a logo is on in `look` is the side the film shows.

Run by the CLI as a user script: argv is [script, frames folder, loops, width, height, engine, az].
"""

import math
import runpy
import sys

import bpy
import numpy as np
from mathutils import Vector

from craft import anim, light, render, scene

script, folder_out, loops = sys.argv[1], sys.argv[2], int(sys.argv[3])
width, height, engine, az = int(sys.argv[4]), int(sys.argv[5]), sys.argv[6], float(sys.argv[7])
runpy.run_path(script, run_name="__main__")
sc = bpy.context.scene

# The clip to loop: the longest action, its range from the action itself.
acts = [a for a in bpy.data.actions if a.users or a.use_fake_user]
lo, hi = max((a.frame_range for a in acts), key=lambda r: r[1] - r[0]) if acts else (1, 48)
lo, hi = int(lo), int(hi)
# Loop frames run on in time, so Cycles modifiers carry the clip: play frames lo .. lo + n - 1.
frames = list(range(lo, lo + (hi - lo + 1) * loops))

# Frame on the whole motion, not just the first pose: the vertices at (up to) 24 frames of one loop.
cloud = []
for f in range(lo, hi + 1, max(1, (hi - lo + 1) // 24)):
    sc.frame_set(f)
    cloud.append(scene.points(cap=2000))
cloud = np.concatenate(cloud)
lo_v, hi_v = Vector(cloud.min(0)), Vector(cloud.max(0))
center = (lo_v + hi_v) / 2
radius = (hi_v - lo_v).length / 2

# The drift ends up to 30 degrees nearer the front (az 0) than it starts: +40 -> +10, -40 -> -10.
az_end = az - math.copysign(min(30.0, 0.75 * abs(az)), az)
lens, sensor, elevation, fill = 55, 36.0, 12, 0.8
aspect = width / height

light.studio(center, radius * 1.2, azimuth=az)
light.fit_sweep(light.sweep_ground(), lo_v, hi_v)
light.sweep_world()

# The distance that fits the motion from every azimuth of the drift; the target, centred on the subject as seen.
fits = [scene.fit_view(cloud, a, elevation, lens, sensor, aspect, fill) for a in (az, (az + az_end) / 2, az_end)]
target = sum((t for t, _ in fits), Vector()) / len(fits)
dist = max(d for _, d in fits)
cam = scene.camera(at=scene.orbit_point(target, dist, az, elevation), target=target, lens=lens)

# A slow drift round the subject over the whole film, eased at both ends.
rig = scene.empty("CamRig", at=target)
scene.parent(cam, rig)
anim.clip(rig, "orbit")
anim.key(rig, "rotation_euler", {frames[0]: (0, 0, 0), frames[-1]: (0, 0, az_end - az)}, interp="SINE",
         easing="EASE_IN_OUT")
con = cam.constraints.new("TRACK_TO")
con.target = scene.empty("CamTarget", at=target)

render.setup(engine=engine, samples=64, size=(width, height))
render.motion_blur()
render.movie(folder_out + ".mp4", frames)
