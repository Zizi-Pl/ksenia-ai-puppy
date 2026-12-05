"""The ChatProvider interface: provider_for() picks by setting, and chat() works with any provider object."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402,F401  (chooses the temporary data folder)

from constants import AiProvider, Usage  # noqa: E402
from ksenia import conversation, openai_compat, providers, settings  # noqa: E402
from ksenia.claude import ChatError, ChatResult, UsageKeys  # noqa: E402


class FakeProvider:
    usage_keys = UsageKeys("fake_we", "fake_wy", "fake_cache_odczyt", "fake_cache_zapis")
    missing_message = "Brak klucza Fake."

    def __init__(self, configured=True):
        self.configured = configured
        self.calls = []

    def is_configured(self):
        return self.configured

    def ask(self, system, messages):
        self.calls.append(messages)
        reply = {
            "tekst": "Hau!",
            "emocja": "radosc",
            "kosteczka": False,
            "czeka_na_odpowiedz": False,
        }
        return ChatResult(reply, 10, 4, cache_write=3, cache_read=2, model="fake-1")

    def check(self):
        return "ok"

    def model_label(self, used=None):
        return "fake:" + (used or "?")


def set_settings(ctx, **changes):
    ctx.settings.values.clear()
    ctx.settings.values.update(dict(settings.DEFAULTS))
    ctx.settings.values.update({"godzina_od": "00:00", "godzina_do": "00:00"})
    ctx.settings.values.update(changes)
    with ctx.database.connect() as con:
        for t in ("wiadomosci", "sesje", "zuzycie", "stan", "historia"):
            con.execute("DELETE FROM " + t)


class TestProviderFor(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()

    def test_choice_follows_the_setting(self):
        set_settings(self.ctx, anthropic_klucz="sk-test")
        self.assertIsInstance(self.ctx.provider(), providers.ClaudeProvider)
        set_settings(self.ctx, dostawca_ai=AiProvider.LM_STUDIO)
        self.assertIsInstance(self.ctx.provider(), openai_compat.LMStudioProvider)
        set_settings(self.ctx, dostawca_ai=AiProvider.OPENAI, openai_klucz="sk-x")
        self.assertIsInstance(self.ctx.provider(), openai_compat.OpenAIProvider)

    def test_explicit_values_override_the_global_settings(self):
        set_settings(self.ctx, anthropic_klucz="sk-global")
        provider = self.ctx.provider(
            {"dostawca_ai": AiProvider.OPENAI, "openai_klucz": "sk-given", "openai_model": ""}
        )
        self.assertIsInstance(provider, openai_compat.OpenAIProvider)
        self.assertEqual(provider.key, "sk-given")
        self.assertEqual(provider.model, settings.DEFAULTS["openai_model"])

    def test_banner(self):
        set_settings(self.ctx, anthropic_klucz="")
        self.assertIn("Brak klucza Anthropic", self.ctx.provider().banner())
        set_settings(self.ctx, anthropic_klucz="sk-test")
        self.assertIsNone(self.ctx.provider().banner())
        set_settings(self.ctx, dostawca_ai=AiProvider.LM_STUDIO, lmstudio_adres="http://x:1/v1")
        self.assertEqual(
            self.ctx.provider().banner(), "Rozmowa: lokalny model w LM Studio (http://x:1/v1)."
        )
        set_settings(
            self.ctx, dostawca_ai=AiProvider.OPENAI, openai_klucz="k", openai_model="gpt-x"
        )
        self.assertEqual(self.ctx.provider().banner(), "Rozmowa: OpenAI (gpt-x).")

    def test_is_configured(self):
        set_settings(self.ctx, anthropic_klucz="")
        self.assertFalse(self.ctx.provider().is_configured())
        set_settings(self.ctx, dostawca_ai=AiProvider.OPENAI, openai_klucz="")
        self.assertFalse(self.ctx.provider().is_configured())
        set_settings(self.ctx, dostawca_ai=AiProvider.LM_STUDIO)
        self.assertTrue(self.ctx.provider().is_configured())

    def test_labels_and_counters(self):
        self.assertEqual(
            openai_compat.LMStudioProvider("http://x", "m").model_label("a"), "lmstudio:a"
        )
        self.assertEqual(
            openai_compat.LMStudioProvider("http://x", "m").model_label(), "lmstudio:?"
        )
        self.assertEqual(openai_compat.OpenAIProvider("k", "m").model_label("gpt"), "openai:gpt")
        self.assertEqual(
            providers.ClaudeProvider("k", "claude-x").model_label("ignored"), "claude-x"
        )
        self.assertEqual(
            openai_compat.OpenAIProvider("k", "m").usage_keys.tokens_in, Usage.OPENAI_IN
        )
        self.assertIsNone(openai_compat.LMStudioProvider("http://x").usage_keys.cache_read)


class TestChatWithAnyProvider(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()

    def test_new_provider_needs_no_change_in_chat(self):
        set_settings(self.ctx)
        fake = FakeProvider()
        with mock.patch.object(providers, "provider_for", lambda values: fake):
            d = conversation.chat(self.ctx, "Cześć")
        self.assertTrue(d["ok"])
        self.assertEqual(len(fake.calls), 1)
        with self.ctx.database.connect() as con:
            row = con.execute(
                "SELECT model, tokeny_we, tokeny_wy, cache_odczyt, cache_zapis FROM wiadomosci WHERE rola=?",
                ("ksenia",),
            ).fetchone()
            usage = dict(
                con.execute("SELECT rodzaj, SUM(ilosc) FROM zuzycie GROUP BY rodzaj").fetchall()
            )
        self.assertEqual(tuple(row), ("fake:fake-1", 10, 4, 2, 3))
        self.assertEqual(
            usage, {"fake_we": 10, "fake_wy": 4, "fake_cache_odczyt": 2, "fake_cache_zapis": 3}
        )

    def test_unconfigured_provider_raises_its_message(self):
        set_settings(self.ctx)
        with mock.patch.object(
            providers, "provider_for", lambda values: FakeProvider(configured=False)
        ):
            with self.assertRaisesRegex(ChatError, "Brak klucza Fake"):
                conversation.chat(self.ctx, "Cześć")


if __name__ == "__main__":
    unittest.main()
