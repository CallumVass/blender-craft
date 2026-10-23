"""Render settings: the GPU, the engine, colour management and quick output."""

import bpy


def gpu():
    """Turn on the best Cycles GPU backend found and return its name, or None for the CPU."""
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = backend
        except TypeError:
            continue
        prefs.get_devices()
        devices = [d for d in prefs.devices if d.type == backend]
        if devices:
            for d in prefs.devices:
                d.use = d.type == backend
            return f"{backend}: {', '.join(d.name for d in devices)}"
    prefs.compute_device_type = "NONE"
    return None


def setup(scene=None, engine="eevee", samples=None, size=(1600, 1200), transparent=False,
          look="AgX - Medium High Contrast", exposure=0.0):
    """Set the engine and colour management every render here uses.

    eevee: fast (about a second a frame), good for looking and iterating.
    cycles: path traced on the GPU with the denoiser, for finals and anything glassy or with bounce light.
    """
    sc = scene or bpy.context.scene
    r = sc.render
    if engine == "cycles":
        r.engine = "CYCLES"
        sc.cycles.device = "GPU" if gpu() else "CPU"
        sc.cycles.samples = samples or 64
        sc.cycles.use_denoising = True
        sc.cycles.use_adaptive_sampling = True
    else:
        r.engine = "BLENDER_EEVEE"
        sc.eevee.taa_render_samples = samples or 32
        sc.eevee.use_raytracing = True
        sc.eevee.use_shadows = True
    r.resolution_x, r.resolution_y = size
    r.resolution_percentage = 100
    r.film_transparent = transparent
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA" if transparent else "RGB"
    vs = sc.view_settings
    vs.view_transform = "AgX"
    try:
        vs.look = look
    except TypeError:
        vs.look = "None"
    vs.exposure = exposure
    return sc


def motion_blur(scene=None, shutter=0.5, steps=8):
    """Blur fast motion across each frame's exposure, as a film camera does. At 24 fps a quick move
    without it strobes and reads as choppy; with it the same keys look smooth. Use it for films people
    watch, not for the filmstrips you judge spacing from (blur hides the poses). `shutter` is the share
    of a frame the shutter is open (0.5 is film's 180°); `steps` how many sub-frames EEVEE blends."""
    sc = scene or bpy.context.scene
    sc.render.use_motion_blur = True
    sc.render.motion_blur_shutter = shutter
    sc.render.motion_blur_position = "CENTER"
    sc.eevee.motion_blur_steps = steps
    return sc


def still(path, scene=None):
    """Render the current frame from the scene camera to a PNG."""
    sc = scene or bpy.context.scene
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True, scene=sc.name)
    return path


def movie(path, frames, scene=None, fps=None):
    """Render `frames` (an iterable of frame numbers, which may run past a looping clip's end) from the
    scene camera to PNGs beside `path`, then return the folder. `blender-craft movie` turns them into
    an mp4; from a script, call ffmpeg on the folder outside Blender."""
    import os
    sc = scene or bpy.context.scene
    folder = os.path.splitext(path)[0] + "_frames"
    os.makedirs(folder, exist_ok=True)
    for i, f in enumerate(frames, 1):
        sc.frame_set(f)
        still(os.path.join(folder, f"{i:04d}.png"), sc)
    return folder
