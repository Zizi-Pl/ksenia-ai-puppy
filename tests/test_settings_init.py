import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402  (chooses the temporary data folder)

from ksenia import settings  # noqa: E402


class TestSettingsInit(unittest.TestCase):
    def tearDown(self):
        settings.init(isolation.DATA_DIR)

    def test_failed_init_can_be_retried(self):
        settings._current = None
        with mock.patch("os.makedirs", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                settings.init(isolation.DATA_DIR)
        self.assertFalse(settings.is_initialized())
        settings.init(isolation.DATA_DIR)
        self.assertTrue(settings.is_initialized())

    def test_settings_dict_keeps_identity(self):
        before = settings.SETTINGS
        settings.init(isolation.DATA_DIR)
        self.assertIs(settings.SETTINGS, before)
        settings.current().replace({"port": 1234}, save=False)
        self.assertIs(settings.SETTINGS, before)
        self.assertEqual(before["port"], 1234)
        self.assertTrue(os.path.isdir(isolation.DATA_DIR))


if __name__ == "__main__":
    unittest.main()
