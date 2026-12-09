# Paczka poleceń do grafik pieska

Plik wygenerowany z `www/dog-rig.json` przez `uv run dev.py art-prompts`. Nie poprawiaj go ręcznie.

## Jak to działa

1. Najpierw powstaje jeden **piesek wzorcowy**. Wszystkie części robimy potem jako **poprawki tego
   samego obrazka**: ten sam rozmiar i to samo miejsce na obrazku. Dzięki temu części do siebie pasują.
2. Polecenia (po angielsku) wklejasz do generatora obrazków razem z załączonym pieskiem wzorcowym.
   Opisy po polsku są dla Ciebie.
3. Tło ma być **jednolite zielone (#00FF00)**. Program wytnie je sam i zrobi prawdziwą przezroczystość:
   `uv run dev.py art-check <folder> --key-color #00ff00 --fit`.
   Zielona obroża ma tło różowo-fioletowe (#FF00FF): zapisz ją w **osobnym folderze**
   i sprawdź osobno: `uv run dev.py art-check <inny folder> --key-color #ff00ff --fit`.
4. Jeśli generator pokaże **szachownicę** (szare i białe kratki) jako „przezroczyste tło”, to nie jest
   prawdziwa przezroczystość, tylko narysowane kratki. Taki obrazek trzeba wygenerować jeszcze raz
   z zielonym tłem.
5. Pliki zapisuj pod nazwami z tej paczki (np. `dog-head.png`), wszystkie do jednego folderu.
   Wysyłaj je Claude'owi: sprawdzi każdy i powie, co poprawić.
6. Najlepiej generuj w największej dostępnej rozdzielczości i w proporcji kwadratu (1:1).

## Piesek wzorcowy

Plik `dog-reference.png`, tło #00FF00. Wygeneruj kilka wersji i wybierzcie jedną:

```
Draw a cute puppy with cream-coloured curly fur (like a small poodle mix), big friendly dark eyes, a black nose, long floppy ears hanging down at the sides of the head, a fluffy tail curled up on the right side of the picture, sitting upright with both front legs straight, wearing a pink collar with a small blank golden heart-shaped tag. Children's picture-book illustration, soft shading, gentle clean outlines, warm colours, friendly for a 9-year-old. Front view, centred, symmetrical, the whole dog visible with empty space all around it. Plain solid flat pure green background (#00FF00), with no floor, no shadow, no gradient and no pattern. Do not use green anywhere on the dog. Square picture.
```

## Tułów

### `body`

- Co to jest: tułów z tylnymi łapami, bez głowy i bez przednich łap
- Rozmiar docelowy: 296x308 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 318
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-body.png`** (w programie: `dog-body.webp`), tło #00FF00, rozmiar 296x308:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the body: chest, belly and the sitting hind legs, without the head, the ears, the tail, the collar and the two front legs. Continue the fur up into the neck under where the head was, and down behind the front legs. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

## Głowa

### `head`

- Co to jest: głowa z pyszczkiem i noskiem, ale bez oczu, brwi i buzi
- Rozmiar docelowy: 312x276 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 170
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-head.png`** (w programie: `dog-head.webp`), tło #00FF00, rozmiar 312x276:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the head, with the muzzle and the black nose, but without the eyes, the eyebrows and the mouth: fill those places with the same fur, as a blank face. Continue the fur a little below the chin, where the head overlaps the neck. No ears. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

## Uszy

### `earL`

- Co to jest: ucho po lewej stronie obrazka
- Rozmiar docelowy: 128x192 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 100, 96
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-ear-left.png`** (w programie: `dog-ear-left.webp`), tło #00FF00, rozmiar 128x192:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the ear on the left side of the picture. Continue the top of the ear a little, where it is hidden under the head. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

### `earR`

- Co to jest: ucho po prawej stronie obrazka
- Rozmiar docelowy: 128x192 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 200, 96
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-ear-right.png`** (w programie: `dog-ear-right.webp`), tło #00FF00, rozmiar 128x192:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the ear on the right side of the picture. Continue the top of the ear a little, where it is hidden under the head. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

## Ogon

### `tail`

- Co to jest: ogon
- Rozmiar docelowy: 136x176 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 212, 258
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-tail.png`** (w programie: `dog-tail.webp`), tło #00FF00, rozmiar 136x176:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the tail. Continue the base of the tail a little, where it is hidden behind the body. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

## Łapy

### `pawL`

- Co to jest: przednia łapa po lewej stronie obrazka
- Rozmiar docelowy: 96x208 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 124, 236
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-paw-left.png`** (w programie: `dog-paw-left.webp`), tło #00FF00, rozmiar 96x208:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the front leg on the left side of the picture, with its paw. Continue the top of the leg a little, where it is hidden under the chest. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

### `pawR`

- Co to jest: przednia łapa po prawej stronie obrazka
- Rozmiar docelowy: 96x208 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 176, 236
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-paw-right.png`** (w programie: `dog-paw-right.webp`), tło #00FF00, rozmiar 96x208:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the front leg on the right side of the picture, with its paw. Continue the top of the leg a little, where it is hidden under the chest. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

## Twarz

### `eyes`

- Co to jest: oczy (bez źrenic, bo źrenice to osobna warstwa i chodzą na boki)
- Rozmiar docelowy: 176x80 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 112
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-eyes-open.png` (open)** (w programie: `dog-eyes-open.webp`), tło #00FF00, rozmiar 176x80:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only both eyes. Big round dark-brown eyes, open, WITHOUT the black pupils and WITHOUT the white shine dots. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-eyes-closed.png` (closed)** (w programie: `dog-eyes-closed.webp`), tło #00FF00, rozmiar 176x80:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only both eyes. Eyes gently closed, as when sleeping: soft curved lines. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-eyes-happy.png` (happy)** (w programie: `dog-eyes-happy.webp`), tło #00FF00, rozmiar 176x80:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only both eyes. Eyes squinting happily: upward curved arcs, like a big smile. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-eyes-wide.png` (wide)** (w programie: `dog-eyes-wide.webp`), tło #00FF00, rozmiar 176x80:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only both eyes. Eyes wide open in surprise, larger and rounder, WITHOUT the black pupils and WITHOUT the white shine dots. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-eyes-sad.png` (sad)** (w programie: `dog-eyes-sad.webp`), tło #00FF00, rozmiar 176x80:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only both eyes. Sad open eyes, upper lids drooping towards the outer corners, WITHOUT the black pupils and WITHOUT the white shine dots. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

### `pupils`

- Co to jest: same źrenice z białymi błyskami
- Rozmiar docelowy: 176x80 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 112
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-pupils.png`** (w programie: `dog-pupils.webp`), tło #00FF00, rozmiar 176x80:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the two black pupils with their small white shine dots, without the rest of the eyes. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

### `lids`

- Co to jest: powieki do mrugania (łatki futra zasłaniające oczy)
- Rozmiar docelowy: 176x80 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 112
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-lids.png`** (w programie: `dog-lids.webp`), tło #00FF00, rozmiar 176x80:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only two closed eyelids: two patches of the same cream fur, each exactly covering one eye. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

### `brows`

- Co to jest: brwi
- Rozmiar docelowy: 184x48 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 92
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-brows-neutral.png` (neutral)** (w programie: `dog-brows-neutral.webp`), tło #00FF00, rozmiar 184x48:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the two eyebrow tufts above the eyes. Eyebrows in a calm, neutral position. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-brows-raised.png` (raised)** (w programie: `dog-brows-raised.webp`), tło #00FF00, rozmiar 184x48:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the two eyebrow tufts above the eyes. Eyebrows raised high, curious or surprised. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-brows-worried.png` (worried)** (w programie: `dog-brows-worried.webp`), tło #00FF00, rozmiar 184x48:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the two eyebrow tufts above the eyes. Eyebrows with the inner ends raised, worried and sad. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-brows-relaxed.png` (relaxed)** (w programie: `dog-brows-relaxed.webp`), tło #00FF00, rozmiar 184x48:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the two eyebrow tufts above the eyes. Eyebrows soft and slightly lowered, content and relaxed. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

### `mouth`

- Co to jest: buzia (pod noskiem)
- Rozmiar docelowy: 112x96 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 150
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-mouth-closed.png` (closed)** (w programie: `dog-mouth-closed.webp`), tło #00FF00, rozmiar 112x96:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the mouth (below the nose), without the nose. Mouth closed: a small calm mouth line. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-mouth-open1.png` (open1)** (w programie: `dog-mouth-open1.webp`), tło #00FF00, rozmiar 112x96:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the mouth (below the nose), without the nose. Mouth slightly open, a little of the dark inside visible. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-mouth-open2.png` (open2)** (w programie: `dog-mouth-open2.webp`), tło #00FF00, rozmiar 112x96:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the mouth (below the nose), without the nose. Mouth half open, the tip of the tongue visible inside. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-mouth-open3.png` (open3)** (w programie: `dog-mouth-open3.webp`), tło #00FF00, rozmiar 112x96:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the mouth (below the nose), without the nose. Mouth wide open, as when barking or laughing. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-mouth-smile.png` (smile)** (w programie: `dog-mouth-smile.webp`), tło #00FF00, rozmiar 112x96:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the mouth (below the nose), without the nose. Mouth closed with a happy upturned smile. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-mouth-sad.png` (sad)** (w programie: `dog-mouth-sad.webp`), tło #00FF00, rozmiar 112x96:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the mouth (below the nose), without the nose. Mouth closed with the corners turned down, sad. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

### `tongue`

- Co to jest: język wystawiony przy dyszeniu
- Rozmiar docelowy: 64x76 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 160
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-tongue.png`** (w programie: `dog-tongue.webp`), tło #00FF00, rozmiar 64x76:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only a pink tongue hanging out, as when a puppy pants, without the mouth around it. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

### `blush`

- Co to jest: rumieńce na policzkach
- Rozmiar docelowy: 240x48 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 140
- Plik: `dog-blush.webp`
- **Tego nie generujesz.** Claude dorysuje to programem (miękki, półprzezroczysty kształt).

## Obroże

### `collar`

- Co to jest: obroża bez zawieszki
- Rozmiar docelowy: 184x92 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 180
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-collar-pink.png` (pink)** (w programie: `dog-collar-pink.webp`), tło #00FF00, rozmiar 184x92:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the collar, as a band around the neck seen from the front, without the tag. The collar is pink. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-collar-blue.png` (blue)** (w programie: `dog-collar-blue.webp`), tło #00FF00, rozmiar 184x92:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the collar, as a band around the neck seen from the front, without the tag. The collar is blue. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

**Zapisz jako `dog-collar-green.png` (green)** (w programie: `dog-collar-green.webp`), tło #FF00FF, rozmiar 184x92:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the collar, as a band around the neck seen from the front, without the tag. The collar is green. Replace everything else with a plain solid flat colour #FF00FF, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

### `tag`

- Co to jest: złota zawieszka w kształcie serduszka
- Rozmiar docelowy: 88x76 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 193
- Załącz: obrazek pieska wzorcowego (`dog-reference.png`)

**Zapisz jako `dog-tag.png`** (w programie: `dog-tag.webp`), tło #00FF00, rozmiar 88x76:

```
Edit the attached picture of the puppy. Keep exactly the same drawing style, colours, size and position on the canvas, and the same canvas size. Show only the golden heart-shaped tag with its small ring, without the collar. Replace everything else with a plain solid flat colour #00FF00, with no shadow, gradient or pattern. Do not use that colour anywhere on the drawing.
```

## Cień

### `shadow`

- Co to jest: cień pod pieskiem
- Rozmiar docelowy: 368x56 px (po wycięciu i dopasowaniu)
- Punkt obrotu (w układzie pieska): 150, 318
- Plik: `dog-shadow.webp`
- **Tego nie generujesz.** Claude dorysuje to programem (miękki, półprzezroczysty kształt).
