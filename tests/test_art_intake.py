"""The intake checker for the dog's layer images (tools/art_intake.py)."""

import os
import tempfile
import unittest

import isolation  # noqa: F401  (puts the repository root on sys.path)
from PIL import Image, ImageDraw

from tools import art_intake

CREAM = (236, 214, 178, 255)
SPEC = {"width": 200, "height": 200}


class TestArtIntake(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def disc(self, name, size=(200, 200), margin=12, background=(0, 0, 0, 0), ring=None):
        img = Image.new("RGBA", size, background)
        draw = ImageDraw.Draw(img)
        box = (margin, margin, size[0] - 1 - margin, size[1] - 1 - margin)
        if ring:
            draw.ellipse(box, fill=ring)
            box = (box[0] + 2, box[1] + 2, box[2] - 2, box[3] - 2)
        draw.ellipse(box, fill=CREAM)
        path = self.path(name)
        img.save(path)
        return path

    def codes(self, path, spec=SPEC):
        return [issue.code for issue in art_intake.check_layer("layer", path, spec)]

    def test_opaque_image_has_no_alpha(self):
        path = self.path("rgb.png")
        Image.new("RGB", (200, 200), (255, 255, 255)).save(path)
        self.assertIn("NO_ALPHA", self.codes(path))

    def test_baked_in_checkerboard_is_rejected(self):
        img = Image.new("RGBA", (200, 200), (255, 255, 255, 255))
        draw = ImageDraw.Draw(img)
        for y in range(0, 200, 16):
            for x in range(0, 200, 16):
                if (x // 16 + y // 16) % 2:
                    draw.rectangle((x, y, x + 15, y + 15), fill=(204, 204, 204, 255))
        draw.ellipse((40, 40, 160, 160), fill=CREAM)
        path = self.path("checker.png")
        img.save(path)
        self.assertIn("FAKE_CHECKERBOARD", self.codes(path))

    def test_clean_cutout_passes(self):
        self.assertEqual(self.codes(self.disc("clean.png")), [])

    def test_light_fringe_is_flagged(self):
        path = self.disc("fringe.png", ring=(255, 255, 255, 255))
        self.assertIn("BACKGROUND_FRINGE", self.codes(path))

    def test_no_transparent_margin(self):
        self.assertIn("NO_MARGIN", self.codes(self.disc("edge.png", margin=0)))

    def test_wrong_aspect(self):
        path = self.disc("wide.png", size=(300, 150))
        self.assertIn("WRONG_ASPECT", self.codes(path))

    def test_wrong_size(self):
        path = self.disc("small.png", size=(100, 100))
        self.assertIn("WRONG_SIZE", self.codes(path))

    def test_not_an_image(self):
        path = self.path("note.png")
        with open(path, "w") as f:
            f.write("not an image")
        self.assertEqual(self.codes(path), ["NOT_IMAGE"])

    def test_flat_green_background_is_keyed_out(self):
        src = self.disc("green.png", background=(0, 255, 0, 255))
        out = self.path("green-cut.png")
        art_intake.remove_flat_background(src, out, "#00ff00")
        with Image.open(out) as img:
            img = img.convert("RGBA")
            self.assertEqual(img.getpixel((0, 0))[3], 0)
            self.assertEqual(img.getpixel((100, 100))[3], 255)
        self.assertEqual(self.codes(out), [])

    def test_fit_pads_a_part_to_the_layer_shape(self):
        src = self.disc("square.png", size=(400, 400), margin=100)
        out = self.path("fitted.png")
        art_intake.fit_to_layer(src, out, [300, 150])
        with Image.open(out) as img:
            self.assertAlmostEqual(img.width / img.height, 2, places=1)
            self.assertGreaterEqual(img.height, 200)
        self.assertEqual(self.codes(out, {"width": 300, "height": 150}), [])

    def test_green_screen_part_is_cut_and_fitted_by_check_folder(self):
        folder = self.path("gemini")
        os.mkdir(folder)
        self.disc(
            os.path.join("gemini", "dog-head.png"),
            size=(1024, 1024),
            margin=200,
            background=(8, 248, 12, 255),
        )
        rig = {"layers": {"head": {"file": "dog-head.webp", "px": [300, 150]}}}
        lines = []
        code = art_intake.check_folder(folder, rig, lines.append, key_color="#00ff00", fit=True)
        self.assertEqual(code, 0, lines)

    def test_main_reports_each_layer_and_fails_on_a_bad_one(self):
        folder = self.path("art")
        os.mkdir(folder)
        self.disc(os.path.join("art", "dog-head.png"))
        Image.new("RGB", (200, 200)).save(os.path.join(folder, "dog-body.png"))
        rig = {
            "layers": {
                "head": {"file": "dog-head.webp", "px": [200, 200]},
                "body": {"file": "dog-body.webp", "px": [200, 200]},
                "tail": {"file": "dog-tail.webp", "px": [200, 200]},
            }
        }
        lines = []
        code = art_intake.check_folder(folder, rig, lines.append)
        self.assertEqual(code, 1)
        text = "\n".join(lines)
        self.assertIn("dog-head", text)
        self.assertIn("NO_ALPHA", text)


if __name__ == "__main__":
    unittest.main()
