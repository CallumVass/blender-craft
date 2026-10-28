"""inspect's rig checks, through the CLI on real scenes: fixtures that must be caught, and the worked examples
(and correct fixtures) that must stay clean. Needs Blender; skipped without it.

    python3 tests/test_rig_checks.py
"""

import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "bin", "blender-craft")
HAVE_BLENDER = subprocess.run([sys.executable, CLI, "doctor"], capture_output=True).returncode == 0

RIG_WARNING = ("parts separate", "joint flip", "joint bends backward")


def inspect(path):
    out = subprocess.run([sys.executable, CLI, "inspect", path, "--json"], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)["warnings"]


def rig_warnings(path):
    return [w for w in inspect(path) if any(k in w for k in RIG_WARNING)]


@unittest.skipUnless(HAVE_BLENDER, "Blender not found")
class RigChecks(unittest.TestCase):
    def fixture(self, name):
        return rig_warnings(os.path.join(ROOT, "tests", "fixtures", name + ".py"))

    def test_a_part_that_stays_upright_while_its_torso_leans_separates(self):
        found = self.fixture("parts_drift")
        self.assertEqual(len(found), 1, found)
        self.assertIn("parts separate", found[0])
        self.assertIn("Torso", found[0])
        self.assertIn("arm_L", found[0])

    def test_an_arm_that_follows_the_torso_stays_joined(self):
        self.assertEqual(self.fixture("parts_follow"), [])

    def test_a_part_declared_loose_may_come_away(self):
        self.assertEqual(self.fixture("parts_loose"), [])

    def test_an_elbow_that_jumps_to_the_other_side_flips(self):
        found = self.fixture("joint_flip")
        self.assertEqual(len(found), 1, found)
        self.assertIn("joint flip: fore", found[0])
        self.assertIn("f9", found[0])

    def test_an_elbow_that_bends_slowly_past_straight_bends_backward(self):
        found = self.fixture("joint_hyper")
        self.assertEqual(len(found), 1, found)
        self.assertIn("joint bends backward: fore", found[0])

    def test_an_elbow_that_bends_one_way_is_fine(self):
        self.assertEqual(self.fixture("joint_ok"), [])

    def test_the_worked_examples_are_clean(self):
        for name in ("walker", "hopper", "lantern", "iso_soldier"):
            with self.subTest(example=name):
                self.assertEqual(rig_warnings(os.path.join(ROOT, "examples", name + ".py")), [])


if __name__ == "__main__":
    unittest.main()
