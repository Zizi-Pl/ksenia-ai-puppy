#!/usr/bin/env python3
"""Generate CODEBASE_INDEX, a compact map of the repository for coding agents.

Run with `uv run python scripts/generate-codebase-index.py`; the pre-commit hook runs it with
`--stage`. Standard library only. Only files known to git (tracked or staged) are listed.
"""

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_FILE = "CODEBASE_INDEX"
SOURCE_EXTS = (".py", ".js", ".html", ".css")

# (directory, purpose). A directory with sources that is missing here shows up as [unannotated].
ANNOTATIONS = [
    (".", "entry points (start.py, dev.py, build.py) and helpers shared with the package"),
    ("ksenia", "backend package on the stdlib ThreadingHTTPServer"),
    ("www", "child screen (ksenia.*), parent panel (ustawienia.*), certificate page, PWA"),
    ("tests", "unittest suite with stubbed Claude/TTS; demo.py is the fake-Claude server"),
    ("scripts", "repository tooling"),
    ("tools", "dev tools for the dog's art pipeline (not shipped in Ksenia.exe)"),
]


def git(*args):
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return result.stdout


def tracked_sources():
    paths = (Path(p) for p in git("ls-files", "-z").split("\0") if p)
    return sorted(p for p in paths if p.suffix in SOURCE_EXTS and (ROOT / p).is_file())


def parse(path):
    return ast.parse((ROOT / path).read_text(encoding="utf-8"))


def structure_section(files):
    directories = {}
    for path in files:
        # Python modules go by name; web files keep the extension (ksenia.html/.css/.js).
        name = path.stem if path.suffix == ".py" else path.name
        directories.setdefault(path.parent.as_posix(), []).append(name)
    out = ["=STRUCTURE="]
    for directory, purpose in ANNOTATIONS:
        if directory in directories:
            out.append(f"{directory} — {purpose}")
            out.append("  " + " ".join(directories[directory]))
    unannotated = sorted(set(directories) - {d for d, _ in ANNOTATIONS})
    if unannotated:
        out.append(f"[unannotated]: {' '.join(unannotated)}")
    return out


def symbols_section(files):
    """Public top-level classes and functions of every Python module outside tests/."""
    out = ["", "=SYMBOLS="]
    kinds = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    for path in files:
        if path.suffix != ".py" or path.parts[0] in ("tests", "scripts"):
            continue
        # routes.py handlers are listed under =ROUTES=
        if path.as_posix() == "ksenia/routes.py":
            continue
        names = [
            node.name
            for node in parse(path).body
            if isinstance(node, kinds) and not node.name.startswith("_")
        ]
        if names:
            out.append(f"{path.as_posix()}: {' '.join(names)}")
    return out


def routes_section():
    """`METHOD paths [access] function` for every @get/@post in ksenia/routes.py."""
    out = ["", "=ROUTES= (ksenia/routes.py)"]
    for node in parse("ksenia/routes.py").body:
        if not isinstance(node, ast.FunctionDef):
            continue
        for call in node.decorator_list:
            if not (isinstance(call, ast.Call) and getattr(call.func, "id", "") in ("get", "post")):
                continue
            paths = " ".join(
                a.value if isinstance(a, ast.Constant) else ast.unparse(a) for a in call.args
            )
            access = next(k.value.attr for k in call.keywords if k.arg == "access")
            out.append(f"{call.func.id.upper()} {paths} [{access}] {node.name}")
    return out


def tables_section():
    """SQLite tables and their columns, read from the schema in ksenia/database.py."""
    text = (ROOT / "ksenia/database.py").read_text(encoding="utf-8")
    out = ["", "=TABLES= (ksenia/database.py)"]
    for name, body in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\);", text, re.S):
        body = re.sub(r"--[^\n]*", "", body)
        columns = re.findall(r"(?:^|,)\s*(?!PRIMARY KEY)(\w+) (?:TEXT|INTEGER|REAL|BLOB)", body)
        out.append(f"{name}({','.join(columns)})")
    return out


def main(argv):
    files = tracked_sources()
    lines = structure_section(files) + symbols_section(files) + routes_section() + tables_section()
    (ROOT / INDEX_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    if "--stage" in argv:
        git("add", INDEX_FILE)
    print(f"Generated {INDEX_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
