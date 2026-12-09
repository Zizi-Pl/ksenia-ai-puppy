"""One entry point for dev tasks, so everything runs through uv.

Run with: uv run dev.py <task> [arguments]

Tasks:
  test [unittest args]   all tests (Claude/TTS stubbed; no keys or internet), e.g.
                         uv run dev.py test -k chat
                         uv run dev.py test tests.test_server.TestServer.test_pages
  run [server args]      the real server (data in ./dane), e.g. uv run dev.py run --konsola
  demo                   server with a fake Claude on http://localhost:8799
  check                  Ruff (lint + format check), mypy and the JavaScript linter (Biome, needs Node.js)
  lint-js                only the JavaScript linter (used by the pre-commit hook)
  fix                    Ruff auto-fix and format, Biome safe fixes
  hooks                  install the git hooks (pre-commit, pre-push)
  art-check <folder>     check the dog's layer images (see tools/art_intake.py)
  art-prompts            write docs/art/prompt-pack.md from www/dog-rig.json
  art-fit <folder>       place cut-out layers (same canvas as the reference dog) into the rig, write WebP to www/
  build [--quiet]        tests + PyInstaller -> Ksenia/Ksenia.exe (see build.py)
"""

import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def biome(*args):
    """Runs Biome (the JavaScript linter from package.json) on www/. Installs it on first use."""
    npm = shutil.which("npm")
    if not npm:
        print(
            "Node.js (npm) not found - skipping the JavaScript lint. Install it from https://nodejs.org"
        )
        return 0
    if not os.path.isdir(os.path.join(ROOT, "node_modules", "@biomejs")):
        code = subprocess.call([npm, "install", "--no-audit", "--no-fund"], cwd=ROOT)
        if code != 0:
            return code
    return subprocess.call([npm, "exec", "--", "biome", "lint", "www", *args], cwd=ROOT)


# Each task is a list of commands (run in order, stops at the first failure). A command is a list
# of arguments for Python, or a function that returns an exit code. Extra command-line arguments
# are appended to the last one.
TASKS = {
    "test": [["-m", "unittest", "discover", "-s", "tests"]],
    "run": [["start.py"]],
    "demo": [["tests/demo.py"]],
    "check": [
        ["-m", "ruff", "check", "."],
        ["-m", "ruff", "format", "--check", "."],
        ["-m", "mypy"],
        biome,
    ],
    "lint-js": [biome],
    "fix": [
        ["-m", "ruff", "check", "--fix", "."],
        ["-m", "ruff", "format", "."],
        lambda: biome("--write"),
    ],
    "hooks": [
        ["-m", "pre_commit", "install", "--hook-type", "pre-commit", "--hook-type", "pre-push"]
    ],
    "build": [["build.py"]],
    "art-check": [["-m", "tools.art_intake"]],
    "art-prompts": [["-m", "tools.prompt_pack"]],
    "art-fit": [["-m", "tools.fit_rig"]],
}


def main(argv):
    if not argv or argv[0] not in TASKS:
        print(__doc__)
        return 0 if not argv or argv[0] in ("-h", "--help", "help") else 2
    commands = [list(c) if isinstance(c, list) else c for c in TASKS[argv[0]]]
    if isinstance(commands[-1], list):
        commands[-1] += argv[1:]
    for args in commands:
        if callable(args):
            code = args()
        else:
            code = subprocess.call([sys.executable, *args], cwd=ROOT)
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
