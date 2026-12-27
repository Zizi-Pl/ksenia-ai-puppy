"""SQLite: connection, schema, speech history, usage counters and small state values."""

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from constants import Format, Role
from utils import format_time

DB_TIMEOUT_S = 10  # how long we wait while another thread holds the database


@dataclass
class StoredMessage:
    """A row of `wiadomosci` as the conversation and the parent panel see it."""

    id: int
    session_id: int
    time: str
    role: str
    text: str
    mode: str
    emotion: str | None
    photo: str | None


@dataclass
class NewMessage:
    """A message to store. The token fields and the model are filled in for Ksenia's replies only."""

    session_id: int
    time: str
    day: str
    role: str
    text: str
    mode: str
    emotion: str | None = None
    photo: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    model: str | None = None
    cache_read: int = 0
    cache_write: int = 0


@dataclass
class DayStats:
    day: str
    messages: int
    photos: int
    conversations: int
    first_time: str
    last_time: str


@dataclass
class HistoryEntry:
    time: str
    text: str
    voice: str | None
    from_cache: bool


@dataclass
class ModelUsage:
    """Tokens of Ksenia's replies for one model."""

    model: str | None
    tokens_in: int
    tokens_out: int
    cache_read: int
    cache_write: int


@dataclass
class MonthUsage:
    month: str
    kind: str
    amount: int


@dataclass
class Reward:
    """A reward the parent offers for bones (table `nagrody`)."""

    id: int
    name: str
    price: int


@dataclass
class Purchase:
    """Something bought with bones (table `zakupy`): a wardrobe item or an ordered reward."""

    id: int
    time: str
    kind: str  # Purchase kinds: constants.Shop.WARDROBE or constants.Shop.REWARD
    item: str  # the wardrobe item id or the reward id (as text)
    name: str
    price: int
    status: str  # constants.Shop.BOUGHT, PENDING, HANDED_OVER or CANCELLED


@dataclass
class ProgressEntry:
    """A question Ksenia asked the child (table `postepy`)."""

    id: int
    session_id: int
    time: str
    topic: str  # constants.Mode
    question: str
    grade: str  # constants.Grade

    @property
    def day(self) -> str:
        return self.time[:10]


def _create_schema(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS historia (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        czas TEXT NOT NULL,
        tekst TEXT NOT NULL,
        glos TEXT,
        z_pamieci INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS sesje (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        poczatek TEXT NOT NULL,
        ostatnia REAL NOT NULL,
        zamknieta INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS wiadomosci (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sesja_id INTEGER NOT NULL,
        czas TEXT NOT NULL,
        dzien TEXT NOT NULL,
        rola TEXT NOT NULL,            -- 'dziecko' (child), 'ksenia' or 'notatka' (note from the app)
        tekst TEXT NOT NULL,
        tryb TEXT DEFAULT 'rozmowa',
        emocja TEXT,
        zdjecie TEXT,                  -- path relative to dane/zdjecia
        tokeny_we INTEGER DEFAULT 0,
        tokeny_wy INTEGER DEFAULT 0,
        model TEXT,
        cache_odczyt INTEGER DEFAULT 0,  -- input tokens read from Claude's cache
        cache_zapis INTEGER DEFAULT 0);  -- tokens written to the cache
    CREATE INDEX IF NOT EXISTS wiadomosci_dzien ON wiadomosci(dzien);
    CREATE INDEX IF NOT EXISTS wiadomosci_sesja ON wiadomosci(sesja_id);
    CREATE TABLE IF NOT EXISTS zuzycie (
        miesiac TEXT NOT NULL,
        rodzaj TEXT NOT NULL,
        ilosc INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (miesiac, rodzaj));
    CREATE TABLE IF NOT EXISTS stan (
        klucz TEXT PRIMARY KEY,
        wartosc TEXT);
    CREATE TABLE IF NOT EXISTS nagrody (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nazwa TEXT NOT NULL,
        cena INTEGER NOT NULL,
        usunieta INTEGER DEFAULT 0);    -- removed by the parent (kept for the purchase history)
    CREATE TABLE IF NOT EXISTS zakupy (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        czas TEXT NOT NULL,
        rodzaj TEXT NOT NULL,          -- 'szafa' (wardrobe item) or 'nagroda' (reward from the parent)
        przedmiot TEXT NOT NULL,       -- wardrobe item id or reward id
        nazwa TEXT NOT NULL,
        cena INTEGER NOT NULL,
        stan TEXT NOT NULL);           -- 'kupione', 'czeka', 'wydana' or 'anulowana' (bones returned)
    CREATE TABLE IF NOT EXISTS postepy (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sesja_id INTEGER NOT NULL,
        czas TEXT NOT NULL,
        temat TEXT NOT NULL,           -- the game, as in wiadomosci.tryb
        pytanie TEXT NOT NULL,
        wynik TEXT NOT NULL);          -- 'dobrze', 'zle' or 'brak' (not answered)
    """)
    # older databases: add the cache columns
    columns = {row[1] for row in con.execute("PRAGMA table_info(wiadomosci)")}
    for k in ("cache_odczyt", "cache_zapis"):
        if k not in columns:
            con.execute("ALTER TABLE wiadomosci ADD COLUMN %s INTEGER DEFAULT 0" % k)


class Transaction:
    """Named queries on one open connection. Everything done through it is committed together."""

    def __init__(self, con: sqlite3.Connection):
        self._con = con

    # --- sessions ---
    def current_session(self, now: float, idle_limit_s: float, new: bool = False) -> int:
        """The open session if it was active recently, otherwise a new one (closing the old one)."""
        row = self._con.execute(
            "SELECT id, ostatnia, zamknieta FROM sesje ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row and not new and not row[2] and now - row[1] < idle_limit_s:
            return row[0]
        if row and not row[2]:
            self._con.execute("UPDATE sesje SET zamknieta=1 WHERE id=?", (row[0],))
        cur = self._con.execute(
            "INSERT INTO sesje (poczatek, ostatnia) VALUES (?,?)",
            (format_time(Format.DATE_TIME, now), now),
        )
        assert cur.lastrowid is not None
        return cur.lastrowid

    def close_sessions(self) -> None:
        self._con.execute("UPDATE sesje SET zamknieta=1 WHERE zamknieta=0")

    def touch_session(self, session_id: int, now: float) -> None:
        self._con.execute("UPDATE sesje SET ostatnia=? WHERE id=?", (now, session_id))

    # --- messages ---
    def add_message(self, message: NewMessage) -> None:
        self._con.execute(
            "INSERT INTO wiadomosci (sesja_id, czas, dzien, rola, tekst, tryb, emocja, zdjecie, "
            "tokeny_we, tokeny_wy, model, cache_odczyt, cache_zapis) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                message.session_id,
                message.time,
                message.day,
                message.role,
                message.text,
                message.mode,
                message.emotion,
                message.photo,
                message.tokens_in,
                message.tokens_out,
                message.model,
                message.cache_read,
                message.cache_write,
            ),
        )

    def session_messages(self, session_id: int) -> list[StoredMessage]:
        rows = self._con.execute(
            "SELECT id, sesja_id, czas, rola, tekst, tryb, emocja, zdjecie FROM wiadomosci "
            "WHERE sesja_id=? ORDER BY id",
            (session_id,),
        ).fetchall()
        return [StoredMessage(*row) for row in rows]

    def messages(
        self, day=None, date_from=None, date_to=None, limit: int = 1000
    ) -> list[StoredMessage]:
        """The newest `limit` messages of a day or a range of days, in time order."""
        conditions: list[str] = []
        args: list[Any] = []
        for column, value in (
            ("dzien = ?", day),
            ("dzien >= ?", date_from),
            ("dzien <= ?", date_to),
        ):
            if value:
                conditions.append(column)
                args.append(value)
        sql = (
            "SELECT id, sesja_id, czas, rola, tekst, tryb, emocja, zdjecie FROM wiadomosci %s "
            "ORDER BY id DESC LIMIT ?" % ("WHERE " + " AND ".join(conditions) if conditions else "")
        )
        rows = self._con.execute(sql, args + [limit]).fetchall()[::-1]
        return [StoredMessage(*row) for row in rows]

    def messages_from_child(self, day: str) -> int:
        return self._con.execute(
            "SELECT COUNT(*) FROM wiadomosci WHERE dzien=? AND rola IN (?,?)",
            (day, *Role.FROM_CHILD),
        ).fetchone()[0]

    def days(self) -> list[DayStats]:
        rows = self._con.execute(
            "SELECT dzien, SUM(rola IN (?,?)), SUM(zdjecie IS NOT NULL), COUNT(DISTINCT sesja_id), "
            # characters 12–16 of the czas column are hour and minute
            "MIN(substr(czas,12,5)), MAX(substr(czas,12,5)) FROM wiadomosci GROUP BY dzien ORDER BY dzien DESC",
            Role.FROM_CHILD,
        ).fetchall()
        return [
            DayStats(day, n or 0, photos or 0, sessions, first, last)
            for day, n, photos, sessions, first, last in rows
        ]

    def reply_usage_by_model(self, month: str) -> list[ModelUsage]:
        rows = self._con.execute(
            "SELECT model, SUM(tokeny_we), SUM(tokeny_wy), SUM(cache_odczyt), "
            "SUM(cache_zapis) FROM wiadomosci WHERE rola=? AND substr(dzien,1,7)=? "
            "GROUP BY model",
            (Role.KSENIA, month),
        ).fetchall()
        return [ModelUsage(*row) for row in rows]

    # --- speech history ---
    def add_history(self, text: str, voice: str | None, from_cache: bool) -> None:
        self._con.execute(
            "INSERT INTO historia (czas, tekst, glos, z_pamieci) VALUES (?,?,?,?)",
            (format_time(Format.DATE_TIME), text, voice, 1 if from_cache else 0),
        )

    def history(self, limit: int) -> list[HistoryEntry]:
        rows = self._con.execute(
            "SELECT czas, tekst, glos, z_pamieci FROM historia ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [HistoryEntry(t, text, voice, bool(cached)) for t, text, voice, cached in rows]

    # --- usage counters ---
    def usage_add(self, month: str, kind: str, amount: int) -> None:
        self._con.execute(
            "INSERT INTO zuzycie (miesiac, rodzaj, ilosc) VALUES (?,?,?) "
            "ON CONFLICT(miesiac, rodzaj) DO UPDATE SET ilosc = ilosc + excluded.ilosc",
            (month, kind, amount),
        )

    def usage_of_month(self, month: str) -> dict[str, int]:
        return dict(
            self._con.execute(
                "SELECT rodzaj, ilosc FROM zuzycie WHERE miesiac=?", (month,)
            ).fetchall()
        )

    def usage_before(self, month: str, limit: int) -> list[MonthUsage]:
        rows = self._con.execute(
            "SELECT miesiac, rodzaj, ilosc FROM zuzycie WHERE miesiac<>? "
            "ORDER BY miesiac DESC LIMIT ?",
            (month, limit),
        ).fetchall()
        return [MonthUsage(*row) for row in rows]

    # --- rewards and purchases (bones) ---
    def rewards(self) -> list[Reward]:
        rows = self._con.execute(
            "SELECT id, nazwa, cena FROM nagrody WHERE usunieta=0 ORDER BY cena, id"
        ).fetchall()
        return [Reward(*row) for row in rows]

    def reward(self, reward_id: int) -> Reward | None:
        row = self._con.execute(
            "SELECT id, nazwa, cena FROM nagrody WHERE id=? AND usunieta=0", (reward_id,)
        ).fetchone()
        return Reward(*row) if row else None

    def add_reward(self, name: str, price: int) -> int:
        cur = self._con.execute("INSERT INTO nagrody (nazwa, cena) VALUES (?,?)", (name, price))
        assert cur.lastrowid is not None
        return cur.lastrowid

    def remove_reward(self, reward_id: int) -> bool:
        cur = self._con.execute(
            "UPDATE nagrody SET usunieta=1 WHERE id=? AND usunieta=0", (reward_id,)
        )
        return cur.rowcount > 0

    def add_purchase(self, kind: str, item: str, name: str, price: int, status: str) -> int:
        cur = self._con.execute(
            "INSERT INTO zakupy (czas, rodzaj, przedmiot, nazwa, cena, stan) VALUES (?,?,?,?,?,?)",
            (format_time(Format.DATE_TIME), kind, item, name, price, status),
        )
        assert cur.lastrowid is not None
        return cur.lastrowid

    def purchases(
        self, kind: str | None = None, status: str | None = None, limit: int = 1000
    ) -> list[Purchase]:
        """The newest purchases first, optionally of one kind and/or one status."""
        conditions = [(c, v) for c, v in (("rodzaj=?", kind), ("stan=?", status)) if v]
        where = "WHERE " + " AND ".join(c for c, _ in conditions) if conditions else ""
        args: list[Any] = [v for _, v in conditions]
        rows = self._con.execute(
            "SELECT id, czas, rodzaj, przedmiot, nazwa, cena, stan FROM zakupy %s "
            "ORDER BY id DESC LIMIT ?" % where,
            args + [limit],
        ).fetchall()
        return [Purchase(*row) for row in rows]

    def purchase(self, purchase_id: int) -> Purchase | None:
        row = self._con.execute(
            "SELECT id, czas, rodzaj, przedmiot, nazwa, cena, stan FROM zakupy WHERE id=?",
            (purchase_id,),
        ).fetchone()
        return Purchase(*row) if row else None

    def set_purchase_status(self, purchase_id: int, status: str) -> None:
        self._con.execute("UPDATE zakupy SET stan=? WHERE id=?", (status, purchase_id))

    def bones_spent(self, refunded_status: str) -> int:
        """Bones paid for everything except purchases with `refunded_status` (cancelled orders)."""
        return self._con.execute(
            "SELECT COALESCE(SUM(cena), 0) FROM zakupy WHERE stan<>?", (refunded_status,)
        ).fetchone()[0]

    # --- the child's progress ---
    def add_progress(self, entry: ProgressEntry) -> None:
        """Stores a new entry (its id is ignored)."""
        self._con.execute(
            "INSERT INTO postepy (sesja_id, czas, temat, pytanie, wynik) VALUES (?,?,?,?,?)",
            (entry.session_id, entry.time, entry.topic, entry.question, entry.grade),
        )

    def last_progress(self, session_id: int) -> ProgressEntry | None:
        row = self._con.execute(
            "SELECT id, sesja_id, czas, temat, pytanie, wynik FROM postepy WHERE sesja_id=? "
            "ORDER BY id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        return ProgressEntry(*row) if row else None

    def set_progress_grade(self, entry_id: int, grade: str) -> None:
        self._con.execute("UPDATE postepy SET wynik=? WHERE id=?", (grade, entry_id))

    def progress(self) -> list[ProgressEntry]:
        """The whole diary, newest first."""
        rows = self._con.execute(
            "SELECT id, sesja_id, czas, temat, pytanie, wynik FROM postepy ORDER BY czas DESC, id DESC"
        ).fetchall()
        return [ProgressEntry(*row) for row in rows]

    def clear_progress(self) -> None:
        self._con.execute("DELETE FROM postepy")

    # --- small state values (JSON) ---
    def get_state(self, key: str, default=None):
        row = self._con.execute("SELECT wartosc FROM stan WHERE klucz=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_state(self, key: str, value) -> None:
        self._con.execute(
            "INSERT OR REPLACE INTO stan (klucz, wartosc) VALUES (?,?)", (key, json.dumps(value))
        )


class Database:
    """One SQLite file: the connection, the schema and the named queries.

    Every connection is closed after use (important on Windows). Single queries are methods
    of this class; several steps that must commit together use `transaction()`.
    """

    def __init__(self, path: str):
        self.path = path
        self._schema_ready = False

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Raw connection: commits the changes and always closes the file."""
        con = sqlite3.connect(self.path, timeout=DB_TIMEOUT_S)
        try:
            if not self._schema_ready:
                _create_schema(con)
                self._schema_ready = True
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        with self.connect() as con:
            yield Transaction(con)

    @contextmanager
    def write_transaction(self) -> Iterator[Transaction]:
        """A transaction that takes the write lock before its first read, so a read-check-write
        (e.g. the bone balance before a purchase) cannot interleave with another thread."""
        with self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            yield Transaction(con)

    # --- single queries ---
    def messages_today(self, day: str) -> int:
        with self.transaction() as tx:
            return tx.messages_from_child(day)

    def chat_days(self) -> list[DayStats]:
        with self.transaction() as tx:
            return tx.days()

    def messages(self, day=None, date_from=None, date_to=None, limit: int = 1000):
        with self.transaction() as tx:
            return tx.messages(day, date_from, date_to, limit)

    def progress(self) -> list[ProgressEntry]:
        with self.transaction() as tx:
            return tx.progress()

    def clear_progress(self) -> None:
        with self.transaction() as tx:
            tx.clear_progress()

    def close_sessions(self) -> None:
        with self.transaction() as tx:
            tx.close_sessions()

    def history(self, limit: int) -> list[HistoryEntry]:
        with self.transaction() as tx:
            return tx.history(limit)

    def save_history(self, text: str, voice: str | None, from_cache: bool) -> None:
        try:
            with self.transaction() as tx:
                tx.add_history(text, voice, from_cache)
        except Exception as e:
            print("Błąd zapisu historii:", e)

    def usage_add(self, kind: str, amount, now=None) -> None:
        """Monthly counter, e.g. 'tts_azure' (characters), 'claude_we' / 'claude_wy' (tokens)."""
        if not amount:
            return
        month = format_time(Format.MONTH, now or time.time())
        try:
            with self.transaction() as tx:
                tx.usage_add(month, kind, int(amount))
        except Exception as e:
            print("Błąd licznika zużycia:", e)

    def usage_of_month(self, month=None) -> dict[str, int]:
        with self.transaction() as tx:
            return tx.usage_of_month(month or format_time(Format.MONTH))

    def usage_report_rows(self, month: str, earlier_limit: int):
        """Reply tokens per model this month and the counters of earlier months, in one snapshot."""
        with self.transaction() as tx:
            return tx.reply_usage_by_model(month), tx.usage_before(month, earlier_limit)

    def get_state(self, key: str, default=None):
        with self.transaction() as tx:
            return tx.get_state(key, default)

    def set_state(self, key: str, value) -> None:
        with self.transaction() as tx:
            tx.set_state(key, value)

    def increment_state(self, key: str, by: int = 1) -> int:
        """Adds to a numeric state value (missing = 0) atomically and returns the new total."""
        with self.write_transaction() as tx:
            total = int(tx.get_state(key, 0)) + by
            tx.set_state(key, total)
            return total
