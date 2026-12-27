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

    def test_every_layer_file_is_cached_by_the_service_worker(self):
        sw = read("sw.js")
        self.assertIn("...DOG", re.search(r"SHELL\s*=\s*\[(.*?)\]", sw, re.S).group(1))
        cached = set(re.findall(r"'([^']+)'", re.search(r"DOG\s*=\s*\[(.*?)\]", sw, re.S).group(1)))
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

    def test_pivots_match_the_css_transform_origins(self):
        css = read("ksenia.css")
        for name, layer in RIG["layers"].items():
            group = layer["parent"]
            if (
                group != name
            ):  # face parts sit on the head; only a group's own layer shares its pivot
                continue
            found = re.search(r"#%s \{[^}]*transform-origin:\s*(\d+)px (\d+)px" % group, css)
            if found:
                self.assertEqual([int(found.group(1)), int(found.group(2))], layer["pivot"], name)

    def test_every_layer_has_an_image_slot_in_the_page(self):
        slots = re.findall(r'data-layer="([^"]+)"', read("ksenia.html"))
        self.assertEqual(sorted(slots), sorted(RIG["layers"]))

    def test_open_mouth_is_drawn_over_the_collar(self):
        # a wide-open jaw reaches the collar; the later element in the SVG is drawn on top
        slots = re.findall(r'data-layer="([^"]+)"', read("ksenia.html"))
        self.assertGreater(slots.index("mouth"), slots.index("collar"))

    def test_pupils_are_clipped_to_the_eyes(self):
        html = read("ksenia.html")
        self.assertRegex(html, r'<g mask="url\(#eyeMask\)"><g id="pupils">')
        self.assertIn("getElementById('eyeMaskImage')", read("dog-rig.js"))

    def test_no_separate_tongue_layer(self):
        # every open mouth has its tongue drawn in; another one would hang out below the jaw
        self.assertNotIn("tongue", RIG["layers"])
        self.assertNotIn("setTongue", read("ksenia.js"))

    def test_every_wardrobe_item_has_a_drawing(self):
        from ksenia import bones

        drawn = set(re.findall(r'id="acc-(\w+)" class="acc"', read("ksenia.html")))
        self.assertEqual(drawn, {i.id for i in bones.WARDROBE if i.slot != "obroza"})

    def test_cone_is_drawn_behind_the_ears_and_the_face(self):
        html = read("ksenia.html")
        cone = html.index('id="acc-kolnierz"')
        self.assertGreater(cone, html.index('id="head"'))
        self.assertLess(cone, html.index('data-layer="earL"'))

    def test_ksenia_js_no_longer_generates_curls(self):
        js = read("ksenia.js")
        self.assertNotIn("curl(", js)
        self.assertNotIn("fur(", js)

    def test_collar_ids_map_to_rig_variants(self):
        from ksenia import bones

        js = read("ksenia.js")
        collars = dict(
            re.findall(r"(\w+): '(\w+)'", re.search(r"const COLLARS = \{(.*?)\}", js).group(1))
        )
        for item in bones.WARDROBE:
            if item.slot == "obroza":
                self.assertIn(collars[item.id], RIG["variants"]["collar"], item.id)

    def test_layer_pixel_size_keeps_the_layer_shape(self):
        for name, layer in RIG["layers"].items():
            w, h = layer["px"]
            shape = layer["width"] / layer["height"]
            self.assertAlmostEqual(w / h, shape, delta=shape * 0.03, msg=name)


if __name__ == "__main__":
    unittest.main()
