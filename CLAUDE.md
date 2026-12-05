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

Ruff (lint + format) and mypy are configured in `pyproject.toml`; mypy checks function bodies (`check_untyped_defs = true`) as on Windows (`platform = "win32"`), so Windows-only calls type-check on any OS; use `ctx.paths.x` where a data-folder path is needed; `.pre-commit-config.yaml` runs Ruff on commit and mypy + tests on push (`uv run pre-commit install --hook-type pre-commit --hook-type pre-push`). Run `uv run dev.py fix` and `uv run dev.py check` before pushing. `tests/test_tray.py` cannot import `pystray` on headless Linux (pre-existing).

**Importing the `ksenia` package has no side effects, and the package has no module-level mutable state**: everything one running Ksenia owns lives in an `AppContext` (`ksenia/context.py`), built by `AppContext.create(data_dir=None)` (called by `app.main()`; defaults to `KSENIA_DANE`, else `./dane`; it creates the folder and loads the settings). The context holds `paths`, `settings`, `database`, `auth` (tokens, PIN lockout), `tablet` (last tablet seen), `connection` (certificate info, why HTTPS did not start), `voice_cache`, `tts_providers` and `last_error`, and `ctx.provider()` builds the AI provider from the live settings. Servers carry it as `server.ctx` (`app.HttpServer(address, handler, ctx)`; handlers read `self.ctx`), the tray gets it in `tray.run(ctx, srv, srv_https)`, and services take it as their first argument (`limits.check_availability(ctx, ...)`, `conversation.chat(ctx, ...)`, `voice.synthesize(ctx, ...)`). Two contexts can live in one process. TTS providers get only the settings (and the voice list cache) they need, not the whole `ctx`. Tests build one per test or class with `isolation.new_context()` (a temporary folder); `demo.py` creates its own; never call `AppContext.create()` without an argument in a test.

## No real API keys during development or testing

Never use a real API key that gives access to an external service (Anthropic, Azure, ElevenLabs or any other) while developing or testing. Replace every external call with a dummy implementation, as `tests/` and `tests/demo.py` do, and use obviously fake key values.

This also means: do not read keys from `dane/`, do not run the app against `dane/` (set `KSENIA_DANE` to a temp directory), and pass the same rule to any subagent.

## Workflow

All development is done in feature branches, never directly on `main`. Update `main` (`git pull`) before creating a branch.

The project is hosted on GitHub. When the work on a branch is finished, push it and open a new pull request with the `gh` CLI (`gh pr create`).

## Architecture

- `start.py` — entry point (`uv run start.py`, and the PyInstaller script); calls `ksenia.app.main()`.
- `ksenia/` — the backend package, on the stdlib `ThreadingHTTPServer`. Modules, bottom-up: `paths` (program folders and the frozen `Paths` dataclass with plain `str` fields, built by `Paths.for_data_dir()`), `network` (`Connection`: certificate info and the HTTPS error; `TabletTracker`: the last tablet seen; `lan_address`), `settings` (the `Settings` class: the values, `Settings.load()`/`read_or_create()`/`save()`, `masked()`, typed accessors such as `daily_limit`, `ai_provider`; validation stays in `settings_form`, which sits above `settings`), `database` (the `Database` class: connection, schema and all SQL as named methods returning dataclasses such as `StoredMessage`; `Database.transaction()` groups steps; no raw SQL or row tuples outside this module, tests excepted), `auth` (PIN format; the `Auth` class: session tokens and PIN lockout; `login()` / `set_first_pin()` raise `LoginError`), `voice` (`TtsProvider` interface with `AzureTts`/`ElevenTts` built by `build_providers(settings, cache)` and held in `ctx.tts_providers`; `synthesize()`/`list_voices()` only loop over them, and a provider's `changes_pitch` decides whether pitch/rate enter the cache key; Azure STT; `speak()`, `transcribe()`, `clear_cache()`; `VoiceListCache`), `limits` (hours, daily limit, play time, pauses, parsing of the pause/add-minutes values), `claude` (prompt, reply schema, `ChatResult`, Claude API call), `openai_compat` (LM Studio and OpenAI), `providers` (`ChatProvider` interface, `ClaudeProvider`, `provider_for(values)`, `provider_to_check(ctx, data)`), `context` (`AppContext`, see above), `conversation` (`chat()` as a short orchestration of steps: `check_allowed`, `prepare_message`, `build_context`, `merge_user_message`, `store_question`, `store_reply`, `record_usage`, `award_bone`; photos, `chat_from_request`, `tablet_status`), `reports` (parent conversations, history, usage), `pages` (export, QR, connect page), `settings_form` (validating and saving settings), `request` (`Request`: the one HTTP request as routes see it, with the response helpers), `routes` (the route table), `handler` (access checks, the https redirect and dispatch), `app` (servers, HTTPS, `main()`). Modules call each other as `module.name(...)` (never `from module import name`), so a test can replace one function or value on its module. A module must not import one above it; modules below `context` name `AppContext` in annotations only, under `TYPE_CHECKING`.
- Routes: `routes.py` holds the route table. Each endpoint is a function registered with `@get(path, access=...)` or `@post(path, access=...)`, taking `(req, query)` or `(req, data)`, where `req` is a `request.Request` (`req.ctx`, `req.send/ok/error/attachment/file`, `req.client_ip`, `req.token()`, `req.int_param()`; routes never touch the `Handler`). A route only maps the request to a service call and the service's errors to status codes; key checks, validation and parsing belong in the services. `Access.PARENT` needs the parent token, `Access.OPEN` is the tablet (refused/redirected on plain http while https runs), `Access.PLAIN_HTTP` is certificate set-up only. `handler.Handler` looks the path up in `GET_ROUTES` / `POST_ROUTES`; unknown `www/` file names are served as before.
- `constants.py` — shared constants grouped in plain classes (roles, modes, emotions, block reasons, state keys, voice providers, usage counters, date and WAV formats, MIME types). Many values are stored in the database or read by `www/`. Limits used in one place stay next to their code.
- `utils.py` — small stdlib-only helpers (LAN address probe, atomic file write, time formatting), shared with `certificates.py`.
- `certificates.py` — home CA with Name Constraints (LAN ranges and this computer's names only) plus the server certificate, reissued when the IP changes or expiry nears.
- `tray.py` — Windows tray icon. It works on the `AppContext` it is given (tablet, connection, auth, settings, paths) and imports the `ksenia` modules it needs (`limits`, `network`, `pages`, `paths`); `main()` calls `tray.run(ctx, srv, srv_https)`.
- `www/` — vanilla HTML/CSS/JS with no build step: `ksenia.html` + `ksenia.css` + `ksenia.js` (child screen: SVG dog, speech, camera, games), `ustawienia.html` + `ustawienia.css` + `ustawienia.js` (parent panel), PWA files. CSS and JS are separate files linted by Biome (`biome.json`, `package.json`); files are served flat by base name from `www/`. `instaluj-certyfikat.html` keeps its style and script inline on purpose: it is served on plain http before the tablet trusts the certificate, and other `www/` files are redirected to https. A `www/` folder next to the exe overrides the bundled one. The root-level `ksenia.html` is empty and is not what gets served.

### Conversation flow

`POST /api/chat` → `conversation.chat()`: availability check (`limits.check_availability`) → pick or open a session → last N messages as context → `providers.provider_for().ask()` → `ChatResult` → store reply, token usage and bones. Claude must answer in the JSON shape `REPLY_SCHEMA` (`tekst`, `emocja`, `kosteczka`, `czeka_na_odpowiedz`). The tablet then asks `/api/tts` for audio (cached in `dane/cache_glosu`) and animates the dog.

Messages with role `notatka` (prefixed `[Notatka]`) are generated by the app (game start, idle prompting) and count toward the daily message limit.

Tests and `demo.py` work by replacing `claude.ask_claude` (it returns a `ChatResult`) or `providers.provider_for` (a fake `ChatProvider`; it takes the settings dictionary), and the `ctx.tts_providers` entries (fake `voice.TtsProvider` objects), so keep external calls behind those (and call them as `claude.ask_claude(...)`, not via a `from` import).

- **New TTS provider**: a `voice.TtsProvider` subclass (`name`, `changes_pitch`, `list_voices`, `synthesize`), added to `voice.build_providers()` and `Provider` in `constants.py`; `synthesize()` needs no change.
- **New AI provider**: a class with `ask`, `check`, `is_configured`, `model_label`, `usage_keys`, `missing_message` (see `providers.ChatProvider`), a branch in `providers.provider_for()` and the new `Usage` counters. `conversation.chat()` needs no change.

### Changes that span several places

- **New setting**: add to `DEFAULTS` (the save endpoint ignores other keys); add to `SECRET_SETTINGS` / `NUMERIC_SETTINGS` / `API_KEY_SETTINGS` / `SETTING_VALIDATORS` as needed; expose via `tablet_status()` if the tablet needs it; add the field to `www/ustawienia.html`.
- **New endpoint**: add a function to `ksenia/routes.py` with `@get(...)` / `@post(...)` and an explicit `access=`. Parent-only data must use `Access.PARENT`; add the path to `PARENT_GET` / `PARENT_POST` in `tests/test_routes.py`, which pins the parent routes.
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
