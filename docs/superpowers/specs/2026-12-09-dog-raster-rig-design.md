# Ksenia dog: layered raster rig (design)

Status: draft for approval. Branch `dog-raster-rig`.

## Intent and why

The owner (the parent) asked whether the puppy can look better and show emotion better, with tricks that are more animated. Today the dog is hand-drawn SVG shapes moved by CSS keyframes. Every emotion is a rigid rotation of an ear or the head. The face never changes shape. The art looks flat, and the owner expects the current result to be weak.

Goal: replace the dog's art and motion with a **layered raster cutout puppet** built from AI-generated transparent images, with swappable face parts, so the dog looks better and moves more expressively. **No new behaviour**: the dog does exactly what it does today.

## Goals

- Better-looking dog: raster art with real shading and fur, in place of the flat SVG ellipses.
- Expressive face: swappable eyes, eyebrows and mouth shapes per emotion, instead of rotated ears only.
- Smoother, more natural motion: overshoot, follow-through, squash and stretch, offsets between parts.
- Mouth follows the real loudness of the cloud voices (already true today) and stays plausible on the tablet voice.
- I (Claude) can write, tune and verify the whole rig from text files and headless-browser screenshots. No GUI editor.
- Keeps working as a PWA on the tablet: no build step, files served flat from `www/`.

## Non-goals

- No new dog behaviours, tricks, emotions, moods or shop items.
- No change to the server, the reply schema, the database or settings.
- No mesh warping or game-engine renderer (a later upgrade, not part of this).
- No viseme-accurate lip-sync (needs server timing data).
- No change to the dog's *role*: still a front-facing puppy in the same place on the child screen.

## Anti-goals (a failure even if it technically works)

- Slower or choppier on the tablet than today.
- Visible seams, gaps or misaligned parts when a part moves.
- Any existing behaviour silently lost or looking broken (see the list below).
- The dog no longer looking like Ksenia, so the child doesn't recognise her.

## Constraints

- `www/` is vanilla HTML/CSS/JS with no build step. Linted by Biome. Files are served flat by base name from `www/`. New images must be reachable by that rule and added to `SHELL` in `www/sw.js` with `CACHE` bumped (CLAUDE.md rule), or cached by a deliberate scheme.
- App interface strings are Polish; code, comments and file names are English. Existing Polish IDs stay (`obroza_niebieska`, `pajaczek`, trick ids, `emocja` values, mood class names are internal and may be kept).
- Stored and wire values do not change: trick ids, wardrobe ids, emotion values.
- No real API keys or `dane/` while developing; demo server `uv run dev.py demo` (fake Claude) is the way to see it.
- Windows `Ksenia.exe` ships `www/` via PyInstaller `--add-data`; the images are data files, so `build.py` must still include them.
- Work in a feature branch and open a PR; never commit to `main`.

## Behaviours that must be preserved

Verified in `www/ksenia.js`, `www/ksenia.css`, `www/ksenia.html`, `ksenia/bones.py`:

- **Idle:** breathing, occasional head tilt, blinking every ~3.8 s, pupils looking around every ~2 s, occasional panting with the tongue out, tail wagging, collar tag swinging.
- **Talking:** head bob, ears flopping, fast tail, mouth opening (jaw + tongue). Cloud voice: mouth driven by the audio analyser. Tablet voice: approximate (start/end events).
- **Moods** (class on the SVG): `think`, `wow`, `sad`, `sleep`, `listen`; plus **joy** (three jumps, hearts) and `duma` (joy plus hearts).
- **Petting:** hearts, blush up, bark, tail and ears.
- **Walk away / come back:** the whole dog shrinks and moves into the distance and returns (`#walker`), with the "away" scene shown while she is gone.
- **Shop tricks:** `obrocik` (spin), `prosi` (beg on hind legs, paws up), `lapa` (give the right paw), `taniec` (dance, paws up).
- **Wardrobe:** two collar colours, bandana, cap, sunglasses, spider tag. One item per slot. Each must look right on the new art and follow the moving part it is attached to.
- **Bones/hearts/bubble UI** around the dog stay as they are.

## Approaches considered

1. **Layered raster cutout rig, DOM/CSS + small JS (chosen).** Separate transparent layers with pivots; swappable face parts; rig described in JSON.
2. Same layers with mesh warping (PixiJS vendored). Smoother ears and tail, but adds a library and a canvas renderer and rewrites how every existing animation is triggered. Possible later upgrade.
3. Pre-rendered video/sprite clips per emotion. Richest look but no live lip-sync, heavy files, every state is a new generation, loops must blend.
4. Keep the SVG, improve face poses and easing. Cheapest, but the ceiling is the current art, which is what the owner questions.

Chosen: **1**, by the user, because better art and better motion both land without a human animator, and it is the one I can author and verify end to end.

## The design

### Layers (to be generated as transparent WebP/PNG)

Body (with front legs as separate paw layers for the tricks), head, ear L, ear R, tail, collar (+ two recolour variants), tag, shadow. Face layers with variants: eyes (open, closed, happy squint, wide, sad), eyebrows (neutral, raised, worried, relaxed), mouth (closed, 3 open levels for lip-sync, smile, sad), tongue, blush. Wardrobe items stay **vector (SVG) overlays** anchored to the moving part they sit on (head, collar), redrawn to fit the new art, because they are small and already work. (My call.)

### Rig

A `rig.json` lists each layer: image, size, pivot, parent, z-order, and which variants it has. A small JS module builds the layer tree into the stage and exposes the same hooks the page already uses today (`setMouth`, `setMood`, `startTalking` / `stopTalking`, the trick classes, `wearItems`, `walker` / `jumper`), so `ksenia.js` callers change little. (My call.)

### Motion

Idle and emotion animations are written as multi-keyframe CSS or Web Animations with overshoot and offset between head, ears and tail. Emotions select face variants plus a body/ear pose. Tricks reuse the same class names and durations as today. Lip-sync maps the amplitude level to the mouth variants.

### Delivery

- Placeholder rig first: coloured shapes standing in for each layer, with the exact layer list, sizes and pivots, so the image prompts match.
- Then real art swapped in once generated.
- Old SVG dog stays until the new rig passes the checks below (my call: removed in the same PR only when it does).
- The art images are generated by the owner/user with image models, not by the app; none are produced at runtime.

### Verification

- Headless Chromium screenshots of every state (each mood, each trick, each accessory, talking frames, walk away/back) compared against the list above, plus computed transforms/pivots for alignment.
- `uv run dev.py check` (Biome, ruff, mypy) and `uv run dev.py test` pass; `tests/` pages test still passes with the new files served.
- Run in the demo server and on a real tablet before calling it done (performance and PWA cache are not provable from the laptop).

## Left to the builder

File names and folder for the layer images, exact rig schema, easing curves, image resolution and format (WebP vs PNG), how the placeholder rig is shown, and the order of work.

## Open for the user (calls I made, please check)

- Wardrobe stays vector overlays, not raster.
- The old SVG dog is removed only when the new one passes all checks.
- Tablet-voice lip-sync stays approximate.
- Image generation and background removal are done by the user; I install nothing on the machine without asking.

## Calls made after the builder check (my calls, please check)

- **Art production:** the user generates one full-body reference dog first, then edits it into the layers (hidden areas inpainted), so parts match. Each layer needs generous overlap and bleed under its neighbours. Pivots and sizes are first fixed by the placeholder rig and then re-measured from the real art in an explicit fitting step.
- **Fallback if art is late or misaligned:** the placeholder rig and the old SVG dog stay in place; nothing ships until the art passes the screenshot checks.
- **Face variants combine independently:** eyes (variant), eyelids (blink), pupils (separate layer, so looking around keeps working), brows and mouth are separate layers, so `listen` + talking + blinking + looking around work together.
- **Wardrobe anchors:** defined in the placeholder rig and re-fitted after the art lands. The vector items get a light shading pass so they do not look flat next to raster art.
- **Delivery boundary:** one PR with the new dog complete and the old SVG removed (it stays in git history). The PR is not merged until the real-tablet check is done; no switch between two dogs (that would be new behaviour).
- **Body poses (`sleep`, `sad`):** done with transforms and face variants on the same layers, as today.

## Decisions from the user after the builder check

- **Look:** a restyle is allowed. Breed and colours stay (cream curly puppy), art style may change; the check for "still Ksenia" is that she is recognisably the same puppy (cream curly fur, collar with a tag).
- **Beg and dance:** faked with transforms of the same layers (taller stretched body, paws lifted, head shift, squash and stretch). No extra standing-pose art.

## Still open (my call until the user says otherwise)

- **Tablet model and performance budget:** unknown. Assumption: a mid-range Android tablet with a recent Chrome. Keep the layer count and image weight modest (about 20 layers, WebP, display size x2 at most), animate only `transform` and `opacity`, and measure on the real tablet before merging.

## Art pipeline: model-agnostic, guided by Claude (added at the user's request)

**Requirement:** the owner produces the art with whichever image generation models he chooses, and Claude guides him through it. The plan must not depend on one model.

**What a model must be able to do** (the qualification test below checks each item; a model that fails an item can still be used for the other jobs):

1. Generate the **full dog** (one reference image), several times, from a text prompt and, where supported, from a reference image.
2. Generate or edit **parts** (head, ears, tail, paws, face variants) that match the reference.
3. Produce output **with transparency** (transparent PNG), or on a flat plain background that can be removed cleanly. Both paths are supported:
   - *Native alpha:* used as is.
   - *Flat background:* the owner asks for a solid colour that does not occur in the dog (for example pure green or magenta). The intake tool (below) removes it and checks the fur edge.
   Opaque output with a baked-in checkerboard is rejected: it is not transparency.
4. Edit an existing image (inpaint hidden regions, change only the eyes or mouth) while keeping the rest identical.

**Qualification test per model** (about 10 minutes, owner runs it, Claude judges the results): generate the same short set of images and send them to Claude: (a) a full dog from the text prompt, (b) the same dog edited to a new pose or expression, (c) one part on a transparent or flat background, (d) one hidden-area fill. Claude reports pass or fail per item and recommends which model to use for which layer. Claude does not claim in advance what any model can do; the test decides.

**Prompt pack, written by Claude:** one document with, for every layer and variant in the rig: the exact name, target pixel size, pivot, what must overlap its neighbours, a ready-to-paste prompt (generic, so it works across models), the reference image to attach, and the expected background. A model-specific tweak is added only after the qualification test shows it is needed.

**Intake and validation tool (dev tool in the repo, not shipped in `Ksenia.exe`):** a script that takes a folder of delivered images and checks each against the rig spec: file type, size and aspect, real alpha channel (not fake checkerboard), no stray background colour at the edge, enough transparent margin, overlap and bleed present, consistent scale against the reference. It prints a pass or fail per layer with the reason, so Claude and the owner see what to regenerate. It also removes a flat background where the model gave one. It uses only libraries already in the project or ones the user approves; nothing is installed without asking.

**Guided loop:** for each layer the owner generates, sends the image to Claude, Claude checks it (the tool plus looking at it), says what to fix, and the owner regenerates. When a layer passes it goes into the rig and Claude renders a screenshot of the assembled dog. This repeats until every layer in the rig passes, in the order: reference dog, body, head, ears, tail, paws, face variants, collar variants.

**Fallbacks:** if a model cannot do transparency, use the flat-background path. If a model cannot keep parts consistent, generate the full dog at high resolution and cut the parts out of it. Cutting needs a hidden-area fill from a model that edits images. If no available model can do that, the unreachable layers are drawn as simple fills by hand; this is a last resort.

**Not decided here:** which models the owner will use. It depends on what he has access to and what they cost; he picks, and the qualification test shows whether each fits.
