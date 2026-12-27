"""Tests pinning down details of behaviour: settings validation, requests to voice services, texts from the app.

The services are stubbed – no keys or internet needed.
"""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402,F401  (chooses the temporary data folder)

import utils  # noqa: E402
from ksenia import (  # noqa: E402
    app,
    claude,
    conversation,
    handler,
    limits,
    network,
    pages,
    reports,
    settings,
    voice,
)
from ksenia.claude import ChatResult  # noqa: E402

handler.Handler.log_message = lambda *a: None


def use_test_settings(ctx, **changes):
    ctx.settings.values.clear()
    ctx.settings.values.update(dict(settings.DEFAULTS))
    ctx.settings.values.update(
        {"anthropic_klucz": "sk-test", "godzina_od": "00:00", "godzina_do": "00:00"}
    )
    ctx.settings.values.update(changes)


def clear_database(ctx):
    with ctx.database.connect() as con:
        for t in ("wiadomosci", "sesje", "zuzycie", "stan", "historia"):
            con.execute("DELETE FROM " + t)


class FakeTts(voice.TtsProvider):
    """A TTS provider that records its calls and returns fixed audio."""

    def __init__(self, name, changes_pitch=True, calls=None):
        self.name = name
        self.changes_pitch = changes_pitch
        self.calls = [] if calls is None else calls

    def list_voices(self):
        return []

    def synthesize(self, text, voice, pitch, rate):
        self.calls.append((text, voice, pitch, rate))
        return b"x"


class TestSavingSettings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = isolation.new_context()
        cls.srv = app.HttpServer(("127.0.0.1", 0), handler.Handler, cls.ctx)
        cls.url = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        use_test_settings(self.ctx, pin_rodzica="1234", azure_klucz="az-stary")
        self.token = self.ctx.auth.new_token()

    def save(self, data):
        req = urllib.request.Request(
            self.url + "/api/settings",
            data=json.dumps(data).encode("utf-8"),
            headers={"X-Token": self.token},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_value_conversions(self):
        code, d = self.save(
            {
                "azure_glosy": " a , ,b ",
                "limit_dzienny": -5,
                "przerwa_min": "",
                "zabawa_max_min": None,
                "port": "9000",
                "zagadywanie": "tak",
                "zywa_rozmowa": "nie",
                "https": 1,
                "glos_domyslny": "g" * 400,
                "glos_tabletu": 12,
                "glos_wysokosc": "0.1",
                "glos_szybkosc": 1.234,
                "azure_klucz": " ab c\n",
                "elevenlabs_klucz": "••xy z",
                "nieznane": "x",
            }
        )
        self.assertEqual((code, d), (200, {"ok": True}))
        saved = self.ctx.settings.values
        self.assertEqual(saved["azure_glosy"], ["a", "b"])
        self.assertEqual(
            (
                saved["limit_dzienny"],
                saved["przerwa_min"],
                saved["zabawa_max_min"],
                saved["port"],
            ),
            (0, 30, 30, 9000),
        )
        self.assertIs(saved["zagadywanie"], True)
        self.assertIs(saved["zywa_rozmowa"], False)
        self.assertIs(saved["https"], True)
        self.assertEqual(saved["glos_domyslny"], "g" * 300)
        self.assertEqual(saved["glos_tabletu"], "12")
        self.assertEqual((saved["glos_wysokosc"], saved["glos_szybkosc"]), (0.5, 1.23))
        self.assertEqual((saved["azure_klucz"], saved["elevenlabs_klucz"]), ("abc", "xyz"))
        self.assertNotIn("nieznane", saved)
        with open(self.ctx.paths.settings_file, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["azure_klucz"], "abc")
        self.assertFalse(os.path.exists(self.ctx.paths.settings_file + ".tmp"))

    def test_voice_list_and_mask(self):
        self.save({"azure_glosy": ["x ", "", 5 * "y"], "azure_klucz": settings.MASK})
        self.assertEqual(self.ctx.settings.values["azure_glosy"], ["x", "yyyyy"])
        self.assertEqual(self.ctx.settings.values["azure_klucz"], "az-stary")

    def test_error_messages(self):
        for data, message in (
            ({"pin_rodzica": "123456789"}, "PIN to od 4 do 8 cyfr."),
            ({"pin_rodzica": "abcd"}, "PIN to od 4 do 8 cyfr."),
            (
                {"anthropic_klucz": "zly"},
                "Klucz Anthropic powinien zaczynać się od sk-ant-. Sprawdź, czy wkleiłeś cały klucz.",
            ),
            ({"limit_dzienny": "dużo"}, "Pole limit_dzienny musi być liczbą."),
            ({"glos_wysokosc": []}, "Wysokość i szybkość głosu to liczby."),
            ({"godzina_od": "7"}, "Godzinę wpisz jako GG:MM, np. 07:00."),
            ({"stt": "x"}, "Nieznany sposób rozpoznawania mowy."),
        ):
            self.assertEqual(self.save(data), (400, {"error": message}), data)

    def test_error_order_and_no_partial_save(self):
        before = dict(self.ctx.settings.values)
        # the PIN is checked first, then the fields in DEFAULTS order
        self.assertEqual(
            self.save({"port": "x", "pin_rodzica": "1"})[1]["error"], "PIN to od 4 do 8 cyfr."
        )
        self.assertEqual(
            self.save({"stt": "x", "godzina_od": "x", "port": "x", "model": "m"})[1]["error"],
            "Pole port musi być liczbą.",
        )
        self.assertEqual(
            self.save({"stt": "x", "godzina_od": "x", "model": "m"})[1]["error"],
            "Godzinę wpisz jako GG:MM, np. 07:00.",
        )
        self.assertEqual(self.ctx.settings.values, before)


class TestVoiceServices(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()
        use_test_settings(self.ctx, azure_klucz="az", elevenlabs_klucz="el")
        self.requests_made = []
        self.reply = b"mp3"

    def _http(self, req, timeout=30):
        self.requests_made.append((req, timeout))
        return self.reply

    def test_azure_tts(self):
        with mock.patch.object(voice, "_http", self._http):
            self.assertEqual(
                self.ctx.tts_providers["azure"].synthesize("a<b", "pl-PL-ZofiaNeural", 1.35, 0.9),
                b"mp3",
            )
        req, timeout = self.requests_made[0]
        self.assertEqual(
            req.full_url, "https://westeurope.tts.speech.microsoft.com/cognitiveservices/v1"
        )
        self.assertEqual((req.get_method(), timeout), ("POST", 30))
        self.assertEqual(
            req.data.decode("utf-8"),
            "<speak version='1.0' xml:lang='pl-PL'><voice name='pl-PL-ZofiaNeural'>"
            "<prosody pitch='+18%' rate='-10%'>a&lt;b</prosody></voice></speak>",
        )
        self.assertEqual(
            dict(req.header_items()),
            {
                "Ocp-apim-subscription-key": "az",
                "Content-type": "application/ssml+xml",
                "X-microsoft-outputformat": "audio-24khz-48kbitrate-mono-mp3",
                "User-agent": "KseniaSerwer",
            },
        )

    def test_eleven_tts(self):
        with mock.patch.object(voice, "_http", self._http):
            self.ctx.tts_providers["eleven"].synthesize("Hau", "glos1", 1.0, 1.0)
        req, timeout = self.requests_made[0]
        self.assertEqual(
            req.full_url,
            "https://api.elevenlabs.io/v1/text-to-speech/glos1?output_format=mp3_44100_128",
        )
        self.assertEqual((req.get_method(), timeout), ("POST", 60))
        self.assertEqual(
            json.loads(req.data), {"text": "Hau", "model_id": "eleven_multilingual_v2"}
        )
        self.assertEqual(
            dict(req.header_items()),
            {"Xi-api-key": "el", "Content-type": "application/json", "Accept": "audio/mpeg"},
        )

    def test_azure_stt(self):
        self.reply = b'{"RecognitionStatus": "Success", "DisplayText": " Hej "}'
        with mock.patch.object(voice, "_http", self._http):
            self.assertEqual(voice.azure_stt(self.ctx, b"wav"), "Hej")
            self.reply = b'{"RecognitionStatus": "NoMatch"}'
            self.assertEqual(voice.azure_stt(self.ctx, b"wav"), "")
            self.reply = b""
            with self.assertRaisesRegex(voice.VoiceError, r"Azure nie rozpoznał mowy \(None\)\."):
                voice.azure_stt(self.ctx, b"wav")
        req, timeout = self.requests_made[0]
        self.assertEqual(
            req.full_url,
            "https://westeurope.stt.speech.microsoft.com/speech/recognition/conversation/"
            "cognitiveservices/v1?language=pl-PL&format=simple&profanity=masked",
        )
        self.assertEqual((req.data, timeout), (b"wav", 30))
        self.assertEqual(
            dict(req.header_items()),
            {
                "Ocp-apim-subscription-key": "az",
                "Accept": "application/json",
                "Content-type": "audio/wav; codecs=audio/pcm; samplerate=16000",
            },
        )

    def test_missing_keys(self):
        self.ctx.settings.values.update(azure_klucz="", elevenlabs_klucz="")
        for call, message in (
            (
                lambda: self.ctx.tts_providers["azure"].synthesize("a", "g", 1, 1),
                "Brak klucza Azure w ustawieniach.",
            ),
            (
                lambda: self.ctx.tts_providers["eleven"].synthesize("a", "g", 1, 1),
                "Brak klucza ElevenLabs w ustawieniach.",
            ),
            (
                lambda: voice.azure_stt(self.ctx, b""),
                "Brak klucza Azure w ustawieniach – rozpoznawanie mowy przez serwer nie działa.",
            ),
        ):
            with self.assertRaises(voice.VoiceError) as caught:
                call()
            self.assertEqual(str(caught.exception), message)

    def test_voice_list(self):
        self.ctx.settings.values["azure_glosy"] = ["pl-PL-ZofiaNeural"]
        self.reply = b'{"voices": [{"voice_id": "v1", "name": "Ala"}]}'
        self.ctx.voice_cache.expire()
        try:
            with mock.patch.object(voice, "_http", self._http):
                self.assertEqual(
                    voice.list_voices(self.ctx),
                    [
                        {"id": "azure:pl-PL-ZofiaNeural", "name": "Zofia (Azure)", "pitch": True},
                        {"id": "eleven:v1", "name": "Ala (ElevenLabs)", "pitch": False},
                    ],
                )
                voice.list_voices(self.ctx)
        finally:
            self.ctx.voice_cache.expire()
        self.assertEqual(len(self.requests_made), 1)  # the second list comes from the cache
        req, timeout = self.requests_made[0]
        self.assertEqual((req.full_url, timeout), ("https://api.elevenlabs.io/v1/voices", 15))
        self.assertEqual(dict(req.header_items()), {"Xi-api-key": "el"})

    def test_eleven_ignores_pitch(self):
        clear_database(self.ctx)
        calls = []
        fake = FakeTts("eleven", changes_pitch=False, calls=calls)
        with mock.patch.dict(self.ctx.tts_providers, {"eleven": fake}):
            text = "Wspólny cache %f" % time.time()
            self.assertEqual(voice.synthesize(self.ctx, text, "eleven:v", 1.5, 0.7), (b"x", False))
            self.assertEqual(voice.synthesize(self.ctx, text, "eleven:v", 1.0, 1.0), (b"x", True))
        self.assertEqual(calls, [(text, "v", 1.0, 1.0)])
        self.assertEqual(self.ctx.database.usage_of_month()["tts_eleven"], len(text))
        self.assertEqual(
            [f for f in os.listdir(self.ctx.paths.cache_dir) if f.endswith(".tmp")], []
        )


class TestAppTexts(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()
        use_test_settings(self.ctx)
        clear_database(self.ctx)
        self.messages = []
        original = claude.ask_claude
        self.addCleanup(setattr, claude, "ask_claude", original)
        claude.ask_claude = lambda system, messages, model, key: (
            self.messages.append(messages) or ChatResult({"tekst": " ", "emocja": "x"}, 1, 1)
        )

    def test_notes_and_default_reply(self):
        d = conversation.chat(self.ctx, "", "zagaduje")
        self.assertEqual(
            self.messages[0][-1]["content"],
            "[Notatka] Dziecko od dłuższej chwili nic nie mówi. Zagadnij je krótko: "
            "zapytaj, czego chciałoby się dowiedzieć, albo zaproponuj zagadkę, "
            "ciekawostkę o AI albo którąś z gier.",
        )
        self.assertEqual(
            list(d),
            [
                "ok",
                "tekst",
                "emocja",
                "kosteczka",
                "czeka_na_odpowiedz",
                "kosteczki",
                "bones_balance",
                "sesja",
                "availability",
            ],
        )
        self.assertEqual(
            (d["tekst"], d["emocja"], d["kosteczka"], d["czeka_na_odpowiedz"]),
            ("Hau! Nie wiem, co powiedzieć. Spróbujesz inaczej?", "spokoj", False, False),
        )
        conversation.chat(self.ctx, "", "zagadka", new=True)
        self.assertEqual(
            self.messages[1][-1]["content"], "[Notatka] Dziecko wybrało grę: Zagadka. Zacznij ją."
        )
        html = pages.export_html(self.ctx)
        self.assertIn("<div class='m n'><div class='t'>Aplikacja · ", html)
        self.assertIn(" · Ksenia zagaduje</div>Dziecko od dłuższej chwili", html)
        self.assertIn("<div class='m k'><div class='t'>Ksenia · ", html)
        self.assertNotIn("[Notatka]", html)
        self.assertEqual(
            [message["rola"] for message in reports.parent_messages(self.ctx)],
            ["notatka", "ksenia", "notatka", "ksenia"],
        )
        self.assertEqual(reports.chat_days(self.ctx)[0]["messages"], 2)
        self.assertEqual(limits.messages_today(self.ctx), 2)

    def test_reply_when_unavailable(self):
        t = time.time()
        self.ctx.database.set_state(
            "zabawa", {"start": None, "ostatnio": None, "przerwa_do": t + 600}
        )
        d = conversation.chat(self.ctx, "Hej")
        back = time.strftime("%H:%M", time.localtime(t + 600))
        message = "Bawimy się już długo, więc idę na krótki spacer. Wróć do mnie o %s! Hau!" % back
        self.assertEqual(
            list(d),
            [
                "ok",
                "unavailable",
                "tekst",
                "emocja",
                "kosteczka",
                "czeka_na_odpowiedz",
                "availability",
            ],
        )
        self.assertEqual(
            (d["tekst"], d["emocja"], d["availability"]["back_at"]), (message, "spokoj", back)
        )

    def test_break_after_play_and_resume(self):
        self.ctx.settings.values.update(zabawa_max_min=1, przerwa_min=10)
        t = time.time()
        limits.check_availability(self.ctx, t, activity=True)
        s = limits.check_availability(self.ctx, t + 61, activity=True)
        back = time.strftime("%H:%M", time.localtime(t + 661))
        self.assertEqual(
            (s.reason, s.message),
            (
                "przerwa",
                "Bawimy się już długo, więc idę na krótki spacer. Wróć do mnie o %s! Hau!" % back,
            ),
        )
        limits.resume(self.ctx)
        self.assertEqual(
            self.ctx.database.get_state("zabawa"),
            {"start": None, "ostatnio": None, "przerwa_do": None},
        )

    def test_pin_lock_durations(self):
        self.ctx.auth._pin_attempts.clear()
        self.addCleanup(self.ctx.auth._pin_attempts.clear)
        with mock.patch.object(time, "time", return_value=1000.0):
            durations = []
            for _ in range(10):
                self.ctx.auth.record_bad_pin("ip")
                durations.append(self.ctx.auth.pin_lock_remaining("ip"))
        self.assertEqual(durations, [0, 0, 0, 0, 60, 120, 240, 480, 900, 900])


class TestReplyModel(unittest.TestCase):
    def test_schema_keys_and_emotions(self):
        schema = claude.REPLY_SCHEMA
        self.assertEqual(
            set(schema["required"]),
            {"tekst", "emocja", "kosteczka", "czeka_na_odpowiedz", "ocena", "pytanie", "temat"},
        )
        self.assertEqual(schema["properties"]["emocja"]["enum"], list(claude.EMOTIONS))
        self.assertFalse(schema["additionalProperties"])
        self.assertNotIn("title", schema)

    def test_valid_reply(self):
        r = claude.parse_reply(claude.ksenia_reply(" Hau! ", "radosc", True, True))
        self.assertEqual(
            (r.tekst, r.emocja, r.kosteczka, r.czeka_na_odpowiedz), ("Hau!", "radosc", True, True)
        )

    def test_odd_reply_gets_safe_values(self):
        r = claude.parse_reply({"tekst": "", "emocja": "zlosc", "kosteczka": None})
        self.assertTrue(r.tekst.startswith("Hau!"))
        self.assertEqual(r.emocja, "spokoj")
        self.assertFalse(r.kosteczka)
        self.assertFalse(r.czeka_na_odpowiedz)
        self.assertEqual(claude.parse_reply(None).emocja, "spokoj")


class TestUtils(unittest.TestCase):
    def test_atomic_write_keeps_file_on_error(self):
        folder = tempfile.TemporaryDirectory(prefix="ksenia_zapis_")
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "plik")
        with utils.atomic_write(path) as f:
            f.write(b"stare")
        with self.assertRaises(RuntimeError):
            with utils.atomic_write(path) as f:
                f.write(b"pol")
                raise RuntimeError
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"stare")

    def test_lan_address_without_network(self):
        with mock.patch.object(network, "outbound_address", side_effect=OSError):
            self.assertEqual(network.lan_address(), "127.0.0.1")


if __name__ == "__main__":
    unittest.main()


class TestSmallHelpers(unittest.TestCase):
    def test_clamp(self):
        from utils import clamp

        self.assertEqual((clamp(5, 1, 3), clamp(0, 1, 3), clamp(2, 1, 3)), (3, 1, 2))
        self.assertEqual(
            (clamp(1.5, 0.5, 1.2), clamp(0.1, 0.5, 1.2), clamp(0.8, 0.5, 1.2)), (1.2, 0.5, 0.8)
        )
        self.assertIsInstance(clamp(2.0, 1.0, 3.0), float)

    def test_availability_to_dict_keeps_wire_keys(self):
        a = limits.Availability()
        self.assertEqual(
            a.to_dict(), {"available": True, "reason": None, "message": "", "back_at": None}
        )
        a.block_for_break(time.time())
        a.play_left_min = 3
        d = a.to_dict()
        self.assertEqual((d["available"], d["reason"], d["play_left_min"]), (False, "przerwa", 3))
