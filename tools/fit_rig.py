"""Fit the delivered art into the rig (dev tool, not shipped in Ksenia.exe).

    uv run python -m tools.fit_rig <folder>

<folder> holds the cut-out layer images (PNG with transparency, e.g. the `keyed/` folder that
`art-check --key-color` writes), all drawn on the same canvas as the reference dog. For every layer
of www/dog-rig.json found there, the box around its drawing (the same box for all variants of a
layer) is mapped from the canvas into the dog's SVG coordinates, written back to the rig (x, y,
width, height, px) and the cropped images are saved as WebP into www/.

The mapping puts the reference dog's feet on the floor line of the SVG and its body in the middle,
at a height of DOG_HEIGHT units, like the drawn dog it replaces.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass

from PIL import Image

from tools import art_intake

FLOOR_Y = 318  # the dog stands on this line in the SVG (pivot of #dog, #jumper, #walker)
CENTRE_X = 150
DOG_HEIGHT = 270  # units from the top of the head to the feet
PAD = 12  # canvas pixels of transparent margin kept around each layer
UNITS_TO_PX = 2  # image pixels per SVG unit (display size x2 for sharp tablets)


@dataclass
class Mapping:
    """Canvas pixels -> SVG units: x' = CENTRE_X + (x - centre) * scale, y' = FLOOR_Y + (y - floor) * scale."""

    scale: float
    centre: float
    floor: float

    def point(self, x: float, y: float) -> tuple[float, float]:
        return CENTRE_X + (x - self.centre) * self.scale, FLOOR_Y + (y - self.floor) * self.scale


def mapping_for(dog_box: tuple[int, int, int, int], body_box: tuple[int, int, int, int]) -> Mapping:
    """The mapping for a reference dog with this box (whole dog) and body box (to centre on)."""
    scale = DOG_HEIGHT / (dog_box[3] - dog_box[1])
    return Mapping(scale, (body_box[0] + body_box[2]) / 2, dog_box[3])


def layer_box(
    boxes: list[tuple[int, int, int, int]], size: tuple[int, int]
) -> tuple[int, int, int, int]:
    """One crop box for all variants of a layer, with a margin, inside the canvas."""
    box = art_intake._union(boxes)
    assert box
    return (
        max(0, box[0] - PAD),
        max(0, box[1] - PAD),
        min(size[0], box[2] + PAD),
        min(size[1], box[3] + PAD),
    )


def place(layer: dict, box: tuple[int, int, int, int], m: Mapping) -> None:
    """Write the layer's position, size and image pixel size for a crop box on the canvas."""
    x, y = m.point(box[0], box[1])
    w, h = (box[2] - box[0]) * m.scale, (box[3] - box[1]) * m.scale
    layer.update(
        x=round(x, 2),
        y=round(y, 2),
        width=round(w, 2),
        height=round(h, 2),
        px=[max(1, round(w * UNITS_TO_PX)), max(1, round(h * UNITS_TO_PX))],
    )


def fit(folder: str, rig: dict, www_dir: str, reference: str, body: str) -> list[str]:
    """Fit every layer found in `folder`; returns the files written to `www_dir`."""
    dog_box = art_intake.drawing_box(os.path.join(folder, reference))
    body_box = art_intake.drawing_box(os.path.join(folder, body))
    assert dog_box and body_box, "reference or body image has no drawing"
    m = mapping_for(dog_box, body_box)
    written = []
    for layer in rig["layers"].values():
        named = layer["file"]
        files = list(named.values()) if isinstance(named, dict) else [named]
        found = {f: os.path.join(folder, os.path.splitext(f)[0] + ".png") for f in files}
        found = {f: p for f, p in found.items() if os.path.isfile(p)}
        if not found:
            continue
        boxes = [b for b in map(art_intake.drawing_box, found.values()) if b]
        if not boxes:
            continue
        with Image.open(next(iter(found.values()))) as img:
            size = img.size
        box = layer_box(boxes, size)
        place(layer, box, m)
        for file_name, path in found.items():
            with Image.open(path) as img:
                part = (
                    img.convert("RGBA")
                    .crop(box)
                    .resize(tuple(layer["px"]), Image.Resampling.LANCZOS)
                )
            part = art_intake.remove_stray_pixels(part)  # specks that resizing leaves behind
            part.save(
                os.path.join(www_dir, file_name), "WEBP", quality=art_intake.WEBP_QUALITY, method=6
            )
            written.append(file_name)
    return written


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="fit_rig", description=__doc__)
    parser.add_argument("folder")
    parser.add_argument("--reference", default="dog-reference.png")
    parser.add_argument("--body", default="dog-body.png")
    args = parser.parse_args(argv)
    with open(art_intake.RIG_FILE, encoding="utf-8") as f:
        rig = json.load(f)
    for name in fit(args.folder, rig, art_intake.WWW_DIR, args.reference, args.body):
        print("written", name)
    with open(art_intake.RIG_FILE, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rig, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
