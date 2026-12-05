"""One entry point for dev tasks, so everything runs through uv.

Run with: uv run dev.py <task> [arguments]

Tasks:
  test [unittest args]   all tests (Claude/TTS stubbed; no keys or internet), e.g.
                         uv run dev.py test -k chat
                         uv run dev.py test tests.test_server.TestServer.test_pages
  run [server args]      the real server (data in ./dane), e.g. uv run dev.py run --konsola
  demo                   server with a fake Claude on http://localhost:8799
  check                  Ruff (lint + format check) and mypy, as in the git hooks
  fix                    Ruff auto-fix and format
  hooks                  install the git hooks (pre-commit, pre-push)
  build [--quiet]        tests + PyInstaller -> Ksenia/Ksenia.exe (see build.py)
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))

# Each task is a list of commands (run in order, stops at the first failure);
# extra command-line arguments are appended to the last one.
TASKS = {
    "test": [["-m", "unittest", "discover", "-s", "tests"]],
    "run": [["ksenia_server.py"]],
    "demo": [["tests/demo.py"]],
    "check": [
        ["-m", "ruff", "check", "."],
        ["-m", "ruff", "format", "--check", "."],
        ["-m", "mypy"],
    ],
    "fix": [["-m", "ruff", "check", "--fix", "."], ["-m", "ruff", "format", "."]],
    "hooks": [
        ["-m", "pre_commit", "install", "--hook-type", "pre-commit", "--hook-type", "pre-push"]
    ],
    "build": [["build.py"]],
}


def main(argv):
    if not argv or argv[0] not in TASKS:
        print(__doc__)
        return 0 if not argv or argv[0] in ("-h", "--help", "help") else 2
    commands = [list(c) for c in TASKS[argv[0]]]
    commands[-1] += argv[1:]
    for args in commands:
        code = subprocess.call([sys.executable, *args], cwd=ROOT)
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
