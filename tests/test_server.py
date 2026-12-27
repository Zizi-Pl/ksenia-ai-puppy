"""Tests of Ksenia's server. The Claude and TTS services are stubbed – no keys or internet needed.

Run:  python -m unittest discover -s tests -v
"""

import dataclasses
import json
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from socketserver import StreamRequestHandler
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402,F401  (chooses the temporary data folder)

from constants import AiProvider, Reason  # noqa: E402
from ksenia import (  # noqa: E402
    app,
    claude,
    conversation,
    handler,
    limits,
    network,
    openai_compat,
    paths,
    settings,
    voice,
)
from ksenia.claude import ChatResult  # noqa: E402

handler.Handler.log_message = lambda *a: None  # keep the test log quiet
ORIGINAL_CLAUDE = claude.ask_claude


class StubClaude:
    """Pretends to be Claude: remembers the requests and returns a prepared reply."""

    def __init__(self):
        self.calls = []
        self.reply = {
            "tekst": "Hau! Cześć!",
            "emocja": "radosc",
            "kosteczka": False,
            "czeka_na_odpowiedz": True,
        }

    def __call__(self, system, messages, model, key):
        self.calls.append(
            {
                "system": system,
                "messages": json.loads(json.dumps(messages)),
                "model": model,
                "key": key,
            }
        )
        return ChatResult(dict(self.reply), 120, 30)


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = isolation.new_context()
        cls.srv = app.HttpServer(("127.0.0.1", 0), handler.Handler, cls.ctx)
        cls.url = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.tts_calls = []

        class FakeAzure(voice.TtsProvider):
            name = "azure"

            def synthesize(self, text, voice_name, pitch, rate):
                cls.tts_calls.append(text)
                return b"ID3-udawane-mp3-" + text.encode("utf-8")

        cls.ctx.tts_providers["azure"] = FakeAzure(cls.ctx.settings)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        claude.ask_claude = ORIGINAL_CLAUDE

    def setUp(self):
        self.ctx.settings.values.clear()
        self.ctx.settings.values.update(dict(settings.DEFAULTS))
        self.ctx.settings.values.update(
            {
                "anthropic_klucz": "sk-test",
                "azure_klucz": "az-test",
                "godzina_od": "00:00",
                "godzina_do": "00:00",
            }
        )  # round the clock
        with self.ctx.database.connect() as con:
            for t in ("wiadomosci", "sesje", "zuzycie", "stan", "historia"):
                con.execute("DELETE FROM " + t)
        self.claude = StubClaude()
        claude.ask_claude = self.claude
        self.tts_calls.clear()

    # helpers
    def get(self, path, token=None):
        req = urllib.request.Request(self.url + path, headers={"X-Token": token} if token else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def log_in(self, pin="1234"):
        self.ctx.settings.values["pin_rodzica"] = pin
        code, d = self.post_json("/api/login", {"pin": pin})
        self.assertEqual(code, 200, d)
        return d["token"]

    def post(self, path, data, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Token"] = token
        req = urllib.request.Request(
            self.url + path, data=json.dumps(data).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def post_json(self, path, data, token=None):
        code, body, _ = self.post(path, data, token)
        return code, json.loads(body)

    # --- pages and status ---
    def test_pages(self):
        for page in ("/", "/ustawienia"):
            code, body, headers = self.get(page)
            self.assertEqual(code, 200)
            self.assertIn("text/html", headers["Content-Type"])
        code, body, _ = self.get("/api/status")
        d = json.loads(body)
        self.assertTrue(d["chat"])
        self.assertTrue(d["available"])

    def test_clear_button_next_to_question_field(self):
        """The ✕ follows the text field directly (the CSS hides it while the field is empty)."""
        html = self.get("/")[1].decode("utf-8")
        self.assertRegex(html, r'<input id="txt"[^>]*>\s*<button id="clearTxt"')
        self.assertIn('aria-label="Wyczyść pole"', html)
        self.assertIn("getElementById('clearTxt')", self.get("/ksenia.js")[1].decode("utf-8"))

    def test_pages_use_separate_script_and_style_files(self):
        """CSS and JavaScript live in their own files, served with the right type."""
        files = {
            "/": ("/ksenia.css", "/ksenia.js"),
            "/ustawienia": ("/ustawienia.css", "/ustawienia.js"),
        }
        for page, (css, js) in files.items():
            html = self.get(page)[1].decode("utf-8")
            self.assertNotIn("<style>", html)
            self.assertNotIn("<script>", html)
            self.assertIn('href="%s"' % css, html)
            self.assertIn('src="%s"' % js, html)
            for path, kind in ((css, "text/css"), (js, "javascript")):
                code, body, headers = self.get(path)
                self.assertEqual(code, 200, path)
                self.assertIn(kind, headers["Content-Type"])
                self.assertTrue(body)

    def test_webp_files_are_served_as_webp(self):
        """The dog's layer images are WebP files and need the right type."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            img = os.path.join(tmp, "dog-test.webp")
            with open(img, "wb") as f:
                f.write(b"RIFF\x00\x00\x00\x00WEBP")
            with mock.patch.object(
                paths, "www_file", lambda name: img if name == "dog-test.webp" else None
            ):
                code, body, headers = self.get("/dog-test.webp")
        self.assertEqual(code, 200)
        self.assertIn("image/webp", headers["Content-Type"])

    def test_service_worker_caches_the_page_files(self):
        _, body, _ = self.get("/sw.js")
        shell = body.decode("utf-8")
        for path in ("/ksenia.css", "/ksenia.js"):
            self.assertIn("'%s'" % path, shell)

    def test_panel_handles_every_unavailability_reason(self):
        """Each Reason must have its own status text, not fall through to the daily limit."""
        _, body, _ = self.get("/ustawienia.js")
        page = body.decode("utf-8")
        for reason in (Reason.PAUSE, Reason.BREAK, Reason.HOURS):
            self.assertIn("s.reason === '%s'" % reason, page)
        self.assertIn("wstrzymana do", page)

    def test_pwa(self):
        code, body, headers = self.get("/manifest.webmanifest")
        self.assertEqual(code, 200)
        self.assertIn("manifest+json", headers["Content-Type"])
        m = json.loads(body)
        self.assertEqual(m["display"], "fullscreen")
        for icon in m["icons"]:
            code, png, headers = self.get(icon["src"])
            self.assertEqual(
                (code, headers["Content-Type"], png[:4]), (200, "image/png", b"\x89PNG")
            )
        code, js, headers = self.get("/sw.js")
        self.assertEqual(code, 200)
        self.assertIn("javascript", headers["Content-Type"])

    def test_status_does_not_leak_keys(self):
        code, body, _ = self.get("/api/status")
        self.assertNotIn(b"sk-test", body)
        self.assertNotIn(b"az-test", body)

    # --- TTS ---
    def test_tts_and_cache(self):
        code, audio, headers = self.post(
            "/api/tts", {"tekst": "Hau hau", "glos": "azure:pl-PL-ZofiaNeural"}
        )
        self.assertEqual(code, 200)
        self.assertEqual(headers["X-From-Cache"], "0")
        code, audio2, headers = self.post(
            "/api/tts", {"tekst": "Hau hau", "glos": "azure:pl-PL-ZofiaNeural"}
        )
        self.assertEqual(headers["X-From-Cache"], "1")
        self.assertEqual(audio, audio2)
        self.assertEqual(self.tts_calls, ["Hau hau"])
        self.assertEqual(
            self.ctx.database.usage_of_month().get("tts_azure"), 7
        )  # cached audio is not counted

    # --- chat ---
    def test_basic_chat(self):
        code, d = self.post_json("/api/chat", {"tekst": "Co to jest AI?"})
        self.assertEqual(code, 200, d)
        self.assertEqual(d["tekst"], "Hau! Cześć!")
        self.assertEqual(d["emocja"], "radosc")
        call = self.claude.calls[0]
        self.assertEqual(call["model"], "claude-haiku-5-5")
        self.assertEqual(call["key"], "sk-test")
        self.assertIn("Ksenią", call["system"])
        self.assertEqual(call["messages"], [{"role": "user", "content": "Co to jest AI?"}])
        u = self.ctx.database.usage_of_month()
        self.assertEqual((u["claude_we"], u["claude_wy"]), (120, 30))

    def test_ask_ai_question_mode(self):
        self.post_json(
            "/api/chat", {"tekst": "Dlaczego liście żółkną jesienią?", "tryb": "pytanie"}
        )
        self.post_json("/api/chat", {"tekst": "A dlaczego zimą jest ślisko?", "tryb": "pytanie"})
        first, second = self.claude.calls
        self.assertEqual(
            first["messages"][-1]["content"], "[Pytanie do AI] Dlaczego liście żółkną jesienią?"
        )
        # the question rebuilt from history looks exactly like when it was sent (prompt cache hits)
        self.assertEqual(second["messages"][: len(first["messages"])], first["messages"])
        self.assertTrue(second["messages"][-1]["content"].startswith("[Pytanie do AI] "))
        # the parent sees the question without the prefix
        tok = self.log_in()
        code, body, _ = self.get("/api/conversations", tok)
        child = [m for m in json.loads(body) if m["rola"] == "dziecko"]
        self.assertEqual(child[0]["tekst"], "Dlaczego liście żółkną jesienią?")
        self.assertEqual(child[0]["tryb"], "pytanie")

    def test_prompt_is_factual(self):
        prompt = claude.SYSTEM_PROMPT
        self.assertIn("PYTANIA DO AI", prompt)
        self.assertIn("Chwal za to, co dziecko zrobiło", prompt)
        self.assertIn("porównanie", prompt)
        self.assertNotIn("chwal za wysiłek", prompt)

    def test_context_and_sessions(self):
        self.post_json("/api/chat", {"tekst": "Pierwsze"})
        self.claude.reply["tekst"] = "Druga odpowiedź"
        self.post_json("/api/chat", {"tekst": "Drugie"})
        role = [m["role"] for m in self.claude.calls[1]["messages"]]
        self.assertEqual(role, ["user", "assistant", "user"])
        # new conversation = clean context
        self.post_json("/api/new_conversation", {})
        self.post_json("/api/chat", {"tekst": "Trzecie"})
        self.assertEqual(len(self.claude.calls[2]["messages"]), 1)
        with self.ctx.database.connect() as con:
            self.assertEqual(
                con.execute("SELECT COUNT(DISTINCT sesja_id) FROM wiadomosci").fetchone()[0], 2
            )

    def test_context_limited_to_n(self):
        self.ctx.settings.values["kontekst_wiadomosci"] = 4
        for i in range(8):
            self.post_json("/api/chat", {"tekst": "Pytanie %d" % i})
        last = self.claude.calls[-1]["messages"]
        self.assertLessEqual(len(last), 13)  # at most 3×N messages + the current one
        self.assertGreaterEqual(len(last), 4)
        self.ctx.settings.values["kontekst_wiadomosci"] = 4
        self.post_json("/api/chat", {"tekst": "Pytanie 8"})
        last = self.claude.calls[-1]["messages"]
        self.assertEqual(last[-1]["content"], "Pytanie 8")

    def test_context_start_jumps_instead_of_sliding(self):
        # with N=10 the context grows to 30, then jumps to the last 10 and grows again
        starts = [conversation.context_start(count, 10) for count in range(1, 80)]
        self.assertEqual(starts[:30], [0] * 30)
        for count in range(1, 80):
            s = conversation.context_start(count, 10)
            self.assertGreaterEqual(count - s, 10 if count >= 10 else count)
            self.assertLessEqual(count - s, 30)
        # the start changes rarely (every 20 messages), so the conversation prefix hits the cache
        self.assertLessEqual(len(set(starts)), 4)

    def test_context_stable_prefix(self):
        self.ctx.settings.values["kontekst_wiadomosci"] = 4  # at most 12 messages in the context
        for i in range(8):
            self.post_json("/api/chat", {"tekst": "Pytanie %d" % i})
        calls = self.claude.calls
        for a, b in zip(
            calls[:5], calls[1:6]
        ):  # until there is a jump – the old context is a prefix
            self.assertEqual(b["messages"][: len(a["messages"])], a["messages"])
        self.assertLessEqual(
            max(len(x["messages"]) for x in calls), 13
        )  # 3×N from history + the current one

    def test_cache_counters(self):
        tok = self.log_in()
        self.claude_returns_cache = True
        original = self.claude.__class__.__call__

        def with_cache(slf, system, messages, model, key):
            result = original(slf, system, messages, model, key)
            return ChatResult(result.reply, 1000, 30, cache_write=100, cache_read=800)

        self.claude.__class__.__call__ = with_cache
        try:
            self.post_json("/api/chat", {"tekst": "Cześć"})
        finally:
            self.claude.__class__.__call__ = original
        code, body, _ = self.get("/api/usage", tok)
        d = json.loads(body)
        self.assertEqual((d["claude_cache_odczyt"], d["claude_cache_zapis"]), (800, 100))
        expected = (100 + 1.25 * 100 + 0.1 * 800) / 1e6 * 0.10 + 30 / 1e6 * 0.50
        self.assertAlmostEqual(d["claude_cost_usd"], expected, places=6)

    def test_new_session_after_gap(self):
        t = time.time()
        conversation.chat(self.ctx, "Raz", now=t)
        conversation.chat(self.ctx, "Dwa", now=t + 31 * 60)
        self.assertEqual(len(self.claude.calls[1]["messages"]), 1)

    def test_extra_parent_instructions(self):
        self.ctx.settings.values["dodatkowe_instrukcje"] = "Dziecko lubi dinozaury."
        self.post_json("/api/chat", {"tekst": "Cześć"})
        self.assertIn("Dziecko lubi dinozaury.", self.claude.calls[0]["system"])

    def test_game_starts_with_note(self):
        code, d = self.post_json("/api/chat", {"tryb": "tabliczka"})
        self.assertEqual(code, 200)
        body = self.claude.calls[0]["messages"][-1]["content"]
        self.assertIn("Tabliczka mnożenia", body)
        self.assertTrue(body.startswith("[Notatka]"))

    def test_new_games(self):
        for mode, name in (
            ("angielski", "Angielski"),
            ("rymy", "Rymy hip-hop"),
            ("ciekawostki", "Ciekawostki"),
        ):
            self.post_json("/api/chat", {"tryb": mode})
            self.assertIn(name, self.claude.calls[-1]["messages"][-1]["content"])
        self.assertIn("czytaj", claude.SYSTEM_PROMPT)

    def test_initial_instructions(self):
        file_path = os.path.join(self.ctx.paths.data_dir, "ustawienia_test.json")
        store = settings.Settings(dataclasses.replace(self.ctx.paths, settings_file=file_path))
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump({"dodatkowe_instrukcje": "", "pin_rodzica": "1234"}, f)
            loaded = store.read_or_create()  # existing installation with empty instructions
            self.assertEqual(loaded["dodatkowe_instrukcje"], settings.INITIAL_INSTRUCTIONS)
            self.assertTrue(loaded["instrukcje_startowe_wpisane"])
            loaded["dodatkowe_instrukcje"] = ""  # the parent cleared them on purpose
            store.save(loaded)
            self.assertEqual(store.read_or_create()["dodatkowe_instrukcje"], "")
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump({"dodatkowe_instrukcje": "Własne"}, f)
            self.assertEqual(
                store.read_or_create()["dodatkowe_instrukcje"], "Własne"
            )  # does not overwrite
        finally:
            os.remove(file_path)

    def test_bones(self):
        self.claude.reply["kosteczka"] = True
        self.post_json("/api/chat", {"tekst": "56"})
        code, d = self.post_json("/api/chat", {"tekst": "42"})
        self.assertEqual(d["kosteczki"], 2)
        code, body, _ = self.get("/api/status")
        self.assertEqual(json.loads(body)["kosteczki"], 2)

    def test_bad_emotion_replaced(self):
        self.claude.reply["emocja"] = "wsciekla"
        code, d = self.post_json("/api/chat", {"tekst": "x"})
        self.assertEqual(d["emocja"], "spokoj")

    def test_missing_key(self):
        self.ctx.settings.values["anthropic_klucz"] = ""
        code, d = self.post_json("/api/chat", {"tekst": "x"})
        self.assertEqual(code, 502)
        self.assertIn("klucza Anthropic", d["error"])

    def test_claude_error_keeps_question(self):
        def broken(*a):
            raise claude.ChatError("Brak połączenia")

        claude.ask_claude = broken
        code, d = self.post_json("/api/chat", {"tekst": "Pierwsze pytanie"})
        self.assertEqual(code, 502)
        claude.ask_claude = self.claude
        self.post_json("/api/chat", {"tekst": "Drugie pytanie"})
        messages = self.claude.calls[0]["messages"]
        self.assertEqual(len(messages), 1)
        self.assertIn("Pierwsze pytanie", messages[0]["content"])
        self.assertIn("Drugie pytanie", messages[0]["content"])

    # --- limits ---
    def test_hours(self):
        self.ctx.settings.values.update({"godzina_od": "07:00", "godzina_do": "20:00"})
        night = time.mktime(time.strptime("2026-12-04 22:30", "%Y-%m-%d %H:%M"))
        d = conversation.chat(self.ctx, "Hej", now=night)
        self.assertFalse(d["ok"])
        self.assertEqual(d["availability"]["reason"], "godziny")
        self.assertIn("07:00", d["tekst"])
        self.assertEqual(self.claude.calls, [])
        day = time.mktime(time.strptime("2026-12-04 10:00", "%Y-%m-%d %H:%M"))
        self.assertTrue(conversation.chat(self.ctx, "Hej", now=day)["ok"])

    def test_pause_until_tomorrow_ends_at_the_start_hour(self):
        now = time.mktime((2026, 6, 10, 15, 30, 0, 0, 0, -1))
        for start, expected in (("00:00", "00:00"), ("09:15", "09:15"), ("", "07:00")):
            with self.subTest(start=start):
                self.ctx.settings.values["godzina_od"] = start
                until = limits.pause(self.ctx, now=now)
                self.assertEqual(
                    time.strftime("%Y-%m-%d %H:%M", time.localtime(until)),
                    "2026-06-11 " + expected,
                )

    def test_bad_parent_input_is_rejected_with_400(self):
        token = self.log_in()
        code, d = self.post_json("/api/pause", {"minutes": "abc"}, token)
        self.assertEqual((code, d["error"]), (400, "Podaj liczbę minut."))
        code, d = self.post_json("/api/add_minutes", {"minutes": 0}, token)
        self.assertEqual((code, d["error"]), (400, "Podaj liczbę minut (co najmniej 1)."))
        code, body, _ = self.get("/api/history?limit=abc", token)
        self.assertEqual(code, 400)
        self.assertEqual(json.loads(body)["error"], "Parametr limit musi być liczbą całkowitą.")

    def test_daily_limit(self):
        self.ctx.settings.values["limit_dzienny"] = 2
        self.assertTrue(self.post_json("/api/chat", {"tekst": "1"})[1]["ok"])
        self.assertTrue(self.post_json("/api/chat", {"tekst": "2"})[1]["ok"])
        code, d = self.post_json("/api/chat", {"tekst": "3"})
        self.assertFalse(d["ok"])
        self.assertEqual(d["availability"]["reason"], "limit")
        self.assertEqual(len(self.claude.calls), 2)

    def test_play_time_and_break(self):
        self.ctx.settings.values.update({"zabawa_max_min": 30, "przerwa_min": 30})
        t = time.mktime(time.strptime("2026-12-04 10:00", "%Y-%m-%d %H:%M"))
        for minute in range(0, 30, 5):  # 25 minutes of play – still allowed
            self.assertTrue(
                limits.check_availability(self.ctx, t + minute * 60, activity=True).available
            )
        s = limits.check_availability(self.ctx, t + 30 * 60, activity=True)
        self.assertFalse(s.available)
        self.assertEqual(s.reason, "przerwa")
        self.assertEqual(s.back_at, "11:00")
        self.assertFalse(limits.check_availability(self.ctx, t + 45 * 60).available)
        self.assertTrue(limits.check_availability(self.ctx, t + 61 * 60, activity=True).available)

    def test_natural_break_resets_play(self):
        self.ctx.settings.values.update({"zabawa_max_min": 30, "przerwa_min": 30})
        t = time.time()
        limits.check_availability(self.ctx, t, activity=True)
        limits.check_availability(self.ctx, t + 20 * 60, activity=True)
        # 40 minutes unused, then another 20 minutes – no forced break
        self.assertTrue(limits.check_availability(self.ctx, t + 60 * 60, activity=True).available)
        self.assertTrue(limits.check_availability(self.ctx, t + 80 * 60, activity=True).available)

    def test_presence(self):
        code, d = self.post_json("/api/presence", {})
        self.assertEqual(code, 200)
        self.assertTrue(d["available"])

    def test_tablet_is_remembered(self):
        """Any of the tablet's requests marks it as seen (for the tray icon)."""
        tablet_ip = "192.168.1.50"

        def setup_as_tablet(handler):
            # the test client connects over loopback, which is never counted as the tablet
            handler.client_address = (tablet_ip, handler.client_address[1])
            StreamRequestHandler.setup(handler)

        requests = (
            ("/api/presence", {}),
            ("/api/chat", {"tekst": "Cześć"}),
            ("/api/tts", {"tekst": "Hau", "glos": "azure:pl-PL-ZofiaNeural"}),
        )
        for path, data in requests:
            with (
                self.subTest(path=path),
                mock.patch.object(self.ctx, "tablet", network.TabletTracker()),
                mock.patch.object(handler.Handler, "setup", setup_as_tablet),
                mock.patch.object(network, "lan_address", return_value="192.168.1.10"),
            ):
                before = time.time()
                code, body, _ = self.post(path, data)
                self.assertEqual(code, 200, body)
                self.assertEqual(self.ctx.tablet.ip, tablet_ip)
                self.assertGreaterEqual(self.ctx.tablet.time, before)

    # --- settings ---
    def test_settings_pin_and_masks(self):
        tok = self.log_in()
        self.assertEqual(self.get("/api/settings")[0], 403)  # without logging in
        self.assertEqual(self.get("/api/settings", "zly-token")[0], 403)
        code, body, _ = self.get("/api/settings", tok)
        d = json.loads(body)
        self.assertEqual(d["anthropic_klucz"], settings.MASK)
        self.assertEqual(d["pin_rodzica"], settings.MASK)
        self.assertNotIn(b"sk-test", body)
        code, d = self.post_json(
            "/api/settings",
            {
                "anthropic_klucz": settings.MASK,
                "pin_rodzica": settings.MASK,
                "limit_dzienny": "25",
                "godzina_od": "08:30",
                "model": "claude-sonnet-5-5",
            },
            tok,
        )
        self.assertEqual(code, 200, d)
        self.assertEqual(self.ctx.settings.values["anthropic_klucz"], "sk-test")
        self.assertEqual(self.ctx.settings.values["pin_rodzica"], "1234")
        self.assertEqual(self.ctx.settings.values["limit_dzienny"], 25)
        self.assertEqual(self.ctx.settings.values["model"], "claude-sonnet-5-5")
        self.assertEqual(self.post_json("/api/settings", {"godzina_do": "dwudziesta"}, tok)[0], 400)
        self.assertEqual(self.post_json("/api/settings", {"pin_rodzica": "12"}, tok)[0], 400)
        self.assertEqual(self.post_json("/api/settings", {"limit_dzienny": "5"})[0], 403)

    def test_voice_saved_on_server(self):
        tok = self.log_in()
        code, d = self.post_json(
            "/api/settings",
            {
                "glos_tabletu": "cloud:azure:pl-PL-ZofiaNeural",
                "glos_wysokosc": 1.6,
                "glos_szybkosc": "0.9",
            },
            tok,
        )
        self.assertEqual(code, 200, d)
        code, body, _ = self.get("/api/status")  # every device gets the same
        s = json.loads(body)
        self.assertEqual(
            (s["glos"], s["wysokosc"], s["szybkosc"]), ("cloud:azure:pl-PL-ZofiaNeural", 1.6, 0.9)
        )
        self.assertEqual(self.post_json("/api/settings", {"glos_wysokosc": 9}, tok)[0], 200)
        self.assertEqual(self.ctx.settings.values["glos_wysokosc"], 2.0)  # clamped to the range
        self.assertEqual(self.post_json("/api/settings", {"glos_szybkosc": "szybko"}, tok)[0], 400)
        self.assertEqual(
            self.post_json("/api/settings", {"glos_tabletu": "x"})[0], 403
        )  # not without the PIN

    def test_saving_anthropic_key(self):
        tok = self.log_in()
        # the browser typed the saved PIN into the key field – do not overwrite the key
        code, d = self.post_json("/api/settings", {"anthropic_klucz": "1234"}, tok)
        self.assertEqual(code, 400)
        self.assertIn("sk-ant-", d["error"])
        self.assertEqual(self.ctx.settings.values["anthropic_klucz"], "sk-test")
        # spaces and newlines picked up when copying disappear
        code, d = self.post_json(
            "/api/settings", {"anthropic_klucz": "  sk-ant-api03-abc\n def "}, tok
        )
        self.assertEqual(code, 200, d)
        self.assertEqual(self.ctx.settings.values["anthropic_klucz"], "sk-ant-api03-abcdef")
        # dots from the masked field do not replace the key
        self.post_json("/api/settings", {"anthropic_klucz": "•••••"}, tok)
        self.assertEqual(self.ctx.settings.values["anthropic_klucz"], "sk-ant-api03-abcdef")
        # key pasted after the mask dots – only the key itself is saved
        code, d = self.post_json(
            "/api/settings", {"anthropic_klucz": settings.MASK + "sk-ant-api03-nowy"}, tok
        )
        self.assertEqual(code, 200, d)
        self.assertEqual(self.ctx.settings.values["anthropic_klucz"], "sk-ant-api03-nowy")

    def test_check_key(self):
        tok = self.log_in()
        self.assertEqual(self.post_json("/api/check_key", {"key": "x"})[0], 403)
        code, d = self.post_json("/api/check_key", {"key": "zly"}, tok)
        self.assertEqual(code, 400)
        original = claude.check_anthropic_key
        claude.check_anthropic_key = lambda k, m: "OK %s %s" % (k, m)
        try:
            code, d = self.post_json(
                "/api/check_key", {"key": settings.MASK, "model": "claude-haiku-5-5"}, tok
            )
            self.assertEqual(d["message"], "OK sk-test claude-haiku-5-5")  # mask = the saved key
        finally:
            claude.check_anthropic_key = original

    def test_check_key_openai(self):
        tok = self.log_in()
        self.ctx.settings.values["openai_klucz"] = "sk-saved"
        calls = []

        def fake_request(url, body=None, timeout=0, key=None, service=""):
            calls.append((url, key))
            return {"data": [{"id": "gpt-4o-mini"}]}

        with mock.patch.object(openai_compat, "_local_request", fake_request):
            code, d = self.post_json(
                "/api/check_key",
                {
                    "provider": AiProvider.OPENAI,
                    "key": settings.MASK_CHAR * 5,
                    "model": "gpt-4o-mini",
                },
                tok,
            )
            self.assertEqual(code, 200, d)
            self.assertEqual(
                calls[-1], (openai_compat.OPENAI_URL + "/models", "sk-saved")
            )  # masked: saved key
            code, d = self.post_json(
                "/api/check_key",
                {"provider": AiProvider.OPENAI, "key": "sk-typed", "model": "gpt-4o-mini"},
                tok,
            )
            self.assertEqual(code, 200, d)
            self.assertEqual(calls[-1][1], "sk-typed")
            code, d = self.post_json(
                "/api/check_key",
                {"provider": AiProvider.OPENAI, "key": "sk-typed", "model": "nie-ma"},
                tok,
            )
            self.assertEqual(code, 400)
            self.assertIn("nie jest dostępny", d["error"])
        self.ctx.settings.values["openai_klucz"] = ""
        code, d = self.post_json(
            "/api/check_key", {"provider": AiProvider.OPENAI, "key": settings.MASK_CHAR}, tok
        )
        self.assertEqual((code, d["error"]), (400, "Brak klucza OpenAI."))

    def test_check_key_lm_studio(self):
        tok = self.log_in()
        urls = []

        def fake_request(url, body=None, timeout=0, key=None, service=""):
            urls.append(url)
            return {"data": [{"id": "gemma"}]}

        with mock.patch.object(openai_compat, "_local_request", fake_request):
            code, d = self.post_json(
                "/api/check_key",
                {
                    "provider": AiProvider.LM_STUDIO,
                    "url": "http://localhost:1234/v1",
                    "model": "gemma",
                },
                tok,
            )
            self.assertEqual(code, 200, d)
            self.assertEqual(urls[-1], "http://localhost:1234/v1/models")
            self.assertIn("Model: gemma", d["message"])
            code, d = self.post_json(
                "/api/check_key",
                {"provider": AiProvider.LM_STUDIO, "url": "localhost:1234", "model": "gemma"},
                tok,
            )
            self.assertEqual(code, 400)
            self.assertIn("http://", d["error"])
            code, d = self.post_json(
                "/api/check_key",
                {"provider": AiProvider.LM_STUDIO, "url": "http://localhost:abc/v1"},
                tok,
            )
            self.assertEqual(
                (code, d["error"]), (400, "Adres LM Studio ma niepoprawny numer portu.")
            )
            code, d = self.post_json(
                "/api/check_key",
                {
                    "provider": AiProvider.LM_STUDIO,
                    "url": "http://localhost:1234/v1",
                    "model": "inny",
                },
                tok,
            )
            self.assertEqual(code, 400)
            self.assertIn("nie zna modelu inny", d["error"])

    def test_first_pin(self):
        self.ctx.settings.values["pin_rodzica"] = ""
        code, d = self.post_json("/api/login", {"pin": ""})
        self.assertTrue(d.get("set_pin"))
        self.assertEqual(self.post_json("/api/set_pin", {"pin": "abc"})[0], 400)
        code, d = self.post_json("/api/set_pin", {"pin": "2468"})
        self.assertEqual(code, 200)
        self.assertEqual(self.get("/api/settings", d["token"])[0], 200)
        self.assertEqual(
            self.post_json("/api/set_pin", {"pin": "1111"})[0], 403
        )  # not allowed a second time
        self.assertEqual(self.ctx.settings.values["pin_rodzica"], "2468")

    def test_lock_after_bad_pins(self):
        self.ctx.settings.values["pin_rodzica"] = "1234"
        self.ctx.auth._pin_attempts.clear()
        for _ in range(5):
            self.assertEqual(self.post_json("/api/login", {"pin": "0000"})[0], 403)
        code, d = self.post_json("/api/login", {"pin": "1234"})  # even the right PIN has to wait
        self.assertEqual(code, 429)
        self.ctx.auth._pin_attempts.clear()
        self.assertEqual(self.post_json("/api/login", {"pin": "1234"})[0], 200)

    def test_logout(self):
        tok = self.log_in()
        self.assertEqual(self.post_json("/api/logout", {}, tok)[0], 200)
        self.assertEqual(self.get("/api/settings", tok)[0], 403)

    # --- speaking (Azure STT through the server) ---
    def _wav(self, seconds=1.0):
        import struct

        data = b"\x00\x00" * int(16000 * seconds)
        return (
            b"RIFF"
            + struct.pack("<I", 36 + len(data))
            + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
            + b"data"
            + struct.pack("<I", len(data))
            + data
        )

    def _post_wav(self, data):
        req = urllib.request.Request(
            self.url + "/api/stt", data=data, method="POST", headers={"Content-Type": "audio/wav"}
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_stt_azure(self):
        original = voice.azure_stt
        recordings = []
        voice.azure_stt = lambda ctx, wav: recordings.append(wav) or "Ile to siedem razy osiem?"
        try:
            code, d = self._post_wav(self._wav(2))
            self.assertEqual(code, 200, d)
            self.assertEqual(d["tekst"], "Ile to siedem razy osiem?")
            self.assertEqual(len(recordings), 1)
            self.assertEqual(self.ctx.database.usage_of_month().get("stt_azure_s"), 2)
            code, d = self._post_wav(b"to nie jest wav, tylko tekst udajacy nagranie" * 3)
            self.assertEqual(code, 400)
            code, d = self._post_wav(b"")
            self.assertEqual(code, 400)
        finally:
            voice.azure_stt = original

    def test_stt_without_key(self):
        self.ctx.settings.values["azure_klucz"] = ""
        code, d = self._post_wav(self._wav(1))
        self.assertEqual(code, 502)
        self.assertIn("Azure", d["error"])

    def test_status_speech(self):
        code, body, _ = self.get("/api/status")
        d = json.loads(body)
        self.assertEqual(d["stt"], "przegladarka")
        self.assertTrue(d["stt_azure"])
        self.assertTrue(d["zywa_rozmowa"])
        tok = self.log_in()
        self.assertEqual(self.post_json("/api/settings", {"stt": "google"}, tok)[0], 400)
        self.assertEqual(
            self.post_json("/api/settings", {"stt": "azure", "zywa_rozmowa": False}, tok)[0], 200
        )
        self.assertEqual(self.ctx.settings.values["stt"], "azure")
        self.assertFalse(self.ctx.settings.values["zywa_rozmowa"])

    def test_check_before_sending(self):
        """The parent can make the child read and fix what the microphone heard before sending it."""
        self.assertFalse(json.loads(self.get("/api/status")[1])["sprawdz_przed_wyslaniem"])
        tok = self.log_in()
        self.assertEqual(
            self.post_json("/api/settings", {"sprawdz_przed_wyslaniem": True}, tok)[0], 200
        )
        self.assertIs(self.ctx.settings.values["sprawdz_przed_wyslaniem"], True)
        self.assertTrue(json.loads(self.get("/api/status")[1])["sprawdz_przed_wyslaniem"])

    # --- photos ---
    JPEG = b"\xff\xd8\xff\xe0" + b"udawany-jpeg" * 50 + b"\xff\xd9"

    def test_photo_to_claude_and_parent(self):
        import base64

        tok = self.log_in()
        b64 = "data:image/jpeg;base64," + base64.b64encode(self.JPEG).decode()
        code, d = self.post_json("/api/chat", {"zdjecie": b64})
        self.assertEqual(code, 200, d)
        body = self.claude.calls[0]["messages"][-1]["content"]
        self.assertEqual(body[0]["type"], "image")
        self.assertEqual(body[0]["source"]["media_type"], "image/jpeg")
        self.assertEqual(base64.b64decode(body[0]["source"]["data"]), self.JPEG)
        self.assertEqual(body[1], {"type": "text", "text": "Co to jest?"})
        # the photo is saved and visible to the parent next to the conversation
        code, body, _ = self.get("/api/conversations", tok)
        entry = [message for message in json.loads(body) if message["rola"] == "dziecko"][0]
        self.assertEqual(entry["tryb"], "zdjecie")
        self.assertTrue(entry["zdjecie"].endswith(".jpg"))
        self.assertTrue(
            os.path.isfile(os.path.join(self.ctx.paths.data_dir, "zdjecia", entry["zdjecie"]))
        )
        # image in the panel: token in the URL (an <img> tag sends no headers)
        code, jpg, headers = self.get("/api/photo?t=%s&file=%s" % (tok, entry["zdjecie"]))
        self.assertEqual((code, jpg, headers["Content-Type"]), (200, self.JPEG, "image/jpeg"))
        self.assertEqual(self.get("/api/photo?t=zly&file=" + entry["zdjecie"])[0], 403)
        # the export contains the photo embedded in the file
        code, html, headers = self.get("/api/export", tok)
        self.assertEqual(code, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertIn(base64.b64encode(self.JPEG), html)
        # on the next question the photo is not sent again
        self.post_json("/api/chat", {"tekst": "Czy to kot?"})
        history = self.claude.calls[1]["messages"]
        self.assertIsInstance(history[0]["content"], str)
        self.assertIn("zdjęcie", history[0]["content"])

    def test_photo_with_question(self):
        import base64

        self.post_json(
            "/api/chat", {"zdjecie": base64.b64encode(self.JPEG).decode(), "tekst": "Jaki to ptak?"}
        )
        self.assertEqual(
            self.claude.calls[0]["messages"][-1]["content"][1]["text"], "Jaki to ptak?"
        )

    def test_bad_photo(self):
        import base64

        code, d = self.post_json("/api/chat", {"zdjecie": base64.b64encode(b"GIF89a....").decode()})
        self.assertEqual(code, 502)
        self.assertIn("JPEG", d["error"])
        code, d = self.post_json("/api/chat", {"zdjecie": "@@@ to nie base64 @@@"})
        self.assertEqual(code, 502)
        self.assertEqual(self.claude.calls, [])

    def test_photo_no_path_traversal(self):
        tok = self.log_in()
        for bad_path in (
            "../ustawienia.json",
            "..\\ksenia.db",
            "C:/Windows/win.ini",
            "../../start.py",
        ):
            self.assertEqual(
                self.get("/api/photo?file=" + urllib.request.quote(bad_path), tok)[0], 404, bad_path
            )

    def test_messages_for_parent(self):
        tok = self.log_in()
        self.post_json("/api/chat", {"tekst": "Ile to siedem razy osiem?"})
        code, body, _ = self.get("/api/conversations", tok)
        d = json.loads(body)
        self.assertEqual([message["rola"] for message in d], ["dziecko", "ksenia"])
        self.assertEqual(self.get("/api/conversations")[0], 403)

    def test_non_numeric_limit(self):
        tok = self.log_in()
        for path in ("/api/conversations", "/api/history"):
            for bad_limit in ("x", "1.5"):
                code, body, _ = self.get("%s?limit=%s" % (path, bad_limit), tok)
                self.assertEqual(code, 400, path)
                self.assertIn("limit", json.loads(body)["error"])
            # an empty value still means the default count
            self.assertEqual(self.get(path + "?limit=", tok)[0], 200, path)
            self.assertEqual(self.get(path + "?limit=5", tok)[0], 200, path)

    def test_days_and_day_messages(self):
        tok = self.log_in()
        yesterday = time.time() - 86400
        conversation.chat(self.ctx, "Wczorajsze", now=yesterday)
        self.post_json("/api/chat", {"tekst": "Dzisiejsze"})
        code, body, _ = self.get("/api/days", tok)
        days = json.loads(body)
        self.assertEqual(
            [d["dzien"] for d in days],
            [time.strftime("%Y-%m-%d"), time.strftime("%Y-%m-%d", time.localtime(yesterday))],
        )
        self.assertEqual(days[0]["messages"], 1)
        code, body, _ = self.get("/api/conversations?day=" + days[1]["dzien"], tok)
        self.assertEqual([message["tekst"] for message in json.loads(body)][0], "Wczorajsze")
        code, html, _ = self.get(
            "/api/export?from=%s&to=%s" % (days[0]["dzien"], days[0]["dzien"]), tok
        )
        self.assertIn(b"Dzisiejsze", html)
        self.assertNotIn(b"Wczorajsze", html)

    def test_export_escapes_html(self):
        tok = self.log_in()
        self.post_json("/api/chat", {"tekst": "<script>alert(1)</script>"})
        code, html, _ = self.get("/api/export", tok)
        self.assertNotIn(b"<script>alert", html)
        self.assertIn(b"&lt;script&gt;", html)

    def test_usage(self):
        tok = self.log_in()
        self.post_json("/api/chat", {"tekst": "Cześć"})
        self.post(
            "/api/tts", {"tekst": "Liczę znaki %f" % time.time(), "glos": "azure:pl-PL-ZofiaNeural"}
        )
        code, body, _ = self.get("/api/usage", tok)
        d = json.loads(body)
        self.assertEqual((d["claude_we"], d["claude_wy"]), (120, 30))
        self.assertGreater(d["tts_azure_znaki"], 10)
        self.assertEqual(d["tts_azure_limit"], 500000)
        self.assertAlmostEqual(d["claude_cost_usd"], 120 / 1e6 * 0.10 + 30 / 1e6 * 0.50, places=6)

    def test_unblock_break(self):
        tok = self.log_in()
        self.ctx.database.set_state(
            "zabawa", {"start": None, "ostatnio": None, "przerwa_do": time.time() + 600}
        )
        self.assertFalse(limits.check_availability(self.ctx).available)
        self.assertEqual(self.post_json("/api/unblock", {})[0], 403)
        code, d = self.post_json("/api/unblock", {}, tok)
        self.assertTrue(d["availability"]["available"])


class TestRealClaudeOffline(unittest.TestCase):
    """Checks that the real function builds a correct request to the SDK (SDK stubbed)."""

    def test_request_params(self):
        import types

        captured = {}

        class Response:
            stop_reason = "end_turn"
            usage = types.SimpleNamespace(
                input_tokens=10,
                output_tokens=5,
                cache_creation_input_tokens=0,
                cache_read_input_tokens=90,
            )
            content = [
                types.SimpleNamespace(
                    type="text",
                    text=json.dumps(
                        {
                            "tekst": "Hau",
                            "emocja": "radosc",
                            "kosteczka": False,
                            "czeka_na_odpowiedz": False,
                        }
                    ),
                )
            ]

        class Messages:
            def create(self, **kw):
                captured.update(kw)
                return Response()

        class Client:
            def __init__(self, **kw):
                captured["client"] = kw
                self.messages = Messages()
                self.beta = types.SimpleNamespace(messages=Messages())

        import anthropic

        original = anthropic.Anthropic
        anthropic.Anthropic = Client
        try:
            result = ORIGINAL_CLAUDE(
                "system", [{"role": "user", "content": "x"}], "claude-haiku-5-5", "sk-x"
            )
            self.assertEqual(result.reply["tekst"], "Hau")
            self.assertEqual((result.tokens_in, result.tokens_out), (100, 5))
            self.assertEqual((result.cache_write, result.cache_read), (0, 90))
            self.assertEqual(result.model, "claude-haiku-5-5")
            self.assertEqual(captured["cache_control"], {"type": "ephemeral"})
            self.assertEqual(captured["client"]["api_key"], "sk-x")
            self.assertEqual(captured["output_config"]["format"]["type"], "json_schema")
            self.assertNotIn("fallbacks", captured)
            captured.clear()
            ORIGINAL_CLAUDE("s", [{"role": "user", "content": "x"}], "claude-opus-5-5", "k")
            self.assertEqual(captured["fallbacks"], "default")
            Response.stop_reason = "refusal"
            result = ORIGINAL_CLAUDE(
                "s", [{"role": "user", "content": "x"}], "claude-haiku-5-5", "k"
            )
            self.assertIn("mamą", result.reply["tekst"])
        finally:
            anthropic.Anthropic = original


if __name__ == "__main__":
    unittest.main()
