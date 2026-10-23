"""Poly Haven (CC0 textures, HDRIs, models) for `blender-craft asset`.

Runs in plain WSL python3, stdlib only. API docs: https://github.com/Poly-Haven/Public-API
Downloads go to <cache>/polyhaven/<id>/ with an asset.json that says what is there:

  {"id", "type": "texture|hdri|model", "name", "res", "licence": "CC0", "authors": [...],
   "url": "https://polyhaven.com/a/<id>", "files": {role: filename relative to the folder}}

Roles: textures -> diffuse, roughness, normal (GL), displacement, ao, metal (only those present);
HDRIs -> hdri; models -> gltf (the main .gltf; its .bin and textures sit beside it at their
relative paths).
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.polyhaven.com"
USER_AGENT = "blender-craft"  # Poly Haven asks API users to identify themselves
TYPES = {0: "hdri", 1: "texture", 2: "model"}
API_TYPE = {"hdri": "hdris", "texture": "textures", "model": "models"}
CLI_TYPE = {"hdris": "hdri", "hdri": "hdri", "textures": "texture", "texture": "texture",
            "models": "model", "model": "model"}
# texture role -> API map names to try, in order (the API's names are not consistent across assets)
TEXTURE_MAPS = {
    "diffuse": ("Diffuse", "diff"),
    "roughness": ("Rough", "rough"),
    "normal": ("nor_gl",),
    "displacement": ("Displacement", "disp"),
    "ao": ("AO", "ao"),
    "metal": ("Metal", "metal", "Metallic"),
}
INDEX_TTL = 24 * 3600


class PolyHavenError(Exception):
    pass


def request(url):
    return urllib.request.Request(url, headers={"User-Agent": USER_AGENT})


def get_json(path):
    try:
        with urllib.request.urlopen(request(API + path), timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise PolyHavenError(f"no such Poly Haven asset or path: {path}")
        raise PolyHavenError(f"Poly Haven API error {e.code} for {path}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise PolyHavenError(f"cannot reach Poly Haven ({e})")


def download(url, dest, size=None):
    """Fetch url to dest unless it is already there (same size when known); returns True if downloaded."""
    if os.path.exists(dest) and (size is None or os.path.getsize(dest) == size):
        return False
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    try:
        with urllib.request.urlopen(request(url), timeout=60) as r, open(part, "wb") as f:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
    except (urllib.error.URLError, TimeoutError) as e:
        if os.path.exists(part):
            os.remove(part)
        raise PolyHavenError(f"download failed for {url} ({e})")
    os.replace(part, dest)
    return True


def index(cache, kind):
    """All assets of one type, cached for a day so repeated searches don't hit the API."""
    path = os.path.join(cache, "polyhaven", f"_index-{kind}.json")
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < INDEX_TTL:
        with open(path) as f:
            return json.load(f)
    data = get_json(f"/assets?t={API_TYPE[kind]}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f)
    return data


# ---------------------------------------------------------------- search


def cmd_search(argv, cache):
    kind = None
    limit = 10
    words = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--type", "--limit"):
            if i + 1 >= len(argv):
                raise PolyHavenError(f"{a} needs a value")
            if a == "--type":
                kind = CLI_TYPE.get(argv[i + 1].lower())
                if not kind:
                    raise PolyHavenError("--type is one of textures, hdris, models")
            else:
                limit = int(argv[i + 1])
            i += 2
        else:
            words.append(a.lower())
            i += 1
    if not words:
        raise PolyHavenError("usage: blender-craft asset search <words> [--type textures|hdris|models] [--limit 10]")

    hits = []
    for k in ([kind] if kind else ["texture", "hdri", "model"]):
        for aid, info in index(cache, k).items():
            name = info.get("name", "")
            tags = [t.lower() for t in info.get("tags", [])]
            cats = [c.lower() for c in info.get("categories", [])]
            head = (aid + " " + name).lower()
            score = 0
            for w in words:
                if w in head:
                    score += 3
                elif any(w in t for t in tags):
                    score += 2
                elif any(w in c for c in cats):
                    score += 1
                else:
                    score = -1
                    break
            if score > 0:
                hits.append((score, info.get("download_count", 0), k, aid, name, info.get("tags", [])))
    hits.sort(key=lambda h: (-h[0], -h[1]))
    for _, _, k, aid, name, tags in hits[:limit]:
        print(f"{aid}  {k}  {name}  [{', '.join(tags[:8])}]")
    if not hits:
        print("no matches")
    elif len(hits) > limit:
        print(f"({len(hits) - limit} more; raise --limit)")
    return 0


# ---------------------------------------------------------------- get


def pick_res(available, wanted):
    """The wanted resolution, or the nearest lower one, or the lowest there is."""
    def px(r):
        return int(r.rstrip("k"))
    if wanted in available:
        return wanted
    lower = [r for r in available if px(r) < px(wanted)]
    return max(lower, key=px) if lower else min(available, key=px)


def pick_format(formats, prefer=("jpg", "png", "exr")):
    for f in prefer:
        if f in formats:
            return f
    return next(iter(formats))


def get_texture(folder, files, res):
    out = {}
    for role, names in TEXTURE_MAPS.items():
        maps = next((files[n] for n in names if n in files), None)
        if not maps:
            continue
        r = pick_res(list(maps), res)
        formats = maps[r]
        # displacement keeps png when offered: jpg bands visibly in height
        fmt = pick_format(formats, ("png", "jpg") if role == "displacement" else ("jpg", "png"))
        info = formats[fmt]
        fname = os.path.basename(urllib.parse.urlparse(info["url"]).path)
        download(info["url"], os.path.join(folder, fname), info.get("size"))
        out[role] = fname
    if "diffuse" not in out:
        raise PolyHavenError("this texture has no diffuse map")
    return out


def get_hdri(folder, files, res):
    maps = files["hdri"]
    r = pick_res(list(maps), res)
    fmt = pick_format(maps[r], ("hdr", "exr"))
    info = maps[r][fmt]
    fname = os.path.basename(urllib.parse.urlparse(info["url"]).path)
    download(info["url"], os.path.join(folder, fname), info.get("size"))
    return {"hdri": fname}, r


def get_model(folder, files, res):
    maps = files["gltf"]
    r = pick_res(list(maps), res)
    main = maps[r]["gltf"]
    fname = os.path.basename(urllib.parse.urlparse(main["url"]).path)
    download(main["url"], os.path.join(folder, fname), main.get("size"))
    # keep the relative paths the .gltf refers to (textures/..., the .bin)
    for rel, info in main.get("include", {}).items():
        dest = os.path.normpath(os.path.join(folder, rel))
        if not dest.startswith(os.path.abspath(folder) + os.sep):
            raise PolyHavenError(f"refusing path outside the asset folder: {rel}")
        download(info["url"], dest, info.get("size"))
    return {"gltf": fname}, r


def cmd_get(argv, cache):
    res = None
    ids = []
    i = 0
    while i < len(argv):
        if argv[i] == "--res":
            if i + 1 >= len(argv):
                raise PolyHavenError("--res needs a value")
            res = argv[i + 1].lower()
            i += 2
        else:
            ids.append(argv[i])
            i += 1
    if len(ids) != 1:
        raise PolyHavenError("usage: blender-craft asset get <id> [--res 1k|2k|4k]")
    aid = ids[0]
    if "/" in aid or aid.startswith("."):
        raise PolyHavenError(f"bad asset id: {aid}")

    info = get_json(f"/info/{aid}")
    kind = TYPES.get(info.get("type"))
    if not kind:
        raise PolyHavenError(f"unknown asset type for {aid}")
    res = res or ("2k" if kind == "hdri" else "1k")
    files = get_json(f"/files/{aid}")
    folder = os.path.join(cache, "polyhaven", aid)
    os.makedirs(folder, exist_ok=True)

    if kind == "texture":
        roles = get_texture(folder, files, res)
        got = res
    elif kind == "hdri":
        roles, got = get_hdri(folder, files, res)
    else:
        roles, got = get_model(folder, files, res)

    meta = {
        "id": aid,
        "type": kind,
        "name": info.get("name", aid),
        "res": got,
        "licence": "CC0",
        "authors": sorted(info.get("authors", {})),
        "url": f"https://polyhaven.com/a/{aid}",
        "files": roles,
    }
    with open(os.path.join(folder, "asset.json"), "w") as f:
        json.dump(meta, f, indent=1)
    note = f" (asked for {res}, using {got})" if got != res else ""
    print(f"{aid}: {kind} {meta['name']} {got}{note}, files: {', '.join(f'{k}={v}' for k, v in roles.items())}")
    print(folder)
    return 0


def main(argv, cache):
    usage = "usage: blender-craft asset search <words> [--type textures|hdris|models] [--limit N] | get <id> [--res 1k|2k|4k]"
    if not argv or argv[0] in ("-h", "--help"):
        print(usage)
        return 0 if argv else 2
    try:
        if argv[0] == "search":
            return cmd_search(argv[1:], cache)
        if argv[0] == "get":
            return cmd_get(argv[1:], cache)
        print("blender-craft: " + usage, file=sys.stderr)
        return 2
    except PolyHavenError as e:
        print(f"blender-craft: {e}", file=sys.stderr)
        return 1
