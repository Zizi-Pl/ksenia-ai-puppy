"""Tests of the local model in LM Studio. LM Studio is replaced by a tiny fake server on localhost."""

import base64
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402,F401  (chooses the temporary data folder)

import utils  # noqa: E402
from constants import AiProvider, Format, Usage  # noqa: E402
from ksenia import claude, conversation, openai_compat, reports, settings, settings_form  # noqa: E402

ORIGINAL_CLAUDE = claude.ask_claude


class FakeLmStudio(BaseHTTPRequestHandler):
    """Answers like LM Studio's OpenAI-compatible server and remembers the last request."""

    requests = []
    auth = []
    content = json.dumps(
        {
            "tekst": "Liście żółkną, bo drzewo przestaje robić chlorofil.",
            "emocja": "zamyslenie",
            "kosteczka": False,
            "czeka_na_odpowiedz": True,
        }
    )
    models = ["gemma-3-12b-it"]
    finish_reason = "stop"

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
        self._send(
            {
                "choices": [
                    {"message": {"content": self.content}, "finish_reason": self.finish_reason}
                ],
                "model": "gemma-3-12b-it",
                "usage": {"prompt_tokens": 900, "completion_tokens": 60},
            }
        )


class TestLmStudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = isolation.new_context()
        cls.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeLmStudio)
        cls.url = "http://127.0.0.1:%d/v1" % cls.fake.server_address[1]
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()
        cls.fake.server_close()
        claude.ask_claude = ORIGINAL_CLAUDE

    def setUp(self):
        self.ctx.settings.values.clear()
        self.ctx.settings.values.update(dict(settings.DEFAULTS))
        self.ctx.settings.values.update(
            {
                "dostawca_ai": AiProvider.LM_STUDIO,
                "lmstudio_adres": self.url,
                "lmstudio_model": "gemma-3-12b-it",
                "anthropic_klucz": "",
                "godzina_od": "00:00",
                "godzina_do": "00:00",
            }
        )
        with self.ctx.database.connect() as con:
            for t in ("wiadomosci", "sesje", "zuzycie", "stan"):
                con.execute("DELETE FROM " + t)
        FakeLmStudio.requests.clear()
        FakeLmStudio.content = json.dumps(
            {
                "tekst": "Liście żółkną, bo drzewo przestaje robić chlorofil.",
                "emocja": "zamyslenie",
                "kosteczka": False,
                "czeka_na_odpowiedz": True,
            }
        )

        def no_claude(*a):
            raise AssertionError("Claude must not be called when LM Studio is chosen")

        claude.ask_claude = no_claude

    def test_chat_goes_to_lm_studio_without_anthropic_key(self):
        d = conversation.chat(self.ctx, "Dlaczego liście żółkną?", "pytanie")
        self.assertTrue(d["ok"])
        self.assertIn("chlorofil", d["tekst"])
        sent = FakeLmStudio.requests[0]
        self.assertEqual(sent["model"], "gemma-3-12b-it")
        self.assertIn("max_tokens", sent)
        self.assertNotIn("max_completion_tokens", sent)
        self.assertEqual(sent["temperature"], 0.7)
        self.assertEqual(sent["messages"][0]["role"], "system")
        self.assertIn("Ksenią", sent["messages"][0]["content"])
        self.assertEqual(
            sent["messages"][-1],
            {"role": "user", "content": "[Pytanie do AI] Dlaczego liście żółkną?"},
        )
        self.assertEqual(sent["response_format"]["type"], "json_schema")
        self.assertEqual(sent["response_format"]["json_schema"]["schema"], claude.REPLY_SCHEMA)
        # local tokens are counted separately and cost nothing
        u = self.ctx.database.usage_of_month(utils.format_time(Format.MONTH))
        self.assertEqual((u.get(Usage.LOCAL_IN), u.get(Usage.LOCAL_OUT)), (900, 60))
        self.assertIsNone(u.get(Usage.CLAUDE_IN))
        report = reports.usage_report(self.ctx)
        self.assertEqual(report["claude_cost_usd"], 0)
        self.assertEqual((report["local_in"], report["local_out"]), (900, 60))
        with self.ctx.database.connect() as con:
            model = con.execute("SELECT model FROM wiadomosci WHERE rola='ksenia'").fetchone()[0]
        self.assertEqual(model, "lmstudio:gemma-3-12b-it")
        self.assertTrue(conversation.tablet_status(self.ctx)["chat"])

    def test_photo_is_sent_as_data_url(self):
        jpg = b"\xff\xd8\xff\xe0" + b"x" * 50
        conversation.chat(
            self.ctx,
            "Co to jest?",
            "zdjecie",
            photo_b64=base64.b64encode(jpg).decode(),
            photo_file="a.jpg",
        )
        content = FakeLmStudio.requests[0]["messages"][-1]["content"]
        self.assertEqual(content[0]["type"], "image_url")
        self.assertTrue(content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(content[1], {"type": "text", "text": "Co to jest?"})

    def test_thinking_and_plain_text_replies(self):
        FakeLmStudio.content = (
            '<think>hmm</think>{"tekst": "Hau!", "emocja": "radosc", "kosteczka": false, '
            '"czeka_na_odpowiedz": false}'
        )
        self.assertEqual(conversation.chat(self.ctx, "Cześć")["tekst"], "Hau!")
        FakeLmStudio.content = "Zwykły tekst bez JSON-a."
        self.assertEqual(conversation.chat(self.ctx, "Cześć")["tekst"], "Zwykły tekst bez JSON-a.")

    def test_lm_studio_not_running(self):
        self.ctx.settings.values["lmstudio_adres"] = "http://127.0.0.1:9/v1"  # nothing listens here
        with self.assertRaises(claude.ChatError) as e:
            conversation.chat(self.ctx, "Cześć")
        self.assertIn("LM Studio", str(e.exception))

    def test_check_local_model(self):
        self.assertIn("gemma-3-12b-it", openai_compat.check_local_model(self.url, ""))
        with self.assertRaises(claude.ChatError):
            openai_compat.check_local_model(self.url, "nie-ma-takiego")

    def test_openai_provider(self):
        original_url = openai_compat.OPENAI_URL
        openai_compat.OPENAI_URL = self.url  # the fake server pretends to be OpenAI
        self.ctx.settings.values.update(
            {
                "dostawca_ai": AiProvider.OPENAI,
                "openai_klucz": "sk-test-openai",
                "openai_model": "gpt-4o-mini",
            }
        )
        FakeLmStudio.auth.clear()
        try:
            self.assertTrue(conversation.tablet_status(self.ctx)["chat"])
            d = conversation.chat(self.ctx, "Dlaczego zimą jest ślisko?", "pytanie")
            self.assertTrue(d["ok"])
            sent = FakeLmStudio.requests[-1]
            self.assertEqual(FakeLmStudio.auth[-1], "Bearer sk-test-openai")
            self.assertEqual(sent["model"], "gpt-4o-mini")
            self.assertIn("max_completion_tokens", sent)
            self.assertNotIn("temperature", sent)
            self.assertEqual(
                sent["messages"][-1]["content"], "[Pytanie do AI] Dlaczego zimą jest ślisko?"
            )
            u = self.ctx.database.usage_of_month()
            self.assertEqual((u.get(Usage.OPENAI_IN), u.get(Usage.OPENAI_OUT)), (900, 60))
            self.assertIsNone(u.get(Usage.CLAUDE_IN))
            with self.ctx.database.connect() as con:
                model = con.execute("SELECT model FROM wiadomosci WHERE rola='ksenia'").fetchone()[
                    0
                ]
            self.assertTrue(model.startswith(openai_compat.OPENAI_MODEL_PREFIX))
            self.assertIn(
                "gemma-3-12b-it", openai_compat.check_openai("sk-test-openai", "gemma-3-12b-it")
            )
            with self.assertRaises(claude.ChatError):
                openai_compat.check_openai("sk-test-openai", "gpt-nie-ma")
            self.ctx.settings.values["openai_klucz"] = "sk-zly"
            with self.assertRaises(claude.ChatError) as e:
                conversation.chat(self.ctx, "Cześć")
            self.assertIn("Zły klucz OpenAI", str(e.exception))
            self.ctx.settings.values["openai_klucz"] = ""
            self.assertFalse(conversation.tablet_status(self.ctx)["chat"])
        finally:
            openai_compat.OPENAI_URL = original_url

    def test_openai_key_is_secret(self):
        self.ctx.settings.values["openai_klucz"] = "sk-sekret"
        self.assertIn("openai_klucz", settings.SECRET_SETTINGS)
        self.assertNotIn("sk-sekret", json.dumps(conversation.tablet_status(self.ctx)))

    def test_settings_validation(self):
        new = settings_form.merge_settings(
            self.ctx.settings.values,
            {"dostawca_ai": "claude", "lmstudio_adres": "http://192.168.1.5:1234/v1/"},
        )
        self.assertEqual(new["lmstudio_adres"], "http://192.168.1.5:1234/v1")
        with self.assertRaises(settings_form.SettingsError):
            settings_form.merge_settings(self.ctx.settings.values, {"dostawca_ai": "chatgpt"})
        with self.assertRaises(settings_form.SettingsError):
            settings_form.merge_settings(
                self.ctx.settings.values, {"lmstudio_adres": "file:///C:/Windows"}
            )

    def test_unbalanced_thinking_never_reaches_the_child(self):
        for raw in (
            "<think>The child asked",
            'reasoning</think>{"tekst": "Hau!", "emocja": "radosc", '
            '"kosteczka": false, "czeka_na_odpowiedz": false}',
        ):
            FakeLmStudio.content = raw
            text = conversation.chat(self.ctx, "Cześć")["tekst"]
            self.assertNotIn("think", text.lower())
            self.assertNotIn("child asked", text)
            self.assertNotIn("reasoning", text)

    def test_markdown_and_broken_json_are_not_read_aloud(self):
        FakeLmStudio.content = (
            '```json\n{"tekst": "Hau!", "emocja": "radosc", "kosteczka": false, '
            '"czeka_na_odpowiedz": false}\n```'
        )
        self.assertEqual(conversation.chat(self.ctx, "Cześć")["tekst"], "Hau!")
        FakeLmStudio.content = '{"tekst": "Liście żół'
        self.assertEqual(conversation.chat(self.ctx, "Cześć")["tekst"], openai_compat.FALLBACK_TEXT)

    def test_truncated_reply_gives_polish_error(self):
        FakeLmStudio.content = '{"tekst": "Liście żół'
        FakeLmStudio.finish_reason = "length"
        try:
            with self.assertRaises(claude.ChatError) as e:
                conversation.chat(self.ctx, "Cześć")
        finally:
            FakeLmStudio.finish_reason = "stop"
        self.assertIn("za długa", str(e.exception))

    def test_http_error_text_stays_out_of_the_message(self):
        class Broken(FakeLmStudio):
            def do_POST(self):
                body = b"Internal secret English error text"
                self.send_response(500)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Broken)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.ctx.settings.values["lmstudio_adres"] = (
            "http://127.0.0.1:%d/v1" % srv.server_address[1]
        )
        try:
            with self.assertRaises(claude.ChatError) as e:
                conversation.chat(self.ctx, "Cześć")
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertNotIn("secret", str(e.exception))
        self.assertIn("LM Studio", str(e.exception))

    def test_bad_address_and_odd_responses(self):
        with self.assertRaises(settings_form.SettingsError):
            settings_form.merge_settings(
                self.ctx.settings.values, {"lmstudio_adres": "http://localhost:12a4/v1"}
            )
        with self.assertRaises(settings_form.SettingsError):
            settings_form.merge_settings(self.ctx.settings.values, {"lmstudio_adres": "http://"})
        FakeLmStudio.models = []
        try:
            with self.assertRaises(claude.ChatError):
                openai_compat.check_local_model(self.url, "")
        finally:
            FakeLmStudio.models = ["gemma-3-12b-it"]
        # a response that is a JSON list instead of an object
        with mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b"[]"
            with self.assertRaises(claude.ChatError):
                openai_compat.check_local_model(self.url, "")

    def test_empty_model_records_the_model_that_answered(self):
        self.ctx.settings.values["lmstudio_model"] = ""
        conversation.chat(self.ctx, "Cześć")
        self.assertNotIn("model", FakeLmStudio.requests[0])
        with self.ctx.database.connect() as con:
            model = con.execute("SELECT model FROM wiadomosci WHERE rola='ksenia'").fetchone()[0]
        self.assertEqual(model, "lmstudio:gemma-3-12b-it")
        self.assertIn("Nie wybrano modelu", openai_compat.check_local_model(self.url, ""))


if __name__ == "__main__":
    unittest.main()
