"""TTS provider objects: the ElevenLabs voice list lock and live settings."""

import json
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402

from ksenia import voice  # noqa: E402


def _voices_reply(name):
    return json.dumps({"voices": [{"voice_id": "v1", "name": name}]}).encode()


class TestElevenVoiceList(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()
        self.ctx.settings.values["elevenlabs_klucz"] = "fake-key"
        self.eleven = self.ctx.tts_providers[voice.Provider.ELEVEN]

    def test_expire_does_not_block_during_fetch(self):
        started, release = threading.Event(), threading.Event()

        def slow_http(req, timeout=None):
            started.set()
            release.wait(5)
            return _voices_reply("Ala")

        result = []
        with mock.patch.object(voice, "_http", slow_http):
            t = threading.Thread(target=lambda: result.append(self.eleven.list_voices()))
            t.start()
            self.assertTrue(started.wait(5))
            done = threading.Event()
            e = threading.Thread(target=lambda: (self.ctx.voice_cache.expire(), done.set()))
            e.start()
            self.assertTrue(done.wait(2), "expire() blocked while a fetch was in progress")
            release.set()
            t.join(5)
            e.join(5)
        self.assertEqual(result[0][0]["name"], "Ala (ElevenLabs)")

    def test_stale_list_kept_on_failure(self):
        with mock.patch.object(voice, "_http", lambda req, timeout=None: _voices_reply("Ala")):
            self.assertEqual(len(self.eleven.list_voices()), 1)
        self.ctx.voice_cache.expire()

        def boom(req, timeout=None):
            raise OSError("down")

        with mock.patch.object(voice, "_http", boom):
            voices = self.eleven.list_voices()
        self.assertEqual(voices[0]["name"], "Ala (ElevenLabs)")


class TestLiveSettings(unittest.TestCase):
    def test_settings_change_reaches_providers(self):
        ctx = isolation.new_context()
        eleven = ctx.tts_providers[voice.Provider.ELEVEN]
        azure = ctx.tts_providers[voice.Provider.AZURE]
        self.assertEqual(eleven.list_voices(), [])
        new = dict(ctx.settings.values, elevenlabs_klucz="fake-key", azure_region="northeurope")
        ctx.settings.replace(new, save=False)
        self.assertEqual(eleven.settings.values["elevenlabs_klucz"], "fake-key")
        seen = []
        with mock.patch.object(
            voice,
            "_http",
            lambda req, timeout=None: seen.append(req.full_url) or _voices_reply("X"),
        ):
            self.assertEqual(len(eleven.list_voices()), 1)
        self.assertEqual(len(seen), 1)
        self.assertEqual(azure.settings.values["azure_region"], "northeurope")


if __name__ == "__main__":
    unittest.main()
