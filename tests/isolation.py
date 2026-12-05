"""Points the server at a throwaway data folder. Every test module imports this first.

Importing the ksenia package has no side effects; this module chooses a temporary data folder with
init(). The tests delete database rows and rewrite the settings file, so they must never see a real
data folder: the folder is passed explicitly and KSENIA_DANE is ignored. Until init() runs, the
server refuses to touch the disk.
"""

import atexit
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ksenia import settings  # noqa: E402

DATA_DIR = tempfile.mkdtemp(prefix="ksenia_test_")
# only ever remove the folder created above
atexit.register(shutil.rmtree, DATA_DIR, True)
settings.init(DATA_DIR)
