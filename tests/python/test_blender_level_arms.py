"""A model made with its arms straight out keeps them on the arms, and hair over an arm stays on the head."""

from pathlib import Path
import shutil
import subprocess
import unittest

SCENE = """
import sys
import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, "lib/blender")
from fit_model import head_mask

CLOTH, SKIN, HAIR = (0.1, 0.2, 0.6), (0.8, 0.55, 0.4), (0.35, 0.2, 0.6)
bpy.ops.wm.read_factory_settings(use_empty=True)
image = bpy.data.images.new("paint", 3, 1, float_buffer=True)
image.colorspace_settings.name = "Non-Color"
image.pixels = [c for rgb in (CLOTH, SKIN, HAIR) for c in (*rgb, 1.0)]

points, faces, paint, part = [], [], [], []
def tube(a, b, radius, colour, name):
    a, b = Vector(a), Vector(b)
    turn = (b - a).to_track_quat("Z", "Y").to_matrix()
    start, rings = len(points), 24
    for i in range(rings):
        for k in range(12):
            angle = 2 * np.pi * k / 12
            points.append(tuple(a.lerp(b, i / (rings - 1)) + turn @ Vector((radius * np.cos(angle), radius * np.sin(angle), 0))))
            paint.append(colour)
            part.append(name)
    for i in range(rings - 1):
        for k in range(12):
            p, q = start + 12 * i + k, start + 12 * i + (k + 1) % 12
            faces.append((p, q, q + 12, p + 12))

tube((0, 0, 0.9), (0, 0, 1.42), 0.13, 0, "spine")
tube((0, 0, 1.45), (0, 0, 1.75), 0.09, 1, "neck")
for s, sd in ((1, "L"), (-1, "R")):
    tube((0.14 * s, 0, 1.38), (0.42 * s, 0, 1.38), 0.045, 0, "upper." + sd)
    tube((0.42 * s, 0, 1.38), (0.66 * s, 0, 1.38), 0.04, 0, "fore." + sd)
    tube((0.68 * s, 0, 1.38), (0.82 * s, 0, 1.38), 0.03, 1, "hand." + sd)
tube((0.2, 0, 1.6), (0.2, 0, 1.47), 0.02, 2, "curl")  # hair over the left arm, given that arm's weight by the copy

mesh = bpy.data.meshes.new("body")
mesh.from_pydata(points, [], faces)
body = bpy.data.objects.new("body", mesh)
bpy.context.scene.collection.objects.link(body)
uv = mesh.uv_layers.new()
for loop in mesh.loops:
    uv.data[loop.index].uv = ((paint[loop.vertex_index] + 0.5) / 3, 0.5)
material = bpy.data.materials.new("skin")
material.use_nodes = True
nodes = material.node_tree.nodes
texture = nodes.new("ShaderNodeTexImage")
texture.image = image
material.node_tree.links.new(texture.outputs["Color"], next(n for n in nodes if n.type == "BSDF_PRINCIPLED").inputs["Base Color"])
mesh.materials.append(material)
for i, name in enumerate(part):
    name = "upper.L" if name == "curl" else name
    (body.vertex_groups.get(name) or body.vertex_groups.new(name=name)).add([i], 1.0, "REPLACE")

joints = {k + sd: Vector((x * s, 0, 1.38)) for s, sd in ((1, "L"), (-1, "R")) for k, x in (("sh", 0.14), ("el", 0.42), ("wr", 0.67))}
clothes = {"sample": [-0.1, 0.1, 1.0, 1.3], "below": 1.3, "above": 1.55}
part = np.array(part)
before = head_mask(body, clothes)
after = head_mask(body, clothes, joints)
hands = np.char.startswith(part, "hand.")
arms = hands | np.char.startswith(part, "upper.") | np.char.startswith(part, "fore.")
assert np.median(before[hands]) > 0.9, "without the joints a level hand is taken for the head"
assert after[arms].max() == 0.0, after[arms].max()
assert after[part == "curl"].min() > 0.9, after[part == "curl"].min()
assert np.allclose(after[part == "neck"], before[part == "neck"], atol=1e-6)
print("LEVEL ARMS OK")
"""


@unittest.skipUnless(shutil.which("blender"), "Blender required")
class LevelArms(unittest.TestCase):
    def test_level_arms_are_not_the_head(self):
        result = subprocess.run(
            [shutil.which("blender"), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", "--python-expr", SCENE],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("LEVEL ARMS OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
