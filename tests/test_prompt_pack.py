"""The art prompt pack is generated from the rig and covers every layer and variant."""

import json
import os
import unittest

import isolation  # noqa: F401  (puts the repository root on sys.path)

from tools import art_intake, prompt_pack

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "www", "dog-rig.json"), encoding="utf-8") as f:
    RIG = json.load(f)
PACK = prompt_pack.build_prompt_pack(RIG)


class TestPromptPack(unittest.TestCase):
    def test_every_layer_and_variant_is_in_the_pack(self):
        for file_name, (_layer, px) in art_intake.layer_files(RIG).items():
            self.assertIn(file_name, PACK)
            self.assertIn("%dx%d" % tuple(px), PACK, file_name)
        for name in RIG["layers"]:
            self.assertIn("`%s`" % name, PACK)

    def test_pack_says_how_to_handle_no_transparency(self):
        self.assertIn("#00FF00", PACK)
        self.assertIn("--key-color", PACK)
        self.assertIn("szachownic", PACK)

    def test_pack_lists_layers_in_the_agreed_order(self):
        headings = [
            "Piesek wzorcowy",
            "Tułów",
            "Głowa",
            "Uszy",
            "Ogon",
            "Łapy",
            "Twarz",
            "Obroże",
        ]
        positions = [PACK.find("## " + h) for h in headings]
        self.assertNotIn(-1, positions, positions)
        self.assertEqual(positions, sorted(positions))

    def test_every_layer_has_a_polish_name(self):
        self.assertEqual(set(prompt_pack.NAMES_PL), set(RIG["layers"]))

    def test_every_layer_is_in_exactly_one_group(self):
        grouped = [name for _, names in prompt_pack.ORDER for name in names]
        self.assertEqual(sorted(grouped), sorted(RIG["layers"]))

    def test_generated_file_is_up_to_date(self):
        with open(os.path.join(ROOT, "docs", "art", "prompt-pack.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), PACK, "run: uv run dev.py art-prompts")


if __name__ == "__main__":
    unittest.main()
