# Ksenia dog: layered raster rig Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the procedurally drawn SVG dog with a layered raster cutout puppet (AI-generated transparent images, swappable face parts) with no change in behaviour, and give the owner a model-agnostic, Claude-guided art pipeline to produce the images.

**Architecture:** `#dogSvg` stays as the container, so the viewBox, the pixel pivots, the existing CSS selectors (`#head`, `#earL`, `#pawL`, `#walker`, `#jumper`, mood and trick classes) and the vector wardrobe overlays keep working. The drawn ellipses and generated curls become `<image>` layers whose files, sizes, pivots and face variants are described in one data file, `www/dog-rig.json`. A small renderer (`www/dog-rig.js`) places the layers and swaps face variants. The same rig file drives the placeholder art, the art prompt pack and the intake checker, so they cannot drift apart. If SVG `<image>` transforms turn out too slow on the tablet, only the renderer changes; the rig file does not.

**Tech Stack:** Vanilla JS/CSS in `www/` (no build step, Biome), Python 3.13 stdlib `unittest`, Pillow (already a dependency) for the dev tools.

**Spec:** `docs/superpowers/specs/2026-12-09-dog-raster-rig-design.md`

## Global Constraints

- `www/` has no build step; files are served **flat by base name** (`paths.www_file` uses `os.path.basename`), so layer images and the rig file live directly in `www/`, named `dog-<name>.webp` and `dog-rig.json`. No subfolders.
- Every new `www/` file the child page needs is added to `SHELL` in `www/sw.js` and `CACHE` is bumped (`ksenia-v6` -> next). The dog is inline today and shows offline, so **all layer images must be in `SHELL`** or the dog vanishes offline.
- `ksenia/request.py` `CONTENT_TYPES` has no `.webp`; add it (with a `Mime.WEBP` constant in `constants.py`).
- App strings Polish; code, comments, file names English. Stored and wire values unchanged: trick ids `obrocik`/`prosi`/`lapa`/`taniec`, wardrobe ids `obroza_niebieska`/`obroza_zielona`/`bandana`/`czapka`/`okulary`/`pajaczek`, `emocja` values, mood class names `think`/`wow`/`sad`/`sleep`/`listen`.
- No server, schema, database or settings changes.
- No real API keys, no `dane/`; use `uv run dev.py demo` (port 8799) to see the page.
- Dev tools live in `tools/` at the repo root and are not imported by `start.py`, so `Ksenia.exe` does not ship them. Add `tools` to `ANNOTATIONS` in `scripts/generate-codebase-index.py`.
- Install nothing on the machine without asking. Pillow is already in `pyproject.toml`.
- Commit messages in Polish, no co-author trailer naming Claude. Work in branch `dog-raster-rig` (worktree `/Users/rad/dev/ksenia-ai-puppy-dog-rig`); verify `git branch --show-current` before each commit. Never commit to `main`; open a PR, never merge.
- Run `uv run dev.py fix` and `uv run dev.py check` before pushing; `uv run dev.py test` must pass.

## Review Focus

Failure modes the spec implies; each has a test in the named task.

1. **Offline or first-load: a layer image is missing or still loading** — the dog must never render as an empty stage; the page waits for all layers before showing the dog, and a missing file is caught by a consistency test (Task 3, Task 5).
2. **Fake transparency** — an image with a baked-in checkerboard or an opaque white background looks transparent in the generator preview but not in the app (Task 2).
3. **Light fringe halo** — keyed-out or cut-out fur edges with a white or green rim show on the cream stage background (Task 2).
4. **Mood and speech combinations** — `listen` while talking, `sleep` while blinking, a trick while a mood is set must pick one face without leaving two mouths or two eyes visible (Task 5).
5. **Memory and weight** — too many large layers make the tablet drop frames; a total image-size budget is enforced by a test (Task 3).

---

### Task 1: Serve WebP

**Files:**
- Modify: `constants.py` (`Mime`), `ksenia/request.py:20-30` (`CONTENT_TYPES`)
- Test: `tests/test_server.py`

**Interfaces:**
- Produces: `Mime.WEBP == "image/webp"`; `request.CONTENT_TYPES[".webp"] is Mime.WEBP`.

- [ ] **Step 1: Write the failing test** `test_webp_files_are_served_as_webp` in `tests/test_server.py`: write a tiny `dog-test.webp` into the test context's served `www` (use the same mechanism `test_pages_use_separate_script_and_style_files` relies on, or a temp `www/` next to the exe override), GET `/dog-test.webp`, assert 200 and `image/webp` in `Content-Type`.
- [ ] **Step 2: Run** `uv run dev.py test tests.test_server.TestServer.test_webp_files_are_served_as_webp`. Expected: FAIL (`application/octet-stream`).
- [ ] **Step 3: Add** `Mime.WEBP` and the `.webp` entry.
- [ ] **Step 4: Run it again**; expected PASS.
- [ ] **Step 5: Commit** (`feat: serwowanie plików WebP`).

### Task 2: Art intake checker (`tools/art_intake.py`)

**Files:**
- Create: `tools/art_intake.py`, `tests/test_art_intake.py`
- Modify: `dev.py` (new task `art-check`), `scripts/generate-codebase-index.py` (`ANNOTATIONS`)

**Interfaces:**
- Consumes: rig data from Task 3 (`www/dog-rig.json`), but the checker takes a plain dict so it is testable first.
- Produces:
  - `@dataclass Issue(layer: str, code: str, message: str)` with `code` one of `NOT_IMAGE`, `NO_ALPHA`, `FAKE_CHECKERBOARD`, `BACKGROUND_FRINGE`, `NO_MARGIN`, `WRONG_SIZE`, `WRONG_ASPECT`.
  - `check_layer(name: str, path: str, spec: dict) -> list[Issue]` where `spec` has `width`, `height` (target px) and optional `key_color` (hex string).
  - `remove_flat_background(path: str, out_path: str, key_color: str, tolerance: int = 24) -> None` writes a PNG with real alpha.
  - `main(argv) -> int` for `uv run dev.py art-check <folder>`: prints one pass/fail line per layer with the reason, exit 1 if any fail.

- [ ] **Step 1: Write failing tests** in `tests/test_art_intake.py`, building images with Pillow in a temp dir:
  - `test_opaque_image_has_no_alpha`: an RGB PNG -> `NO_ALPHA`.
  - `test_baked_in_checkerboard_is_rejected`: an RGBA image that is fully opaque with a grey/white 16 px checker pattern in the corners -> `FAKE_CHECKERBOARD`.
  - `test_clean_cutout_passes`: a cream disc on a fully transparent background, 12 px transparent margin -> `[]`.
  - `test_light_fringe_is_flagged`: same disc with a 2 px opaque white ring at the edge -> `BACKGROUND_FRINGE`.
  - `test_no_transparent_margin`: disc touching the image edge -> `NO_MARGIN`.
  - `test_wrong_aspect`: image with a different aspect than the spec -> `WRONG_ASPECT`.
  - `test_flat_green_background_is_keyed_out`: disc on `#00ff00` -> after `remove_flat_background` the corner pixel alpha is 0, the disc centre alpha is 255, and `check_layer` passes.
- [ ] **Step 2: Run** `uv run dev.py test -k art_intake`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** the functions in `tools/art_intake.py`. Fringe check: compare the colour of pixels with alpha in 1..254 on the silhouette edge against the layer's interior median; flag when the edge is markedly lighter or equals `key_color`. Checkerboard check: opaque pixels in all four corners with two alternating near-grey tones. Add the `art-check` entry to `dev.py` `TASKS` and `("tools", "dev tools for the art pipeline (not shipped in Ksenia.exe)")` to `ANNOTATIONS`.
- [ ] **Step 4: Run** the tests; expected PASS. Run `uv run dev.py check`.
- [ ] **Step 5: Commit** (`feat: kontrola grafik warstw pieska`).

### Task 3: Rig data, placeholder art and consistency guard

**Files:**
- Create: `www/dog-rig.json`, `tools/make_placeholders.py`, `www/dog-*.webp` (generated placeholders), `tests/test_dog_rig.py`

**Interfaces:**
- Produces `www/dog-rig.json` (the single source of truth):
  - `"viewBox": [0, 30, 300, 300]` (same as `#dogSvg`).
  - `"layers"`: an object keyed by layer name (`tail`, `body`, `pawL`, `pawR`, `collar`, `tag`, `head`, `earL`, `earR`, `shadow`, plus face layers `eyes`, `lids`, `pupils`, `brows`, `mouth`, `tongue`, `blush`). Each has `file` (a `dog-<name>.webp` or a `{variant: file}` map for variant layers), `x`, `y`, `width`, `height` in viewBox units, `pivot: [x, y]`, `parent` (a group id: `tail`, `dog`, `head`, `earL`, `earR`, `pawL`, `pawR`), `z`, and `px` (target pixel size for the artist, about 2x display size).
  - `"variants"`: `eyes` (`open`, `closed`, `happy`, `wide`, `sad`), `brows` (`neutral`, `raised`, `worried`, `relaxed`), `mouth` (`closed`, `open1`, `open2`, `open3`, `smile`, `sad`), `collar` (`pink`, `blue`, `green`).
  - `"moods"`: for each of `""`, `think`, `wow`, `sad`, `sleep`, `listen`, `joy` the `eyes`/`brows`/`mouth` variant chosen. `""` is neutral.
  - `"mouthLevels"`: thresholds mapping a 0..1 open level to `closed`/`open1`/`open2`/`open3`.
  - `"budget"`: `{"maxTotalBytes": 3145728}`.
- `tools/make_placeholders.py`: writes coloured, labelled placeholder WebP files for every file named in the rig, at each layer's `px` size, so the page renders before real art exists. Real art later overwrites the same file names.

- [ ] **Step 1: Write failing tests** in `tests/test_dog_rig.py`:
  - `test_every_layer_file_exists_in_www`: each `file` in the rig exists in `www/`.
  - `test_every_layer_file_is_cached_by_the_service_worker`: each `/<file>` and `/dog-rig.json`, `/dog-rig.js` appears in `SHELL` in `www/sw.js` (parse the JS list with a regex).
  - `test_rig_parent_groups_exist_in_html`: each layer's `parent` id exists in `www/ksenia.html`.
  - `test_moods_cover_every_mood_and_use_existing_variants`: the `moods` keys equal the `MOODS` list in `www/ksenia.js` plus `""` and `joy`; every variant named exists in `variants`.
  - `test_total_image_weight_within_budget`: sum of the file sizes of all layer images <= `budget.maxTotalBytes`.
  - `test_layer_images_match_declared_pixel_size`: each image's Pillow size equals the layer's `px`.
- [ ] **Step 2: Run** `uv run dev.py test -k dog_rig`. Expected: FAIL.
- [ ] **Step 3: Write** `www/dog-rig.json` with coordinates measured from the current SVG (`#head` pivot `150,170`, `#tail` pivot `212,258`, `#dog`/`#jumper`/`#walker` pivot `150,318`, `#pawL` `124,236`, `#pawR` `176,236`, face positions from the current ellipses). Implement `tools/make_placeholders.py` and run it. Tests that need Task 4-5 files (`sw.js`, the HTML groups) stay failing until those tasks; keep this task's commit to the tests that can pass and mark the others `skip` with a reason that Task 4/5 removes.
- [ ] **Step 4: Run** the tests; the unskipped ones PASS.
- [ ] **Step 5: Commit** (`feat: opis warstw pieska i grafiki zastępcze`).

### Task 4: Prompt pack and model qualification (`tools/prompt_pack.py`)

**Files:**
- Create: `tools/prompt_pack.py`, `docs/art/prompt-pack.md` (generated), `docs/art/model-qualification.md`, `tests/test_prompt_pack.py`
- Modify: `dev.py` (task `art-prompts`)

**Interfaces:**
- Consumes: `www/dog-rig.json`.
- Produces: `build_prompt_pack(rig: dict) -> str` (Markdown). For every layer and variant: name, file, target `px`, pivot, what must overlap neighbours, background (`transparent` or flat `#00ff00`), reference image to attach, and a generic prompt. Written in Polish for the owner where he reads it; prompts themselves in English (image models).

- [ ] **Step 1: Write failing tests**: `test_every_layer_and_variant_is_in_the_pack` (every layer name, variant file and its `px` string appears); `test_pack_says_how_to_handle_no_transparency` (contains the flat background colour and the words for the fallback path); `test_pack_lists_layers_in_the_agreed_order` (reference dog, body, head, ears, tail, paws, face variants, collar variants).
- [ ] **Step 2: Run** `uv run dev.py test -k prompt_pack`. Expected FAIL.
- [ ] **Step 3: Implement** `build_prompt_pack` and a `main` that writes `docs/art/prompt-pack.md`. Write `docs/art/model-qualification.md` by hand: the four test images (full dog from text; same dog edited to a new expression; one part on transparent or flat background; one hidden-area fill), the pass/fail rule for each, and how to send results to Claude. It makes no claim about what any specific model supports.
- [ ] **Step 4: Run** tests; PASS. Generate the pack and read it once for sense.
- [ ] **Step 5: Commit** (`docs: paczka promptów i test modeli graficznych`).

### Task 5: Renderer and structure (`www/dog-rig.js`, `www/ksenia.html`)

**Files:**
- Create: `www/dog-rig.js`
- Modify: `www/ksenia.html` (group skeleton with `<image data-layer>` elements, script tag), `www/sw.js`
- Test: `tests/test_dog_rig.py` (un-skip the Task 3 tests), `tests/test_server.py` (the page links `dog-rig.js`)

**Interfaces:**
- Produces, on `window.DogRig`: `ready: Promise<void>` (resolves when the rig is loaded and every layer image has decoded); `setFace({eyes?, brows?, mouth?, collar?}): void`; `setMouthLevel(level: number): void` (0..1, uses `mouthLevels`); `setMood(mood: string): void` (applies the `moods` entry); `setBlink(on: boolean): void`; `setPupilOffset(x: number, y: number): void`.
- Consumes: `dog-rig.json`.

- [ ] **Step 1: Write failing tests**: the un-skipped Task 3 tests, plus `test_child_page_loads_the_rig_script` (GET `/`: HTML contains `src="/dog-rig.js"`; GET `/dog-rig.js` and `/dog-rig.json` return 200 with the right types).
- [ ] **Step 2: Run** `uv run dev.py test -k "dog_rig or child_page_loads"`. Expected FAIL.
- [ ] **Step 3: Implement.** In `ksenia.html`, keep the group ids (`walker`, `jumper`, `dog`, `tail`, `head`, `earL`, `earR`, `pawL`, `pawR`, `collar`, `tag`, `pupils`, `lids`, `jaw`, `tongue`) and replace the ellipse/curl art in them with `<image data-layer="...">` placeholders; keep the wardrobe `acc-*` groups, the blush ellipses and the hearts unchanged for now. `dog-rig.js` fetches the rig, sets each image's `href`, `x`, `y`, `width`, `height` and the parent's `transform-origin` from `pivot`, and shows the stage only after every image has decoded; if loading fails after a bounded wait (10 s), it still reveals the page so the child sees the controls. Add `/dog-rig.js`, `/dog-rig.json` and every layer file to `SHELL` and bump `CACHE`.
- [ ] **Step 4: Run** the tests, `uv run dev.py check`, then open the demo (`uv run dev.py demo`) with Playwright and take a screenshot to confirm the placeholder dog appears.
- [ ] **Step 5: Commit** (`feat: renderer warstw pieska`).

### Task 6: Wire behaviour to the rig (`www/ksenia.js`)

**Files:**
- Modify: `www/ksenia.js` (`setMouth`, blink, pupils, `setMood`, `showEmotion`, `wearItems`, petting/blush)

**Interfaces:**
- Consumes: `DogRig.setMouthLevel`, `setBlink`, `setPupilOffset`, `setMood`, `setFace` (Task 5).
- Produces: unchanged public behaviour of `setMouth(open)`, `setMood(m)`, `wearItems(ids)`, `startTalking`/`stopTalking`; the `COLLARS` map now selects a collar variant (`pink`/`blue`/`green`) instead of an SVG fill.

- [ ] **Step 1: Write failing tests** for what Python can see: `test_ksenia_js_no_longer_generates_curls` (no `curl(`/`fur(` calls remain in `www/ksenia.js`); `test_collar_ids_map_to_rig_variants` (each wardrobe collar id in `ksenia/bones.py` `WARDROBE` with slot `obroza` has a variant in the rig `collar` variants).
- [ ] **Step 2: Run** `uv run dev.py test -k "curls or collar_ids"`. Expected FAIL.
- [ ] **Step 3: Implement.** Replace the setters with calls into `DogRig`; delete the fur/curl generation block and the SVG-specific `blushes` opacity handling only if the blush becomes a raster layer, otherwise keep it. `startTalking`/`stopTalking`, the cloud-voice analyser loop and the tablet-voice path keep calling `setMouth` unchanged. When a mood is set while talking, the mouth level wins over the mood's mouth variant (pin this rule with a comment).
- [ ] **Step 4: Run** tests and `uv run dev.py check`.
- [ ] **Step 5: Commit** (`feat: zachowania pieska sterują warstwami`).

### Task 7: Motion pass (`www/ksenia.css`)

**Files:**
- Modify: `www/ksenia.css`

**Interfaces:** keeps every selector and class name in use (`#head.talk`, `.flop`, `#tail.fast`, `svg.think|wow|sad|sleep|listen`, `#jumper.joy`, `.walking`, `#walker.leave|back|gone`, `.trick`, `.spin|beg|paw|dance`, `#pawL`, `#pawR`) and every duration the JS timers rely on (`TRICKS[*].ms`, joy 1400 ms).

- [ ] **Step 1: Write the check** as a Playwright run against the demo server, recorded as a checklist in `docs/art/verification.md`: each mood, joy, each trick, walk away and back, talking, petting, each wardrobe item, blink; for each, a screenshot and the computed `transform` of the moving parts at two times.
- [ ] **Step 2: Run** it against the current CSS to capture the baseline. Expected: baseline screenshots exist.
- [ ] **Step 3: Rewrite the keyframes** with multi-step easing, overshoot, squash and stretch, and offsets between head, ears and tail. `prosi` and `taniec` fake standing with a taller stretched body, lifted paws and a shifted head (no extra art). Animate only `transform` and `opacity`.
- [ ] **Step 4: Re-run** the checklist; compare against baseline; confirm the trick and joy durations still match the JS timers.
- [ ] **Step 5: Commit** (`feat: nowa animacja pieska`).

### Task 8: Wardrobe fit

**Files:**
- Modify: `www/ksenia.html` (the `acc-*` groups), `www/dog-rig.json` (anchors)

- [ ] **Step 1: Write failing test** `test_wardrobe_overlays_have_an_anchor_in_the_rig`: every `acc-<id>` group in `www/ksenia.html` matches an id in `WARDROBE` and has an anchor entry in the rig naming its parent group.
- [ ] **Step 2: Run** it; expected FAIL.
- [ ] **Step 3: Implement.** Re-place the cap, sunglasses, bandana and spider tag overlays on the placeholder geometry, parented to `head` or `collar` so they move with the part; add a light shading (a gradient and soft shadow) so they are not flat next to raster art. Anchors are re-checked in Task 9 after the real art lands.
- [ ] **Step 4: Run** the test; screenshot each item worn.
- [ ] **Step 5: Commit** (`feat: akcesoria pasują do nowej grafiki`).

### Task 9: Real art, guided with the owner (process, no new code)

**Files:**
- Modify: `www/dog-*.webp` (replace placeholders), `www/dog-rig.json` (re-measured pivots and anchors)

This task is a loop with the owner, in the order from the spec: reference dog, body, head, ears, tail, paws, face variants, collar variants.

- [ ] **Step 1: Qualify the models.** The owner follows `docs/art/model-qualification.md` for each candidate model and sends the four images. Claude records pass or fail per item and recommends a model per job. Nothing is assumed beforehand.
- [ ] **Step 2: Reference dog.** Generate the reference (cream curly puppy, collar and tag; style may be new). The owner and Claude agree on one.
- [ ] **Step 3: Layer loop.** For each layer: the owner generates it from the prompt pack, runs `uv run dev.py art-check <folder>` (or sends the files to Claude), fixes what fails, and the layer is converted to WebP at the declared `px` into `www/`. After each layer Claude renders the assembled dog and sends a screenshot.
- [ ] **Step 4: Fit.** Re-measure pivots and wardrobe anchors on the real art; update `dog-rig.json`.
- [ ] **Step 5: Verify** with the Task 7 checklist, all states, then `uv run dev.py test` and `uv run dev.py check`.
- [ ] **Step 6: Commit** the art in small commits per group (`grafika: <grupa warstw>`).

### Task 10: Remove the old dog, document, open the PR

**Files:**
- Modify: `www/ksenia.html` (delete leftover SVG art and gradients), `CLAUDE.md` (architecture note: the dog is raster layers described by `dog-rig.json`; the "New emotion" line gains `dog-rig.json` moods), `README.md` if it describes the drawing

- [ ] **Step 1: Delete** unused SVG art, gradients, `feTurbulence` filter and curl code; confirm with `rg` that nothing references them.
- [ ] **Step 2: Run** `uv run dev.py fix`, `uv run dev.py check`, `uv run dev.py test`; all pass.
- [ ] **Step 3: Check the build still includes the files:** `www` is added whole by `build.py` (`--add-data www`), so the images ship; confirm by listing the PyInstaller data after `uv run dev.py build`, or note it as a CI/Windows check.
- [ ] **Step 4: Real tablet check** (cannot be proven on the laptop): load the page from the tablet over HTTPS, watch the idle and talking animation for dropped frames, confirm the dog shows with the PC offline (service worker cache), and report the result. The PR is not merged before this.
- [ ] **Step 5: Push and open the PR** with `gh pr create` (Polish title and description). Do not merge.
