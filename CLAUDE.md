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

Ruff (lint + format) and mypy are configured in `pyproject.toml`; mypy checks function bodies (`check_untyped_defs = true`) as on Windows (`platform = "win32"`), so Windows-only calls type-check on any OS; use `paths.required(paths.X)` where a data-folder path is needed (they are `str | None` until `init()`); `.pre-commit-config.yaml` runs Ruff on commit and mypy + tests on push (`uv run pre-commit install --hook-type pre-commit --hook-type pre-push`). Run `uv run dev.py fix` and `uv run dev.py check` before pushing. `tests/test_tray.py` cannot import `pystray` on headless Linux (pre-existing).

**Importing the `ksenia` package has no side effects**: the data folder is chosen and created by `settings.init(data_dir=None)` (called by `app.main()`; defaults to `KSENIA_DANE`, else `./dane`). Until then `paths.DATA_DIR` and the paths derived from it are `None` and `database.db()` / `settings.save_settings()` raise. Tests get a temporary folder from `tests/isolation.py` (`init(tmp)`), `demo.py` does the same; never call `init()` without an argument in a test.

## No real API keys during development or testing

Never use a real API key that gives access to an external service (Anthropic, Azure, ElevenLabs or any other) while developing or testing. Replace every external call with a dummy implementation, as `tests/` and `tests/demo.py` do, and use obviously fake key values.

This also means: do not read keys from `dane/`, do not run the app against `dane/` (set `KSENIA_DANE` to a temp directory), and pass the same rule to any subagent.

## Workflow

All development is done in feature branches, never directly on `main`. Update `main` (`git pull`) before creating a branch.

The project is hosted on GitHub. When the work on a branch is finished, push it and open a new pull request with the `gh` CLI (`gh pr create`).

## Architecture

- `start.py` — entry point (`uv run start.py`, and the PyInstaller script); calls `ksenia.app.main()`.
- `ksenia/` — the backend package, on the stdlib `ThreadingHTTPServer`. Modules, bottom-up: `paths` (program/data folders; `DATA_DIR` etc. are set by `choose_data_dir`), `network` (`CERT`, `HTTPS_ERROR`, `lan_address`), `settings` (settings file, `init()`), `database` (SQLite, usage, state), `voice` (TTS/STT), `limits` (hours, daily limit, play time, pauses, `TABLET`), `claude` (prompt, reply schema, API call), `conversation` (`chat()`, photos, `tablet_status`), `auth` (PIN, tokens), `reports` (parent conversations, usage), `pages` (export, QR, connect page), `settings_form` (validating saved settings), `routes` (the route table), `handler` (HTTP plumbing and dispatch), `app` (servers, HTTPS, `main()`). Modules call each other as `module.name(...)` (never `from module import name`), so a test can replace one function or value on its module. A module must not import one above it.
- Routes: `routes.py` holds the route table. Each endpoint is a function registered with `@get(path, access=...)` or `@post(path, access=...)`, taking `(handler, query)` or `(handler, data)`. `Access.PARENT` needs the parent token, `Access.OPEN` is the tablet (refused/redirected on plain http while https runs), `Access.PLAIN_HTTP` is certificate set-up only. `handler.Handler` looks the path up in `GET_ROUTES` / `POST_ROUTES`; unknown `www/` file names are served as before.
- `constants.py` — shared constants grouped in plain classes (roles, modes, emotions, block reasons, state keys, voice providers, usage counters, date and WAV formats, MIME types). Many values are stored in the database or read by `www/`. Limits used in one place stay next to their code.
- `utils.py` — small stdlib-only helpers (LAN address probe, atomic file write, time formatting), shared with `certificates.py`.
- `certificates.py` — home CA with Name Constraints (LAN ranges and this computer's names only) plus the server certificate, reissued when the IP changes or expiry nears.
- `tray.py` — Windows tray icon. It imports the `ksenia` modules it needs (`auth`, `limits`, `network`, `pages`, `paths`, `settings`) and shares their state; `main()` calls `tray.run(srv, srv_https)`.
- `www/` — vanilla HTML/CSS/JS with no build step: `ksenia.html` + `ksenia.css` + `ksenia.js` (child screen: SVG dog, speech, camera, games), `ustawienia.html` + `ustawienia.css` + `ustawienia.js` (parent panel), PWA files. CSS and JS are separate files linted by Biome (`biome.json`, `package.json`); files are served flat by base name from `www/`. `instaluj-certyfikat.html` keeps its style and script inline on purpose: it is served on plain http before the tablet trusts the certificate, and other `www/` files are redirected to https. A `www/` folder next to the exe overrides the bundled one. The root-level `ksenia.html` is empty and is not what gets served.

### Conversation flow

`POST /api/chat` → `conversation.chat()`: availability check (`limits.check_availability`) → pick or open a session → last N messages as context → `claude.ask_claude()` → store reply, token usage and bones. Claude must answer in the JSON shape `REPLY_SCHEMA` (`tekst`, `emocja`, `kosteczka`, `czeka_na_odpowiedz`). The tablet then asks `/api/tts` for audio (cached in `dane/cache_glosu`) and animates the dog.

Messages with role `notatka` (prefixed `[Notatka]`) are generated by the app (game start, idle prompting) and count toward the daily message limit.

Tests and `demo.py` work by replacing `claude.ask_claude` and the `voice.PROVIDERS` entries, so keep external calls behind those (and call them as `claude.ask_claude(...)`, not via a `from` import).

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

## Working with the owner (not a developer, Windows only)

The person asking for changes is usually a parent, not a programmer, and works on Windows. They describe what they want, not how. You are responsible for the engineering quality.

- **Talk in Polish, in plain language.** No jargon without a one-line explanation. Say what changed for the child or the parent ("Ksenia now ..."), not which functions you touched. Keep summaries short.
- **Ask first when it matters.** If a request is ambiguous, or the answer changes what you build, ask one short question. Ask before anything hard to undo: deleting data or branches, changing stored data formats, renaming Polish storage names (see Language rules), adding a dependency, changing child-safety rules in `SYSTEM_PROMPT`.
- **Say what you could not test.** Tests cover the server logic only. The Windows build (`Ksenia.exe`), the tray icon, the tablet, HTTPS certificates, the microphone/camera and real voices are not testable here. List what still needs a human check, as concrete steps ("start Ksenia.exe, open the panel, ...").
- **Never invent facts about the project.** If you do not know, read the code or say you do not know.

## How to make a change well

1. **Understand first.** Read the code the change touches and the tests around it. Follow "Changes that span several places" above; most features touch more than one file.
2. **Plan briefly.** For anything beyond a small fix, write the plan in 3-6 lines before coding and wait for a go-ahead if it is large or risky.
3. **Keep it small and scoped.** One change per branch and PR. No drive-by refactors, renames, formatting sweeps or "improvements" nobody asked for. If you see another problem, mention it at the end (or suggest an issue) instead of fixing it.
4. **Match the existing style.** Follow the conventions in this file: module-call style (`module.name(...)`), routes via the route table, constants in `constants.py`, English code with Polish user-facing text. Prefer the simplest solution; no new framework, abstraction or dependency unless needed.
5. **Tests are part of the change.** Add or update a test for every behaviour change or bug fix (a bug fix gets a test that fails without the fix). Use the existing stubs; never call real services.
6. **Verify before you say "done".** Run `uv run dev.py fix`, then `uv run dev.py check` and `uv run dev.py test`. Report the real result. If something fails, fix it or say so; never skip, weaken or delete a test to get green, and never bypass the git hooks (`--no-verify`).
7. **Keep docs in step.** User-visible behaviour, settings, costs or setup steps change the Polish `README.md`; code structure or conventions change this file. Only describe what exists in the code now.
8. **Branch, commit, PR.** Work on a feature branch from an up-to-date `main`, with small commits (Polish messages), then open a PR with a short Polish description: what changed, why, how it was checked, what still needs a manual check. Never push to `main`, never force-push, never merge your own PR unless the owner explicitly asks.

## Safety and data

- Never commit or print secrets: API keys, the PIN, tokens, certificates or private keys, anything from `dane/`. Never put them in logs, URLs, test fixtures or examples. Check `git status` and the diff for stray files before committing.
- Child safety comes first. Do not weaken the rules in `SYSTEM_PROMPT` or the limits (hours, daily cap, breaks) without asking, and keep all new text suitable for a 9-year-old.
- Anything that sends data outside the home network (a new external service, analytics, telemetry) needs the owner's explicit approval.
- Do not add real personal details about the child anywhere in the code, tests or docs.

## Direction of the code (object-oriented refactor, issues #47-#54)

The code is being refactored in ordered steps (design notes in the issues; step order: #47 -> #48 -> #49 -> #50 -> #51 -> #53, with #52 after #47 and #54 independent). Until a step lands, the "Architecture" section above is the truth; once it lands, that step updates the Architecture section. New code must fit the target and must not undo it:

- **Providers (#47, #52):** do not add `if local / if openai / if provider == ...` branches or new tuple-returning `ask_*` functions. Until #47 lands, keep the existing shape and keep provider-specific code in one place so it is easy to move behind a `ChatProvider` (chat) or a TTS provider object (voice). Do not add new special cases for one TTS provider inside `synthesize()` / `list_voices()`.
- **No new module-level mutable state (#51):** do not add new globals for per-server state (tokens, counters, caches, trackers, certificate info). Until `AppContext` exists, put such state in a small object or class with its own tests, not in a bare module variable.
- **Settings and paths (#50):** keep reading settings and paths through the existing `settings` / `paths` functions (they become wrappers); do not read `settings.SETTINGS` or `paths.DATA_DIR` directly in new code, and do not add new global dicts. Once `Settings` / `Paths` exist, use them and add new settings as typed fields.
- **Database (#49):** put SQL in `database.py` only, as a named function, and return named fields, not tuples indexed by number. Do not add raw SQL to `conversation`, `limits`, `reports` or routes. Keep Polish table/column names and always close connections.
- **Conversation (#48):** do not grow `conversation.chat()`; add logic as a small named function it calls.
- **Routes and handler (#53):** keep `routes.py` / `handler.py` thin (parse the request, call a function in the domain module, return the result); put validation and business logic in the domain modules, not in route functions.
- **Small things (#54):** return typed results (dataclass or the `KseniaReply` model) instead of ad-hoc dicts and tuples in new code.
- **Both old and new during the transition:** keep calling other modules as `module.name(...)`, and keep old function names working while a step is in progress; do not delete a compatibility wrapper unless the step's issue says so.

Do not start a refactor step unprompted, do not mix a step with a feature, and when a step lands, update this section and the Architecture section in the same PR.
