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


def still(path, scene=None):
    """Render the current frame from the scene camera to a PNG."""
    sc = scene or bpy.context.scene
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True, scene=sc.name)
    return path
