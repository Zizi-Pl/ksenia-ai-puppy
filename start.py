"""Starts Ksenia's server (also the entry point of the PyInstaller build).

Run with: uv run start.py [--konsola]   (or: python -m ksenia)
"""

from ksenia.app import main

if __name__ == "__main__":
    main()
