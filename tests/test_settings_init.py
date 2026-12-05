"""AppContext.create(): choosing and creating the data folder, independent contexts."""

import os
import unittest
from unittest import mock

import isolation  # noqa: F401  (temporary data folders)

from ksenia.context import AppContext


class TestAppContextCreate(unittest.TestCase):
    def test_failed_create_can_be_retried(self):
        folder = os.path.join(isolation.ROOT_DIR, "retry")
        with mock.patch("os.makedirs", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                AppContext.create(folder)
        ctx = AppContext.create(folder)
        self.assertTrue(os.path.isdir(ctx.paths.cache_dir))
        self.assertTrue(os.path.isfile(ctx.paths.settings_file))

    def test_two_contexts_are_independent(self):
        a, b = isolation.new_context(), isolation.new_context()
        a.settings.replace({"port": 1234}, save=False)
        self.assertNotEqual(a.settings.values.get("port"), b.settings.values.get("port"))
        self.assertIsNot(a.settings.values, b.settings.values)
        self.assertNotEqual(a.paths.data_dir, b.paths.data_dir)
        self.assertIsNot(a.auth, b.auth)
        self.assertIsNot(a.connection, b.connection)
        self.assertIsNot(a.tablet, b.tablet)
        self.assertIsNot(a.voice_cache, b.voice_cache)
        token = a.auth.new_token()
        self.assertTrue(a.auth.token_valid(token))
        self.assertFalse(b.auth.token_valid(token))
        a.database.set_state("x", 1)
        self.assertIsNone(b.database.get_state("x"))

    def test_provider_follows_the_live_settings(self):
        ctx = isolation.new_context()
        ctx.settings.values["dostawca_ai"] = "lmstudio"
        self.assertEqual(type(ctx.provider()).__name__, "LMStudioProvider")
        ctx.settings.values["dostawca_ai"] = "claude"
        self.assertEqual(type(ctx.provider()).__name__, "ClaudeProvider")

    def test_two_servers_in_one_process(self):
        """Each server answers from its own context: PIN, tokens, settings and data are not shared."""
        import json
        import threading
        import urllib.request

        from ksenia import app, handler

        contexts = [isolation.new_context(), isolation.new_context()]
        contexts[0].settings.values["pin_rodzica"] = "1111"
        contexts[1].settings.values["pin_rodzica"] = "2222"
        servers = [app.HttpServer(("127.0.0.1", 0), handler.Handler, c) for c in contexts]
        for s in servers:
            threading.Thread(target=s.serve_forever, daemon=True).start()
            self.addCleanup(s.server_close)
            self.addCleanup(s.shutdown)

        def login(server, pin):
            req = urllib.request.Request(
                "http://127.0.0.1:%d/api/login" % server.server_address[1],
                data=json.dumps({"pin": pin}).encode(),
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, json.loads(e.read())

        code, body = login(servers[0], "1111")
        self.assertEqual(code, 200)
        self.assertTrue(contexts[0].auth.token_valid(body["token"]))
        self.assertFalse(contexts[1].auth.token_valid(body["token"]))
        self.assertEqual(login(servers[1], "1111")[0], 403)  # the other app has another PIN
        self.assertEqual(login(servers[1], "2222")[0], 200)


if __name__ == "__main__":
    unittest.main()
