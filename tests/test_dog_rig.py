"""The layered dog's rig file (www/dog-rig.json) agrees with its images, the page and the cache."""

import json
import os
import re
import unittest

import isolation  # noqa: F401  (puts the repository root on sys.path)
from PIL import Image

from tools import art_intake

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WWW = os.path.join(ROOT, "www")


def read(name):
    with open(os.path.join(WWW, name), encoding="utf-8") as f:
        return f.read()


RIG = json.loads(read("dog-rig.json"))
FILES = art_intake.layer_files(RIG)


class TestDogRig(unittest.TestCase):
    def test_every_layer_file_exists_in_www(self):
        for name in FILES:
            self.assertTrue(os.path.isfile(os.path.join(WWW, name)), name)

    @unittest.skip("the page does not load the rig yet; the renderer step adds the files to SHELL")
    def test_every_layer_file_is_cached_by_the_service_worker(self):
        shell = re.search(r"SHELL\s*=\s*\[(.*?)\]", read("sw.js"), re.S)
        self.assertIsNotNone(shell)
        cached = set(re.findall(r"'([^']+)'", shell.group(1)))
        for name in [*FILES, "dog-rig.json", "dog-rig.js"]:
            self.assertIn("/" + name, cached)

    def test_rig_parent_groups_exist_in_html(self):
        html = read("ksenia.html")
        for name, layer in RIG["layers"].items():
            self.assertIn('id="%s"' % layer["parent"], html, name)

    def test_moods_cover_every_mood_and_use_existing_variants(self):
        moods = re.search(r"const MOODS = \[(.*?)\]", read("ksenia.js"))
        self.assertIsNotNone(moods)
        page_moods = set(re.findall(r"'([^']+)'", moods.group(1)))
        self.assertEqual(set(RIG["moods"]), page_moods | {"", "joy"})
        for mood, face in RIG["moods"].items():
            for part, variant in face.items():
                self.assertIn(variant, RIG["variants"][part], (mood, part))
        for _, variant in RIG["mouthLevels"]:
            self.assertIn(variant, RIG["variants"]["mouth"])
        for variant in RIG["eyesWithoutPupils"]:
            self.assertIn(variant, RIG["variants"]["eyes"])

    def test_variant_layers_name_a_file_for_every_variant(self):
        for name, layer in RIG["layers"].items():
            if isinstance(layer["file"], dict):
                self.assertEqual(set(layer["file"]), set(RIG["variants"][name]), name)

    def test_total_image_weight_within_budget(self):
        total = sum(os.path.getsize(os.path.join(WWW, name)) for name in FILES)
        self.assertLessEqual(total, RIG["budget"]["maxTotalBytes"])

    def test_layer_images_match_declared_pixel_size(self):
        for name, (_layer, px) in FILES.items():
            with Image.open(os.path.join(WWW, name)) as img:
                self.assertEqual(list(img.size), px, name)
                self.assertEqual(img.mode, "RGBA", name)

    def test_layer_images_pass_the_intake_checker(self):
        for name, (layer, px) in FILES.items():
            spec = {"width": px[0], "height": px[1]}
            self.assertEqual(art_intake.check_layer(layer, os.path.join(WWW, name), spec), [], name)

    def test_layer_pixel_size_keeps_the_layer_shape(self):
        for name, layer in RIG["layers"].items():
            w, h = layer["px"]
            self.assertAlmostEqual(w / h, layer["width"] / layer["height"], places=2, msg=name)


if __name__ == "__main__":
    unittest.main()
