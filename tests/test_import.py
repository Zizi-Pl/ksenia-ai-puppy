"""Importing the server must not touch the disk; the data folder is chosen by init()."""

import dataclasses
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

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


class TestPaths(unittest.TestCase):
    def test_paths_for_a_folder(self):
        from ksenia import paths

        p = paths.Paths.for_data_dir("/x")
        self.assertEqual(p.data_dir, "/x")
        self.assertEqual(p.settings_file, os.path.join("/x", "ustawienia.json"))
        self.assertEqual(p.db_file, os.path.join("/x", "ksenia.db"))
        self.assertEqual(p.cache_dir, os.path.join("/x", "cache_glosu"))
        self.assertEqual(p.cert_dir, os.path.join("/x", "certyfikaty"))
        self.assertEqual(p.photos_dir, os.path.join("/x", "zdjecia"))
        self.assertEqual(p.log_file, os.path.join("/x", "ksenia.log"))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            p.data_dir = "/y"  # frozen

    def test_default_folder_from_environment(self):
        from ksenia import paths

        with mock.patch.dict(os.environ, {"KSENIA_DANE": "/env"}):
            self.assertEqual(paths.Paths.for_data_dir().data_dir, "/env")
        with mock.patch.dict(os.environ):
            os.environ.pop("KSENIA_DANE", None)
            self.assertEqual(
                paths.Paths.for_data_dir().data_dir, os.path.join(paths.APP_DIR, "dane")
            )

    def test_no_paths_before_init(self):
        with tempfile.TemporaryDirectory() as work:
            code = (
                "from ksenia import paths, settings\n"
                "for f in (paths.current, settings.current):\n"
                "    try:\n        f()\n    except RuntimeError:\n        pass\n"
                "    else:\n        raise SystemExit('no error')\n"
            )
            r = run_python(code, os.path.join(work, "dane"), work)
            self.assertEqual(r.returncode, 0, r.stderr)


class TestSettingsClass(unittest.TestCase):
    def test_existing_file_from_main_loads_and_is_kept(self):
        """A file written by the previous version (Polish keys, extra unknown key) reads the same."""
        with tempfile.TemporaryDirectory() as work:
            from ksenia import paths, settings

            old = {
                "pin_rodzica": "1234",
                "limit_dzienny": 12,
                "dostawca_ai": "lmstudio",
                "dodatkowe_instrukcje": "Moje",
                "instrukcje_startowe_wpisane": True,
                "nieznany_klucz": "x",
            }
            file = os.path.join(work, "ustawienia.json")
            with open(file, "w", encoding="utf-8") as f:
                json.dump(old, f)
            store = settings.Settings(paths.Paths.for_data_dir(work))
            loaded = store.read_or_create()
            for k, v in old.items():
                self.assertEqual(loaded[k], v)
            self.assertEqual(loaded["port"], settings.DEFAULTS["port"])  # defaults fill the gaps
            store.replace(loaded)
            self.assertEqual(store.daily_limit, 12)
            self.assertEqual(store.ai_provider, "lmstudio")
            self.assertEqual(store.parent_pin, "1234")
            with open(file, encoding="utf-8") as f:
                self.assertEqual(json.load(f), loaded)  # same keys, same values on disk

    def test_masked_hides_only_secrets_that_are_set(self):
        from ksenia import paths, settings

        store = settings.Settings(
            paths.Paths.for_data_dir("/x"), {"pin_rodzica": "1", "azure_klucz": "", "port": 1}
        )
        m = store.masked()
        self.assertEqual(m["pin_rodzica"], settings.MASK)
        self.assertEqual(m["azure_klucz"], "")
        self.assertEqual(m["port"], 1)
        self.assertEqual(store.values["pin_rodzica"], "1")  # the original is untouched

    def test_get_and_setting_fallbacks(self):
        from ksenia import paths, settings

        store = settings.Settings(paths.Paths.for_data_dir("/x"), {"limit_dzienny": 0, "port": 0})
        self.assertEqual(store.get("nope", 5), 5)
        self.assertEqual(store.daily_limit, 0)  # 0 = no limit stays 0
        self.assertEqual(store.setting("port"), settings.DEFAULTS["port"])  # empty -> default


if __name__ == "__main__":
    unittest.main()
