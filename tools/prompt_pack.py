"""Write the art prompt pack for the layered dog from www/dog-rig.json (dev tool).

    uv run dev.py art-prompts      writes docs/art/prompt-pack.md

The pack is read by the parent, so its explanations are in Polish; the prompts themselves are in
English, which image models follow best. The prompts are generic (no model-specific tricks): a
tweak for one model is added only after the qualification test in docs/art/model-qualification.md
shows it is needed.
"""

from __future__ import annotations

import json
import os
import sys

from tools import art_intake

PACK_FILE = os.path.join(art_intake.ROOT, "docs", "art", "prompt-pack.md")
KEY = "#00FF00"
KEY_ALT = "#FF00FF"  # for parts that are green themselves

# Groups in the order the art is made (the spec's order), each with its layers.
ORDER = [
    ("Tułów", ["body"]),
    ("Głowa", ["head"]),
    ("Uszy", ["earL", "earR"]),
    ("Ogon", ["tail"]),
    ("Łapy", ["pawL", "pawR"]),
    ("Twarz", ["eyes", "pupils", "lids", "brows", "mouth", "tongue", "blush"]),
    ("Obroże", ["collar", "tag"]),
    ("Cień", ["shadow"]),
]

# Layers drawn by a script (soft, semi-transparent shapes image models do badly on a key colour).
MADE_BY_CODE = {"shadow", "blush"}

DOG = (
    "a cute puppy with cream-coloured curly fur (like a small poodle mix), big friendly dark eyes, "
    "a black nose, long floppy ears hanging down at the sides of the head, a fluffy tail curled up "
    "on the right side of the picture, sitting upright with both front legs straight, "
    "wearing a pink collar with a small blank golden heart-shaped tag"
)
STYLE = (
    "Children's picture-book illustration, soft shading, gentle clean outlines, warm colours, "
    "friendly for a 9-year-old. Front view, centred, symmetrical, the whole dog visible with "
    "empty space all around it."
)

# What each layer shows, and what it must overlap (hidden parts are drawn a little further).
PARTS = {
    "body": (
        "the body: chest, belly and the sitting hind legs, without the head, the ears, "
        "the tail, the collar and the two front legs",
        "Continue the fur up into the neck under where the head was, and down behind the front legs.",
    ),
    "head": (
        "the head, with the muzzle and the black nose, but without the eyes, the eyebrows "
        "and the mouth: fill those places with the same fur, as a blank face",
        "Continue the fur a little below the chin, where the head overlaps the neck. No ears.",
    ),
    "earL": (
        "the ear on the left side of the picture",
        "Continue the top of the ear a little, where it is hidden under the head.",
    ),
    "earR": (
        "the ear on the right side of the picture",
        "Continue the top of the ear a little, where it is hidden under the head.",
    ),
    "tail": (
        "the tail",
        "Continue the base of the tail a little, where it is hidden behind the body.",
    ),
    "pawL": (
        "the front leg on the left side of the picture, with its paw",
        "Continue the top of the leg a little, where it is hidden under the chest.",
    ),
    "pawR": (
        "the front leg on the right side of the picture, with its paw",
        "Continue the top of the leg a little, where it is hidden under the chest.",
    ),
    "eyes": ("both eyes", ""),
    "pupils": (
        "the two black pupils with their small white shine dots, without the rest of the eyes",
        "",
    ),
    "lids": (
        "two closed eyelids: two patches of the same cream fur, each exactly covering one eye",
        "",
    ),
    "brows": ("the two eyebrow tufts above the eyes", ""),
    "mouth": ("the mouth (below the nose), without the nose", ""),
    "tongue": (
        "a pink tongue hanging out, as when a puppy pants, without the mouth around it",
        "",
    ),
    "collar": (
        "the collar, as a band around the neck seen from the front, without the tag",
        "",
    ),
    "tag": ("the golden heart-shaped tag with its small ring, without the collar", ""),
    "shadow": ("a soft oval shadow on the floor", ""),
    "blush": ("two soft pink cheek blushes", ""),
}

# What each layer is, for the parent (Polish).
NAMES_PL = {
    "body": "tułów z tylnymi łapami, bez głowy i bez przednich łap",
    "head": "głowa z pyszczkiem i noskiem, ale bez oczu, brwi i buzi",
    "earL": "ucho po lewej stronie obrazka",
    "earR": "ucho po prawej stronie obrazka",
    "tail": "ogon",
    "pawL": "przednia łapa po lewej stronie obrazka",
    "pawR": "przednia łapa po prawej stronie obrazka",
    "eyes": "oczy (bez źrenic, bo źrenice to osobna warstwa i chodzą na boki)",
    "pupils": "same źrenice z białymi błyskami",
    "lids": "powieki do mrugania (łatki futra zasłaniające oczy)",
    "brows": "brwi",
    "mouth": "buzia (pod noskiem)",
    "tongue": "język wystawiony przy dyszeniu",
    "blush": "rumieńce na policzkach",
    "collar": "obroża bez zawieszki",
    "tag": "złota zawieszka w kształcie serduszka",
    "shadow": "cień pod pieskiem",
}

VARIANTS = {
    "eyes": {
        "open": "Big round dark-brown eyes, open, WITHOUT the black pupils and WITHOUT the white shine dots.",
        "closed": "Eyes gently closed, as when sleeping: soft curved lines.",
        "happy": "Eyes squinting happily: upward curved arcs, like a big smile.",
        "wide": "Eyes wide open in surprise, larger and rounder, WITHOUT the black pupils and WITHOUT the white shine dots.",
        "sad": "Sad open eyes, upper lids drooping towards the outer corners, WITHOUT the black pupils and WITHOUT the white shine dots.",
    },
    "brows": {
        "neutral": "Eyebrows in a calm, neutral position.",
        "raised": "Eyebrows raised high, curious or surprised.",
        "worried": "Eyebrows with the inner ends raised, worried and sad.",
        "relaxed": "Eyebrows soft and slightly lowered, content and relaxed.",
    },
    "mouth": {
        "closed": "Mouth closed: a small calm mouth line.",
        "open1": "Mouth slightly open, a little of the dark inside visible.",
        "open2": "Mouth half open, the tip of the tongue visible inside.",
        "open3": "Mouth wide open, as when barking or laughing.",
        "smile": "Mouth closed with a happy upturned smile.",
        "sad": "Mouth closed with the corners turned down, sad.",
    },
    "collar": {
        "pink": "The collar is pink.",
        "blue": "The collar is blue.",
        "green": "The collar is green.",
    },
}


def key_for(layer: str, variant: str | None) -> str:
    return KEY_ALT if layer == "collar" and variant == "green" else KEY


def reference_prompt() -> str:
    return (
        f"Draw {DOG}. {STYLE} Plain solid flat pure green background ({KEY}), with no floor, "
        "no shadow, no gradient and no pattern. Do not use green anywhere on the dog. Square picture."
    )


def part_prompt(layer: str, variant: str | None) -> str:
    what, overlap = PARTS[layer]
    key = key_for(layer, variant)
    lines = [
        "Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size "
        "and position on the canvas, and the same canvas size.",
        f"Show only {what}.",
    ]
    if variant:
        lines.append(VARIANTS[layer][variant])
    if overlap:
        lines.append(overlap)
    lines.append(
        f"Replace everything else with a plain solid flat colour {key}, with no shadow, gradient "
        "or pattern. Do not use that colour anywhere on the drawing."
    )
    return " ".join(lines)


def _layer_section(name: str, layer: dict) -> list[str]:
    out = [f"### `{name}`", ""]
    out.append(f"- Co to jest: {NAMES_PL[name]}")
    out.append(
        f"- Rozmiar docelowy: {layer['px'][0]}x{layer['px'][1]} px (po wycięciu i dopasowaniu)"
    )
    out.append(f"- Punkt obrotu (w układzie pieska): {layer['pivot'][0]}, {layer['pivot'][1]}")
    named = layer["file"]
    variants = list(named.items()) if isinstance(named, dict) else [(None, named)]
    if name in MADE_BY_CODE:
        files = ", ".join(f"`{f}`" for _, f in variants)
        out.append(f"- Plik: {files}")
        out.append(
            "- **Tego nie generujesz.** Claude dorysuje to programem (miękki, półprzezroczysty kształt)."
        )
        out.append("")
        return out
    out.append("- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)")
    out.append("")
    for variant, file_name in variants:
        label = f" ({variant})" if variant else ""
        save_as = os.path.splitext(file_name)[0] + ".png"
        out.append(
            f"**Zapisz jako `{save_as}`{label}** (w programie: `{file_name}`), "
            f"tło {key_for(name, variant)}, rozmiar {layer['px'][0]}x{layer['px'][1]}:"
        )
        out.append("")
        out.append("```")
        out.append(part_prompt(name, variant))
        out.append("```")
        out.append("")
    return out


def build_prompt_pack(rig: dict) -> str:
    out = [
        "# Paczka poleceń do grafik pieska",
        "",
        "Plik wygenerowany z `www/dog-rig.json` przez `uv run dev.py art-prompts`. Nie poprawiaj go ręcznie.",
        "",
        "## Jak to działa",
        "",
        "1. Najpierw powstaje jeden **piesek wzorcowy**. Wszystkie części robimy potem jako **poprawki tego",
        "   samego obrazka**: ten sam rozmiar i to samo miejsce na obrazku. Dzięki temu części do siebie pasują.",
        "2. Polecenia (po angielsku) wklejasz do generatora obrazków razem z załączonym pieskiem wzorcowym.",
        "   Opisy po polsku są dla Ciebie.",
        f"3. Tło ma być **jednolite zielone ({KEY})**. Program wytnie je sam i zrobi prawdziwą przezroczystość:",
        "   `uv run dev.py art-check <folder> --key-color #00ff00 --fit`.",
        f"   Zielona obroża ma tło różowo-fioletowe ({KEY_ALT}): zapisz ją w **osobnym folderze**",
        "   i sprawdź osobno: `uv run dev.py art-check <inny folder> --key-color #ff00ff --fit`.",
        "4. Jeśli generator pokaże **szachownicę** (szare i białe kratki) jako „przezroczyste tło”, to nie jest",
        "   prawdziwa przezroczystość, tylko narysowane kratki. Taki obrazek trzeba wygenerować jeszcze raz",
        "   z zielonym tłem.",
        "5. Pliki zapisuj pod nazwami z tej paczki (np. `dog-head.png`), wszystkie do jednego folderu.",
        "   Wysyłaj je Claude'owi: sprawdzi każdy i powie, co poprawić.",
        "6. Najlepiej generuj w największej dostępnej rozdzielczości i w proporcji kwadratu (1:1).",
        "",
        "## Piesek wzorcowy",
        "",
        "Plik `dog-reference.png`, tło " + KEY + ". Wygeneruj kilka wersji i wybierzcie jedną:",
        "",
        "```",
        reference_prompt(),
        "```",
        "",
    ]
    layers = rig["layers"]
    for title, names in ORDER:
        out.append(f"## {title}")
        out.append("")
        for name in names:
            out.extend(_layer_section(name, layers[name]))
    return "\n".join(out).rstrip() + "\n"


def main(argv: list[str]) -> int:
    with open(art_intake.RIG_FILE, encoding="utf-8") as f:
        rig = json.load(f)
    os.makedirs(os.path.dirname(PACK_FILE), exist_ok=True)
    with open(PACK_FILE, "w", encoding="utf-8", newline="\n") as f:
        f.write(build_prompt_pack(rig))
    print("written", PACK_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
