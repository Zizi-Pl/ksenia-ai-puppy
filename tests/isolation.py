# -*- coding: utf-8 -*-
"""Points the server at a throwaway data folder. Every test module imports this before ksenia_server.

Any KSENIA_DANE inherited from the shell is deliberately overwritten: the tests delete database rows
and rewrite the settings file, so they must never see a real data folder.
"""
import atexit
import os
import shutil
import sys
import tempfile

if "ksenia_server" in sys.modules:
    raise RuntimeError("isolation must be imported before ksenia_server")

DATA_DIR = tempfile.mkdtemp(prefix="ksenia_test_")
os.environ["KSENIA_DANE"] = DATA_DIR
# only ever remove the folder created above
atexit.register(shutil.rmtree, DATA_DIR, True)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
