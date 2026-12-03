"""Tests for KTX2/Meshopt inspect/look, `blender-craft sculpt`, and `blender-craft export --for web`.

    python3 tests/test_sculpt_and_web.py
"""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "bin", "blender-craft")
BLENDER_DIR = os.path.join(ROOT, "blender")
CACHE = os.environ.get("BLENDER_CRAFT_CACHE", os.path.expanduser("~/.cache/blender-craft"))

sys.path.insert(0, BLENDER_DIR)
import sculpt_host  # noqa: E402


def _load_cli_module():
    loader = importlib.machinery.SourceFileLoader("blender_craft_cli", CLI)
    spec = importlib.util.spec_from_loader("blender_craft_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


cli_mod = _load_cli_module()

TOY_SOLDIERS = os.path.expanduser("~/dev/toy-soldiers")
TOY_BLOCK = os.path.join(TOY_SOLDIERS, "public", "models", "pieces", "block.glb")
TOY_DOMINO = os.path.join(TOY_SOLDIERS, "public", "models", "pieces", "domino.glb")
TOY_GT = os.path.join(TOY_SOLDIERS, "node_modules", ".bin", "gltf-transform")
RAW_PLY = os.path.expanduser("~/dev/toy-soldiers-art/gen3d/work/standing_raw.ply")


def _tool_env():
    env = dict(os.environ)
    if not cli_mod.find_gltf_transform() and os.path.exists(TOY_GT):
        env["BLENDER_CRAFT_GLTF_TRANSFORM"] = TOY_GT
    return env


HAVE_BLENDER = subprocess.run([sys.executable, CLI, "doctor"], capture_output=True, env=_tool_env()).returncode == 0
RUNTIME = sculpt_host.find_runtime(CACHE)


def _read_glb_json(path):
    with open(path, "rb") as f:
        magic, version, _ = struct.unpack("<III", f.read(12))
        assert magic == 0x46546C67 and version == 2
        clen, ctype = struct.unpack("<II", f.read(8))
        assert ctype == 0x4E4F534A
        return json.loads(f.read(clen).decode("utf-8"))


class UnitTests(unittest.TestCase):
    @unittest.skipUnless(os.path.exists(TOY_BLOCK), "toy-soldiers block.glb not present")
    def test_glb_extensions_detects_ktx2_and_meshopt(self):
        exts = cli_mod.glb_extensions(TOY_BLOCK)
        self.assertIn("KHR_texture_basisu", exts)
        self.assertIn("EXT_meshopt_compression", exts)

    @unittest.skipUnless(RUNTIME is not None, "sculpt runtime not available")
    def test_mask_preserves_grey_metal_asset_on_contrasting_backdrop(self):
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            grey_img = os.path.join(tmp, "grey_anvil.png")
            out_dir = os.path.join(tmp, "mask_out")
            # Create a neutral grey object on a dark navy studio backdrop with an enclosed hole.
            subprocess.check_call([
                RUNTIME["python"], "-c",
                "from PIL import Image, ImageDraw\n"
                "im = Image.new('RGB', (320, 320), (22, 32, 58))\n"
                "d = ImageDraw.Draw(im)\n"
                "d.rounded_rectangle((70, 80, 250, 240), radius=24, fill=(145, 148, 152))\n"
                "d.ellipse((135, 135, 185, 185), fill=(22, 32, 58))\n"
                f"im.save({grey_img!r})\n",
            ])
            raw = sculpt_host.run_worker(RUNTIME, ["mask", grey_img, out_dir], capture=True)
            info = json.loads(raw.strip().splitlines()[-1])
            self.assertTrue(os.path.exists(info["mask"]))
            self.assertTrue(os.path.exists(info["input_rgba"]))
            # Verify the grey body stayed opaque and the enclosed dark hole became transparent.
            stats = subprocess.check_call([
                RUNTIME["python"], "-c",
                "import numpy as np\n"
                "from PIL import Image\n"
                f"im = Image.open({grey_img!r})\n"
                f"rgba = Image.open({info['input_rgba']!r})\n"
                "a = np.asarray(rgba)[:, :, 3]\n"
                "cx, cy = a.shape[1] // 2, a.shape[0] // 2\n"
                "assert a[cy, cx] == 0, f'center hole should be transparent, got {a[cy, cx]}'\n"
                "assert a[cy - 55, cx] == 255, f'grey body should be opaque, got {a[cy - 55, cx]}'\n",
            ])
            self.assertEqual(stats, 0)

    @unittest.skipUnless(RUNTIME is not None, "sculpt runtime not available")
    def test_score_ranks_matching_mesh_above_mismatch(self):
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            mask_png = os.path.join(tmp, "mask.png")
            tall_ply = os.path.join(tmp, "tall.ply")
            flat_ply = os.path.join(tmp, "flat.ply")
            subprocess.check_call([
                RUNTIME["python"], "-c",
                "import trimesh\n"
                "from PIL import Image\n"
                "Image.new('L', (128, 512), 255).save(" + repr(mask_png) + ")\n"
                "trimesh.creation.box((0.25, 1.0, 0.25)).export(" + repr(tall_ply) + ")\n"
                "trimesh.creation.box((1.0, 0.25, 1.0)).export(" + repr(flat_ply) + ")\n",
            ])
            out_json = os.path.join(tmp, "scores.json")
            raw = sculpt_host.run_worker(RUNTIME, ["score", mask_png, flat_ply, tall_ply, "--out", out_json], capture=True)
            data = json.loads(raw)
            self.assertEqual(data["best"]["path"], tall_ply)
            self.assertGreater(data["best"]["iou"], 0.85)


@unittest.skipUnless(HAVE_BLENDER, "Blender not found")
class BlenderIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.env = _tool_env()

    def _have_gt(self):
        return bool(self.env.get("BLENDER_CRAFT_GLTF_TRANSFORM") or cli_mod.find_gltf_transform())

    def test_inspect_and_look_ktx2_meshopt_glb(self):
        if not os.path.exists(TOY_DOMINO) or not self._have_gt():
            self.skipTest("domino.glb or gltf-transform not available")
        r = subprocess.run([sys.executable, CLI, "inspect", TOY_DOMINO, "--json"],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        report = json.loads(r.stdout)
        self.assertEqual(report["errors"], [])
        self.assertGreater(report["scene"]["total_tris"], 0)

        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            out_dir = os.path.join(tmp, "look-domino")
            r2 = subprocess.run([sys.executable, CLI, "look", TOY_DOMINO, "--out", out_dir, "--size", "800"],
                                capture_output=True, text=True, env=self.env)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertTrue(os.path.exists(os.path.join(out_dir, "sheet.png")))

    def test_sculpt_mesh_untextured_remesh_and_normalize(self):
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            raw_mesh = RAW_PLY
            if not os.path.exists(raw_mesh):
                # Fallback synthetic noisy ply if toy-soldiers-art isn't present.
                raw_mesh = os.path.join(tmp, "raw.ply")
                self.assertIsNotNone(RUNTIME)
                subprocess.check_call([
                    RUNTIME["python"], "-c",
                    f"import trimesh; trimesh.creation.icosphere(subdivisions=3).export({raw_mesh!r})"
                ])
            out_glb = os.path.join(tmp, "prop.glb")
            out_blend = os.path.join(tmp, "prop.blend")
            r = subprocess.run([
                sys.executable, CLI, "sculpt",
                "--mesh", raw_mesh,
                "--height", "0.5",
                "--tris", "4000",
                "--to", out_glb,
                "--save", out_blend,
            ], capture_output=True, text=True, env=self.env)
            self.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)
            self.assertTrue(os.path.exists(out_glb))
            self.assertTrue(os.path.exists(out_blend))
            self.assertTrue(os.path.exists(os.path.join(tmp, ".look", "prop-glb", "sheet.png")))

            insp = subprocess.run([sys.executable, CLI, "inspect", out_blend, "--json"],
                                  capture_output=True, text=True, env=self.env, check=True)
            data = json.loads(insp.stdout)
            self.assertEqual(data["errors"], [])
            mesh_obj = next(o for o in data["objects"] if o["type"] == "MESH")
            self.assertLessEqual(mesh_obj["tris"], 4500)
            self.assertIn("UV0", mesh_obj["uv_layers"])
            self.assertAlmostEqual(mesh_obj["dimensions"][2], 0.5, delta=0.02)
            self.assertAlmostEqual(mesh_obj["lowest_z"], 0.0, delta=0.005)

    def test_sculpt_mesh_textured_preserves_uv_and_textures(self):
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            src_script = os.path.join(tmp, "mk_tex.py")
            src_glb = os.path.join(tmp, "src_tex.glb")
            tex_png = os.path.join(tmp, "checker.png")
            out_glb = os.path.join(tmp, "clean_tex.glb")
            tex_w = cli_mod.bpath(tex_png)
            glb_w = cli_mod.bpath(src_glb)
            with open(src_script, "w") as f:
                f.write(
                    "import bpy\n"
                    "from craft import scene, mesh, mat\n"
                    "scene.reset()\n"
                    "ob = mesh.box('Crate', (0.6, 0.4, 0.8))\n"
                    "mesh.finish(ob, bevel=0.01, segments=2)\n"
                    "mesh.apply(ob)\n"
                    "bpy.context.view_layer.objects.active = ob; ob.select_set(True)\n"
                    "mesh.uv(ob)\n"
                    "img = bpy.data.images.new('chk', 64, 64)\n"
                    "img.pixels.foreach_set([0.8, 0.2, 0.2, 1.0] * (64 * 64))\n"
                    f"img.filepath_raw = {tex_w!r}; img.file_format = 'PNG'; img.save()\n"
                    "m, b = mat._new('TexMat')\n"
                    "tex = m.node_tree.nodes.new('ShaderNodeTexImage'); tex.image = img\n"
                    "m.node_tree.links.new(tex.outputs['Color'], b.inputs['Base Color'])\n"
                    "ob.data.materials.append(m)\n"
                    f"bpy.ops.export_scene.gltf(filepath={glb_w!r}, export_format='GLB', export_yup=True)\n"
                )
            subprocess.run([sys.executable, CLI, "run", src_script], capture_output=True, text=True, check=True, env=self.env)
            r = subprocess.run([
                sys.executable, CLI, "sculpt",
                "--mesh", src_glb,
                "--height", "1.0",
                "--tris", "1500",
                "--to", out_glb,
                "--no-look",
            ], capture_output=True, text=True, env=self.env)
            self.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)
            self.assertIn("uv-preserved", r.stdout)
            doc = _read_glb_json(out_glb)
            self.assertGreaterEqual(len(doc.get("images", [])), 1)
            insp = json.loads(subprocess.run(
                [sys.executable, CLI, "inspect", out_glb, "--json"],
                capture_output=True, text=True, check=True, env=self.env,
            ).stdout)
            mesh_obj = next(o for o in insp["objects"] if o["type"] == "MESH")
            self.assertAlmostEqual(mesh_obj["dimensions"][2], 1.0, delta=0.02)

    def test_export_for_web_bake_ao_ktx2_meshopt_lod(self):
        lantern = os.path.join(ROOT, "examples", "lantern.py")
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            out_glb = os.path.join(tmp, "lantern.glb")
            cmd = [sys.executable, CLI, "export", lantern, "--to", out_glb, "--for", "web", "--bake-ao", "--ao-size", "256", "--ao-samples", "16"]
            full_web = self._have_gt() and bool(shutil.which("toktx"))
            if full_web:
                cmd += ["--ktx2", "--meshopt", "--lod", "0.25"]
            r = subprocess.run(cmd, capture_output=True, text=True, env=self.env)
            self.assertEqual(r.returncode, 0, r.stdout + "\n" + r.stderr)

            meta_path = os.path.join(tmp, "lantern.meta.json")
            self.assertTrue(os.path.exists(out_glb))
            self.assertTrue(os.path.exists(meta_path))
            with open(meta_path) as f:
                meta = json.load(f)
            self.assertTrue(meta["baked_ao"])
            self.assertIn("Pivot", meta["sockets"])
            self.assertAlmostEqual(meta["size_m"][1], 0.624, delta=0.02)
            self.assertGreater(meta["total_tris"], 100)

            check_glb = os.path.join(tmp, "lantern.preview.glb") if full_web else out_glb
            doc = _read_glb_json(check_glb)
            occ = [m.get("occlusionTexture") for m in doc.get("materials", []) if m.get("occlusionTexture")]
            self.assertGreater(len(occ), 0, "expected occlusionTexture in exported GLB")
            self.assertTrue(all(o.get("texCoord") == 1 for o in occ), f"expected texCoord 1: {occ}")

            if full_web:
                exts = cli_mod.glb_extensions(out_glb)
                self.assertIn("KHR_texture_basisu", exts)
                self.assertIn("EXT_meshopt_compression", exts)
                self.assertTrue(meta["ktx2"])
                self.assertTrue(meta["meshopt"])
                lod_glb = os.path.join(tmp, "lantern_lod1.glb")
                self.assertTrue(os.path.exists(lod_glb))
                # Verify LOD1 inspects cleanly and has fewer triangles than LOD0.
                lod_insp = json.loads(subprocess.run(
                    [sys.executable, CLI, "inspect", lod_glb, "--json"],
                    capture_output=True, text=True, check=True, env=self.env,
                ).stdout)
                self.assertLess(lod_insp["scene"]["total_tris"], meta["total_tris"])


if __name__ == "__main__":
    unittest.main()
