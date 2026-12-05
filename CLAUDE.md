# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Ksenia is a voice-chat puppy assistant for a child of about 9. A Windows PC runs the server (shipped as a single `Ksenia.exe`); an Android tablet only displays the web page in Chrome. Claude is the conversation model; Azure/ElevenLabs provide cloud voices.

Language rules:

- The **app interface is in Polish**: every string the child or parent sees or hears, including error messages, and Ksenia's prompt.
- The **code is in English**: identifiers, comments, file names and API routes. Use English for new JSON fields; some existing ones are still Polish and stay that way unless asked.
- **Stored data and external names stay Polish**: database tables, columns and values, `ustawienia.json` keys, the `dane/` folder and its files, `KSENIA_DANE` / `KSENIA_PORT`, Claude's reply schema keys, page addresses, browser storage keys and the `--konsola` flag. Renaming one would break existing installations.
- Commit messages and the README are in Polish.

## Commands

```sh
uv sync                                       # create .venv and install deps (uv run does it automatically)
uv run dev.py                                 # list the tasks below (dev.py is the single entry point; extra args pass through)
uv run dev.py test                            # all tests (Claude/TTS stubbed; no keys or internet)
uv run dev.py test tests.test_server.TestServer.test_pages   # single test
uv run dev.py test -k chat                    # tests matching a substring
uv run dev.py demo                            # fake-Claude server on http://localhost:8799 (KSENIA_PORT overrides)
uv run dev.py run --konsola                   # real server, ports 8765 (http) / 8443 (https)
uv run dev.py check                           # ruff check + ruff format --check + mypy + Biome (JavaScript lint; needs Node, skipped with a warning without it)
uv run dev.py fix                             # ruff --fix + ruff format + Biome safe fixes
uv run dev.py lint-js                         # only the JavaScript linter
uv run dev.py hooks                           # install the git hooks
uv run dev.py build                           # test, PyInstaller -> Ksenia/Ksenia.exe (same as uv run build.py / build.bat)
```

The older direct commands (`uv run python -m unittest discover -s tests`, `uv run python tests/demo.py`, `uv run build.py`) still work. Keep `dev.py` in step if you add a dev task.

Ruff (lint + format) and mypy are configured in `pyproject.toml`; `.pre-commit-config.yaml` runs Ruff on commit and mypy + tests on push (`uv run pre-commit install --hook-type pre-commit --hook-type pre-push`). Run `uv run dev.py fix` and `uv run dev.py check` before pushing. `tests/test_tray.py` cannot import `pystray` on headless Linux (pre-existing).

**Importing `ksenia_server` has no side effects**: the data folder is chosen and created by `init(data_dir=None)` (called by `main()`; defaults to `KSENIA_DANE`, else `./dane`). Until then `DATA_DIR` and the paths derived from it are `None` and `db()` / `save_settings()` raise. Tests get a temporary folder from `tests/isolation.py` (`init(tmp)`), `demo.py` does the same; never call `init()` without an argument in a test.

## No real API keys during development or testing

Never use a real API key that gives access to an external service (Anthropic, Azure, ElevenLabs or any other) while developing or testing. Replace every external call with a dummy implementation, as `tests/` and `tests/demo.py` do, and use obviously fake key values.

This also means: do not read keys from `dane/`, do not run the app against `dane/` (set `KSENIA_DANE` to a temp directory), and pass the same rule to any subagent.

## Workflow

All development is done in feature branches, never directly on `main`. Update `main` (`git pull`) before creating a branch.

The project is hosted on GitHub. When the work on a branch is finished, push it and open a new pull request with the `gh` CLI (`gh pr create`).

## Architecture

- `ksenia_server.py` — the backend, on the stdlib `ThreadingHTTPServer`: settings, SQLite, TTS/STT, parent limits, Claude conversation, parent panel, export, routing (`Handler`), startup.
- `constants.py` — shared constants grouped in plain classes (roles, modes, emotions, block reasons, state keys, voice providers, usage counters, date and WAV formats, MIME types). Many values are stored in the database or read by `www/`. Limits used in one place stay next to their code.
- `utils.py` — small stdlib-only helpers (LAN address probe, atomic file write, time formatting), shared with `certificates.py`.
- `certificates.py` — home CA with Name Constraints (LAN ranges and this computer's names only) plus the server certificate, reissued when the IP changes or expiry nears.
- `tray.py` — Windows tray icon. It does not import the server: `main()` passes the running server module to `tray.run(app, srv, srv_https)`, which stores it in `tray.ks` (tests set `tray.ks = ks`), so state like tokens, `CERT` and `TABLET` is shared.
- `www/` — vanilla HTML/CSS/JS with no build step: `ksenia.html` + `ksenia.css` + `ksenia.js` (child screen: SVG dog, speech, camera, games), `ustawienia.html` + `ustawienia.css` + `ustawienia.js` (parent panel), PWA files. CSS and JS are separate files linted by Biome (`biome.json`, `package.json`); files are served flat by base name from `www/`. `instaluj-certyfikat.html` keeps its style and script inline on purpose: it is served on plain http before the tablet trusts the certificate, and other `www/` files are redirected to https. A `www/` folder next to the exe overrides the bundled one. The root-level `ksenia.html` is empty and is not what gets served.

### Conversation flow

`POST /api/chat` → `chat()`: availability check (`check_availability`) → pick or open a session → last N messages as context → `ask_claude()` → store reply, token usage and bones. Claude must answer in the JSON shape `REPLY_SCHEMA` (`tekst`, `emocja`, `kosteczka`, `czeka_na_odpowiedz`). The tablet then asks `/api/tts` for audio (cached in `dane/cache_glosu`) and animates the dog.

Messages with role `notatka` (prefixed `[Notatka]`) are generated by the app (game start, idle prompting) and count toward the daily message limit.

Tests and `demo.py` work by replacing the module-level `ask_claude` and `PROVIDERS` entries, so keep external calls behind those.

### Changes that span several places

- **New setting**: add to `DEFAULTS` (the save endpoint ignores other keys); add to `SECRET_SETTINGS` / `NUMERIC_SETTINGS` / `API_KEY_SETTINGS` / `SETTING_VALIDATORS` as needed; expose via `tablet_status()` if the tablet needs it; add the field to `www/ustawienia.html`.
- **New parent-only endpoint**: add its path to the token-gated tuple in `do_GET` or `do_POST`. A route not listed there is open to anyone on the network.
- **New game**: `Mode` in `constants.py`, `MODES`, the games section of `SYSTEM_PROMPT`, a `data-mode` button in `www/ksenia.html`, and its label in `MODE_NAMES` in `www/ustawienia.html`.
- **New emotion**: `Emotion` (including `Emotion.ALL`) in `constants.py`, `SYSTEM_PROMPT`, the mood mapping and CSS in `www/ksenia.html`, and the icon (`EMO`) in `www/ustawienia.html`.
- **New model**: `Model` in `constants.py`, `MODELS` (prices drive the usage-cost report; README has a cost table too). `ask_claude` selects the refusal-fallback beta call by model-ID prefix (`MODELS_WITH_FALLBACK`).
- **New Python dependency or data file**: also check the PyInstaller flags in `build.py` (and `pyproject.toml` + `uv.lock`) (`--add-data`, `--hidden-import`).
- **Changing the cached PWA shell** (including adding a CSS/JS file the main page loads): update `SHELL` and bump `CACHE` in `www/sw.js`.

## Constraints

- API keys and the parent PIN stay on the PC. `SECRET_SETTINGS` values are returned masked (`MASK`), and nothing secret may reach the tablet.
- Tokens must not leak into logs or page URLs; the PIN is never put in a URL.
- `dane/` (conversations, photos, keys, CA private key) is gitignored and holds a child's data.
- The child's interests are entered by the parent in the panel; do not hardcode personal details.
- `SYSTEM_PROMPT` carries the child-safety rules (no personal data, redirect hard topics to a parent). Replies are read aloud, so it forbids lists, emoji and symbols.
- HTTPS is required on the tablet for microphone and camera; plain HTTP redirects pages to HTTPS, and `/api/*` is refused there with 403 while HTTPS runs, except the certificate endpoints (`/api/certificate`, `/api/certificate.crt`, `/ksenia-ca.crt`), the certificate pages and `/polacz`.
- The runtime target is Windows (SQLite connections are always closed by `db()`, `SO_REUSEADDR` is off on `nt`, `winreg` is imported lazily). Keep the server importable on other platforms.
