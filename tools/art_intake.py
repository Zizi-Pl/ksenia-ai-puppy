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
import json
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


@dataclass
class Issue:
    layer: str
    code: str  # NOT_IMAGE, NO_ALPHA, FAKE_CHECKERBOARD, BACKGROUND_FRINGE, NO_MARGIN, WRONG_SIZE, WRONG_ASPECT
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
    if key_color:
        key = Image.new("RGB", img.size, parse_color(key_color))
        distance = ImageChops.difference(img.convert("RGB"), key).convert("L")
        close = distance.point(lambda d: 255 if d < 60 else 0)
        edge_count = ImageStat.Stat(edge).sum[0] / 255
        close_on_edge = ImageStat.Stat(ImageChops.multiply(close, edge)).sum[0] / 255
        if edge_count and close_on_edge / edge_count > FRINGE_KEY_SHARE:
            return True
    return False


def _margin_ok(alpha: Image.Image) -> bool:
    bbox = alpha.point(lambda a: 255 if a > 0 else 0).getbbox()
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
    if _has_fringe(rgba, spec.get("key_color")):
        issues.append(
            Issue(name, "BACKGROUND_FRINGE", "jasna lub kolorowa obwódka po tle wokół rysunku")
        )
    return issues


def remove_flat_background(path: str, out_path: str, key_color: str, tolerance: int = 24) -> None:
    """Turn a flat background colour into real transparency and write the result as PNG.

    Pixels within `tolerance` of the key colour become transparent, pixels up to three times as far
    fade in, and the key colour is taken out of the semi-transparent edge so no coloured rim stays.
    """
    key = parse_color(key_color)
    with Image.open(path) as opened:
        img = opened.convert("RGBA")
    dominant = [i for i, c in enumerate(key) if c >= 200]
    others = [i for i in range(3) if i not in dominant]
    out = []
    pixels: list[tuple[int, int, int, int]] = list(img.getdata())  # type: ignore[call-overload]
    for r, g, b, a in pixels:
        rgb = [r, g, b]
        distance = max(abs(rgb[i] - key[i]) for i in range(3))
        if distance <= tolerance:
            out.append((0, 0, 0, 0))
            continue
        if distance < tolerance * 3:
            a = min(a, round(255 * (distance - tolerance) / (tolerance * 2)))
            if dominant and others:
                limit = max(rgb[i] for i in others)
                for i in dominant:
                    rgb[i] = min(rgb[i], limit)
        out.append((rgb[0], rgb[1], rgb[2], a))
    img.putdata(out)
    img.save(out_path, "PNG")


def fit_to_layer(path: str, out_path: str, px: list[int], margin_share: float = 0.04) -> None:
    """Trim a cut-out part to its drawing and pad it, centred, to the layer's shape.

    Image models return a few fixed shapes (square, 3:4, 16:9...); the rig wants each layer's own
    shape. The position inside the layer is fitted to the real art afterwards.
    """
    with Image.open(path) as opened:
        img = opened.convert("RGBA")
    bbox = img.getchannel("A").point(lambda a: 255 if a > 0 else 0).getbbox()
    if bbox:
        img = img.crop(bbox)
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
    keyed_dir = os.path.join(folder, "keyed")
    for file_name, (layer, px) in sorted(layer_files(rig).items()):
        path = find_delivered(folder, file_name)
        if not path:
            missing.append(os.path.splitext(file_name)[0])
            continue
        stem = os.path.splitext(file_name)[0]
        if key_color:
            os.makedirs(keyed_dir, exist_ok=True)
            keyed = os.path.join(keyed_dir, stem + ".png")
            try:
                remove_flat_background(path, keyed, key_color, KEY_TOLERANCE)
                if fit:
                    fit_to_layer(keyed, keyed, px)
                path = keyed
            except (OSError, UnidentifiedImageError):
                pass  # reported as NOT_IMAGE below
        issues = check_layer(layer, path, {"width": px[0], "height": px[1], "key_color": key_color})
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
