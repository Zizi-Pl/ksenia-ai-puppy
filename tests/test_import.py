"""Importing the server must not touch the disk; the data folder is chosen by init()."""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_python(code, data_dir, cwd):
    env = dict(os.environ, KSENIA_DANE=data_dir, PYTHONPATH=ROOT)
    return subprocess.run(
        [sys.executable, "-c", code], cwd=cwd, env=env, capture_output=True, text=True, timeout=60
    )


class TestImport(unittest.TestCase):
    def test_import_creates_nothing(self):
        with tempfile.TemporaryDirectory() as work:
            data_dir = os.path.join(work, "dane")
            r = run_python("import ksenia_server", data_dir, work)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(os.listdir(work), [])

    def test_refuses_the_disk_before_init(self):
        with tempfile.TemporaryDirectory() as work:
            data_dir = os.path.join(work, "dane")
            code = (
                "import ksenia_server as ks\n"
                "for f in (lambda: ks.db().__enter__(), lambda: ks.save_settings({})):\n"
                "    try:\n        f()\n    except RuntimeError:\n        pass\n"
                "    else:\n        raise SystemExit('touched the disk')\n"
            )
            r = run_python(code, data_dir, work)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(os.listdir(work), [])

    def test_init_creates_the_folder_and_settings(self):
        with tempfile.TemporaryDirectory() as work:
            data_dir = os.path.join(work, "dane")
            r = run_python("import ksenia_server as ks; ks.init()", data_dir, work)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.isfile(os.path.join(data_dir, "ustawienia.json")))


if __name__ == "__main__":
    unittest.main()
