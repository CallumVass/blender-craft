"""Host-side runtime discovery, setup, and optional cloud backend for `blender-craft sculpt` (stdlib only)."""

import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.request


def _venv_python(root):
    for rel in (("venv", "bin", "python"), ("venv", "bin", "python3"), (".venv", "bin", "python")):
        p = os.path.join(root, *rel)
        if os.path.exists(p):
            return p
    return None


def find_runtime(cache):
    """Locate a Python sculpt environment (rembg, trimesh, torch, optionally Hunyuan3D-2).

    Search order: $BLENDER_CRAFT_SCULPT_DIR, <cache>/sculpt, ~/dev/toy-soldiers-art/gen3d.
    Returns dict {dir, python, has_hy3d} or None.
    """
    candidates = []
    env = os.environ.get("BLENDER_CRAFT_SCULPT_DIR")
    if env:
        candidates.append(os.path.expanduser(env))
    candidates.append(os.path.join(cache, "sculpt"))
    candidates.append(os.path.expanduser("~/dev/toy-soldiers-art/gen3d"))

    fallback = None
    for root in candidates:
        if not root or not os.path.isdir(root):
            continue
        py = _venv_python(root)
        if not py:
            continue
        has_hy3d = os.path.isdir(os.path.join(root, "Hunyuan3D-2", "hy3dgen"))
        info = {"dir": os.path.realpath(root), "python": py, "has_hy3d": has_hy3d}
        if has_hy3d:
            return info
        if fallback is None:
            fallback = info
    return fallback


def setup_runtime(cache, from_dir=None):
    """Link an existing sculpt environment into <cache>/sculpt or print install instructions."""
    dest = os.path.join(cache, "sculpt")
    src = os.path.expanduser(from_dir) if from_dir else None
    if src is None:
        default_src = os.path.expanduser("~/dev/toy-soldiers-art/gen3d")
        if os.path.isdir(default_src) and _venv_python(default_src):
            src = default_src
    if src is not None:
        src = os.path.abspath(src)
        if not _venv_python(src):
            raise RuntimeError(f"{src} has no venv/bin/python")
        os.makedirs(cache, exist_ok=True)
        if os.path.islink(dest) or os.path.isfile(dest):
            os.unlink(dest)
        elif os.path.isdir(dest):
            raise RuntimeError(f"{dest} is a real directory; move or remove it before linking")
        os.symlink(src, dest)
        hy = os.path.isdir(os.path.join(src, "Hunyuan3D-2", "hy3dgen"))
        print(f"sculpt: linked {dest} -> {src} (Hunyuan3D-2: {'yes' if hy else 'no'})")
        return 0

    print(
        f"No existing sculpt runtime found. To set up local AI sculpt in {dest}:\n"
        f"  mkdir -p {dest} && cd {dest}\n"
        "  uv venv venv --python 3.11\n"
        "  venv/bin/pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128\n"
        "  venv/bin/pip install pillow numpy scipy trimesh rembg onnxruntime fast-simplification\n"
        "  git clone https://github.com/Tencent/Hunyuan3D-2.git\n"
        "  venv/bin/pip install -r Hunyuan3D-2/requirements.txt\n"
        "Or link an existing directory with: blender-craft sculpt --setup --from /path/to/gen3d"
    )
    return 1


def run_worker(runtime, args, capture=False):
    worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sculpt_worker.py")
    cmd = [runtime["python"], worker, *args]
    env = dict(os.environ)
    env.setdefault("PYTHONUNBUFFERED", "1")
    if capture:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    else:
        r = subprocess.run(cmd, env=env)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout or "").strip() if capture else ""
        raise RuntimeError(f"sculpt worker failed (exit {r.returncode})" + (f":\n{msg}" if msg else ""))
    return r.stdout if capture else ""


def _fal_request(method, url, key, payload=None):
    headers = {"Authorization": f"Key {key}", "Content-Type": "application/json"}
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"fal.ai HTTP {e.code} for {url}: {body[:400]}") from e


def _find_mesh_url(obj):
    if isinstance(obj, dict):
        for k in ("model_mesh", "mesh", "glb", "model"):
            v = obj.get(k)
            if isinstance(v, dict) and isinstance(v.get("url"), str):
                return v["url"]
            if isinstance(v, str) and v.startswith("http") and ".glb" in v.lower():
                return v
        for v in obj.values():
            found = _find_mesh_url(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_mesh_url(v)
            if found:
                return found
    return None


def generate_fal(input_rgba, out_path, model="fal-ai/hunyuan3d/v2", seed=1234, textured=True):
    """Generate a 3D GLB from input_rgba using fal.ai queue API (requires FAL_KEY)."""
    key = os.environ.get("FAL_KEY")
    if not key:
        raise RuntimeError("FAL_KEY is not set; export FAL_KEY=... or use --backend local")
    with open(input_rgba, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    payload = {
        "input_image_url": f"data:image/png;base64,{b64}",
        "seed": int(seed),
        "textured_mesh": bool(textured),
    }
    print(f"sculpt: submitting seed {seed} to fal.ai ({model})...", flush=True)
    queued = _fal_request("POST", f"https://queue.fal.run/{model}", key, payload)
    status_url = queued.get("status_url")
    response_url = queued.get("response_url")
    if not status_url or not response_url:
        result = queued
    else:
        while True:
            st = _fal_request("GET", status_url, key)
            state = st.get("status")
            if state == "COMPLETED":
                break
            if state in ("FAILED", "CANCELLED"):
                raise RuntimeError(f"fal.ai job {state}: {json.dumps(st)[:400]}")
            time.sleep(2.0)
        result = _fal_request("GET", response_url, key)
    mesh_url = _find_mesh_url(result)
    if not mesh_url:
        raise RuntimeError(f"fal.ai response contained no GLB mesh URL: {json.dumps(result)[:400]}")
    with urllib.request.urlopen(mesh_url, timeout=180) as resp:
        with open(out_path, "wb") as out:
            out.write(resp.read())
    return out_path
