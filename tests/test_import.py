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


# every module of the package, imported one by one
MODULES = (
    "paths network settings database voice limits claude conversation auth reports pages "
    "settings_form routes handler app"
).split()
IMPORT_ALL = "import " + ", ".join("ksenia." + m for m in MODULES)


class TestImport(unittest.TestCase):
    def test_import_creates_nothing(self):
        with tempfile.TemporaryDirectory() as work:
            data_dir = os.path.join(work, "dane")
            r = run_python(IMPORT_ALL, data_dir, work)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(os.listdir(work), [])

    def test_refuses_the_disk_before_init(self):
        with tempfile.TemporaryDirectory() as work:
            data_dir = os.path.join(work, "dane")
            code = (
                "from ksenia import database, settings\n"
                "for f in (lambda: database.db().__enter__(), lambda: settings.save_settings({})):\n"
                "    try:\n        f()\n    except RuntimeError:\n        pass\n"
                "    else:\n        raise SystemExit('touched the disk')\n"
            )
            r = run_python(code, data_dir, work)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(os.listdir(work), [])

    def test_init_creates_the_folder_and_settings(self):
        with tempfile.TemporaryDirectory() as work:
            data_dir = os.path.join(work, "dane")
            r = run_python("from ksenia import settings; settings.init()", data_dir, work)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.isfile(os.path.join(data_dir, "ustawienia.json")))


if __name__ == "__main__":
    unittest.main()


class TestPathsRequired(unittest.TestCase):
    def test_required(self):
        from ksenia import paths

        self.assertEqual(paths.required("/x"), "/x")
        with self.assertRaises(RuntimeError):
            paths.required(None)
