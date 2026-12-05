"""Throwaway data folders for the tests. Every test module imports this first.

Importing the ksenia package has no side effects; a test builds its own AppContext with
`new_context()`, which uses a fresh temporary data folder. The tests delete database rows and rewrite
the settings file, so they must never see a real data folder: the folder is passed explicitly and
KSENIA_DANE is ignored.
"""

import atexit
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ksenia.context import AppContext  # noqa: E402

ROOT_DIR = tempfile.mkdtemp(prefix="ksenia_test_")
# only ever remove the folder created above
atexit.register(shutil.rmtree, ROOT_DIR, True)


def new_context() -> AppContext:
    """An app with its own empty data folder (inside ROOT_DIR)."""
    return AppContext.create(tempfile.mkdtemp(dir=ROOT_DIR))
