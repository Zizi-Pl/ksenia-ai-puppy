"""Unit tests of the small steps chat() is made of (no network, no keys)."""

import unittest
from unittest import mock

import isolation  # noqa: F401  (chooses the temporary data folder)

from constants import Mode, Role, Usage
from ksenia import claude, conversation, database
from ksenia.claude import ChatResult, UsageKeys


class TestMergeUserMessage(unittest.TestCase):
    def msg(self, text="cześć", mode=Mode.CHAT, role=Role.CHILD):
        return conversation.Message(mode, role, text)

    def test_appends_to_answered_context(self):
        ctx = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
        out = conversation.merge_user_message(ctx, self.msg("c"), None)
        self.assertEqual(len(out), 3)
        self.assertEqual(out[-1]["role"], "user")
        self.assertIn("c", out[-1]["content"])

    def test_merges_into_unanswered_user_turn(self):
        ctx = [{"role": "user", "content": "pierwsze"}]
        out = conversation.merge_user_message(ctx, self.msg("drugie"), None)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["content"].startswith("pierwsze\n"))
        self.assertIn("drugie", out[0]["content"])

    def test_photo_merge_keeps_image_block(self):
        ctx = [{"role": "user", "content": "pierwsze"}]
        out = conversation.merge_user_message(ctx, self.msg("drugie"), "QUJD")
        content = out[0]["content"]
        self.assertEqual(content[0]["type"], "image")
        self.assertEqual(content[0]["source"]["data"], "QUJD")
        self.assertTrue(content[1]["text"].startswith("pierwsze\n"))

    def test_note_is_not_wrapped_for_claude(self):
        out = conversation.merge_user_message([], self.msg("[Notatka] x", role=Role.NOTE), None)
        self.assertEqual(out[0]["content"], "[Notatka] x")


class TestPrepareMessage(unittest.TestCase):
    def test_plain_text(self):
        m = conversation.prepare_message("  hej  ", Mode.CHAT, None)
        self.assertEqual((m.mode, m.role, m.text), (Mode.CHAT, Role.CHILD, "hej"))

    def test_unknown_mode_becomes_chat(self):
        self.assertEqual(conversation.prepare_message("hej", "nieznany", None).mode, Mode.CHAT)

    def test_nudge_is_a_note(self):
        m = conversation.prepare_message("", Mode.NUDGE, None)
        self.assertEqual(m.role, Role.NOTE)

    def test_photo_without_text_gets_question(self):
        m = conversation.prepare_message("", Mode.CHAT, "QUJD")
        self.assertEqual(m.text, claude.PHOTO_QUESTION)

    def test_empty_message_is_refused(self):
        with self.assertRaises(claude.ChatError):
            conversation.prepare_message("  ", Mode.CHAT, None)


class TestRecordUsage(unittest.TestCase):
    def test_counts_only_the_providers_keys(self):
        result = ChatResult(reply="{}", tokens_in=5, tokens_out=7, cache_read=3, cache_write=2)
        provider = mock.Mock(usage_keys=UsageKeys(Usage.CLAUDE_IN, Usage.CLAUDE_OUT))
        with mock.patch.object(database, "add_usage") as add:
            conversation.record_usage(provider, result, 123)
        self.assertEqual(
            add.call_args_list,
            [mock.call(Usage.CLAUDE_IN, 5, 123), mock.call(Usage.CLAUDE_OUT, 7, 123)],
        )

    def test_counts_cache_when_provider_has_it(self):
        result = ChatResult(reply="{}", tokens_in=1, tokens_out=2, cache_read=3, cache_write=4)
        keys = UsageKeys("a", "b", "c", "d")
        with mock.patch.object(database, "add_usage") as add:
            conversation.record_usage(mock.Mock(usage_keys=keys), result, 9)
        self.assertEqual([c.args[1] for c in add.call_args_list], [1, 2, 3, 4])


if __name__ == "__main__":
    unittest.main()
