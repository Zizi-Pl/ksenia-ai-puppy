"""Check the dog's layer images before they go into the rig (dev tool, not shipped in Ksenia.exe).

    uv run dev.py art-check <folder>                     check every layer image found in <folder>
    uv run dev.py art-check <folder> --key-color #00ff00 first cut a flat background out (to <folder>/keyed/)
    uv run dev.py art-check <folder> --key-color #00ff00 --fit   ...and fit each part to its layer's shape
    uv run dev.py art-check <folder> --install           write the passing layers as WebP into www/

Each image is matched to a layer of `www/dog-rig.json` by its file name without the extension
(`dog-head.png` -> the `dog-head.webp` layer). Layers not delivered yet are listed and skipped.
The messages are in Polish: the parent reads them.
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageFilter, ImageStat, UnidentifiedImageError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG_FILE = os.path.join(ROOT, "www", "dog-rig.json")
WWW_DIR = os.path.join(ROOT, "www")
IMAGE_EXTS = (".png", ".webp", ".jpg", ".jpeg")

# How far the aspect ratio may differ from the rig before the layer would be stretched.
ASPECT_TOLERANCE = 0.03
# The transparent border every layer needs, as a share of its shorter side (at least 2 px).
MIN_MARGIN_SHARE = 0.015
# An edge this much lighter than the inside of the layer is a leftover background rim.
FRINGE_LIGHTER_BY = 25
FRINGE_MIN_LUMA = 200
# Share of edge pixels close to the key colour that counts as a coloured rim.
FRINGE_KEY_SHARE = 0.05
WEBP_QUALITY = 85
# Image models never give exactly one green: allow this much difference from the key colour.
KEY_TOLERANCE = 40
# Spill (how much green stands out over red and blue) at which a pixel is opaque / fully cleared.
SPILL_OPAQUE = 20
SPILL_CLEAR = 100
# Spill on the silhouette band that counts as a background rim.
FRINGE_SPILL = 25
# Separate specks smaller than this share of the main drawing are stray pixels.
STRAY_SHARE = 0.005
ISLAND_GRID = 256


@dataclass
class Issue:
    layer: str
    # NOT_IMAGE, NO_ALPHA, FAKE_CHECKERBOARD, BACKGROUND_FRINGE, STRAY_PIXELS, NO_MARGIN,
    # WRONG_SIZE, WRONG_ASPECT
    code: str
    message: str


def parse_color(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _corner_is_checkerboard(img: Image.Image, box: tuple[int, int, int, int]) -> bool:
    """Two alternating near-grey tones filling an opaque corner: a drawn 'transparency' pattern."""
    corner = img.crop(box)
    pixels = list(corner.getdata())
    if not pixels or any(p[3] < 255 for p in pixels):
        return False
    if any(max(p[:3]) - min(p[:3]) > 12 for p in pixels):
        return False
    tones: dict[int, int] = {}
    for p in pixels:
        tones[p[0] // 8] = tones.get(p[0] // 8, 0) + 1
    common = sorted(tones.items(), key=lambda t: -t[1])[:2]
    if len(common) < 2:
        return False
    (light, n1), (dark, n2) = common
    covered = (n1 + n2) / len(pixels)
    return abs(light - dark) >= 1 and min(n1, n2) / len(pixels) > 0.2 and covered > 0.9


def _is_fake_checkerboard(img: Image.Image) -> bool:
    w, h = img.size
    side = max(8, min(w, h) // 8)
    corners = [
        (0, 0, side, side),
        (w - side, 0, w, side),
        (0, h - side, side, h),
        (w - side, h - side, w, h),
    ]
    return sum(_corner_is_checkerboard(img, box) for box in corners) >= 3


def _masks(alpha: Image.Image) -> tuple[Image.Image, Image.Image]:
    """The silhouette edge (visible pixels touching transparency) and the inside of the layer."""
    visible = alpha.point(lambda a: 255 if a > 0 else 0)
    transparent = alpha.point(lambda a: 255 if a == 0 else 0)
    near_transparent = transparent.filter(ImageFilter.MaxFilter(3))
    edge = ImageChops.multiply(visible, near_transparent)
    inside = visible.filter(ImageFilter.MinFilter(7))
    return edge, inside


def _has_fringe(img: Image.Image, key_color: str | None) -> bool:
    edge, inside = _masks(img.getchannel("A"))
    if not edge.getbbox() or not inside.getbbox():
        return False
    luma = img.convert("RGB").convert("L")
    edge_luma = ImageStat.Stat(luma, edge).mean[0]
    inside_luma = ImageStat.Stat(luma, inside).median[0]
    if edge_luma > FRINGE_MIN_LUMA and edge_luma - inside_luma > FRINGE_LIGHTER_BY:
        return True
    split = _key_channels(parse_color(key_color)) if key_color else None
    if split:
        visible = img.getchannel("A").point(lambda a: 255 if a > 0 else 0)
        transparent = img.getchannel("A").point(lambda a: 255 if a == 0 else 0)
        band = ImageChops.multiply(visible, transparent.filter(ImageFilter.MaxFilter(7)))
        spill = _spill(list(img.convert("RGB").split()), *split)
        tinted = spill.point(lambda v: 255 if v > FRINGE_SPILL else 0)
        band_count = ImageStat.Stat(band).sum[0] / 255
        tinted_on_band = ImageStat.Stat(ImageChops.multiply(tinted, band)).sum[0] / 255
        if band_count and tinted_on_band / band_count > FRINGE_KEY_SHARE:
            return True
    return False


def _margin_ok(alpha: Image.Image) -> bool:
    bbox = alpha.point(lambda a: 255 if a > 8 else 0).getbbox()
    if not bbox:
        return False
    w, h = alpha.size
    need = max(2, round(min(w, h) * MIN_MARGIN_SHARE))
    left, top, right, bottom = bbox
    return min(left, top, w - right, h - bottom) >= need


def check_layer(name: str, path: str, spec: dict) -> list[Issue]:
    """Everything wrong with one delivered layer image; an empty list means it can be used.

    `spec` has the target `width` and `height` in pixels and an optional `key_color` (the flat
    background colour the image was generated on). A larger image with the right shape is fine:
    it is scaled down when installed.
    """
    try:
        with Image.open(path) as opened:
            opened.load()
            img = opened.copy()
    except (OSError, UnidentifiedImageError):
        return [Issue(name, "NOT_IMAGE", "to nie jest obrazek (nie da się go otworzyć)")]

    issues = []
    width, height = spec["width"], spec["height"]
    w, h = img.size
    if abs(w / h - width / height) > ASPECT_TOLERANCE * (width / height):
        issues.append(
            Issue(
                name, "WRONG_ASPECT", f"zły kształt: {w}x{h}, a ma być w proporcji {width}x{height}"
            )
        )
    elif w < width or h < height:
        issues.append(
            Issue(name, "WRONG_SIZE", f"za mały: {w}x{h}, a ma być co najmniej {width}x{height}")
        )

    rgba = img.convert("RGBA")
    has_alpha = "A" in img.getbands() or "transparency" in img.info
    alpha_min = rgba.getchannel("A").getextrema()[0]
    if not has_alpha or alpha_min == 255:
        if _is_fake_checkerboard(rgba):
            issues.append(
                Issue(
                    name,
                    "FAKE_CHECKERBOARD",
                    "szachownica jest narysowana na obrazku, to nie jest prawdziwa przezroczystość",
                )
            )
        else:
            issues.append(
                Issue(name, "NO_ALPHA", "brak przezroczystego tła (całe tło jest zamalowane)")
            )
        return issues

    if not _margin_ok(rgba.getchannel("A")):
        issues.append(
            Issue(name, "NO_MARGIN", "rysunek dotyka brzegu obrazka, potrzebny jest pusty margines")
        )
    if _stray_islands(rgba.getchannel("A"))[0]:
        issues.append(
            Issue(
                name,
                "STRAY_PIXELS",
                "oderwane kropki lub plamki obok rysunku (np. resztki tła, znak wodny)",
            )
        )
    if _has_fringe(rgba, spec.get("key_color")):
        issues.append(
            Issue(name, "BACKGROUND_FRINGE", "jasna lub kolorowa obwódka po tle wokół rysunku")
        )
    return issues


def _key_channels(key: tuple[int, int, int]) -> tuple[list[int], list[int]] | None:
    """For a saturated key such as pure green: its strong channels and its weak channels."""
    strong = [i for i, c in enumerate(key) if c >= 200]
    weak = [i for i, c in enumerate(key) if c <= 55]
    return (strong, weak) if strong and weak and len(strong) + len(weak) == 3 else None


def _spill(channels: list[Image.Image], strong: list[int], weak: list[int]) -> Image.Image:
    """How much the key's strong channels exceed the others, per pixel (0 where they do not)."""
    low = functools.reduce(ImageChops.darker, [channels[i] for i in strong])
    high = functools.reduce(ImageChops.lighter, [channels[i] for i in weak])
    return ImageChops.subtract(low, high)


def _small_mask(alpha: Image.Image) -> tuple[Image.Image, float]:
    """The visible area (alpha > 64) shrunk to at most ISLAND_GRID px, and the shrink factor."""
    mask = alpha.point(lambda a: 255 if a > 64 else 0)
    scale = min(1.0, ISLAND_GRID / max(mask.size))
    size = (max(1, round(mask.width * scale)), max(1, round(mask.height * scale)))
    small = mask.resize(size, Image.Resampling.BOX).point(lambda v: 255 if v > 0 else 0)
    return small, scale


def _neighbours(x: int, y: int) -> list[tuple[int, int]]:
    """All 8 neighbours: a thin anti-aliased stroke often meets the drawing only at a corner."""
    return [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]


def _islands(small: Image.Image) -> list[list[tuple[int, int]]]:
    """Connected visible areas of a small mask, largest first."""
    w, h = small.size
    pixels = small.load()
    assert pixels is not None
    seen = set()
    islands = []
    for y in range(h):
        for x in range(w):
            if pixels[x, y] == 0 or (x, y) in seen:
                continue
            seen.add((x, y))
            stack, island = [(x, y)], []
            while stack:
                cx, cy = stack.pop()
                island.append((cx, cy))
                for nx, ny in _neighbours(cx, cy):
                    if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in seen and pixels[nx, ny]:
                        seen.add((nx, ny))
                        stack.append((nx, ny))
            islands.append(island)
    return sorted(islands, key=len, reverse=True)


def _stray_islands(alpha: Image.Image) -> tuple[list[list[tuple[int, int]]], Image.Image, float]:
    small, scale = _small_mask(alpha)
    islands = _islands(small)
    if not islands:
        return [], small, scale
    limit = len(islands[0]) * STRAY_SHARE
    return [i for i in islands if len(i) < limit], small, scale


def remove_stray_pixels(img: Image.Image) -> Image.Image:
    """Clear small specks (background noise, a watermark) that are not part of the drawing."""
    alpha = img.getchannel("A")
    stray, small, scale = _stray_islands(alpha)
    if not stray:
        return img
    keep = small.copy()
    for island in stray:
        for xy in island:
            keep.putpixel(xy, 0)
    keep = keep.resize(img.size, Image.Resampling.NEAREST)
    grow = 2 * math.ceil(1 / scale) + 1
    keep = keep.filter(ImageFilter.MaxFilter(grow))
    out = img.copy()
    out.putalpha(ImageChops.darker(alpha, keep))
    return out


def remove_flat_background(
    path: str, out_path: str, key_color: str, tolerance: int = KEY_TOLERANCE
) -> None:
    """Turn a flat background colour into real transparency and write the result as PNG.

    For a saturated key (pure green or magenta) transparency follows how much the key's channels
    stand out ("spill"), so fur blended with the background fades out instead of keeping a green rim,
    and the key colour is taken out of every pixel that stays visible. Other key colours use the plain
    distance from the key. Small specks left on the background are cleared.
    """
    key = parse_color(key_color)
    with Image.open(path) as opened:
        img = opened.convert("RGBA")
    r, g, b, a = img.split()
    channels = [r, g, b]
    split = _key_channels(key)
    if split:
        strong, weak = split
        high = functools.reduce(ImageChops.lighter, [channels[i] for i in weak])
        span = SPILL_CLEAR - SPILL_OPAQUE
        key_alpha = _spill(channels, strong, weak).point(
            lambda s: (
                255
                if s <= SPILL_OPAQUE
                else 0
                if s >= SPILL_CLEAR
                else round(255 * (SPILL_CLEAR - s) / span)
            )
        )
        for i in strong:
            channels[i] = ImageChops.darker(channels[i], high)
    else:
        diff = ImageChops.difference(img.convert("RGB"), Image.new("RGB", img.size, key)).split()
        distance = functools.reduce(ImageChops.lighter, diff)
        key_alpha = distance.point(
            lambda d: (
                0
                if d <= tolerance
                else 255
                if d >= 3 * tolerance
                else round(255 * (d - tolerance) / (2 * tolerance))
            )
        )
    out = Image.merge("RGBA", (*channels, ImageChops.darker(a, key_alpha)))
    remove_stray_pixels(out).save(out_path, "PNG")


def drawing_box(path: str) -> tuple[int, int, int, int] | None:
    """The box around the solid part of the drawing, ignoring faint pixels and single specks."""
    with Image.open(path) as opened:
        alpha = opened.convert("RGBA").getchannel("A")
    mask = alpha.point(lambda v: 255 if v > 64 else 0)
    return mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3)).getbbox()


def fit_to_layer(
    path: str,
    out_path: str,
    px: list[int],
    margin_share: float = 0.04,
    box: tuple[int, int, int, int] | None = None,
) -> None:
    """Crop a cut-out part (to `box`, else to its own drawing) and pad it, centred, to the layer's shape.

    Image models return a few fixed shapes (square, 3:4, 16:9...); the rig wants each layer's own
    shape. All variants of one layer are cropped with one shared `box`, so they keep the same scale
    and position relative to each other. The layer's place on the dog is fitted afterwards.
    """
    with Image.open(path) as opened:
        img = opened.convert("RGBA")
    box = box or drawing_box(path)
    if box:
        img = img.crop(box)
    w, h = img.size
    target = px[0] / px[1]
    inner_w, inner_h = (w, round(w / target)) if w / h > target else (round(h * target), h)
    pad = round(max(inner_w, inner_h) * margin_share)
    canvas = Image.new(
        "RGBA", (inner_w + 2 * pad, round((inner_w + 2 * pad) / target)), (0, 0, 0, 0)
    )
    canvas.paste(img, ((canvas.width - w) // 2, (canvas.height - h) // 2))
    canvas.save(out_path, "PNG")


def layer_files(rig: dict) -> dict[str, tuple[str, list[int]]]:
    """Every image file the rig names, mapped to (layer name, target [width, height] in px)."""
    files = {}
    for name, layer in rig["layers"].items():
        named = layer["file"]
        for variant_file in named.values() if isinstance(named, dict) else [named]:
            files[variant_file] = (name, layer["px"])
    return files


def find_delivered(folder: str, file_name: str) -> str | None:
    stem = os.path.splitext(file_name)[0]
    for ext in IMAGE_EXTS:
        candidate = os.path.join(folder, stem + ext)
        if os.path.isfile(candidate):
            return candidate
    return None


def install_layer(src: str, dest: str, px: list[int]) -> None:
    """Scale a checked layer to its target size and save it as WebP with transparency."""
    with Image.open(src) as opened:
        img = opened.convert("RGBA")
    img = img.resize((px[0], px[1]), Image.Resampling.LANCZOS)
    img.save(dest, "WEBP", quality=WEBP_QUALITY, method=6)


def _union(boxes: list[tuple[int, int, int, int]]) -> tuple[int, int, int, int] | None:
    if not boxes:
        return None
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _cut_out(
    folder: str, delivered: dict[str, str], key_color: str, px: list[int], fit: bool
) -> dict[str, str]:
    """Key out the background of one layer's files (to <folder>/keyed/) and fit them together."""
    keyed_dir = os.path.join(folder, "keyed")
    os.makedirs(keyed_dir, exist_ok=True)
    keyed = {}
    for file_name, path in delivered.items():
        out = os.path.join(keyed_dir, os.path.splitext(file_name)[0] + ".png")
        try:
            remove_flat_background(path, out, key_color)
            keyed[file_name] = out
        except (OSError, UnidentifiedImageError):
            keyed[file_name] = path  # reported as NOT_IMAGE by the check
    if fit:
        cut = [p for f, p in keyed.items() if p != delivered[f]]
        sizes = set()
        for p in cut:
            with Image.open(p) as img:
                sizes.add(img.size)
        # Variants delivered on the same canvas share one crop box, so they keep one scale.
        shared = _union([b for b in map(drawing_box, cut) if b]) if len(sizes) == 1 else None
        for p in cut:
            fit_to_layer(p, p, px, box=shared)
    return {**delivered, **keyed}


def check_folder(
    folder: str,
    rig: dict,
    out: Callable[[str], None] = print,
    key_color: str | None = None,
    install_to: str | None = None,
    fit: bool = False,
) -> int:
    """Check every delivered layer in `folder`; 1 if any delivered layer fails, else 0."""
    failed = 0
    passed = 0
    missing = []
    by_layer: dict[str, dict[str, str]] = {}
    files = layer_files(rig)
    for file_name in sorted(files):
        path = find_delivered(folder, file_name)
        if path:
            by_layer.setdefault(files[file_name][0], {})[file_name] = path
        else:
            missing.append(os.path.splitext(file_name)[0])
    for layer, delivered in by_layer.items():
        px = files[next(iter(delivered))][1]
        paths = _cut_out(folder, delivered, key_color, px, fit) if key_color else delivered
        for file_name, path in sorted(paths.items()):
            stem = os.path.splitext(file_name)[0]
            spec = {"width": px[0], "height": px[1], "key_color": key_color}
            issues = check_layer(layer, path, spec)
            if issues:
                failed += 1
                out(f"ŹLE   {stem}:")
                for issue in issues:
                    out(f"        {issue.code}: {issue.message}")
                continue
            passed += 1
            if install_to:
                install_layer(path, os.path.join(install_to, file_name), px)
                out(f"OK    {stem} (zapisany do {os.path.join(install_to, file_name)})")
            else:
                out(f"OK    {stem}")
    if missing:
        out(f"Jeszcze nie ma ({len(missing)}): " + ", ".join(missing))
    out(f"Dobrze: {passed}, do poprawy: {failed}, brakuje: {len(missing)}")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="dev.py art-check", description=__doc__)
    parser.add_argument("folder", help="folder z obrazkami warstw")
    parser.add_argument("--rig", default=RIG_FILE, help="opis warstw (domyślnie www/dog-rig.json)")
    parser.add_argument("--key-color", help="kolor jednolitego tła do wycięcia, np. #00ff00")
    parser.add_argument(
        "--fit", action="store_true", help="przytnij wycięte części i dopasuj do kształtu warstwy"
    )
    parser.add_argument(
        "--install", action="store_true", help="zapisz dobre warstwy jako WebP do www/"
    )
    args = parser.parse_args(argv)
    if not os.path.isdir(args.folder):
        print(f"Nie ma takiego folderu: {args.folder}")
        return 2
    with open(args.rig, encoding="utf-8") as f:
        rig = json.load(f)
    return check_folder(
        args.folder,
        rig,
        key_color=args.key_color,
        install_to=WWW_DIR if args.install else None,
        fit=args.fit,
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
