"""SQLite: connection, schema, speech history, usage counters and small state values."""

import json
import sqlite3
import time
from contextlib import contextmanager

from constants import Format
from ksenia import paths
from utils import format_time

# --- database --------------------------------------------------------------
_schema_ready: set = set()
DB_TIMEOUT_S = 10  # how long we wait while another thread holds the database


@contextmanager
def db():
    """Database connection: commits the changes and always closes the file (important on Windows)."""
    paths.require_init()
    con = sqlite3.connect(paths.required(paths.DB_FILE), timeout=DB_TIMEOUT_S)
    try:
        if paths.required(paths.DB_FILE) not in _schema_ready:
            _create_schema(con)
            _schema_ready.add(paths.required(paths.DB_FILE))
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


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
    """)
    # older databases: add the cache columns
    columns = {row[1] for row in con.execute("PRAGMA table_info(wiadomosci)")}
    for k in ("cache_odczyt", "cache_zapis"):
        if k not in columns:
            con.execute("ALTER TABLE wiadomosci ADD COLUMN %s INTEGER DEFAULT 0" % k)


def save_history(text, voice, from_cache):
    try:
        with db() as con:
            con.execute(
                "INSERT INTO historia (czas, tekst, glos, z_pamieci) VALUES (?,?,?,?)",
                (format_time(Format.DATE_TIME), text, voice, 1 if from_cache else 0),
            )
    except Exception as e:
        print("Błąd zapisu historii:", e)


def add_usage(kind, amount, now=None):
    """Monthly counter, e.g. 'tts_azure' (characters), 'claude_we' / 'claude_wy' (tokens)."""
    if not amount:
        return
    month = format_time(Format.MONTH, now or time.time())
    try:
        with db() as con:
            con.execute(
                "INSERT INTO zuzycie (miesiac, rodzaj, ilosc) VALUES (?,?,?) "
                "ON CONFLICT(miesiac, rodzaj) DO UPDATE SET ilosc = ilosc + excluded.ilosc",
                (month, kind, int(amount)),
            )
    except Exception as e:
        print("Błąd licznika zużycia:", e)


def monthly_usage(month=None):
    month = month or format_time(Format.MONTH)
    with db() as con:
        return dict(
            con.execute("SELECT rodzaj, ilosc FROM zuzycie WHERE miesiac=?", (month,)).fetchall()
        )


def get_state(key, default=None):
    with db() as con:
        row = con.execute("SELECT wartosc FROM stan WHERE klucz=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_state(key, value):
    with db() as con:
        con.execute(
            "INSERT OR REPLACE INTO stan (klucz, wartosc) VALUES (?,?)", (key, json.dumps(value))
        )
