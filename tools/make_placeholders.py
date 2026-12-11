"""Write coloured stand-in images for every layer of the dog (dev tool, not shipped in Ksenia.exe).

    uv run python -m tools.make_placeholders          only the files that do not exist yet
    uv run python -m tools.make_placeholders --all    overwrite every layer file

The stand-ins ("klocki") have each layer's exact size, so the rig and the motion can be built and
checked before the real art exists. Real art later replaces the same file names in www/.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from PIL import Image, ImageDraw

from tools import art_intake

# Fill colour per layer: distinct enough to see which part moves.
COLORS = {
    "shadow": (120, 80, 30, 60),
    "tail": (232, 196, 140, 255),
    "body": (241, 221, 187, 255),
    "pawL": (226, 196, 151, 255),
    "pawR": (214, 184, 139, 255),
    "tag": (243, 200, 75, 255),
    "earL": (210, 173, 120, 255),
    "earR": (196, 160, 108, 255),
    "head": (248, 232, 205, 255),
    "tongue": (242, 139, 154, 255),
    "lids": (239, 216, 178, 255),
    "blush": (255, 143, 163, 120),
}
COLLARS = {"pink": (226, 80, 107, 255), "blue": (47, 128, 237, 255), "green": (47, 168, 79, 255)}
DARK = (31, 20, 12, 255)
WHITE = (255, 255, 255, 255)
MARGIN = 0.06  # share of each side left transparent


def _pair(w: int, h: int, m: int) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Two boxes side by side (left and right eye, eyebrow or cheek)."""
    gap = w // 5
    half = (w - 2 * m - gap) // 2
    return (m, m, m + half, h - m), (w - m - half, m, w - m, h - m)


def _draw_eyes(draw: ImageDraw.ImageDraw, w: int, h: int, m: int, variant: str) -> None:
    for x0, y0, x1, y1 in _pair(w, h, m):
        if variant in ("closed", "happy"):
            mid = (y0 + y1) // 2
            arc = (x0, mid - (y1 - y0) // 3, x1, mid + (y1 - y0) // 3)
            start, end = (200, 340) if variant == "happy" else (20, 160)
            draw.arc(arc, start, end, fill=DARK, width=max(3, h // 12))
            continue
        draw.ellipse((x0, y0, x1, y1), fill=WHITE, outline=DARK, width=max(2, h // 20))
        if variant == "sad":
            draw.polygon(
                [(x0, y0), (x1, y0), (x0 if x0 > w // 2 else x1, y0 + (y1 - y0) // 3)],
                fill=(0, 0, 0, 0),
            )


def _draw_pupils(draw: ImageDraw.ImageDraw, w: int, h: int, m: int) -> None:
    for x0, y0, x1, y1 in _pair(w, h, m):
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        r = (y1 - y0) // 3
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=DARK)
        draw.ellipse((cx, cy - r + 2, cx + r // 2, cy - r // 2 + 2), fill=WHITE)


def _draw_brows(draw: ImageDraw.ImageDraw, w: int, h: int, m: int, variant: str) -> None:
    width = max(4, h // 5)
    for i, (x0, y0, x1, y1) in enumerate(_pair(w, h, m)):
        inner_up = {"neutral": 0, "raised": -1, "worried": 1, "relaxed": 0}[variant]
        room = max(0, (y1 - y0) // 2 - width // 2 - 1)  # keep the stroke inside the margin
        lift = -room // 2 if variant == "raised" else 0
        mid = (y0 + y1) // 2 + lift
        tilt = inner_up * room // 2
        x0, x1 = x0 + width, x1 - width
        outer, inner = (x0, x1) if i == 0 else (x1, x0)
        draw.line(
            [(outer, mid + tilt), (inner, mid - tilt)], fill=(201, 160, 106, 255), width=width
        )


def _draw_mouth(draw: ImageDraw.ImageDraw, w: int, h: int, m: int, variant: str) -> None:
    line = (58, 42, 34, 255)
    stroke = max(3, h // 14)
    opening = {"open1": 0.25, "open2": 0.5, "open3": 0.8}.get(variant)
    if opening:
        top = h // 4
        bottom = top + int((h - m - top) * opening)
        draw.ellipse((w // 3, top, w - w // 3, max(bottom, top + 4)), fill=(122, 39, 48, 255))
    elif variant == "smile":
        draw.arc((m * 3, m, w - m * 3, h // 2), 20, 160, fill=line, width=stroke)
    elif variant == "sad":
        draw.arc((m * 3, h // 3, w - m * 3, h - m), 200, 340, fill=line, width=stroke)
    else:
        draw.line([(w // 2 - w // 5, h // 3), (w // 2 + w // 5, h // 3)], fill=line, width=stroke)


def draw_layer(name: str, px: list[int], variant: str | None) -> Image.Image:
    w, h = px
    m = max(3, round(min(w, h) * MARGIN))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    if name == "eyes":
        _draw_eyes(draw, w, h, m, variant or "open")
    elif name == "pupils":
        _draw_pupils(draw, w, h, m)
    elif name == "brows":
        _draw_brows(draw, w, h, m, variant or "neutral")
    elif name == "mouth":
        _draw_mouth(draw, w, h, m, variant or "closed")
    elif name in ("lids", "blush"):
        for box in _pair(w, h, m):
            draw.ellipse(box, fill=COLORS[name])
    else:
        fill = COLLARS[variant] if name == "collar" and variant else COLORS[name]
        draw.ellipse((m, m, w - 1 - m, h - 1 - m), fill=fill, outline=(150, 110, 60, 255), width=2)
        if min(w, h) >= 60:
            draw.text((w // 2, h // 2), name, fill=(90, 60, 30, 255), anchor="mm")
    return img


def _has_size(path: str, px: list[int]) -> bool:
    with Image.open(path) as img:
        return list(img.size) == list(px)


def write_placeholders(rig: dict, www_dir: str, overwrite: bool = False) -> list[str]:
    written = []
    for name, layer in rig["layers"].items():
        named = layer["file"]
        targets = named.items() if isinstance(named, dict) else [(None, named)]
        for variant, file_name in targets:
            path = os.path.join(www_dir, file_name)
            if os.path.exists(path) and not overwrite and _has_size(path, layer["px"]):
                continue  # real art or a stand-in of the right size; a resized layer gets a new one
            draw_layer(name, layer["px"], variant).save(path, "WEBP", lossless=True)
            written.append(file_name)
    return written


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="make_placeholders", description=__doc__)
    parser.add_argument("--all", action="store_true", help="overwrite existing layer files")
    args = parser.parse_args(argv)
    with open(art_intake.RIG_FILE, encoding="utf-8") as f:
        rig = json.load(f)
    for name in write_placeholders(rig, art_intake.WWW_DIR, overwrite=args.all):
        print("written", name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
