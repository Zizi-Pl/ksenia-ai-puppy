"""Tests of the Database class: migration of an old schema, queries and filters."""

import os
import sqlite3
import tempfile
import unittest

import isolation  # noqa: F401  (chooses the temporary data folder)

from constants import Role, StateKey
from ksenia import database
from ksenia.database import Database, NewMessage

# the `wiadomosci` and `zuzycie` tables as released before the cache columns and chat_days existed
OLD_SCHEMA = """
CREATE TABLE sesje (id INTEGER PRIMARY KEY AUTOINCREMENT, poczatek TEXT NOT NULL,
    ostatnia REAL NOT NULL, zamknieta INTEGER DEFAULT 0);
CREATE TABLE wiadomosci (id INTEGER PRIMARY KEY AUTOINCREMENT, sesja_id INTEGER NOT NULL,
    czas TEXT NOT NULL, dzien TEXT NOT NULL, rola TEXT NOT NULL, tekst TEXT NOT NULL,
    tryb TEXT DEFAULT 'rozmowa', emocja TEXT, zdjecie TEXT, tokeny_we INTEGER DEFAULT 0,
    tokeny_wy INTEGER DEFAULT 0, model TEXT);
INSERT INTO sesje (poczatek, ostatnia) VALUES ('2026-01-01 10:00', 1.0);
INSERT INTO wiadomosci (sesja_id, czas, dzien, rola, tekst)
    VALUES (1, '2026-01-01 10:00', '2026-01-01', 'dziecko', 'stara wiadomość');
"""


def message(day, text, role=Role.CHILD, session_id=1, time="10:00"):
    return NewMessage(session_id, "%s %s" % (day, time), day, role, text, "rozmowa")


class TestDatabase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "test.db")

    def test_old_schema_is_migrated(self):
        con = sqlite3.connect(self.path)
        con.executescript(OLD_SCHEMA)
        con.commit()
        con.close()
        db = Database(self.path)
        with db.connect() as con:
            columns = {r[1] for r in con.execute("PRAGMA table_info(wiadomosci)")}
            tables = {
                r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        self.assertLessEqual({"cache_odczyt", "cache_zapis"}, columns)
        self.assertLessEqual({"historia", "zuzycie", "stan"}, tables)
        # the old row survives and the new API works on the migrated file
        days = db.chat_days()
        self.assertEqual([(d.day, d.messages) for d in days], [("2026-01-01", 1)])
        self.assertEqual(db.messages(day="2026-01-01")[0].text, "stara wiadomość")
        with db.transaction() as tx:
            tx.add_message(message("2026-01-02", "nowa"))
        self.assertEqual(len(db.messages()), 2)
        self.assertEqual(db.increment_state(StateKey.BONES), 1)  # award_bone
        self.assertEqual(db.increment_state(StateKey.BONES), 2)

    def test_messages_filters_and_order(self):
        db = Database(self.path)
        with db.transaction() as tx:
            for day, text in (("2026-02-01", "a"), ("2026-02-02", "b"), ("2026-02-03", "c")):
                tx.add_message(message(day, text))
        self.assertEqual([m.text for m in db.messages()], ["a", "b", "c"])  # time order
        self.assertEqual([m.text for m in db.messages(day="2026-02-02")], ["b"])
        self.assertEqual([m.text for m in db.messages(date_from="2026-02-02")], ["b", "c"])
        self.assertEqual([m.text for m in db.messages(date_to="2026-02-02")], ["a", "b"])
        self.assertEqual(
            [m.text for m in db.messages(date_from="2026-02-02", date_to="2026-02-02")], ["b"]
        )
        # limit keeps the newest messages, still in time order
        self.assertEqual([m.text for m in db.messages(limit=2)], ["b", "c"])

    def test_history_newest_first_and_voice_none(self):
        db = Database(self.path)
        db.save_history("pierwsze", "glos1", False)
        db.save_history("drugie", None, True)
        entries = db.history(10)
        self.assertEqual([e.text for e in entries], ["drugie", "pierwsze"])
        self.assertIsNone(entries[0].voice)
        self.assertTrue(entries[0].from_cache)
        self.assertEqual([e.text for e in db.history(1)], ["drugie"])

    def test_usage_before_excludes_month_and_limits(self):
        db = Database(self.path)
        with db.transaction() as tx:
            tx.usage_add("2026-01", "a", 1)
            tx.usage_add("2026-02", "a", 2)
            tx.usage_add("2026-03", "a", 3)
            rows = tx.usage_before("2026-03", 5)
            limited = tx.usage_before("2026-03", 1)
        self.assertEqual([r.month for r in rows], ["2026-02", "2026-01"])
        self.assertEqual([r.month for r in limited], ["2026-02"])


if __name__ == "__main__":
    unittest.main()
