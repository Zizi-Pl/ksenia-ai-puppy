"""The child's progress diary: recording, the summary for the AI and the parent's view (no network, no keys)."""

import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import isolation  # noqa: F401  (chooses the temporary data folder)

from constants import Grade, Mode, Time
from ksenia import app, claude, conversation, handler, progress
from ksenia.claude import ChatResult

handler.Handler.log_message = lambda *a: None

NOW = time.mktime((2026, 5, 20, 12, 0, 0, 0, 0, -1))
LATER = "2026-05-20 12:01:00"  # as in wiadomosci.czas


def days_ago(n):
    return NOW - n * Time.SECONDS_PER_DAY


def reply(question="", topic=Mode.TIMES_TABLE, grade=Grade.NONE):
    return claude.parse_reply(
        {
            **claude.ksenia_reply("Hau!"),
            "ocena": grade,
            "pytanie": question,
            "temat": topic,
        }
    )


class ProgressCase(unittest.TestCase):
    def setUp(self):
        self.ctx = isolation.new_context()

    def ask(self, question, grade=None, when=NOW, session=1, topic=Mode.TIMES_TABLE):
        """Ksenia asks a question and (optionally) grades the answer in her next reply."""
        progress.record(self.ctx, session, reply(question, topic), when)
        if grade:
            progress.record(self.ctx, session, reply(grade=grade), when)

    def entries(self):
        return [(e["question"], e["grade"]) for e in progress.parent_report(self.ctx)["entries"]]

    def summary(self, session=99, since=None, now=NOW):
        return progress.summary(self.ctx, session, since, now)


class TestRecord(ProgressCase):
    def test_answer_is_graded_on_the_question_asked_before(self):
        self.ask("7×8")
        progress.record(self.ctx, 1, reply("6×7", grade=Grade.GOOD), NOW)
        self.assertEqual(self.entries(), [("6×7", Grade.NONE), ("7×8", Grade.GOOD)])

    def test_first_answer_counts_when_a_hint_helped(self):
        self.ask("7×8", Grade.BAD)
        progress.record(self.ctx, 1, reply("7×8", grade=Grade.GOOD), NOW)
        self.assertEqual(self.entries(), [("7×8", Grade.BAD)])

    def test_grade_from_another_conversation_is_ignored(self):
        self.ask("7×8", session=1)
        progress.record(self.ctx, 2, reply(grade=Grade.GOOD), NOW)
        self.assertEqual(self.entries(), [("7×8", Grade.NONE)])

    def test_reply_without_a_question_adds_nothing(self):
        progress.record(self.ctx, 1, reply(), NOW)
        self.assertEqual(self.entries(), [])


class TestReplyFields(unittest.TestCase):
    def test_missing_or_odd_fields_get_safe_values(self):
        for extra in ({}, {"ocena": "super", "pytanie": None, "temat": "kosmos"}):
            parsed = claude.parse_reply({**claude.ksenia_reply("Hau!"), **extra})
            self.assertEqual(
                (parsed.ocena, parsed.pytanie, parsed.temat), (Grade.NONE, "", Mode.CHAT)
            )

    def test_question_is_one_short_line(self):
        parsed = reply("Co to\njest? " + "x" * 500)
        self.assertNotIn("\n", parsed.pytanie)
        self.assertLessEqual(len(parsed.pytanie), claude.MAX_QUESTION)


class TestSummary(ProgressCase):
    def section(self, text, title):
        return next((line for line in text.splitlines() if line.startswith("- " + title)), "")

    def test_empty_diary_gives_no_summary(self):
        self.assertEqual(self.summary(), "")

    def test_recent_question_is_not_to_be_repeated(self):
        self.ask("7×8", Grade.GOOD, days_ago(1))
        self.ask("6×7", Grade.BAD, days_ago(2))
        self.ask("5×5", when=days_ago(2))
        recent = self.section(self.summary(), "Nie pytaj")
        for question in ("7×8", "6×7", "5×5"):
            self.assertIn(question, recent)
        self.assertEqual(self.section(self.summary(), "Do powtórki"), "")

    def test_wrong_answer_returns_after_a_few_days(self):
        self.ask("6×7", Grade.BAD, days_ago(progress.REPEAT_AFTER_DAYS))
        self.assertIn("6×7", self.section(self.summary(), "Do powtórki"))
        self.assertEqual(self.section(self.summary(), "Nie pytaj"), "")

    def test_latest_answer_decides(self):
        self.ask("6×7", Grade.BAD, days_ago(20))
        self.ask(" 6×7? ", Grade.GOOD, days_ago(10), session=2)
        self.assertIn("6×7", self.section(self.summary(), "Dziecko już umie"))
        self.assertEqual(self.section(self.summary(), "Do powtórki"), "")

    def test_an_unanswered_repeat_does_not_hide_a_mistake(self):
        self.ask("6×7", Grade.BAD, days_ago(20))
        self.ask("6×7", when=days_ago(10), session=2)
        self.assertIn("6×7", self.section(self.summary(), "Do powtórki"))

    def test_current_conversation_is_left_out_while_it_is_in_the_context(self):
        # otherwise the prompt would change on every message and the AI's cache would never hit
        self.ask("7×8", session=5)
        self.assertEqual(self.summary(session=5), "")
        self.assertIn("7×8", self.summary(session=5, since=LATER))

    def test_number_of_questions_is_limited(self):
        for i in range(progress.MAX_RECENT + 5):
            self.ask("zagadka%d;" % i, when=days_ago(1))
        recent = self.section(self.summary(), "Nie pytaj")
        self.assertEqual(recent.count("zagadka"), progress.MAX_RECENT)
        self.assertIn("zagadka%d;" % (progress.MAX_RECENT + 4), recent)  # the newest stay


class TestChat(ProgressCase):
    def test_question_from_one_conversation_reaches_the_prompt_of_the_next(self):
        self.ctx.settings.values.update(
            {
                "anthropic_klucz": "sk-test",
                "godzina_od": "00:00",
                "godzina_do": "00:00",
                "zabawa_max_min": 0,
            }
        )
        systems = []

        def fake(system, messages, model, key):
            systems.append(system)
            data = {**claude.ksenia_reply("Ile to jest?"), "pytanie": "7×8", "temat": "tabliczka"}
            return ChatResult({**data, "ocena": "brak"}, 1, 1)

        with mock.patch.object(claude, "ask_claude", fake):
            out = conversation.chat(self.ctx, "", Mode.TIMES_TABLE)
            conversation.chat(self.ctx, "nie wiem")
            conversation.chat(self.ctx, "", Mode.TIMES_TABLE, new=True)
        self.assertEqual(systems[0], systems[1])
        self.assertNotIn("Nie pytaj teraz", systems[1])
        self.assertIn("7×8", systems[2].split("Nie pytaj teraz")[1])
        self.assertFalse({"pytanie", "temat", "ocena"} & set(out))  # not for the tablet


class TestParentView(ProgressCase):
    def test_report_counts_topics_and_lists_repeats(self):
        self.ask("7×8", Grade.GOOD, days_ago(5))
        self.ask("6×7", Grade.BAD, days_ago(4))
        self.ask("dog", Grade.GOOD, days_ago(1), topic=Mode.ENGLISH)
        report = progress.parent_report(self.ctx)
        self.assertEqual(
            report["topics"],
            [
                {"topic": Mode.ENGLISH, "asked": 1, "good": 1, "bad": 0},
                {"topic": Mode.TIMES_TABLE, "asked": 2, "good": 1, "bad": 1},
            ],
        )
        self.assertEqual(report["to_repeat"], [{"topic": Mode.TIMES_TABLE, "question": "6×7"}])

    def test_clear_removes_the_diary_only(self):
        self.ask("7×8", Grade.GOOD)
        self.ctx.database.set_state("kosteczki", 4)
        progress.clear(self.ctx)
        self.assertEqual(self.entries(), [])
        self.assertEqual(self.ctx.database.get_state("kosteczki"), 4)

    def test_routes(self):
        self.ask("7×8", Grade.GOOD)
        srv = app.HttpServer(("127.0.0.1", 0), handler.Handler, self.ctx)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        token = self.ctx.auth.new_token()

        def call(path, data=None):
            req = urllib.request.Request(
                "http://127.0.0.1:%d%s" % (srv.server_address[1], path),
                data=None if data is None else json.dumps(data).encode(),
                headers={"X-Token": token, "Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.load(r)

        self.assertEqual(len(call("/api/progress")["entries"]), 1)
        self.assertTrue(call("/api/progress/clear", {})["ok"])
        self.assertEqual(call("/api/progress")["entries"], [])


if __name__ == "__main__":
    unittest.main()
