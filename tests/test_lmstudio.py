# -*- coding: utf-8 -*-
"""Tests of the local model in LM Studio. LM Studio is replaced by a tiny fake server on localhost."""
import base64
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402,F401  (must precede ksenia_server)
import ksenia_server as ks  # noqa: E402
from constants import AiProvider, Usage  # noqa: E402

ORIGINAL_LOCAL = ks.ask_local
ORIGINAL_CLAUDE = ks.ask_claude


class FakeLmStudio(BaseHTTPRequestHandler):
    """Answers like LM Studio's OpenAI-compatible server and remembers the last request."""
    requests = []
    auth = []
    content = json.dumps({"tekst": "Liście żółkną, bo drzewo przestaje robić chlorofil.", "emocja": "zamyslenie",
                          "kosteczka": False, "czeka_na_odpowiedz": True})
    models = ["gemma-3-12b-it"]

    def log_message(self, *a):
        pass

    def _send(self, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/v1/models":
            return self._send({"data": [{"id": m} for m in self.models]})
        self.send_error(404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        FakeLmStudio.requests.append(json.loads(self.rfile.read(n)))
        FakeLmStudio.auth.append(self.headers.get("Authorization"))
        if self.headers.get("Authorization") == "Bearer sk-zly":
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send({"choices": [{"message": {"content": self.content}}],
                    "usage": {"prompt_tokens": 900, "completion_tokens": 60}})


class TestLmStudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeLmStudio)
        cls.url = "http://127.0.0.1:%d/v1" % cls.fake.server_address[1]
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()
        cls.fake.server_close()
        ks.ask_local = ORIGINAL_LOCAL
        ks.ask_claude = ORIGINAL_CLAUDE

    def setUp(self):
        ks.SETTINGS.clear()
        ks.SETTINGS.update(dict(ks.DEFAULTS))
        ks.SETTINGS.update({"dostawca_ai": AiProvider.LM_STUDIO, "lmstudio_adres": self.url,
                            "lmstudio_model": "gemma-3-12b-it", "anthropic_klucz": "",
                            "godzina_od": "00:00", "godzina_do": "00:00"})
        with ks.db() as con:
            for t in ("wiadomosci", "sesje", "zuzycie", "stan"):
                con.execute("DELETE FROM " + t)
        FakeLmStudio.requests.clear()
        FakeLmStudio.content = json.dumps({"tekst": "Liście żółkną, bo drzewo przestaje robić chlorofil.",
                                           "emocja": "zamyslenie", "kosteczka": False,
                                           "czeka_na_odpowiedz": True})

        def no_claude(*a):
            raise AssertionError("Claude must not be called when LM Studio is chosen")
        ks.ask_claude = no_claude
        ks.ask_local = ORIGINAL_LOCAL

    def test_chat_goes_to_lm_studio_without_anthropic_key(self):
        d = ks.chat("Dlaczego liście żółkną?", "pytanie")
        self.assertTrue(d["ok"])
        self.assertIn("chlorofil", d["tekst"])
        sent = FakeLmStudio.requests[0]
        self.assertEqual(sent["model"], "gemma-3-12b-it")
        self.assertEqual(sent["messages"][0]["role"], "system")
        self.assertIn("Ksenią", sent["messages"][0]["content"])
        self.assertEqual(sent["messages"][-1], {"role": "user", "content": "[Pytanie do AI] Dlaczego liście żółkną?"})
        self.assertEqual(sent["response_format"]["type"], "json_schema")
        self.assertEqual(sent["response_format"]["json_schema"]["schema"], ks.REPLY_SCHEMA)
        # local tokens are counted separately and cost nothing
        u = ks.monthly_usage()
        self.assertEqual((u.get(Usage.LOCAL_IN), u.get(Usage.LOCAL_OUT)), (900, 60))
        self.assertIsNone(u.get(Usage.CLAUDE_IN))
        report = ks.usage_report()
        self.assertEqual(report["claude_cost_usd"], 0)
        self.assertEqual((report["local_in"], report["local_out"]), (900, 60))
        with ks.db() as con:
            model = con.execute("SELECT model FROM wiadomosci WHERE rola='ksenia'").fetchone()[0]
        self.assertEqual(model, "lmstudio:gemma-3-12b-it")
        self.assertTrue(ks.tablet_status()["chat"])

    def test_photo_is_sent_as_data_url(self):
        jpg = b"\xff\xd8\xff\xe0" + b"x" * 50
        ks.chat("Co to jest?", "zdjecie", photo_b64=base64.b64encode(jpg).decode(), photo_file="a.jpg")
        content = FakeLmStudio.requests[0]["messages"][-1]["content"]
        self.assertEqual(content[0]["type"], "image_url")
        self.assertTrue(content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(content[1], {"type": "text", "text": "Co to jest?"})

    def test_thinking_and_plain_text_replies(self):
        FakeLmStudio.content = '<think>hmm</think>{"tekst": "Hau!", "emocja": "radosc", "kosteczka": false, ' \
                               '"czeka_na_odpowiedz": false}'
        self.assertEqual(ks.chat("Cześć")["tekst"], "Hau!")
        FakeLmStudio.content = "Zwykły tekst bez JSON-a."
        self.assertEqual(ks.chat("Cześć")["tekst"], "Zwykły tekst bez JSON-a.")

    def test_lm_studio_not_running(self):
        ks.SETTINGS["lmstudio_adres"] = "http://127.0.0.1:9/v1"        # nothing listens here
        with self.assertRaises(ks.ChatError) as e:
            ks.chat("Cześć")
        self.assertIn("LM Studio", str(e.exception))

    def test_check_local_model(self):
        self.assertIn("gemma-3-12b-it", ks.check_local_model(self.url, ""))
        with self.assertRaises(ks.ChatError):
            ks.check_local_model(self.url, "nie-ma-takiego")

    def test_openai_provider(self):
        original_url = ks.OPENAI_URL
        ks.OPENAI_URL = self.url                              # the fake server pretends to be OpenAI
        ks.SETTINGS.update({"dostawca_ai": AiProvider.OPENAI, "openai_klucz": "sk-test-openai",
                            "openai_model": "gpt-4o-mini"})
        FakeLmStudio.auth.clear()
        try:
            self.assertTrue(ks.tablet_status()["chat"])
            d = ks.chat("Dlaczego zimą jest ślisko?", "pytanie")
            self.assertTrue(d["ok"])
            sent = FakeLmStudio.requests[-1]
            self.assertEqual(FakeLmStudio.auth[-1], "Bearer sk-test-openai")
            self.assertEqual(sent["model"], "gpt-4o-mini")
            self.assertIn("max_completion_tokens", sent)
            self.assertNotIn("temperature", sent)
            self.assertEqual(sent["messages"][-1]["content"], "[Pytanie do AI] Dlaczego zimą jest ślisko?")
            u = ks.monthly_usage()
            self.assertEqual((u.get(Usage.OPENAI_IN), u.get(Usage.OPENAI_OUT)), (900, 60))
            self.assertIsNone(u.get(Usage.CLAUDE_IN))
            with ks.db() as con:
                model = con.execute("SELECT model FROM wiadomosci WHERE rola='ksenia'").fetchone()[0]
            self.assertEqual(model, "openai:gpt-4o-mini")
            self.assertIn("gemma-3-12b-it", ks.check_openai("sk-test-openai", "gemma-3-12b-it"))
            with self.assertRaises(ks.ChatError):
                ks.check_openai("sk-test-openai", "gpt-nie-ma")
            ks.SETTINGS["openai_klucz"] = "sk-zly"
            with self.assertRaises(ks.ChatError) as e:
                ks.chat("Cześć")
            self.assertIn("Zły klucz OpenAI", str(e.exception))
            ks.SETTINGS["openai_klucz"] = ""
            self.assertFalse(ks.tablet_status()["chat"])
        finally:
            ks.OPENAI_URL = original_url

    def test_openai_key_is_secret(self):
        ks.SETTINGS["openai_klucz"] = "sk-sekret"
        self.assertIn("openai_klucz", ks.SECRET_SETTINGS)
        self.assertNotIn("sk-sekret", json.dumps(ks.tablet_status()))

    def test_settings_validation(self):
        new = ks.merge_settings(ks.SETTINGS, {"dostawca_ai": "claude", "lmstudio_adres": "http://192.168.1.5:1234/v1/"})
        self.assertEqual(new["lmstudio_adres"], "http://192.168.1.5:1234/v1")
        with self.assertRaises(ks.SettingsError):
            ks.merge_settings(ks.SETTINGS, {"dostawca_ai": "chatgpt"})
        with self.assertRaises(ks.SettingsError):
            ks.merge_settings(ks.SETTINGS, {"lmstudio_adres": "file:///C:/Windows"})


if __name__ == "__main__":
    unittest.main()
