"""Routes see only `request.Request`; the logic they used to hold lives in the services."""

import inspect
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402

from ksenia import auth, limits, reports, routes, settings_form, voice  # noqa: E402


class TestRoutesUseRequestOnly(unittest.TestCase):
    def test_no_private_handler_helpers_in_routes(self):
        source = inspect.getsource(routes)
        self.assertIsNone(re.search(r"\bh\._|\bh\.(headers|rfile|wfile|client_address)", source))

    def test_routes_import_no_business_modules_they_do_not_call(self):
        # claude is only needed for the ChatError mapping; openai_compat / hmac moved to services
        source = inspect.getsource(routes)
        for name in ("openai_compat", "hmac", "import os"):
            self.assertNotIn(name, source)


class TestServices(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()

    def test_login_and_first_pin(self):
        with self.assertRaises(auth.LoginError) as e:
            auth.login(self.ctx, "1.1.1.1", "1234")
        self.assertEqual((e.exception.status, e.exception.extra), (403, {"set_pin": True}))
        with self.assertRaises(auth.LoginError) as e:
            auth.set_first_pin(self.ctx, "12")
        self.assertEqual(e.exception.status, 400)
        token = auth.set_first_pin(self.ctx, "1234")
        self.assertTrue(self.ctx.auth.token_valid(token))
        with self.assertRaises(auth.LoginError) as e:
            auth.set_first_pin(self.ctx, "5678")
        self.assertEqual(e.exception.status, 403)
        with self.assertRaises(auth.LoginError) as e:
            auth.login(self.ctx, "1.1.1.1", "0000")
        self.assertEqual(str(e.exception), "Zły PIN rodzica.")
        self.assertTrue(self.ctx.auth.token_valid(auth.login(self.ctx, "1.1.1.1", "1234")))

    def test_minutes_parsing(self):
        self.assertIsNone(limits.parse_pause_minutes("tomorrow"))
        self.assertIsNone(limits.parse_pause_minutes(None))
        self.assertEqual(limits.parse_pause_minutes(10**6), limits.MAX_PARENT_PAUSE_MIN)
        with self.assertRaises(ValueError):
            limits.parse_pause_minutes("abc")
        self.assertEqual(limits.parse_added_minutes("5"), 5)
        for bad in (0, None, "x"):
            with self.assertRaises((TypeError, ValueError)):
                limits.parse_added_minutes(bad)

    def test_history_entries_clamps_the_limit(self):
        self.ctx.database.save_history("a", "v", False)
        self.assertEqual(len(reports.history_entries(self.ctx, 0)), 1)
        self.assertEqual(reports.history_entries(self.ctx, 5)[0]["tekst"], "a")

    def test_settings_save_rejects_bad_pin_and_saves_nothing(self):
        before = dict(self.ctx.settings.values)
        with self.assertRaises(settings_form.SettingsError):
            settings_form.save(self.ctx, {"pin_rodzica": "x"})
        self.assertEqual(self.ctx.settings.values, before)

    def test_is_wav(self):
        self.assertTrue(voice.is_wav(b"RIFF\0\0\0\0WAVE"))
        self.assertFalse(voice.is_wav(b"RIFF\0\0\0\0AVI "))


if __name__ == "__main__":
    unittest.main()
