"""The intake checker for the dog's layer images (tools/art_intake.py)."""

import os
import tempfile
import unittest

import isolation  # noqa: F401  (puts the repository root on sys.path)
from PIL import Image, ImageDraw, ImageFilter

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

    def soft_disc_on_noisy_green(self, name, size=1024, margin=200, specks=False):
        """A cream disc with a blurred (anti-aliased) fur edge on a slightly noisy green, as models give."""
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((margin, margin, size - margin, size - margin), fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(4))
        green = Image.effect_noise((size, size), 12).point(lambda v: max(0, min(255, v - 128)))
        background = Image.merge("RGB", (green, Image.new("L", (size, size), 245), green))
        img = Image.composite(Image.new("RGB", (size, size), CREAM[:3]), background, mask)
        if specks:
            draw = ImageDraw.Draw(img)
            for x, y in ((30, 40), (990, 990), (60, 900), (950, 70)):
                draw.rectangle((x, y, x + 2, y + 2), fill=(120, 90, 60))
        path = self.path(name)
        img.save(path, quality=85)
        return path

    def test_soft_fur_edge_on_noisy_green_leaves_no_green_rim(self):
        src = self.soft_disc_on_noisy_green("soft.jpg")
        out = self.path("soft-cut.png")
        art_intake.remove_flat_background(src, out, "#00ff00", art_intake.KEY_TOLERANCE)
        with Image.open(out) as img:
            greenish = [
                p for p in img.convert("RGBA").getdata() if p[3] > 0 and p[1] - max(p[0], p[2]) > 25
            ]
        self.assertEqual(greenish, [])

    def test_green_rim_is_flagged(self):
        img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse((40, 40, 360, 360), fill=(151, 228, 114, 255))
        draw.ellipse((46, 46, 354, 354), fill=CREAM)
        draw.ellipse((44, 44, 356, 356), outline=(113, 113, 86, 255), width=1)
        path = self.path("rim.png")
        img.save(path)
        self.assertIn(
            "BACKGROUND_FRINGE",
            self.codes(path, {"width": 400, "height": 400, "key_color": "#00ff00"}),
        )

    def test_stray_specks_are_flagged(self):
        img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse((60, 60, 340, 340), fill=CREAM)
        draw.rectangle((10, 380, 12, 382), fill=(120, 90, 60, 255))
        path = self.path("specks.png")
        img.save(path)
        self.assertIn("STRAY_PIXELS", self.codes(path, {"width": 400, "height": 400}))

    def test_a_thin_stroke_touching_only_at_a_corner_is_not_a_speck(self):
        # an eyelash tip that meets the eye only diagonally, as anti-aliasing often leaves it
        img = Image.new("RGBA", (141, 47), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle((20, 20, 120, 40), fill=(30, 20, 10, 255))
        for xy in ((19, 19), (18, 18), (17, 17)):
            img.putpixel(xy, (30, 20, 10, 255))
        path = self.path("lash.png")
        img.save(path)
        self.assertNotIn("STRAY_PIXELS", self.codes(path, {"width": 141, "height": 47}))

    def test_specks_are_removed_before_fitting(self):
        folder = self.path("specks")
        os.mkdir(folder)
        src = self.soft_disc_on_noisy_green(os.path.join("specks", "dog-head.jpg"), specks=True)
        self.assertTrue(os.path.isfile(src))
        rig = {"layers": {"head": {"file": "dog-head.webp", "px": [300, 300]}}}
        lines = []
        code = art_intake.check_folder(folder, rig, lines.append, key_color="#00ff00", fit=True)
        self.assertEqual(code, 0, lines)
        with Image.open(os.path.join(folder, "keyed", "dog-head.png")) as img:
            # trimmed to the disc (about 624 px), not to the specks in the corners (about 1000 px)
            self.assertLess(img.width, 720)

    def test_variants_of_a_layer_keep_one_shared_framing(self):
        folder = self.path("mouths")
        os.mkdir(folder)
        for variant, box in (("closed", (480, 520, 544, 530)), ("open3", (450, 500, 574, 600))):
            img = Image.new("RGB", (1024, 1024), (0, 255, 0))
            ImageDraw.Draw(img).ellipse(box, fill=(122, 39, 48))
            img.save(os.path.join(folder, "dog-mouth-%s.png" % variant))
        rig = {
            "layers": {
                "mouth": {
                    "file": {"closed": "dog-mouth-closed.webp", "open3": "dog-mouth-open3.webp"},
                    "px": [120, 100],
                }
            }
        }
        lines = []
        self.assertEqual(
            art_intake.check_folder(folder, rig, lines.append, key_color="#00ff00", fit=True),
            0,
            lines,
        )
        widths = {}
        for variant in ("closed", "open3"):
            with Image.open(os.path.join(folder, "keyed", "dog-mouth-%s.png" % variant)) as img:
                bbox = img.getchannel("A").getbbox()
                widths[variant] = (bbox[2] - bbox[0]) / img.width
        # the closed mouth (64 px wide) stays about half as wide as the open one (124 px)
        self.assertAlmostEqual(widths["closed"] / widths["open3"], 64 / 124, delta=0.08)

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
