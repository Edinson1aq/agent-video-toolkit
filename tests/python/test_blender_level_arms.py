"""A level arm stays on the arm, while hair and ears over it follow the head."""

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

SHIRT, SKIN, PURPLE, BLACK, GREEN = range(5)
colours = [(0.1, 0.2, 0.6), (0.8, 0.55, 0.4), (0.35, 0.2, 0.6), (0.01, 0.01, 0.01), (0.1, 0.6, 0.2)]
bpy.ops.wm.read_factory_settings(use_empty=True)
image = bpy.data.images.new("paint", len(colours), 1, float_buffer=True)
image.colorspace_settings.name = "Non-Color"
image.pixels = [c for rgb in colours for c in (*rgb, 1.0)]
material = bpy.data.materials.new("skin")
material.use_nodes = True
nodes = material.node_tree.nodes
texture = nodes.new("ShaderNodeTexImage")
texture.image = image
shader = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
material.node_tree.links.new(texture.outputs["Color"], shader.inputs["Base Color"])


def scene(label, sleeve=SHIRT, hand=SKIN, curl=None, tip=1.47, bell=False, gap=False, lowered=False, above=1.55):
    points, faces, paint, part = [], [], [], []

    def tube(a, b, radius, colour, name, rings=8):
        a, b = Vector(a), Vector(b)
        turn = (b - a).to_track_quat("Z", "Y").to_matrix()
        start = len(points)
        for i in range(rings):
            for k in range(12):
                angle = 2 * np.pi * k / 12
                offset = turn @ Vector((radius * np.cos(angle), radius * np.sin(angle), 0))
                if name.startswith("upper"):
                    if offset.z > 0 and sleeve != SHIRT:
                        offset.z *= 1.3  # a bulging upper arm, even under a coloured sleeve
                    if offset.z < 0 and bell:
                        offset.z *= 0.25 / radius
                points.append(tuple(a.lerp(b, i / (rings - 1)) + offset))
                paint.append(colour)
                part.append(name)
                if i:
                    p = start + 12 * i
                    u, v = p + k, p + (k + 1) % 12
                    faces.append((u - 12, v - 12, v, u))

    tube((0, 0, 0.9), (0, 0, 1.42), 0.13, SHIRT, "spine")
    tube((0, 0, 1.45), (0, 0, 1.75), 0.09, SKIN, "neck")
    joints = {}
    for s, sd in ((1, "L"), (-1, "R")):
        sh = joints["sh" + sd] = Vector((0.14 * s, 0, 1.22 if lowered else 1.38))
        el = joints["el" + sd] = Vector((0.42 * s, 0, 1.00 if lowered else 1.38))
        wr = joints["wr" + sd] = Vector((0.67 * s, 0, 0.80 if lowered else 1.38))
        tube(sh, el, 0.045, sleeve, "upper." + sd, rings=36)
        tube(el, wr, 0.04, sleeve, "fore." + sd)
        if hand is not None:
            tube(wr, (0.82 * s, 0, wr.z), 0.03, hand, "hand." + sd)
    if curl is not None:
        tube((0.21, 0, 1.60), (0.21, 0, tip), 0.008, curl, "over")

    mesh = bpy.data.meshes.new("body")
    mesh.from_pydata(points, [], faces)
    body = bpy.data.objects.new("body", mesh)
    mesh.materials.append(material)
    uv = mesh.uv_layers.new()
    for loop in mesh.loops:
        uv.data[loop.index].uv = ((paint[loop.vertex_index] + 0.5) / len(colours), 0.5)
    for i, name in enumerate(part):
        x, _, z = points[i]
        if name == "over":
            name = "upper.L"  # the nearest surface copy gave a curl or ear to the arm
        if gap and 0.20 <= x < 0.22 and z < 1.38:
            name = "spine"    # no underside with arm weight in this slice
        (body.vertex_groups.get(name) or body.vertex_groups.new(name=name)).add([i], 1.0, "REPLACE")

    clothes = {"sample": [-0.1, 0.1, 1.0, 1.3], "below": 1.3, "above": above, "join": 0.018}
    part, points = np.array(part), np.array(points)
    upper = np.char.startswith(part, "upper.")
    hands = np.char.startswith(part, "hand.")
    arms = upper | hands | np.char.startswith(part, "fore.")
    before = head_mask(body, clothes)
    after = head_mask(body, clothes, joints)
    if lowered:
        assert points[arms, 2].max() < clothes["below"]
        np.testing.assert_array_equal(after, before)
        return
    if hand == SKIN:
        assert np.median(before[hands]) > 0.9
    np.testing.assert_array_equal(after[part == "neck"], before[part == "neck"])

    if curl is not None:
        assert after[part == "over"].min() == 1, (label, "hair or ear", after[part == "over"].min())
    if sleeve != SHIRT:
        for side in ("upper.L", "upper.R"):
            shoulder = after[part == side].reshape(-1, 12).mean(axis=1)
            assert shoulder[0] > shoulder[1] > shoulder[2] > shoulder[3] == 0, (label, shoulder[:4])
    else:
        assert after[upper].max() == 0, label
    beyond = arms & (np.abs(points[:, 0]) >= 0.14 + clothes["join"])
    assert after[beyond].max() == 0, (label, after[beyond].max())


for label, options in [
    ("sleeves", {}),
    ("bare", dict(sleeve=SKIN)),
    ("arms crossing above", dict(sleeve=SKIN, above=1.39)),
    ("gloves", dict(sleeve=SKIN, hand=BLACK)),
    ("different sleeve", dict(sleeve=GREEN)),
    ("purple curl", dict(curl=PURPLE)),
    ("black curl", dict(curl=BLACK)),
    ("shirt-coloured curl", dict(curl=SHIRT)),
    ("close curl", dict(sleeve=SKIN, curl=PURPLE, tip=1.442)),
    ("missing hands", dict(sleeve=SKIN, hand=None, curl=PURPLE, tip=1.442)),
    ("ear on sleeve", dict(curl=SKIN, tip=1.42)),
    ("cuff on hand bones", dict(hand=SHIRT, curl=SKIN, tip=1.42)),
    ("bell sleeve", dict(bell=True, curl=SHIRT)),
    ("missing underside", dict(gap=True, curl=SHIRT)),
    ("A-pose", dict(lowered=True, sleeve=SKIN)),
]:
    scene(label, **options)
    print("PASS", label)
print("LEVEL ARMS OK")
"""


@unittest.skipUnless(shutil.which("blender"), "Blender required")
class LevelArms(unittest.TestCase):
    def test_level_arms_are_not_the_head(self):
        result = subprocess.run(
            [shutil.which("blender"), "-b", "--factory-startup", "--disable-autoexec",
             "--python-exit-code", "1", "--python-expr", SCENE],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("above `below`", result.stdout)
        self.assertIn("LEVEL ARMS OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
