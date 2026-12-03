"""Worker running inside the sculpt Python venv: cutout/masking, local Hunyuan3D-2mini, and IoU scoring."""

import argparse
import json
import math
import os
import subprocess
import sys
import threading
import time

# This file lives in blender/, which also holds inspect.py for Blender; keep it off sys.path so stdlib inspect wins.
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path = [p for p in sys.path if os.path.abspath(p or ".") != _HERE]

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage


def _runtime_root():
    env = os.environ.get("BLENDER_CRAFT_SCULPT_DIR")
    if env:
        return os.path.expanduser(env)
    # Infer from <runtime>/venv/bin/python -> <runtime>
    exe = os.path.realpath(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.dirname(exe)))


def cmd_mask(args):
    root = _runtime_root()
    u2net = os.path.join(root, "torch", "u2net")
    if os.path.isdir(u2net):
        os.environ.setdefault("U2NET_HOME", u2net)
    from rembg import new_session, remove

    os.makedirs(args.out_dir, exist_ok=True)
    im = Image.open(args.image).convert("RGB")
    rgba = remove(im, session=new_session(args.model))
    a = np.asarray(rgba)[:, :, 3] > 127

    if not args.no_strip_bg and a.any():
        # Uniform studio backdrop cleanup: sample a 6 px border frame; if the border is uniform,
        # strip interior enclosed backdrop pockets (gaps under arms/handles/legs) that match the border colour.
        rgb = np.asarray(im, dtype=np.float32)
        h, w = rgb.shape[:2]
        pad = max(2, min(6, h // 10, w // 10))
        border = np.concatenate([
            rgb[:pad].reshape(-1, 3),
            rgb[-pad:].reshape(-1, 3),
            rgb[:, :pad].reshape(-1, 3),
            rgb[:, -pad:].reshape(-1, 3),
        ], axis=0)
        if float(border.std(axis=0).mean()) < 20.0:
            median = np.median(border, axis=0)
            dist = np.linalg.norm(rgb - median, axis=2)
            bg_match = a & (dist < 24.0)
            # Guard: never strip if it would eat most of the foreground (e.g. a grey subject on a grey backdrop).
            if int(bg_match.sum()) < 0.60 * int(a.sum()):
                gl, gn = ndimage.label(bg_match)
                if gn > 0:
                    sizes = ndimage.sum(bg_match, gl, range(1, gn + 1))
                    for i, sz in enumerate(sizes):
                        if sz > 400:
                            a[gl == i + 1] = False

    lab, n = ndimage.label(a)
    if n == 0 or not a.any():
        raise RuntimeError(f"rembg produced an empty mask for {args.image}")
    sizes = np.asarray(ndimage.sum(a, lab, range(1, n + 1)))
    max_sz = float(sizes.max())
    # Keep largest component and any substantial parts (>= 2% of largest), dropping tiny specks.
    keep_ids = [i + 1 for i, sz in enumerate(sizes) if sz >= max(100.0, 0.02 * max_sz)]
    if not keep_ids:
        keep_ids = [1 + int(np.argmax(sizes))]
    a = np.isin(lab, keep_ids)

    # Close tiny interior pinholes (< 60 px) while leaving real gaps open.
    holes, nh = ndimage.label(~a)
    if nh > 0:
        hsizes = ndimage.sum(~a, holes, range(1, nh + 1))
        for i, sz in enumerate(hsizes):
            if sz < 60:
                a[holes == i + 1] = True

    ys, xs = np.where(a)
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1

    # Binary mask cropped to bbox, longest side 512.
    m = Image.fromarray((a[y0:y1, x0:x1] * 255).astype(np.uint8))
    k = 512.0 / max(m.size)
    m = m.resize((max(1, round(m.width * k)), max(1, round(m.height * k))), Image.LANCZOS)
    m = m.point(lambda v: 255 if v > 127 else 0)
    mask_path = os.path.join(args.out_dir, "mask.png")
    m.save(mask_path)

    meta_path = os.path.join(args.out_dir, "mask.json")
    with open(meta_path, "w") as f:
        json.dump({"bbox": [x0, y0, x1, y1], "picture": [im.width, im.height], "fg_px": int(a.sum())}, f, indent=1)

    # Square RGBA cutout with 12% margin for Hunyuan3D / image-to-3D backends.
    arr = np.asarray(im.convert("RGBA")).copy()
    arr[:, :, 3] = (a * 255).astype(np.uint8)
    crop = Image.fromarray(arr).crop((x0, y0, x1, y1))
    s = max(16, int(max(crop.size) * 1.12))
    sq = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    sq.paste(crop, ((s - crop.width) // 2, (s - crop.height) // 2))
    rgba_path = os.path.join(args.out_dir, "input_rgba.png")
    sq.save(rgba_path)

    print(json.dumps({"mask": mask_path, "meta": meta_path, "input_rgba": rgba_path, "bbox": [x0, y0, x1, y1]}))


def cmd_gen_local(args):
    root = _runtime_root()
    hy_dir = os.path.join(root, "Hunyuan3D-2")
    if not os.path.isdir(os.path.join(hy_dir, "hy3dgen")):
        raise RuntimeError(f"Hunyuan3D-2 not found at {hy_dir}")

    hf_dir = os.path.join(root, "hf")
    torch_dir = os.path.join(root, "torch")
    os.environ.update(
        HF_HOME=hf_dir,
        TORCH_HOME=torch_dir,
        U2NET_HOME=os.path.join(torch_dir, "u2net"),
    )
    if os.path.isdir(os.path.join(hf_dir, "hub", "models--tencent--Hunyuan3D-2mini")):
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
    sys.path.insert(0, hy_dir)

    import torch
    import trimesh
    from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline

    os.makedirs(args.out_dir, exist_ok=True)
    peak = [0]

    def _poll():
        while not stop_flag[0]:
            try:
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                    capture_output=True, text=True,
                ).stdout.strip()
                if out:
                    peak[0] = max(peak[0], int(out.splitlines()[0]))
            except Exception:
                pass
            time.sleep(0.5)

    stop_flag = [False]
    if torch.cuda.is_available():
        threading.Thread(target=_poll, daemon=True).start()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    t0 = time.time()
    pipe = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
        "tencent/Hunyuan3D-2mini",
        subfolder="hunyuan3d-dit-v2-mini",
        variant="fp16" if device == "cuda" else None,
        use_safetensors=True,
    )
    print(f"sculpt: loaded Hunyuan3D-2mini in {time.time() - t0:.1f}s ({device})", flush=True)

    image = Image.open(args.input_rgba).convert("RGBA")
    seeds = [int(s.strip()) for s in args.seeds.split(",") if s.strip()]
    results = []
    try:
        for seed in seeds:
            if device == "cuda":
                torch.cuda.reset_peak_memory_stats()
            t1 = time.time()
            gen = torch.Generator(device).manual_seed(seed)
            mesh = pipe(
                image=image,
                num_inference_steps=args.steps,
                octree_resolution=args.octree,
                num_chunks=20000,
                generator=gen,
            )[0]
            parts = mesh.split(only_watertight=False)
            keep = [p for p in parts if len(p.faces) > 0.01 * len(mesh.faces)] or [max(parts, key=lambda p: len(p.faces))]
            if not args.keep_parts and len(keep) > 1:
                keep = [max(keep, key=lambda p: len(p.faces))]
            out_mesh = trimesh.util.concatenate(keep) if len(keep) > 1 else keep[0]
            out_ply = os.path.join(args.out_dir, f"seed_{seed}.ply")
            out_mesh.export(out_ply)
            dt = time.time() - t1
            print(f"sculpt: seed {seed} -> {len(out_mesh.faces)} faces, {len(parts)} parts ({dt:.1f}s)", flush=True)
            results.append({"seed": seed, "path": out_ply, "faces": int(len(out_mesh.faces)), "parts": len(parts), "seconds": round(dt, 2)})
    finally:
        stop_flag[0] = True

    with open(os.path.join(args.out_dir, "generated.json"), "w") as f:
        json.dump({"results": results, "peak_vram_mib": peak[0]}, f, indent=1)


def _load_trimesh(path):
    import trimesh
    loaded = trimesh.load(path, process=False)
    if isinstance(loaded, trimesh.Scene):
        geoms = []
        for node_name in loaded.graph.nodes_geometry:
            mat, geom_name = loaded.graph[node_name]
            g = loaded.geometry[geom_name].copy()
            g.apply_transform(mat)
            geoms.append(g)
        if not geoms:
            raise RuntimeError(f"{path} scene has no geometry")
        loaded = trimesh.util.concatenate(geoms) if len(geoms) > 1 else geoms[0]
    return loaded


def _project_points(verts, mid, az_deg, el_deg):
    az = math.radians(az_deg)
    el = math.radians(el_deg)
    d = np.array([math.cos(el) * math.cos(az), math.sin(el), math.cos(el) * math.sin(az)], dtype=np.float64)
    r = np.array([d[2], 0.0, -d[0]], dtype=np.float64)
    rl = float(np.linalg.norm(r))
    if rl < 1e-8:
        r = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    else:
        r /= rl
    u = np.cross(d, r)
    rel = verts - mid
    return rel @ r, rel @ u


def _render_mask_points(pts_u, pts_v, target_w, target_h, coarse=True):
    """Fast vectorized silhouette for coarse search via point splatting + morphological closing."""
    u0, u1 = float(pts_u.min()), float(pts_u.max())
    v0, v1 = float(pts_v.min()), float(pts_v.max())
    du = max(u1 - u0, 1e-8)
    dv = max(v1 - v0, 1e-8)
    scale = min((target_w - 1) / du, (target_h - 1) / dv)
    ox = (target_w - du * scale) * 0.5
    oy = (target_h - dv * scale) * 0.5
    px = np.clip(np.round((pts_u - u0) * scale + ox).astype(np.int32), 0, target_w - 1)
    py = np.clip(np.round((v1 - pts_v) * scale + oy).astype(np.int32), 0, target_h - 1)
    grid = np.zeros((target_h, target_w), dtype=bool)
    grid[py, px] = True
    rad = 2 if coarse else 1
    struct = np.ones((2 * rad + 1, 2 * rad + 1), dtype=bool)
    grid = ndimage.binary_dilation(grid, structure=struct)
    grid = ndimage.binary_fill_holes(grid)
    return grid


def _render_mask_tris(pts_u, pts_v, faces, target_w, target_h):
    """Exact triangle silhouette rasterized with PIL."""
    u0, u1 = float(pts_u.min()), float(pts_u.max())
    v0, v1 = float(pts_v.min()), float(pts_v.max())
    du = max(u1 - u0, 1e-8)
    dv = max(v1 - v0, 1e-8)
    scale = min((target_w - 1) / du, (target_h - 1) / dv)
    ox = (target_w - du * scale) * 0.5
    oy = (target_h - dv * scale) * 0.5
    px = (pts_u - u0) * scale + ox
    py = (v1 - pts_v) * scale + oy

    # Subsample faces only if huge (> 40k) so fine scoring stays < 0.1s/view while exact.
    if len(faces) > 40000:
        step = max(1, len(faces) // 40000)
        faces_draw = faces[::step]
    else:
        faces_draw = faces

    img = Image.new("L", (target_w, target_h), 0)
    draw = ImageDraw.Draw(img)
    tri_x = px[faces_draw]
    tri_y = py[faces_draw]
    for k in range(len(faces_draw)):
        draw.polygon([
            (float(tri_x[k, 0]), float(tri_y[k, 0])),
            (float(tri_x[k, 1]), float(tri_y[k, 1])),
            (float(tri_x[k, 2]), float(tri_y[k, 2])),
        ], fill=255)
    return np.asarray(img) > 127


def _iou(a, b):
    inter = int(np.logical_and(a, b).sum())
    union = int(np.logical_or(a, b).sum())
    return (inter / union) if union else 0.0


def score_mesh(mesh_path, ref_mask_arr):
    mesh = _load_trimesh(mesh_path)
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    if len(verts) == 0 or len(faces) == 0:
        return {"path": mesh_path, "iou": 0.0, "azimuth": 0.0, "elevation": 0.0, "faces": 0, "components": 0}

    mid = (verts.min(axis=0) + verts.max(axis=0)) * 0.5
    mh, mw = ref_mask_arr.shape

    # Downsample mask for fast coarse search (longest side 128), keep 256 for fine triangle scoring.
    cs = 128.0 / max(mh, mw)
    cw, ch = max(16, round(mw * cs)), max(16, round(mh * cs))
    coarse_ref = np.asarray(
        Image.fromarray((ref_mask_arr * 255).astype(np.uint8)).resize((cw, ch), Image.NEAREST)
    ) > 127

    fs = 256.0 / max(mh, mw)
    fw, fh = max(16, round(mw * fs)), max(16, round(mh * fs))
    fine_ref = np.asarray(
        Image.fromarray((ref_mask_arr * 255).astype(np.uint8)).resize((fw, fh), Image.NEAREST)
    ) > 127

    # Sample up to 12k vertices for coarse point-splat sweep.
    if len(verts) > 12000:
        v_coarse = verts[:: max(1, len(verts) // 12000)]
    else:
        v_coarse = verts

    coarse_hits = []
    for az in range(-180, 180, 15):
        for el in (-15, 0, 15, 30, 45):
            pu, pv = _project_points(v_coarse, mid, az, el)
            sil = _render_mask_points(pu, pv, cw, ch, coarse=True)
            coarse_hits.append((_iou(sil, coarse_ref), az, el))
    coarse_hits.sort(reverse=True)

    best = {"iou": -1.0, "azimuth": 0.0, "elevation": 0.0}
    seen = set()
    for _, caz, cel in coarse_hits[:3]:
        for az in range(caz - 15, caz + 16, 3):
            for el in range(max(-60, cel - 10), min(75, cel + 11), 2):
                key = (az % 360, el)
                if key in seen:
                    continue
                seen.add(key)
                pu, pv = _project_points(verts, mid, az, el)
                sil = _render_mask_tris(pu, pv, faces, fw, fh)
                s = _iou(sil, fine_ref)
                if s > best["iou"]:
                    best = {"iou": s, "azimuth": float(az), "elevation": float(el)}

    # Final 1-deg polish around best.
    caz, cel = int(round(best["azimuth"])), int(round(best["elevation"]))
    for az in range(caz - 3, caz + 4, 1):
        for el in range(max(-60, cel - 3), min(75, cel + 4), 1):
            pu, pv = _project_points(verts, mid, az, el)
            sil = _render_mask_tris(pu, pv, faces, fw, fh)
            s = _iou(sil, fine_ref)
            if s > best["iou"]:
                best = {"iou": s, "azimuth": float(az), "elevation": float(el)}

    parts = mesh.split(only_watertight=False)
    return {
        "path": mesh_path,
        "iou": round(float(best["iou"]), 4),
        "azimuth": best["azimuth"],
        "elevation": best["elevation"],
        "faces": int(len(faces)),
        "components": int(len(parts)),
    }


def cmd_score(args):
    mask_im = Image.open(args.mask).convert("L")
    ref = np.asarray(mask_im) > 127
    scores = [score_mesh(m, ref) for m in args.meshes]
    scores.sort(key=lambda r: r["iou"], reverse=True)
    if args.out:
        with open(args.out, "w") as f:
            json.dump({"scores": scores, "best": scores[0] if scores else None}, f, indent=1)
    print(json.dumps({"scores": scores, "best": scores[0] if scores else None}, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_mask = sub.add_parser("mask")
    p_mask.add_argument("image")
    p_mask.add_argument("out_dir")
    p_mask.add_argument("--model", default="isnet-general-use")
    p_mask.add_argument("--no-strip-bg", action="store_true")

    p_gen = sub.add_parser("gen-local")
    p_gen.add_argument("input_rgba")
    p_gen.add_argument("out_dir")
    p_gen.add_argument("--seeds", default="1234,7,99")
    p_gen.add_argument("--steps", type=int, default=50)
    p_gen.add_argument("--octree", type=int, default=384)
    p_gen.add_argument("--keep-parts", action="store_true")

    p_score = sub.add_parser("score")
    p_score.add_argument("mask")
    p_score.add_argument("meshes", nargs="+")
    p_score.add_argument("--out", default=None)

    args = ap.parse_args()
    if args.cmd == "mask":
        cmd_mask(args)
    elif args.cmd == "gen-local":
        cmd_gen_local(args)
    elif args.cmd == "score":
        cmd_score(args)


if __name__ == "__main__":
    main()
