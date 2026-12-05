"""Unit tests of the small steps chat() is made of (no network, no keys)."""

import threading
import unittest
from unittest import mock

import isolation  # noqa: F401  (chooses the temporary data folder)

from constants import Mode, Role, StateKey, Usage
from ksenia import claude, conversation, limits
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
    def setUp(self):
        self.ctx = isolation.new_context()

    def test_counts_only_the_providers_keys(self):
        result = ChatResult(reply="{}", tokens_in=5, tokens_out=7, cache_read=3, cache_write=2)
        provider = FakeProvider(UsageKeys(Usage.CLAUDE_IN, Usage.CLAUDE_OUT))
        with mock.patch.object(self.ctx.database, "usage_add") as add:
            conversation.record_usage(self.ctx, provider, result, 123)
        self.assertEqual(
            add.call_args_list,
            [mock.call(Usage.CLAUDE_IN, 5, 123), mock.call(Usage.CLAUDE_OUT, 7, 123)],
        )

    def test_counts_cache_when_provider_has_it(self):
        result = ChatResult(reply="{}", tokens_in=1, tokens_out=2, cache_read=3, cache_write=4)
        keys = UsageKeys("a", "b", "c", "d")
        with mock.patch.object(self.ctx.database, "usage_add") as add:
            conversation.record_usage(self.ctx, FakeProvider(keys), result, 9)
        self.assertEqual([c.args[1] for c in add.call_args_list], [1, 2, 3, 4])


class FakeProvider:
    """A minimal chat provider: only the attribute record_usage reads."""

    def __init__(self, usage_keys):
        self.usage_keys = usage_keys


class TestStoreQuestion(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()
        with self.ctx.database.transaction() as tx:
            self.session = conversation.current_session(self.ctx, tx, 1000.0, new=True)

    def rows(self):
        with self.ctx.database.transaction() as tx:
            return tx.session_messages(self.session)

    def test_stores_row_and_touches_session(self):
        message = conversation.Message(Mode.CHAT, Role.CHILD, "hej")
        with self.ctx.database.transaction() as tx:
            conversation.store_question(tx, self.session, message, "foto.jpg", 2000.0)
        row = self.rows()[0]
        self.assertEqual(
            (row.role, row.text, row.mode, row.photo), (Role.CHILD, "hej", Mode.CHAT, "foto.jpg")
        )
        with self.ctx.database.connect() as con:
            day = con.execute(
                "SELECT dzien FROM wiadomosci WHERE sesja_id=?", (self.session,)
            ).fetchone()
        self.assertRegex(day[0], r"^\d{4}-\d{2}-\d{2}$")
        with self.ctx.database.connect() as con:
            last = con.execute("SELECT ostatnia FROM sesje WHERE id=?", (self.session,)).fetchone()
        self.assertEqual(last[0], 2000.0)

    def test_unanswered_question_is_merged_into_next_context(self):
        first = conversation.Message(Mode.CHAT, Role.CHILD, "pierwsze")
        with self.ctx.database.transaction() as tx:
            conversation.store_question(tx, self.session, first, None, 1500.0)
        with self.ctx.database.transaction() as tx:
            context = conversation.build_context(self.ctx, tx, self.session)
        self.assertEqual([m["role"] for m in context], ["user"])
        second = conversation.Message(Mode.CHAT, Role.CHILD, "drugie")
        merged = conversation.merge_user_message(context, second, None)
        self.assertEqual(len(merged), 1)
        self.assertIn("pierwsze", merged[0]["content"])
        self.assertIn("drugie", merged[0]["content"])


class TestStoreReply(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()

    def test_stores_reply_fields(self):
        with self.ctx.database.transaction() as tx:
            session = conversation.current_session(self.ctx, tx, 1000.0, new=True)
        parsed = claude.parse_reply(
            {
                "tekst": "Hau!",
                "emocja": "radosc",
                "kosteczka": False,
                "czeka_na_odpowiedz": True,
            }
        )
        result = ChatResult(reply="{}", tokens_in=11, tokens_out=22, cache_read=3, cache_write=4)
        conversation.store_reply(
            self.ctx, session, "2026-01-02", Mode.CHAT, parsed, result, "Model X"
        )
        with self.ctx.database.connect() as con:
            row = con.execute(
                "SELECT rola, tekst, dzien, tryb, emocja, tokeny_we, tokeny_wy, model, "
                "cache_odczyt, cache_zapis, czas FROM wiadomosci WHERE sesja_id=?",
                (session,),
            ).fetchone()
            last = con.execute("SELECT ostatnia FROM sesje WHERE id=?", (session,)).fetchone()
        self.assertEqual(
            row[:10],
            (Role.KSENIA, "Hau!", "2026-01-02", Mode.CHAT, parsed.emocja, 11, 22, "Model X", 3, 4),
        )
        self.assertTrue(row[10])
        self.assertGreater(last[0], 1000.0)


class TestAwardBone(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()
        self.ctx.database.set_state(StateKey.BONES, 0)

    def test_no_bone_keeps_total(self):
        self.assertEqual(conversation.award_bone(self.ctx, False), 0)
        self.assertEqual(conversation.bone_count(self.ctx), 0)

    def test_bone_increments_and_persists(self):
        self.assertEqual(conversation.award_bone(self.ctx, True), 1)
        self.assertEqual(conversation.award_bone(self.ctx, True), 2)
        self.assertEqual(conversation.award_bone(self.ctx, False), 2)
        self.assertEqual(self.ctx.database.get_state(StateKey.BONES), 2)

    def test_concurrent_awards_are_not_lost(self):
        threads = [
            threading.Thread(target=conversation.award_bone, args=(self.ctx, True))
            for _ in range(8)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(conversation.bone_count(self.ctx), 8)


class TestCheckAllowed(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()

    def test_allowed_returns_none_and_counts_activity(self):
        ok = {"available": True, "reason": None, "message": "", "back_at": None}
        with mock.patch.object(limits, "check_availability", return_value=ok) as check:
            self.assertIsNone(conversation.check_allowed(self.ctx, 123.0))
        check.assert_called_once_with(self.ctx, 123.0, activity=True)

    def test_unavailable_returns_reply_for_tablet(self):
        availability = {"available": False, "reason": "x", "message": "Śpię.", "back_at": "07:00"}
        with mock.patch.object(limits, "check_availability", return_value=availability):
            out = conversation.check_allowed(self.ctx, 5.0)
        assert out is not None
        self.assertFalse(out["ok"])
        self.assertTrue(out["unavailable"])
        self.assertEqual(out["tekst"], "Śpię.")
        self.assertEqual(out["availability"], availability)

    def test_parent_pause_is_checked(self):
        self.ctx.database.set_state(StateKey.PARENT_PAUSE, 10_000.0)
        try:
            out = conversation.check_allowed(self.ctx, 5_000.0)
        finally:
            self.ctx.database.set_state(StateKey.PARENT_PAUSE, 0)
        assert out is not None
        self.assertTrue(out["unavailable"])
        self.assertIn("przerw", out["tekst"])


if __name__ == "__main__":
    unittest.main()
