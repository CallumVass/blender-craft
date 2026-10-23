"""Runs inside Blender for every blender-craft command.

argv after `--` is one JSON spec: {"script", "kit", "cache", "argv"?, "save"?, ...}. Puts the kit on
sys.path, hands the spec to the kit (craft.spec), runs the script as __main__ with sys.argv set to
[script, *argv], then saves the file if asked. Any exception exits non-zero with the traceback.
"""

import json
import os
import runpy
import sys
import traceback

import bpy

spec = json.loads(sys.argv[sys.argv.index("--") + 1])
sys.path.insert(0, spec["kit"])
# The kit's own scripts live next to this file and include one called inspect.py, which must never
# shadow the standard library's: blender/ goes at the END of sys.path, and a script's own folder
# goes first only when it is the user's (so their sibling modules import).
HERE = os.path.dirname(os.path.abspath(__file__))
script_dir = os.path.dirname(spec["script"])
if os.path.normcase(os.path.abspath(script_dir)) != os.path.normcase(HERE):
    sys.path.insert(0, script_dir)
sys.path.append(HERE)

import craft  # noqa: E402

craft.spec.update(spec)
craft.CACHE = spec["cache"]

try:
    sys.argv = [spec["script"], *spec.get("argv", [])]
    runpy.run_path(spec["script"], run_name="__main__")
    if spec.get("save"):
        os.makedirs(os.path.dirname(spec["save"]), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=spec["save"], compress=True)
        print("saved:", spec["save"])
except SystemExit as e:
    if e.code not in (None, 0):
        sys.stdout.flush()
        if isinstance(e.code, str):  # sys.exit("message") prints the message, as Python itself would
            print(e.code, file=sys.stderr)
            sys.stderr.flush()
        os._exit(e.code if isinstance(e.code, int) else 1)
except Exception as e:
    # Show only the script's own frames: the bootstrap and runpy are noise to whoever reads this.
    frames = [f for f in traceback.extract_tb(e.__traceback__)
              if f.filename != __file__ and not f.filename.startswith("<frozen")]
    sys.stdout.flush()
    print("Traceback (most recent call last):\n" + "".join(traceback.format_list(frames))
          + "".join(traceback.format_exception_only(e)), end="", file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1)
