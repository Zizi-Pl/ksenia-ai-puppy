"""Builds Ksenia/Ksenia.exe: installs the git hooks, runs the tests, then PyInstaller.

Run with: uv run build.py [--quiet]
"""

import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SEP = os.pathsep  # PyInstaller --add-data separator: ';' on Windows, ':' elsewhere


def run(*args):
    if subprocess.call(args, cwd=ROOT) != 0:
        sys.exit(1)


def install_git_hooks():
    """Installs the pre-commit and pre-push git hooks. Never stops the build."""
    if not os.path.exists(os.path.join(ROOT, ".git")):
        print("=== Hooki git: pomijam (to nie jest kopia repozytorium git) ===\n")
        return
    print("=== Hooki git (pre-commit, pre-push) ===")
    result = subprocess.call(
        [
            sys.executable,
            "-m",
            "pre_commit",
            "install",
            "--hook-type",
            "pre-commit",
            "--hook-type",
            "pre-push",
        ],
        cwd=ROOT,
    )
    if result != 0:
        print("Nie udało się zainstalować hooków git – budowanie trwa dalej.")
    print()


def main():
    install_git_hooks()
    print("=== Testy serwera (podstawione usługi, bez kluczy) ===")
    run(sys.executable, "-m", "unittest", "discover", "-s", "tests")
    print()

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onefile",
        "--clean",
        "--noconfirm",
        "--name",
        "Ksenia",
        "--icon",
        "icon.ico",
        "--noconsole",
        "--add-data",
        f"www{SEP}www",
        "--add-data",
        f"icon.ico{SEP}.",
        "--hidden-import",
        "tray",
        "--collect-submodules",
        "anthropic",
    ]
    if sys.platform == "win32":
        cmd += ["--hidden-import", "pystray._win32"]
    run(*cmd, "ksenia_server.py")

    out = os.path.join(ROOT, "Ksenia")
    os.makedirs(out, exist_ok=True)
    exe = "Ksenia.exe" if sys.platform == "win32" else "Ksenia"
    shutil.copy2(os.path.join(ROOT, "dist", exe), os.path.join(out, exe))
    shutil.rmtree(os.path.join(ROOT, "build"), ignore_errors=True)
    spec = os.path.join(ROOT, "Ksenia.spec")
    if os.path.exists(spec):
        os.remove(spec)

    print()
    print(f'Gotowe: folder "Ksenia" z plikiem {exe}')
    print('Folder "dane" utworzy sie obok exe przy pierwszym uruchomieniu.')
    if "--quiet" not in sys.argv and "/cicho" not in sys.argv and sys.platform == "win32":
        input("Naciśnij Enter, aby zamknąć...")


if __name__ == "__main__":
    main()
