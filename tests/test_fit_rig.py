import os
import tempfile
import unittest

from PIL import Image, ImageDraw

from tools import art_intake, fit_rig


class TestMapping(unittest.TestCase):
    def test_feet_land_on_the_floor_and_body_in_the_middle(self):
        m = fit_rig.mapping_for((100, 50, 900, 590), (300, 200, 700, 590))
        self.assertAlmostEqual(m.scale, fit_rig.DOG_HEIGHT / 540)
        self.assertEqual(m.point(500, 590), (fit_rig.CENTRE_X, fit_rig.FLOOR_Y))
        x, y = m.point(500, 50)
        self.assertAlmostEqual(y, fit_rig.FLOOR_Y - fit_rig.DOG_HEIGHT)

    def test_layer_box_has_a_margin_inside_the_canvas(self):
        box = fit_rig.layer_box([(5, 20, 50, 60), (10, 10, 40, 70)], (55, 200))
        self.assertEqual(box, (0, 0, 55, 70 + fit_rig.PAD))

    def test_place_writes_units_and_double_pixels(self):
        layer: dict = {}
        fit_rig.place(layer, (100, 100, 200, 150), fit_rig.Mapping(0.5, 100, 100))
        self.assertEqual(layer["width"], 50)
        self.assertEqual(layer["height"], 25)
        self.assertEqual(layer["px"], [100, 50])
        self.assertEqual((layer["x"], layer["y"]), (fit_rig.CENTRE_X, fit_rig.FLOOR_Y))


class TestFit(unittest.TestCase):
    def test_fitted_layers_pass_the_intake_checker(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as www:
            dog = Image.new("RGBA", (600, 600), (0, 0, 0, 0))
            ImageDraw.Draw(dog).ellipse((100, 40, 500, 560), fill=(150, 100, 60, 255))
            dog.save(os.path.join(folder, "dog-reference.png"))
            dog.save(os.path.join(folder, "dog-body.png"))
            eyes = Image.new("RGBA", (600, 600), (0, 0, 0, 0))
            draw = ImageDraw.Draw(eyes)
            draw.ellipse((200, 200, 280, 260), fill=(30, 20, 10, 255))
            draw.ellipse((320, 200, 400, 260), fill=(30, 20, 10, 255))
            draw.point((402, 190), fill=(30, 20, 10, 255))  # a lone speck, too small to keep
            eyes.save(os.path.join(folder, "dog-eyes.png"))
            rig = {"layers": {"eyes": {"file": "dog-eyes.webp"}}}
            written = fit_rig.fit(folder, rig, www, "dog-reference.png", "dog-body.png")
            self.assertEqual(written, ["dog-eyes.webp"])
            layer = rig["layers"]["eyes"]
            issues = art_intake.check_layer("eyes", os.path.join(www, "dog-eyes.webp"), layer)
            self.assertEqual([i.code for i in issues], [])


if __name__ == "__main__":
    unittest.main()
