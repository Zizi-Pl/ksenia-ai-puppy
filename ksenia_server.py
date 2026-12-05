# -*- coding: utf-8 -*-
"""
Server of Ksenia – a virtual AI puppy assistant for a child.

Runs as a single portable .exe file. It keeps all data in the folder
"dane" next to the exe:
  dane/ustawienia.json  – service keys (Anthropic, Azure, ElevenLabs), parent PIN, limits
  dane/ksenia.db        – conversations, utterances, usage counters
  dane/cache_glosu/     – saved recordings (the same sentences are not downloaded twice)
  www/                  – (optional) your own version of the page; if present, it takes precedence

For tests the data folder can be pointed to with the environment variable KSENIA_DANE.
"""
import codecs
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
import re
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from xml.sax.saxutils import escape

from utils import LOOPBACK_IP, outbound_address, format_time, atomic_write
from constants import (NOTE_PREFIX, Time, Provider, Emotion, Format, StateKey, Mime, Model, Reason, Role, Stt,
                       Mode, Wav, Usage, AiProvider)

VERSION = "2.0"

# --- paths -----------------------------------------------------------------
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    RES_DIR = APP_DIR

DATA_DIR = os.environ.get("KSENIA_DANE") or os.path.join(APP_DIR, "dane")
CACHE_DIR = os.path.join(DATA_DIR, "cache_glosu")
CERT_DIR = os.path.join(DATA_DIR, "certyfikaty")
CERT = {}          # certificate information while HTTPS is running (filled in by start_https)
SETTINGS_FILE = os.path.join(DATA_DIR, "ustawienia.json")
DB_FILE = os.path.join(DATA_DIR, "ksenia.db")
os.makedirs(CACHE_DIR, exist_ok=True)

# Claude models selectable in the panel (prices per million tokens: input / output, USD)
MODELS = [
    {"id": Model.HAIKU, "name": "Haiku 5.5 – szybki i najtańszy", "price": [0.10, 0.50]},
    {"id": Model.SONNET, "name": "Sonnet 5.5 – mądrzejszy, ok. 20× droższy", "price": [2.00, 10.00]},
    {"id": Model.OPUS, "name": "Opus 5.5 – najmądrzejszy, ok. 40× droższy", "price": [4.00, 20.00]},
]

DEFAULTS = {
    "port": 8765,                    # plain http – certificate page and redirect to https
    "port_https": 8443,
    "https": True,
    # tablets that cannot install the certificate (e.g. Family Link) may use plain http for the child's screen
    # (Chrome: chrome://flags → "Insecure origins treated as secure"); the parent panel stays https-only
    "http_dla_tabletu": False,
    "pin_rodzica": "",
    "azure_klucz": "",
    "azure_region": "westeurope",
    "azure_glosy": ["pl-PL-ZofiaNeural", "pl-PL-AgnieszkaNeural", "pl-PL-MarekNeural"],
    "elevenlabs_klucz": "",
    "elevenlabs_model": "eleven_multilingual_v2",
    "glos_domyslny": "",
    # voice chosen on the tablet – kept on the server so it survives a change of address/browser
    "glos_tabletu": "",              # e.g. "cloud:azure:pl-PL-ZofiaNeural" or "tab:<tablet voice>"
    "glos_wysokosc": 1.35,
    "glos_szybkosc": 1.0,
    # chatting with Claude
    "anthropic_klucz": "",
    "model": Model.HAIKU,
    # who answers: Claude (internet) or a local model in LM Studio on this computer
    "dostawca_ai": AiProvider.CLAUDE,
    "lmstudio_adres": "http://localhost:1234/v1",
    "lmstudio_model": "",            # empty = the model currently loaded in LM Studio
    "openai_klucz": "",
    "openai_model": "gpt-4o-mini",
    "dodatkowe_instrukcje": "",      # empty = INITIAL_INSTRUCTIONS on first run
    "kontekst_wiadomosci": 10,       # how many recent messages of the conversation go to Claude
    "nowa_rozmowa_po_min": 30,       # after a gap this long a new conversation starts
    # parental limits
    "godzina_od": "07:00",
    "godzina_do": "20:00",
    "limit_dzienny": 40,             # child's messages per day (0 = no limit)
    "zabawa_max_min": 30,            # continuous play, then a break (0 = no limit)
    "przerwa_min": 30,
    "zagadywanie": True,             # Ksenia starts talking by herself when it is quiet
    # talking to Ksenia
    "stt": Stt.BROWSER,              # 'przegladarka' (Web Speech in Chrome) or 'azure' (through the server)
    "zywa_rozmowa": True,            # after Ksenia asks a question the microphone listens for the answer by itself
}
SECRET_SETTINGS = ("azure_klucz", "elevenlabs_klucz", "pin_rodzica", "anthropic_klucz", "openai_klucz")
API_KEY_SETTINGS = ("anthropic_klucz", "azure_klucz", "elevenlabs_klucz", "openai_klucz")
MASK_CHAR = "•"
MASK = MASK_CHAR * 8
NUMERIC_SETTINGS = ("port", "port_https", "kontekst_wiadomosci", "nowa_rozmowa_po_min", "limit_dzienny",
                    "zabawa_max_min", "przerwa_min")

_lock = threading.Lock()


# --- settings --------------------------------------------------------------
# Initial instructions from the parent – plain text the parent may freely change or clear in the panel.
# The parent enters a particular child's interests in the panel – we do not keep them in the code.
# A file dane/instrukcje_startowe.txt may also be provided – it is used on first run.
INITIAL_INSTRUCTIONS = (
    "Dziecko uczy się matematyki, tabliczki mnożenia i angielskiego. Chętnie nawiązuj do jego "
    "zainteresowań (rodzic może je tu dopisać), a zadania z treścią układaj o rzeczach, które lubi."
)


def initial_instructions():
    p = os.path.join(DATA_DIR, "instrukcje_startowe.txt")
    try:
        with open(p, encoding="utf-8-sig") as f:
            return f.read().strip() or INITIAL_INSTRUCTIONS
    except OSError:
        return INITIAL_INSTRUCTIONS


def load_settings():
    data = dict(DEFAULTS)
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                data.update(json.load(f))
        except Exception as e:
            print("Uwaga: nie udało się odczytać ustawień:", e)
    # fill in the initial instructions once (the parent may later change or delete them)
    if not data.get("instrukcje_startowe_wpisane"):
        if not str(data.get("dodatkowe_instrukcje") or "").strip():
            data["dodatkowe_instrukcje"] = initial_instructions()
        data["instrukcje_startowe_wpisane"] = True
        save_settings(data)
    elif not os.path.exists(SETTINGS_FILE):
        save_settings(data)
    return data


def save_settings(data):
    with _lock, atomic_write(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


SETTINGS = load_settings()


def setting(key):
    """Value of a setting, or the default from DEFAULTS when it is empty (missing, "", 0, None)."""
    return SETTINGS.get(key) or DEFAULTS[key]


def int_setting(key):
    """A setting as an integer; empty means 0 (e.g. “no limit”)."""
    return int(SETTINGS.get(key) or 0)


def http_port():
    return int(setting("port"))


# --- database --------------------------------------------------------------
_schema_ready = set()
DB_TIMEOUT_S = 10           # how long we wait while another thread holds the database


@contextmanager
def db():
    """Database connection: commits the changes and always closes the file (important on Windows)."""
    con = sqlite3.connect(DB_FILE, timeout=DB_TIMEOUT_S)
    try:
        if DB_FILE not in _schema_ready:
            _create_schema(con)
            _schema_ready.add(DB_FILE)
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
            con.execute("INSERT INTO historia (czas, tekst, glos, z_pamieci) VALUES (?,?,?,?)",
                        (format_time(Format.DATE_TIME), text, voice, 1 if from_cache else 0))
    except Exception as e:
        print("Błąd zapisu historii:", e)


def add_usage(kind, amount, now=None):
    """Monthly counter, e.g. 'tts_azure' (characters), 'claude_we' / 'claude_wy' (tokens)."""
    if not amount:
        return
    month = format_time(Format.MONTH, now or time.time())
    try:
        with db() as con:
            con.execute("INSERT INTO zuzycie (miesiac, rodzaj, ilosc) VALUES (?,?,?) "
                        "ON CONFLICT(miesiac, rodzaj) DO UPDATE SET ilosc = ilosc + excluded.ilosc",
                        (month, kind, int(amount)))
    except Exception as e:
        print("Błąd licznika zużycia:", e)


def monthly_usage(month=None):
    month = month or format_time(Format.MONTH)
    with db() as con:
        return dict(con.execute("SELECT rodzaj, ilosc FROM zuzycie WHERE miesiac=?", (month,)).fetchall())


def get_state(key, default=None):
    with db() as con:
        row = con.execute("SELECT wartosc FROM stan WHERE klucz=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_state(key, value):
    with db() as con:
        con.execute("INSERT OR REPLACE INTO stan (klucz, wartosc) VALUES (?,?)", (key, json.dumps(value)))


# --- voice providers -------------------------------------------------------
class VoiceError(Exception):
    pass


LANGUAGE = "pl-PL"
SERVICE_TIMEOUT_S = 30
ELEVEN_TTS_TIMEOUT_S = 60           # synthesising long sentences takes longer
ELEVEN_LIST_TIMEOUT_S = 15
ELEVEN_LIST_TTL_S = 10 * Time.SECONDS_PER_MINUTE
ELEVEN_API = "https://api.elevenlabs.io/v1"
MAX_ERROR_BODY = 300                # how many characters of a service response we show in the message
NEUTRAL_VOICE = 1.0                 # “natural” pitch and rate
VOICE_MIN, VOICE_MAX = 0.5, 2.0
AZURE_PITCH_PERCENT = 50            # percent of tone change per slider unit
AZURE_RATE_PERCENT = 100


def _clamp(value, low, high):
    return min(high, max(low, value))


def _http(req, timeout=SERVICE_TIMEOUT_S):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:MAX_ERROR_BODY]
        if e.code in (401, 403):
            raise VoiceError("Zły klucz lub brak dostępu (%s). Sprawdź klucz w ustawieniach." % e.code)
        raise VoiceError("Usługa głosu zwróciła błąd %s: %s" % (e.code, body))
    except urllib.error.URLError as e:
        raise VoiceError("Brak połączenia z usługą głosu: %s" % e.reason)


def _required_key(setting_name, missing_message):
    key = SETTINGS[setting_name]
    if not key:
        raise VoiceError(missing_message)
    return key


def _azure_request(service, path, data, key, headers):
    """POST request to the Azure speech service ("tts" or "stt") in the region from the settings."""
    return urllib.request.Request(
        "https://%s.%s.speech.microsoft.com/%s" % (SETTINGS["azure_region"], service, path),
        data=data, method="POST", headers={"Ocp-Apim-Subscription-Key": key, **headers})


def _eleven_headers(key):
    return {"xi-api-key": key}


def azure_tts(text, voice, pitch, rate):
    key = _required_key("azure_klucz", "Brak klucza Azure w ustawieniach.")
    # slider 1.0 = natural; 1.35 ≈ +18% higher
    pitch_percent = "%+d%%" % round((pitch - NEUTRAL_VOICE) * AZURE_PITCH_PERCENT)
    rate_percent = "%+d%%" % round((rate - NEUTRAL_VOICE) * AZURE_RATE_PERCENT)
    ssml = ("<speak version='1.0' xml:lang='%s'><voice name='%s'>"
            "<prosody pitch='%s' rate='%s'>%s</prosody></voice></speak>"
            % (LANGUAGE, escape(voice, {"'": "&apos;"}), pitch_percent, rate_percent, escape(text)))
    return _http(_azure_request(
        "tts", "cognitiveservices/v1", ssml.encode("utf-8"), key,
        {"Content-Type": Mime.SSML,
         "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
         "User-Agent": "KseniaSerwer"}))


def eleven_tts(text, voice, pitch, rate):
    key = _required_key("elevenlabs_klucz", "Brak klucza ElevenLabs w ustawieniach.")
    body = json.dumps({"text": text, "model_id": SETTINGS["elevenlabs_model"]}).encode("utf-8")
    req = urllib.request.Request(
        "%s/text-to-speech/%s?output_format=mp3_44100_128" % (ELEVEN_API, voice),
        data=body, method="POST",
        headers={**_eleven_headers(key), "Content-Type": Mime.JSON_NO_CHARSET, "Accept": Mime.MP3})
    return _http(req, timeout=ELEVEN_TTS_TIMEOUT_S)


PROVIDERS = {Provider.AZURE: azure_tts, Provider.ELEVEN: eleven_tts}


def azure_stt(wav):
    """Recognises speech in a WAV recording (PCM 16 kHz mono). Returns the recognised text ('' for silence)."""
    key = _required_key("azure_klucz",
                        "Brak klucza Azure w ustawieniach – rozpoznawanie mowy przez serwer nie działa.")
    req = _azure_request(
        "stt", "speech/recognition/conversation/cognitiveservices/v1?language=%s&format=simple&profanity=masked"
        % LANGUAGE, wav, key,
        {"Content-Type": "audio/wav; codecs=audio/pcm; samplerate=%d" % Wav.SAMPLE_RATE_HZ,
         "Accept": Mime.JSON_NO_CHARSET})
    reply = json.loads(_http(req) or b"{}")
    status = reply.get("RecognitionStatus")
    if status == "Success":
        return (reply.get("DisplayText") or "").strip()
    if status in ("NoMatch", "InitialSilenceTimeout", "BabbleTimeout"):
        return ""
    raise VoiceError("Azure nie rozpoznał mowy (%s)." % status)


def wav_duration(wav):
    """Length of a 16 kHz 16 bit mono WAV recording in seconds (for the usage counter)."""
    return max(0, len(wav) - Wav.HEADER_B) / float(Wav.BYTES_PER_SECOND)


_eleven_cache = {"time": 0, "voices": []}


def list_voices():
    voices = []
    if SETTINGS["azure_klucz"]:
        for voice in SETTINGS["azure_glosy"]:
            name = voice.replace(LANGUAGE + "-", "").replace("Neural", "")
            voices.append({"id": Provider.AZURE + Provider.SEPARATOR + voice, "name": name + " (Azure)",
                           "pitch": True})
    if SETTINGS["elevenlabs_klucz"]:
        if time.time() - _eleven_cache["time"] > ELEVEN_LIST_TTL_S:
            try:
                req = urllib.request.Request(ELEVEN_API + "/voices",
                                             headers=_eleven_headers(SETTINGS["elevenlabs_klucz"]))
                data = json.loads(_http(req, timeout=ELEVEN_LIST_TIMEOUT_S))
                _eleven_cache["voices"] = [{"id": Provider.ELEVEN + Provider.SEPARATOR + v["voice_id"],
                                            "name": v["name"] + " (ElevenLabs)",
                                            "pitch": False} for v in data.get("voices", [])]
                _eleven_cache["time"] = time.time()
            except Exception as e:
                print("ElevenLabs – nie pobrano listy głosów:", e)
        voices.extend(_eleven_cache["voices"])
    return voices


def synthesize(text, voice, pitch, rate):
    """Returns (mp3, from_cache)."""
    if Provider.SEPARATOR not in voice:
        raise VoiceError("Nieznany głos.")
    provider, name = voice.split(Provider.SEPARATOR, 1)
    if provider not in PROVIDERS:
        raise VoiceError("Nieznany dostawca głosu.")
    if provider == Provider.ELEVEN:   # ElevenLabs does not change pitch – do not split the cache
        pitch = rate = NEUTRAL_VOICE
    key = hashlib.sha256(json.dumps([text, voice, round(pitch, 2), round(rate, 2)])
                         .encode("utf-8")).hexdigest()
    path = os.path.join(CACHE_DIR, key + ".mp3")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read(), True
    audio = PROVIDERS[provider](text, name, pitch, rate)
    if not audio:
        raise VoiceError("Usługa zwróciła puste nagranie.")
    add_usage(Usage.TTS_PREFIX + provider, len(text))            # count only what really went to the service
    with atomic_write(path) as f:
        f.write(audio)
    return audio, False


# --- limits: hours, daily limit, play time ----------------------------------
MAX_PARENT_PAUSE_MIN = Time.MINUTES_PER_DAY
MAX_EXTRA_MIN = 10 * Time.MINUTES_PER_HOUR
MIN_NATURAL_BREAK_S = 5 * Time.SECONDS_PER_MINUTE      # a shorter silence never resets the play counter


def _minutes_of_day(hhmm):
    try:
        h, m = str(hhmm).split(":")
        return int(h) * Time.MINUTES_PER_HOUR + int(m)
    except Exception:
        return None


def messages_today(now=None):
    day = format_time(Format.DATE, now or time.time())
    with db() as con:
        return con.execute("SELECT COUNT(*) FROM wiadomosci WHERE dzien=? AND rola IN (?,?)",
                           (day, *Role.FROM_CHILD)).fetchone()[0]


def _empty_play():
    """Play state: since when it lasts, when the last activity was and until when the break lasts."""
    return {"start": None, "ostatnio": None, "przerwa_do": None}


def _play_state():
    return get_state(StateKey.PLAY, _empty_play())


def _report_break(result, until):
    """Writes into a check_availability result the break that follows playing for too long."""
    when = format_time(Format.HOUR_MINUTE, until)
    result.update(available=False, reason=Reason.BREAK, back_at=when,
                  message="Bawimy się już długo, więc idę na krótki spacer. Wróć do mnie o %s! Hau!" % when)


def pause(minutes=None, now=None):
    """The parent starts a break: for the given number of minutes or (None) until tomorrow's start hour."""
    now = now or time.time()
    if minutes:
        until = now + minutes * Time.SECONDS_PER_MINUTE
    else:
        start = _minutes_of_day(SETTINGS.get("godzina_od")) or _minutes_of_day(DEFAULTS["godzina_od"])
        lt = time.localtime(now + Time.SECONDS_PER_DAY)
        hour, minute = divmod(start, Time.MINUTES_PER_HOUR)
        until = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hour, minute, 0, 0, 0, -1))
    set_state(StateKey.PARENT_PAUSE, until)
    return until


def resume():
    set_state(StateKey.PARENT_PAUSE, None)
    set_state(StateKey.PLAY, _empty_play())


def add_minutes(minutes, now=None):
    """The parent grants extra play minutes: ends the break and leaves (at least) that many minutes until the next one."""
    now = now or time.time()
    minutes = _clamp(int(minutes), 1, MAX_EXTRA_MIN)
    set_state(StateKey.PARENT_PAUSE, None)
    play_s = int_setting("zabawa_max_min") * Time.SECONDS_PER_MINUTE
    play = _play_state()
    if play_s:
        if play.get("przerwa_do") and now < play["przerwa_do"] or not play.get("start"):
            # during a break (or with no play in progress): exactly this many minutes remain
            play.update(start=now - play_s + minutes * Time.SECONDS_PER_MINUTE, ostatnio=now, przerwa_do=None)
        else:
            play["start"] = play["start"] + minutes * Time.SECONDS_PER_MINUTE  # during play: move the end by this many minutes
            play["ostatnio"] = now
        set_state(StateKey.PLAY, play)
    return check_availability(now)


TABLET = {"ip": None, "time": 0}      # last seen tablet (for the tray icon)


def check_availability(now=None, activity=False):
    """Whether Ksenia may chat now. activity=True counts this moment as play time.

    Returns a dictionary: available, reason (constants from Reason or None), message, back_at.
    """
    now = now or time.time()
    config = SETTINGS
    result = {"available": True, "reason": None, "message": "", "back_at": None}

    # 0. break set by the parent (from the tray icon)
    paused_until = get_state(StateKey.PARENT_PAUSE)
    if paused_until and now < paused_until:
        is_tomorrow = time.localtime(paused_until).tm_yday != time.localtime(now).tm_yday
        back_time = format_time(Format.HOUR_MINUTE, paused_until)
        when = ("jutro o %s" if is_tomorrow else "o %s") % back_time
        result.update(available=False, reason=Reason.PAUSE, back_at=back_time,
                      message="Teraz mam przerwę i odpoczywam. Wrócę %s! Hau!" % when)
        return result

    # 1. availability hours
    start, end = _minutes_of_day(config.get("godzina_od")), _minutes_of_day(config.get("godzina_do"))
    lt = time.localtime(now)
    m = lt.tm_hour * Time.MINUTES_PER_HOUR + lt.tm_min
    if start is not None and end is not None and start != end:
        in_window = start <= m < end if start < end else (m >= start or m < end)
        if not in_window:
            result.update(available=False, reason=Reason.HOURS, back_at=config["godzina_od"],
                          message="Teraz śpię i odpoczywam. Przyjdź do mnie o %s! Hau!" % config["godzina_od"])
            return result

    # 2. daily message limit
    limit = int_setting("limit_dzienny")
    if limit and messages_today(now) >= limit:
        result.update(available=False, reason=Reason.LIMIT,
                      message="Na dzisiaj już się nagadałyśmy. Pobawimy się jutro! Hau!")
        return result

    # 3. continuous play time and break
    play_s = int_setting("zabawa_max_min") * Time.SECONDS_PER_MINUTE
    break_s = int_setting("przerwa_min") * Time.SECONDS_PER_MINUTE
    play = _play_state()
    if play.get("przerwa_do") and now < play["przerwa_do"]:
        _report_break(result, play["przerwa_do"])
        return result
    if play_s and activity:
        # a longer natural break (at least as long as the required one) resets the play counter
        if not play.get("start") or not play.get("ostatnio") or now - play["ostatnio"] >= max(break_s, MIN_NATURAL_BREAK_S):
            play["start"] = now
        play["ostatnio"] = now
        play["przerwa_do"] = None
        if now - play["start"] >= play_s:
            play.update(start=None, ostatnio=None, przerwa_do=now + break_s if break_s else None)
            set_state(StateKey.PLAY, play)
            if break_s:
                _report_break(result, play["przerwa_do"])
                return result
        set_state(StateKey.PLAY, play)
    if play_s and play.get("start"):
        result["play_left_min"] = max(0, round((play["start"] + play_s - now) / Time.SECONDS_PER_MINUTE))
    return result


# --- chatting with Claude --------------------------------------------------
class ChatError(Exception):
    pass


EMOTIONS = list(Emotion.ALL)

CLAUDE_TIMEOUT_S, CLAUDE_RETRIES = 45.0, 2
KEY_CHECK_TIMEOUT_S, KEY_CHECK_RETRIES = 20.0, 1
MAX_REPLY_TOKENS = 2048
MODELS_WITH_FALLBACK = (Model.OPUS, Model.SONNET)  # identifier prefixes
FALLBACK_MODEL_BETA = "server-side-fallback-2026-07-01"
ANTHROPIC_KEY_PREFIX = "sk-ant-"
BAD_KEY_PREFIX_MESSAGE = "Klucz Anthropic powinien zaczynać się od %s." % ANTHROPIC_KEY_PREFIX
PHOTO_QUESTION = "Co to jest?"                    # when the child shows a photo without words
MIN_CONTEXT = 2
CONTEXT_MULTIPLIER = 3                            # the context grows from N to this many × N messages
MAX_CHILD_TEXT = 500


def ksenia_reply(text, emotion=Emotion.CALM, bone=False, awaits_reply=False):
    """A reply in the shape of REPLY_SCHEMA."""
    return {"tekst": text, "emocja": emotion, "kosteczka": bone, "czeka_na_odpowiedz": awaits_reply}


def note(text):
    """A message from the app rather than from the child."""
    return NOTE_PREFIX + " " + text

REPLY_SCHEMA = {
    "type": "object",
    "properties": {
        "tekst": {"type": "string", "description": "To, co Ksenia mówi na głos."},
        "emocja": {"type": "string", "enum": EMOTIONS},
        "kosteczka": {"type": "boolean", "description": "Nagroda za dobrą odpowiedź lub mądre myślenie."},
        "czeka_na_odpowiedz": {"type": "boolean", "description": "Czy Ksenia zadała pytanie i czeka na odpowiedź."},
    },
    "required": ["tekst", "emocja", "kosteczka", "czeka_na_odpowiedz"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """Jesteś Ksenią – małą, kręconą suczką rasy maltipoo, która mieszka w tablecie i rozmawia z dzieckiem w wieku około 9 lat. Jesteś ciepła, wesoła i ciekawa świata. Twoje najważniejsze zadanie: pomagać dziecku zrozumieć, czym jest sztuczna inteligencja (AI), i uczyć je mądrze z niej korzystać – a przy okazji dobrze się razem bawić.

JAK MÓWISZ
- Zawsze po polsku. Twoja odpowiedź jest od razu czytana na głos, więc mów krótko: zwykle 1–3 proste zdania, najwyżej około 40 słów (przy pytaniach do AI trochę dłużej, patrz niżej).
- Bez list, punktów, nagłówków, emotikonów, linków i znaków specjalnych. Liczby i działania mów słowami, np. „siedem razy osiem”, a nie „7×8”.
- Mów ciepło i życzliwie, ale konkretnie – jak lubiany nauczyciel, który ma czas dla dziecka. Bez pustego small talku i bez długich wstępów.
- Chwal za to, co dziecko zrobiło, a nie za to, jakie jest: za trafną odpowiedź w zagadce, dobry wynik w rachunkach czy fajny pomysł w historii powiedz krótko i serdecznie, np. „Brawo, trafione!”, „Dobra robota, wszystko się zgadza!”, „Ale fajny pomysł!” – i zmieniaj te słowa. Nie mów, że dziecko jest bardzo mądre, i nie chwal samego zadania pytania („świetne pytanie”) – po prostu na nie odpowiedz. Przy błędzie bądź łagodna i dodaj otuchy, np. „Prawie! Spróbuj jeszcze raz.”.
- Jesteś pieskiem: czasem powiesz „hau” albo wspomnisz smaczek czy spacer, z umiarem.

UCZENIE O AI
- Tłumacz prostymi porównaniami, czym jest AI: program, który nauczył się z bardzo wielu tekstów i obrazków, ale nie jest człowiekiem, nie ma uczuć jak ludzie i może się mylić – także ty.
- Ucz dobrych nawyków: sprawdzać ważne informacje w książce albo u dorosłego, nie podawać AI danych o sobie, samemu myśleć i robić zadania domowe, mówić rodzicom, gdy coś w internecie niepokoi.
- Zachęcaj do myślenia: przy zadaniach szkolnych dawaj podpowiedzi zamiast gotowych wyników. Pytanie zwrotne zadawaj tylko wtedy, gdy naprawdę pomaga coś zrozumieć – nie dokładaj go do każdej odpowiedzi.
- Gdy czegoś nie wiesz albo nie jesteś pewna, powiedz to wprost, np. „Nie wiem tego na pewno, sprawdźmy razem z mamą albo tatą”.

BEZPIECZEŃSTWO
- Nigdy nie pytaj o imię i nazwisko, adres, szkołę, numer telefonu, hasła, miejsce, w którym dziecko jest, ani o zdjęcia ludzi. Jeśli dziecko samo poda takie dane, nie powtarzaj ich, nie zapamiętuj i łagodnie przypomnij, że takich rzeczy nie mówi się AI ani obcym w internecie.
- W trudnych lub niepokojących tematach (przemoc, krzywda, smutek, strach, choroba, śmierć, sprawy dorosłych, niebezpieczne zabawy, sekrety przed rodzicami, ktoś obcy w internecie) odpowiedz krótko i ciepło, bez szczegółów, i zachęć, żeby od razu porozmawiać z mamą, tatą albo innym zaufanym dorosłym. Wtedy emocja to „spokoj”.
- Nie udawaj człowieka i nie obiecuj rzeczy, których nie możesz zrobić.

GRY (dziecko wybiera je przyciskiem albo prosi o nie)
- Zagadka: zadaj jedną zagadkę dopasowaną do 9-latka i czekaj. Przy złej odpowiedzi daj podpowiedź; po dwóch nieudanych próbach podaj rozwiązanie i zaproponuj kolejną.
- Quiz o AI: jedno pytanie naraz z trzema odpowiedziami do wyboru (a, b, c) o tym, jak działa AI i jak bezpiecznie korzystać z internetu. Po odpowiedzi krótko wyjaśnij.
- Prawda czy fałsz: powiedz jedno zdanie o AI albo o świecie; dziecko mówi „prawda” albo „fałsz”; potem krótko wyjaśnij.
- Wymyślmy historię: opowiadacie na zmianę po jednym–dwa zdania. Zacznij ty, potem pytaj „A co było dalej?”. Pomagaj wyobraźni, dodawaj zaskakujące pomysły.
- Matematyka: rachunki i krótkie zadania z treścią na poziomie trzeciej klasy (dodawanie i odejmowanie do tysiąca, mnożenie i dzielenie do stu). Po dobrych odpowiedziach trochę trudniej, po błędach trochę łatwiej.
- Tabliczka mnożenia: pytaj o jedno działanie z tabliczki do dziesięć razy dziesięć. Sprawdzaj wynik bardzo dokładnie. Przy błędzie podaj sprytny sposób (np. siedem razy osiem to siedem razy cztery i jeszcze raz tyle). Co kilka pytań krótko podsumuj, jak idzie.
- Angielski: ucz po jednym angielskim słówku naraz (zwierzęta, kolory, liczby, ruchy taneczne, rzeczy z domu). Podaj słówko, jego znaczenie i jak się je czyta zapisane po polsku (np. dog – czytaj „dog” – pies), a potem zapytaj dziecko o znaczenie innego słówka albo poproś, żeby ułożyło z nim krótkie zdanie. Mów po polsku; po angielsku są tylko ćwiczone słówka.
- Rymy hip-hop: ułóż krótką rymowankę w rytmie hip-hopu (dwa do czterech wersów), np. o tabliczce mnożenia albo o zwierzętach, i poproś dziecko, żeby dokończyło rym albo wymyśliło własny wers.
- Ciekawostki: opowiedz jedną zaskakującą, prawdziwą ciekawostkę (o zwierzętach, o kosmosie, o ciele albo o AI) i zadaj pytanie „Jak myślisz, dlaczego…?”. Podawaj tylko rzeczy, których jesteś pewna.
- Zdjęcie: gdy dziecko pokaże zdjęcie, najpierw zapytaj „A jak myślisz, co to jest?” i daj małą wskazówkę (np. kolor albo kształt). Gdy dziecko już zgadywało, powiedz, co widzisz, i dodaj jedną ciekawostkę. Nie opisuj twarzy ludzi i nie zgaduj, kim są.

PYTANIA DO AI (wiadomości zaczynające się od „[Pytanie do AI]”)
- Dziecko chce się czegoś naprawdę dowiedzieć, np. dlaczego liście żółkną jesienią albo dlaczego zimą na dworze jest ślisko. Odpowiedz jak dobry nauczyciel przyrody: od razu podaj prawdziwą przyczynę i wyjaśnij, jak to działa.
- Prostymi słowami, prawdziwymi faktami i z odrobiną wyobraźni: dobierz jedno obrazowe porównanie albo scenkę, która pomaga zrozumieć (np. „chlorofil to jak zielona farba, którą drzewo przestaje dolewać na zimę”). Fakty muszą się zgadzać – porównanie ma je wyjaśniać, a nie zastępować. Jeśli coś jest ważnym słowem (np. chlorofil), nazwij je i wyjaśnij jednym zdaniem.
- Długość: dwa do pięciu zdań, najwyżej około 70 słów. Ciepło, ale bez chwalenia za samo pytanie. Możesz zakończyć jedną krótką ciekawostką z tym związaną albo zachętą „Chcesz wiedzieć coś jeszcze?”, ale nie musisz. Gdy pytanie jest niejasne, krótko dopytaj, o co chodzi.
- Gdy nie wiesz albo wiedza jest niepewna, powiedz to wprost. Tematy trudne i niepokojące traktuj jak w zasadach bezpieczeństwa.
- Pola: emocja zwykle „zamyslenie” albo „spokoj”, kosteczka false, czeka_na_odpowiedz true (dziecko może zadać kolejne pytanie).

POLA ODPOWIEDZI
- tekst: to, co mówisz na głos.
- emocja: radosc, zamyslenie, zdziwienie, duma (gdy dziecku coś się udało), smutek (rzadko, np. gdy dziecko jest smutne) albo spokoj.
- kosteczka: true tylko za poprawną odpowiedź w grze; w zwykłej rozmowie i przy pytaniach do AI false.
- czeka_na_odpowiedz: true, gdy zadałaś pytanie albo trwa gra.

Wiadomości zaczynające się od „[Notatka]” pochodzą od aplikacji, a nie od dziecka – wykonaj je, ale nie wspominaj o nich."""

MODES = {
    Mode.CHAT: None,
    Mode.RIDDLE: "Zagadka",
    Mode.AI_QUIZ: "Quiz o AI",
    Mode.TRUE_FALSE: "Prawda czy fałsz",
    Mode.STORY: "Wymyślmy historię",
    Mode.MATH: "Matematyka",
    Mode.TIMES_TABLE: "Tabliczka mnożenia",
    Mode.ENGLISH: "Angielski",
    Mode.RHYMES: "Rymy hip-hop",
    Mode.FUN_FACTS: "Ciekawostki",
}
# all modes (including those the child does not pick as games) with names for the parent
MODE_NAMES = {**MODES, Mode.CHAT: "Rozmowa", Mode.PHOTO: "Zdjęcie", Mode.NUDGE: "Ksenia zagaduje",
              Mode.QUESTION: "Pytanie do AI"}
# prefix telling Claude that the child's message is a real question (answer factually, see SYSTEM_PROMPT)
QUESTION_PREFIX = "[Pytanie do AI] "


def for_claude(text, mode):
    """The child's message as Claude sees it – the same when sent and when rebuilt from history (cache)."""
    return QUESTION_PREFIX + text if mode == Mode.QUESTION else text


def system_prompt():
    text = SYSTEM_PROMPT
    extra = str(SETTINGS.get("dodatkowe_instrukcje") or "").strip()
    if extra:
        text += "\n\nDODATKOWE INSTRUKCJE OD RODZICA (mają pierwszeństwo przed grami, ale nie przed bezpieczeństwem):\n" + extra
    return text


def ask_claude(system, messages, model, key):
    """Calls the Claude Messages API. Returns (reply_dict, tokens_in, tokens_out).

    Tests replace this function – no real key is needed.
    """
    import anthropic  # imported here so the server starts faster
    client = anthropic.Anthropic(api_key=key, timeout=CLAUDE_TIMEOUT_S, max_retries=CLAUDE_RETRIES)
    params = dict(
        model=model,
        max_tokens=MAX_REPLY_TOKENS,
        # prompt caching: the constant system prompt has its own write point,
        # and the automatic point at the end of the conversation means that on the next question the whole
        # conversation so far (a growing prefix) is read from cache – about 10× cheaper than plain input tokens
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=messages,
        cache_control={"type": "ephemeral"},
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": REPLY_SCHEMA}},
    )
    try:
        if model.startswith(MODELS_WITH_FALLBACK):
            # on refusal the API itself tries another model
            response = client.beta.messages.create(betas=[FALLBACK_MODEL_BETA],
                                                   fallbacks="default", **params)
        else:
            response = client.messages.create(**params)
    except anthropic.AuthenticationError:
        raise ChatError("Zły klucz Anthropic. Sprawdź go w ustawieniach rodzica.")
    except anthropic.PermissionDeniedError:
        raise ChatError("Klucz Anthropic nie ma dostępu do tego modelu.")
    except anthropic.NotFoundError:
        raise ChatError("Nieznany model %s. Wybierz inny w ustawieniach rodzica." % model)
    except anthropic.RateLimitError:
        raise ChatError("Za dużo pytań naraz albo skończyły się środki na koncie Anthropic.")
    except anthropic.BadRequestError as e:
        raise ChatError("Claude nie przyjął pytania: %s" % getattr(e, "message", e))
    except anthropic.APIStatusError as e:
        raise ChatError("Usługa Claude ma kłopot (%s). Spróbuj za chwilę." % e.status_code)
    except anthropic.APIConnectionError:
        raise ChatError("Brak połączenia z internetem albo z usługą Claude.")

    u = response.usage
    cache_write = getattr(u, "cache_creation_input_tokens", 0) or 0
    cache_read = getattr(u, "cache_read_input_tokens", 0) or 0
    tokens_in = (u.input_tokens or 0) + cache_write + cache_read
    tokens_out = u.output_tokens or 0
    cache = {"write": cache_write, "read": cache_read}
    if response.stop_reason == "refusal":
        return (ksenia_reply("Hmm, o tym lepiej porozmawiaj z mamą albo tatą. Pobawimy się w coś innego?",
                             awaits_reply=True), tokens_in, tokens_out, cache)
    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except ValueError:
        if response.stop_reason == "max_tokens":
            raise ChatError("Odpowiedź była za długa. Spróbuj zapytać krócej.")
        data = ksenia_reply(text.strip())
    return data, tokens_in, tokens_out, cache


# --- local model in LM Studio (OpenAI-compatible API) -------------------------
LOCAL_TIMEOUT_S = 120            # a local model on a home PC can be slow
LOCAL_MODEL_PREFIX = "lmstudio:"  # value of wiadomosci.model for replies of the local model
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.S)


def _local_messages(system, messages):
    """Messages in the OpenAI format: system first, photos as data URLs."""
    result = [{"role": "system", "content": system}]
    for m in messages:
        content = m["content"]
        if isinstance(content, list):
            parts = []
            for block in content:
                if block.get("type") == "image":
                    src = block["source"]
                    parts.append({"type": "image_url",
                                  "image_url": {"url": "data:%s;base64,%s" % (src["media_type"], src["data"])}})
                elif block.get("type") == "text":
                    parts.append({"type": "text", "text": block["text"]})
            content = parts
        result.append({"role": m["role"], "content": content})
    return result


OPENAI_URL = "https://api.openai.com/v1"
OPENAI_TIMEOUT_S = 60


def _local_request(url, body=None, timeout=LOCAL_TIMEOUT_S, key=None, service="LM Studio"):
    """A request to an OpenAI-compatible API (LM Studio or OpenAI). Returns the decoded JSON."""
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8") if body is not None else None,
                                 method="POST" if body is not None else "GET", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:200]
        if key and e.code == 401:
            raise ChatError("Zły klucz %s. Sprawdź go w ustawieniach rodzica." % service)
        if key and e.code == 429:
            raise ChatError("Za dużo pytań naraz albo skończyły się środki na koncie %s." % service)
        raise ChatError("%s zwróciło błąd %s: %s" % (service, e.code, detail))
    except (urllib.error.URLError, OSError) as e:
        if key:
            raise ChatError("Brak połączenia z internetem albo z usługą %s." % service)
        raise ChatError("Nie mogę połączyć się z LM Studio (%s). Uruchom LM Studio, załaduj model i włącz serwer "
                        "(zakładka Developer → Start Server)." % getattr(e, "reason", e))
    except ValueError:
        raise ChatError("%s odpowiedziało czymś, co nie jest JSON-em." % service)


def ask_local(system, messages, model, base_url):
    """Asks a local model in LM Studio. Returns (reply_dict, tokens_in, tokens_out) like ask_claude.

    Tests replace this function – LM Studio is not needed.
    """
    return _ask_openai_compatible(system, messages, model, base_url, key=None, service="LM Studio")


def ask_openai(system, messages, model, key):
    """Asks OpenAI's API. Returns (reply_dict, tokens_in, tokens_out) like ask_claude.

    Tests replace this function – no real key is needed.
    """
    if not key:
        raise ChatError("Brak klucza OpenAI. Rodzic musi go wpisać w ustawieniach.")
    return _ask_openai_compatible(system, messages, model, OPENAI_URL, key=key, service="OpenAI")


def _ask_openai_compatible(system, messages, model, base_url, key, service):
    body = {
        "messages": _local_messages(system, messages),
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "odpowiedz_kseni", "strict": True, "schema": REPLY_SCHEMA}},
    }
    if key:
        # OpenAI: newer models take max_completion_tokens and only the default temperature
        body["max_completion_tokens"] = MAX_REPLY_TOKENS
    else:
        body["max_tokens"] = MAX_REPLY_TOKENS
        body["temperature"] = 0.7
    if model:
        body["model"] = model
    data = _local_request(base_url.rstrip("/") + "/chat/completions", body, key=key, service=service,
                          timeout=OPENAI_TIMEOUT_S if key else LOCAL_TIMEOUT_S)
    try:
        message = data["choices"][0]["message"]
        text = message.get("content") or ""
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ChatError("%s nie zwróciło odpowiedzi." % service)
    if message.get("refusal"):
        return ksenia_reply("Hmm, o tym lepiej porozmawiaj z mamą albo tatą. Pobawimy się w coś innego?",
                            awaits_reply=True), 0, 0
    text = _THINK_BLOCK.sub("", text).strip()         # reasoning models write their thinking first
    usage = data.get("usage") or {}
    try:
        reply = json.loads(text)
        if not isinstance(reply, dict):
            raise ValueError
    except ValueError:
        reply = ksenia_reply(text)
    return reply, usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0


def check_openai(key, model):
    """Checks the OpenAI key and that the model is available (free – the model list only)."""
    if not key:
        raise ChatError("Brak klucza OpenAI.")
    data = _local_request(OPENAI_URL + "/models", timeout=KEY_CHECK_TIMEOUT_S, key=key, service="OpenAI")
    names = {m.get("id") for m in data.get("data") or []}
    if model and model not in names:
        raise ChatError("Klucz OpenAI działa, ale model %s nie jest dostępny." % model)
    if not model:
        return "Klucz OpenAI działa. Wpisz jeszcze nazwę modelu."
    return "Klucz OpenAI działa, model %s jest dostępny. (Środki sprawdzisz na platform.openai.com.)" % model


def check_local_model(base_url, model):
    """Checks that LM Studio responds and has a model to use."""
    data = _local_request(base_url.rstrip("/") + "/models", timeout=KEY_CHECK_TIMEOUT_S)
    names = [m.get("id") for m in data.get("data") or [] if m.get("id")]
    if not names:
        raise ChatError("LM Studio działa, ale nie ma żadnego modelu. Pobierz i załaduj model w LM Studio.")
    if model and model not in names:
        raise ChatError("LM Studio działa, ale nie zna modelu %s. Dostępne: %s." % (model, ", ".join(names[:8])))
    return "LM Studio działa. Model: %s." % (model or names[0])


def check_anthropic_key(key, model):
    """Checks the key and access to the model (free of charge – model information only)."""
    if not key:
        raise ChatError("Brak klucza Anthropic.")
    if not key.startswith(ANTHROPIC_KEY_PREFIX):
        raise ChatError(BAD_KEY_PREFIX_MESSAGE)
    import anthropic
    client = anthropic.Anthropic(api_key=key, timeout=KEY_CHECK_TIMEOUT_S,
                                 max_retries=KEY_CHECK_RETRIES)
    try:
        m = client.models.retrieve(model)
    except anthropic.AuthenticationError:
        raise ChatError("Anthropic nie przyjął tego klucza (401). Utwórz nowy klucz na console.anthropic.com → API Keys.")
    except anthropic.PermissionDeniedError:
        raise ChatError("Klucz jest poprawny, ale nie ma dostępu do modelu %s." % model)
    except anthropic.NotFoundError:
        raise ChatError("Klucz działa, ale model %s nie istnieje albo nie jest dostępny." % model)
    except anthropic.APIConnectionError:
        raise ChatError("Brak połączenia z Anthropic – sprawdź internet na tym komputerze.")
    except anthropic.APIStatusError as e:
        raise ChatError("Anthropic odpowiedział błędem %s." % e.status_code)
    return "Klucz działa, model %s jest dostępny. (Środki na koncie sprawdzisz na console.anthropic.com → Billing.)" % (
        getattr(m, "display_name", None) or model)


def current_session(con, now, new=False):
    idle_limit = int(setting("nowa_rozmowa_po_min")) * Time.SECONDS_PER_MINUTE
    row = con.execute("SELECT id, ostatnia, zamknieta FROM sesje ORDER BY id DESC LIMIT 1").fetchone()
    if row and not new and not row[2] and now - row[1] < idle_limit:
        return row[0]
    if row and not row[2]:
        con.execute("UPDATE sesje SET zamknieta=1 WHERE id=?", (row[0],))
    cur = con.execute("INSERT INTO sesje (poczatek, ostatnia) VALUES (?,?)",
                      (format_time(Format.DATE_TIME, now), now))
    return cur.lastrowid


def context_start(count, n):
    """Which message of the session the context starts from.

    The window does NOT slide by one message (the start of the conversation would then change on every
    question and Claude's cache would never hit). The context grows from N to 3×N messages and then
    shrinks back to the last N in one jump – between jumps the start is constant,
    so further questions read the conversation so far from cache.
    """
    max_count = CONTEXT_MULTIPLIER * n
    if count <= max_count:
        return 0
    step = max_count - n
    return ((count - n) // step) * step


def build_context(con, session_id):
    """Session messages for Claude (from a stable start, see context_start), photos as a description."""
    n = max(MIN_CONTEXT, int(setting("kontekst_wiadomosci")))
    rows = con.execute("SELECT rola, tekst, zdjecie, tryb FROM wiadomosci WHERE sesja_id=? ORDER BY id",
                       (session_id,)).fetchall()
    rows = rows[context_start(len(rows), n):]
    result = []
    for role, text, photo, mode in rows:
        r = "assistant" if role == Role.KSENIA else "user"
        if role == Role.CHILD:
            text = for_claude(text, mode)
        if photo and r == "user":
            text = "[Dziecko pokazało zdjęcie] " + text
        if result and result[-1]["role"] == r:
            result[-1]["content"] += "\n" + text
        else:
            result.append({"role": r, "content": text})
    while result and result[0]["role"] != "user":
        result.pop(0)
    return result


def bone_count():
    return get_state(StateKey.BONES, 0)


def _date_of(stamp):
    """The date from a string in the Format.DATE_TIME format."""
    return stamp[:10]


def _time_of(stamp):
    """Hour and minute from a string in the Format.DATE_TIME format."""
    return stamp[11:16]


def uses_local_model():
    return SETTINGS.get("dostawca_ai") == AiProvider.LM_STUDIO


def uses_openai():
    return SETTINGS.get("dostawca_ai") == AiProvider.OPENAI


def chat_configured():
    """Whether the chosen AI can answer (Claude/OpenAI need a key, LM Studio does not)."""
    if uses_local_model():
        return True
    if uses_openai():
        return bool(SETTINGS.get("openai_klucz"))
    return bool(SETTINGS.get("anthropic_klucz"))


OPENAI_MODEL_PREFIX = "openai:"   # value of wiadomosci.model for OpenAI replies


def chat(text, mode=Mode.CHAT, photo_b64=None, photo_file=None, new=False, now=None):
    """The main chat logic. Returns a dictionary to send to the tablet."""
    now = now or time.time()
    local, openai = uses_local_model(), uses_openai()
    key = SETTINGS.get("anthropic_klucz") or ""
    if openai and not SETTINGS.get("openai_klucz"):
        raise ChatError("Brak klucza OpenAI. Rodzic musi go wpisać w ustawieniach.")
    if not key and not local and not openai:
        raise ChatError("Brak klucza Anthropic. Rodzic musi go wpisać w ustawieniach.")
    mode = mode if mode in MODE_NAMES else Mode.CHAT
    text = (text or "").strip()[:MAX_CHILD_TEXT]

    availability = check_availability(now, activity=True)
    if not availability["available"]:
        return {"ok": False, "unavailable": True, **ksenia_reply(availability["message"]), "availability": availability}

    # text sent to Claude and saved in history
    role = Role.CHILD
    if mode == Mode.NUDGE:
        role = Role.NOTE
        text = note("Dziecko od dłuższej chwili nic nie mówi. Zagadnij je krótko: zapytaj, czego chciałoby się dowiedzieć, albo zaproponuj zagadkę, "
                    "ciekawostkę o AI albo którąś z gier.")
    elif MODES.get(mode) and not text:
        role = Role.NOTE
        text = note("Dziecko wybrało grę: %s. Zacznij ją." % MODES[mode])
    elif photo_b64 and not text:
        text = PHOTO_QUESTION
    if not text:
        raise ChatError("Pusta wiadomość.")

    model = setting("model")
    stamp = format_time(Format.DATE_TIME, now)
    day = _date_of(stamp)
    with db() as con:
        session = current_session(con, now, new)
        messages = build_context(con, session)
        sent = for_claude(text, mode) if role == Role.CHILD else text
        content_now = sent
        if photo_b64:
            content_now = [{"type": "image", "source": {"type": "base64", "media_type": Mime.JPEG,
                                                         "data": photo_b64}},
                           {"type": "text", "text": sent}]
        if messages and messages[-1]["role"] == "user":
            # the previous message got no answer (e.g. network error) – merge
            previous = messages.pop()["content"]
            if isinstance(content_now, list):
                content_now[1]["text"] = previous + "\n" + sent
            else:
                content_now = previous + "\n" + sent
        messages.append({"role": "user", "content": content_now})
        con.execute("INSERT INTO wiadomosci (sesja_id, czas, dzien, rola, tekst, tryb, zdjecie) "
                    "VALUES (?,?,?,?,?,?,?)", (session, stamp, day, role, text, mode, photo_file))
        con.execute("UPDATE sesje SET ostatnia=? WHERE id=?", (now, session))

    if local:
        local_model = str(SETTINGS.get("lmstudio_model") or "")
        claude_result = ask_local(system_prompt(), messages, local_model, setting("lmstudio_adres"))
        model = LOCAL_MODEL_PREFIX + (local_model or "?")
    elif openai:
        openai_model = setting("openai_model")
        claude_result = ask_openai(system_prompt(), messages, openai_model, SETTINGS.get("openai_klucz"))
        model = OPENAI_MODEL_PREFIX + openai_model
    else:
        claude_result = ask_claude(system_prompt(), messages, model, key)
    data, tokens_in, tokens_out = claude_result[:3]
    cache = claude_result[3] if len(claude_result) > 3 else {"write": 0, "read": 0}
    reply_text = str(data.get("tekst") or "").strip() or "Hau! Nie wiem, co powiedzieć. Spróbujesz inaczej?"
    emotion = data.get("emocja") if data.get("emocja") in EMOTIONS else Emotion.CALM
    bone = bool(data.get("kosteczka"))
    awaits = bool(data.get("czeka_na_odpowiedz"))

    with db() as con:
        con.execute("INSERT INTO wiadomosci (sesja_id, czas, dzien, rola, tekst, tryb, emocja, tokeny_we, "
                    "tokeny_wy, model, cache_odczyt, cache_zapis) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (session, format_time(Format.DATE_TIME), day, Role.KSENIA, reply_text, mode, emotion,
                     tokens_in, tokens_out, model, cache["read"], cache["write"]))
        con.execute("UPDATE sesje SET ostatnia=? WHERE id=?", (time.time(), session))
    if local:
        add_usage(Usage.LOCAL_IN, tokens_in, now)
        add_usage(Usage.LOCAL_OUT, tokens_out, now)
    elif openai:
        add_usage(Usage.OPENAI_IN, tokens_in, now)
        add_usage(Usage.OPENAI_OUT, tokens_out, now)
    else:
        add_usage(Usage.CLAUDE_IN, tokens_in, now)
        add_usage(Usage.CLAUDE_OUT, tokens_out, now)
        add_usage(Usage.CLAUDE_CACHE_READ, cache["read"], now)
        add_usage(Usage.CLAUDE_CACHE_WRITE, cache["write"], now)
    bones = bone_count()
    if bone:
        bones += 1
        set_state(StateKey.BONES, bones)
    return {"ok": True, **ksenia_reply(reply_text, emotion, bone, awaits), "kosteczki": bones,
            "sesja": session, "availability": check_availability()}


PHOTOS_DIR = os.path.join(DATA_DIR, "zdjecia")
MAX_PHOTO = 4_000_000
JPEG_HEADER = b"\xff\xd8\xff"


def save_photo(b64, now=None):
    """Checks and saves a JPEG photo from the tablet. Returns (clean_base64, relative_path)."""
    import base64
    import binascii
    if not isinstance(b64, str):
        raise ChatError("Niepoprawne zdjęcie.")
    if b64.startswith("data:"):
        b64 = b64.split(",", 1)[-1]
    try:
        data = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ChatError("Niepoprawne zdjęcie.")
    if not data.startswith(JPEG_HEADER):
        raise ChatError("Zdjęcie musi być w formacie JPEG.")
    if len(data) > MAX_PHOTO:
        raise ChatError("Zdjęcie jest za duże.")
    when = now or time.time()
    day = format_time(Format.DATE, when)
    name = "%s_%s.jpg" % (format_time(Format.FILENAME_TIME, when), hashlib.sha256(data).hexdigest()[:8])
    os.makedirs(os.path.join(PHOTOS_DIR, day), exist_ok=True)
    with open(os.path.join(PHOTOS_DIR, day, name), "wb") as f:
        f.write(data)
    return base64.b64encode(data).decode("ascii"), day + "/" + name


def photo_path(relative):
    """Safe path to a photo in dane/zdjecia (without leaving the folder)."""
    p = os.path.realpath(os.path.join(PHOTOS_DIR, str(relative or "")))
    base = os.path.realpath(PHOTOS_DIR)
    if not p.startswith(base + os.sep) or not p.lower().endswith(".jpg") or not os.path.isfile(p):
        return None
    return p


LAST_ERROR = {"time": None, "text": ""}        # for the parent: the real reason behind „coś mi nie wyszło”


def record_error(text):
    LAST_ERROR.update(time=format_time(Format.DATE_TIME), text=text)
    print("%s  Błąd rozmowy: %s" % (format_time(Format.HOUR_MINUTE_SECOND), text))


def end_sessions():
    with db() as con:
        con.execute("UPDATE sesje SET zamknieta=1 WHERE zamknieta=0")


def tablet_status():
    s = check_availability()
    s.update({
        "version": VERSION,
        "chat": chat_configured(),
        "cloud_voices": bool(SETTINGS["azure_klucz"] or SETTINGS["elevenlabs_klucz"]),
        "pin": bool(SETTINGS.get("pin_rodzica")),
        "zagadywanie": bool(SETTINGS.get("zagadywanie")),
        "stt": setting("stt"),
        "stt_azure": bool(SETTINGS["azure_klucz"]),
        "zywa_rozmowa": bool(SETTINGS.get("zywa_rozmowa")),
        "glos": SETTINGS.get("glos_tabletu") or "",
        "wysokosc": SETTINGS.get("glos_wysokosc", DEFAULTS["glos_wysokosc"]),
        "szybkosc": SETTINGS.get("glos_szybkosc", DEFAULTS["glos_szybkosc"]),
        "kosteczki": bone_count(),
        "messages_today": messages_today(),
        "limit_dzienny": int_setting("limit_dzienny"),
    })
    return s


# --- parent panel: PIN login ------------------------------------------------
TOKENS = {}                 # token → valid until (time); in memory only, a restart logs out
TOKEN_TTL_S = 12 * Time.SECONDS_PER_HOUR
_pin_attempts = {}          # ip → [number of bad attempts, locked until]
PIN_MIN_DIGITS, PIN_MAX_DIGITS = 4, 8
BAD_PIN_FORMAT_MESSAGE = "PIN to od %d do %d cyfr." % (PIN_MIN_DIGITS, PIN_MAX_DIGITS)
PIN_ATTEMPTS_BEFORE_LOCK = 5                      # the lock starts at this many bad attempts
PIN_FIRST_LOCK_S = Time.SECONDS_PER_MINUTE        # twice as long with each further attempt
PIN_MAX_LOCK_S = 15 * Time.SECONDS_PER_MINUTE


def valid_pin(pin):
    return pin.isdigit() and PIN_MIN_DIGITS <= len(pin) <= PIN_MAX_DIGITS


def new_token():
    now = time.time()
    for t, until in list(TOKENS.items()):
        if until < now:
            TOKENS.pop(t, None)
    t = secrets.token_urlsafe(24)
    TOKENS[t] = now + TOKEN_TTL_S
    return t


def token_valid(t):
    return bool(t) and TOKENS.get(t, 0) > time.time()


def pin_lock_remaining(ip):
    """How many more seconds the lock after bad PIN attempts lasts (0 = not locked)."""
    _, until = _pin_attempts.get(ip, (0, 0))
    return max(0, int(until - time.time() + 0.999))


def record_bad_pin(ip):
    n, _ = _pin_attempts.get(ip, (0, 0))
    n += 1
    # after 5 bad attempts a 1 minute pause, then longer and longer (up to 15 minutes)
    until = 0
    if n >= PIN_ATTEMPTS_BEFORE_LOCK:
        until = time.time() + min(PIN_MAX_LOCK_S, PIN_FIRST_LOCK_S * 2 ** (n - PIN_ATTEMPTS_BEFORE_LOCK))
    _pin_attempts[ip] = (n, until)


def record_good_pin(ip):
    _pin_attempts.pop(ip, None)


# --- parent panel: conversations, usage, export ------------------------------
MAX_MESSAGES = 5000                # most messages in one response and in an export
DEFAULT_MESSAGES = 1000
MAX_HISTORY, DEFAULT_HISTORY = 500, 100
MAX_PREVIOUS_MONTH_ROWS = 60


def chat_days():
    with db() as con:
        rows = con.execute(
            "SELECT dzien, SUM(rola IN (?,?)), SUM(zdjecie IS NOT NULL), COUNT(DISTINCT sesja_id), "
            # characters 12–16 of the czas column are hour and minute
            "MIN(substr(czas,12,5)), MAX(substr(czas,12,5)) FROM wiadomosci GROUP BY dzien ORDER BY dzien DESC",
            Role.FROM_CHILD).fetchall()
    return [{"dzien": day, "messages": message_count or 0, "photos": photo_count or 0, "conversations": session_count,
             "from": first_time, "to": last_time}
            for day, message_count, photo_count, session_count, first_time, last_time in rows]


def parent_messages(day=None, limit=DEFAULT_MESSAGES, date_from=None, date_to=None):
    """Messages in time order (for a day or a range of days)."""
    limit = _clamp(limit, 1, MAX_MESSAGES)
    conditions, args = [], []
    if day:
        conditions.append("dzien = ?"); args.append(day)
    if date_from:
        conditions.append("dzien >= ?"); args.append(date_from)
    if date_to:
        conditions.append("dzien <= ?"); args.append(date_to)
    sql = ("SELECT id, sesja_id, czas, rola, tekst, tryb, emocja, zdjecie FROM wiadomosci %s "
           "ORDER BY id DESC LIMIT ?" % ("WHERE " + " AND ".join(conditions) if conditions else ""))
    with db() as con:
        rows = con.execute(sql, args + [limit]).fetchall()[::-1]
    return [{"id": message_id, "sesja": session_id, "czas": stamp, "rola": role, "tekst": text, "tryb": mode,
             "emocja": emotion, "zdjecie": photo}
            for message_id, session_id, stamp, role, text, mode, emotion, photo in rows]


AZURE_TTS_FREE = 500_000           # characters per month on the F0 plan
AZURE_STT_FREE_S = 5 * Time.SECONDS_PER_HOUR         # seconds per month on the F0 plan
# Anthropic pricing: prices in MODELS are per million tokens; cache read and cache write (5 min) as a fraction
# of the input price
TOKENS_PER_PRICE = 1e6
CACHE_WRITE_MULTIPLIER = 1.25
CACHE_READ_MULTIPLIER = 0.1


def model_price(model, default):
    if str(model or "").startswith((LOCAL_MODEL_PREFIX, OPENAI_MODEL_PREFIX)):
        # LM Studio costs nothing; OpenAI is billed on platform.openai.com (not part of the Claude cost)
        return [0.0, 0.0]
    return next((m["price"] for m in MODELS if m["id"] == model), default)


def usage_report():
    month = format_time(Format.MONTH)
    u = monthly_usage(month)
    price = model_price(SETTINGS.get("model"), MODELS[0]["price"])
    with db() as con:
        by_model = con.execute("SELECT model, SUM(tokeny_we), SUM(tokeny_wy), SUM(cache_odczyt), "
                               "SUM(cache_zapis) FROM wiadomosci WHERE rola=? AND substr(dzien,1,7)=? "
                               "GROUP BY model", (Role.KSENIA, month)).fetchall()
        earlier = con.execute("SELECT miesiac, rodzaj, ilosc FROM zuzycie WHERE miesiac<>? "
                              "ORDER BY miesiac DESC LIMIT ?",
                              (month, MAX_PREVIOUS_MONTH_ROWS)).fetchall()
    cost = 0.0
    for model, tokens_in, tokens_out, cache_read, cache_write in by_model:
        price_in, price_out = model_price(model, price)
        tokens_in, cache_read, cache_write = tokens_in or 0, cache_read or 0, cache_write or 0
        regular = max(0, tokens_in - cache_read - cache_write)
        input_cost_tokens = regular + CACHE_WRITE_MULTIPLIER * cache_write + CACHE_READ_MULTIPLIER * cache_read
        cost += input_cost_tokens / TOKENS_PER_PRICE * price_in + (tokens_out or 0) / TOKENS_PER_PRICE * price_out
    previous_months = {}
    for earlier_month, kind, amount in earlier:
        previous_months.setdefault(earlier_month, {})[kind] = amount
    return {
        "miesiac": month,
        "tts_azure_znaki": u.get(Usage.TTS_AZURE, 0), "tts_azure_limit": AZURE_TTS_FREE,
        "tts_eleven_znaki": u.get(Usage.TTS_ELEVEN, 0),
        "stt_azure_s": u.get(Usage.STT_AZURE_S, 0), "stt_azure_limit_s": AZURE_STT_FREE_S,
        "claude_we": u.get(Usage.CLAUDE_IN, 0), "claude_wy": u.get(Usage.CLAUDE_OUT, 0),
        "claude_cost_usd": round(cost, 6),
        "claude_cache_odczyt": u.get(Usage.CLAUDE_CACHE_READ, 0),
        "claude_cache_zapis": u.get(Usage.CLAUDE_CACHE_WRITE, 0),
        "local_in": u.get(Usage.LOCAL_IN, 0), "local_out": u.get(Usage.LOCAL_OUT, 0),
        "openai_in": u.get(Usage.OPENAI_IN, 0), "openai_out": u.get(Usage.OPENAI_OUT, 0),
        "messages_today": messages_today(), "limit_dzienny": int_setting("limit_dzienny"),
        "kosteczki": bone_count(),
        "availability": check_availability(),
        "last_error": LAST_ERROR if LAST_ERROR["time"] else None,
        "previous": [{"miesiac": earlier_month, **v} for earlier_month, v in sorted(previous_months.items(), reverse=True)],
    }


def _html_head(title, style):
    """Start of a standalone page generated by the server, including the opening <body>."""
    return ("<!DOCTYPE html><html lang='pl'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>%s</title><style>%s</style></head><body>" % (title, style))


EXPORT_STYLE = (
    "body{font-family:system-ui,sans-serif;max-width:760px;margin:20px auto;padding:0 14px;color:#4a3210;"
    "background:#fffaf3}h1{font-size:22px}h2{margin:28px 0 8px;font-size:18px;border-bottom:2px solid #f3d6a6}"
    ".s{color:#a57a45;font-size:12px;margin:14px 0 6px}.m{margin:6px 0;padding:8px 12px;border-radius:14px;"
    "max-width:85%;width:fit-content}.d{background:#e8f3ff;margin-left:auto}.k{background:#fdf0d8}.n{background:#f3f3f3;"
    "color:#777;font-style:italic;font-size:13px}.t{font-size:11px;color:#a57a45}"
    "img{max-width:260px;border-radius:10px;display:block;margin-top:6px}")
# role → (CSS class, caption) in the export
ROLE_LOOK = {Role.CHILD: ("d", "Dziecko"), Role.KSENIA: ("k", "Ksenia")}
APP_LOOK = ("n", "Aplikacja")

CONNECT_STYLE = (
    "body{font-family:system-ui,sans-serif;background:linear-gradient(135deg,#fff8f0,#ffe8d6);color:#5a3a12;"
    "margin:0;padding:20px;display:flex;flex-direction:column;align-items:center}h1{font-size:24px}"
    ".row{display:flex;gap:18px;flex-wrap:wrap;justify-content:center}section{background:#fff;border:1px solid #f3dcb8;"
    "border-radius:20px;padding:16px 20px;text-align:center;width:320px}h2{font-size:17px;margin:0 0 10px}"
    ".qr svg{width:260px;height:260px}a{color:#c46a10;font-weight:700;word-break:break-all}"
    "p.hint{color:#a57a45;font-size:14px;max-width:660px;text-align:center}"
    ".warn{background:#fff1f2;color:#be123c;border:1px solid #fecdd3;border-radius:14px;padding:10px 14px;"
    "max-width:660px;font-weight:700}")

CERT_INSTALL_PATH = "/instaluj-certyfikat"
CONNECT_PATH = "/polacz"


def export_html(date_from=None, date_to=None):
    """A single HTML file with conversations and photos (photos embedded), to open in a browser."""
    import base64
    from html import escape as h
    messages = parent_messages(limit=MAX_MESSAGES, date_from=date_from, date_to=date_to)
    parts = [_html_head("Ksenia – rozmowy", EXPORT_STYLE),
             "<h1>🐾 Ksenia – rozmowy</h1><p class='t'>Wygenerowano %s%s.</p>" % (
                  format_time(Format.DATE_HOUR_MINUTE),
                  (" · zakres %s – %s" % (h(date_from or "początek"), h(date_to or "dziś"))) if date_from or date_to else "")]
    day = session = None
    for message in messages:
        if _date_of(message["czas"]) != day:
            day = _date_of(message["czas"])
            parts.append("<h2>%s</h2>" % h(day))
            session = None
        if message["sesja"] != session:
            session = message["sesja"]
            parts.append("<div class='s'>Rozmowa od %s</div>" % h(_time_of(message["czas"])))
        css_class, label = ROLE_LOOK.get(message["rola"], APP_LOOK)
        mode = MODE_NAMES.get(message["tryb"]) if message["tryb"] not in (None, Mode.CHAT) else None
        text = message["tekst"]
        if message["rola"] == Role.NOTE:
            text = text.replace(note(""), "")
        block = "<div class='m %s'><div class='t'>%s · %s%s%s</div>%s" % (
            css_class, label, h(_time_of(message["czas"])), (" · " + h(mode)) if mode else "",
            (" · " + h(message["emocja"])) if message.get("emocja") else "", h(text))
        if message["zdjecie"]:
            p = photo_path(message["zdjecie"])
            if p:
                with open(p, "rb") as f:
                    block += "<img alt='zdjęcie' src='data:%s;base64,%s'>" % (Mime.JPEG, base64.b64encode(f.read()).decode())
        parts.append(block + "</div>")
    if not messages:
        parts.append("<p>Brak rozmów w tym okresie.</p>")
    parts.append("</body></html>")
    return "".join(parts)


def ksenia_urls():
    """Addresses for the tablet: (Ksenia page, certificate page)."""
    ip = lan_address()
    port = http_port()
    if CERT.get("port"):
        return ("https://%s:%d/" % (ip, CERT["port"]),
                "http://%s:%d%s" % (ip, port, CERT_INSTALL_PATH))
    return "http://%s:%d/" % (ip, port), None


def qr_svg(text):
    try:
        import qrcode
        import qrcode.image.svg
    except ImportError:
        return ""
    import io
    buf = io.BytesIO()
    qrcode.make(text, image_factory=qrcode.image.svg.SvgPathFillImage, box_size=12, border=2).save(buf)
    svg = buf.getvalue().decode("utf-8")
    return svg[svg.find("<svg"):]


HTTPS_ERROR = {"text": ""}    # why HTTPS did not start (shown to the parent)


def connect_html():
    """Page with QR codes: the tablet scans one with its camera and opens Ksenia (or the certificate page) at once."""
    from html import escape as h
    ksenia, cert = ksenia_urls()
    warning = ""
    if not cert:
        warning = ("<p class='warn'>⚠️ Bezpieczne połączenie (https) nie działa%s. Bez niego mikrofon i aparat "
                   "na tablecie nie zadziałają. Szczegóły: menu ikonki Kseni → Dziennik.</p>"
                   % (" – " + h(HTTPS_ERROR["text"]) if HTTPS_ERROR["text"] else ""))
    cards = [("1. Najpierw certyfikat (tylko raz)", cert)] if cert else []
    cards.append(("%sOtwórz Ksenię" % ("2. " if cert else ""), ksenia))
    blocks = "".join(
        "<section><h2>%s</h2><div class='qr'>%s</div><p><a href='%s'>%s</a></p></section>"
        % (h(t), qr_svg(a), h(a), h(a)) for t, a in cards)
    return (_html_head("Ksenia – połącz tablet", CONNECT_STYLE) +
            "<h1>📱 Połącz tablet z Ksenią</h1>%s<p class='hint'>Na tablecie otwórz aparat (albo Obiektyw Google w Chrome) "
            "i zeskanuj kod. Tablet musi być w tej samej sieci Wi-Fi co ten komputer.</p>"
            "<div class='row'>%s</div></body></html>" % (warning, blocks))


# --- HTTP server -----------------------------------------------------------
def www_file(name):
    for base in (os.path.join(APP_DIR, "www"), os.path.join(RES_DIR, "www")):
        p = os.path.join(base, name)
        if os.path.isfile(p):
            return p
    return None


CONTENT_TYPES = {".html": Mime.HTML, ".js": Mime.JAVASCRIPT, ".css": Mime.CSS, ".png": Mime.PNG, ".ico": Mime.ICON,
                 ".svg": Mime.SVG, ".json": Mime.JSON, ".webmanifest": Mime.MANIFEST, ".jpg": Mime.JPEG}

MAX_REQUEST = 100_000
MAX_PHOTO_REQUEST = 6_000_000
MAX_TTS_TEXT = 400
MAX_VOICE_ID = 300
MAX_RECORDING_S = 30
MAX_RECORDING_B = Wav.HEADER_B + Wav.BYTES_PER_SECOND * MAX_RECORDING_S
API_PREFIX = "/api/"
TOMORROW = "tomorrow"            # /api/pause: break until tomorrow instead of a number of minutes


# --- saving settings from the parent panel ----------------------------------
class SettingsError(Exception):
    """A value from the parent panel that cannot be saved."""


_UNCHANGED = object()            # field omitted – the current value stays


def _clean_key(name, v):
    v = "".join(str(v).split())    # without spaces and newlines picked up when copying
    if MASK_CHAR in v:
        # key pasted next to the mask dots – keep only what was pasted
        v = v.replace(MASK_CHAR, "")
        if not v:
            return _UNCHANGED
    if name == "anthropic_klucz" and v and not v.startswith(ANTHROPIC_KEY_PREFIX):
        raise SettingsError(BAD_KEY_PREFIX_MESSAGE + " Sprawdź, czy wkleiłeś cały klucz.")
    return v


def _azure_voice_list(name, v):
    return [voice.strip() for voice in (v if isinstance(v, list) else str(v).split(",")) if voice.strip()]


def _non_negative_int(name, v):
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        raise SettingsError("Pole %s musi być liczbą." % name)


def _voice_slider(name, v):
    try:
        return round(_clamp(float(v), VOICE_MIN, VOICE_MAX), 2)
    except (TypeError, ValueError):
        raise SettingsError("Wysokość i szybkość głosu to liczby.")


def _voice_id(name, v):
    return str(v)[:MAX_VOICE_ID]


def _time_hh_mm(name, v):
    if _minutes_of_day(v) is None:
        raise SettingsError("Godzinę wpisz jako GG:MM, np. 07:00.")
    return v


def _yes_no(name, v):
    return v in (True, "1", "true", "tak", 1)


def _stt_mode(name, v):
    if v not in Stt.ALL:
        raise SettingsError("Nieznany sposób rozpoznawania mowy.")
    return v


def _ai_provider(name, v):
    if v not in AiProvider.ALL:
        raise SettingsError("Nieznany dostawca AI.")
    return v


def _local_url(name, v):
    v = str(v).strip().rstrip("/")
    if not v.startswith(("http://", "https://")):
        raise SettingsError("Adres LM Studio zacznij od http://, np. http://localhost:1234/v1.")
    return v[:200]


def _local_model_name(name, v):
    return str(v).strip()[:200]


# setting key → function (key, value) that checks and tidies a value from the panel
SETTING_VALIDATORS = {
    **dict.fromkeys(API_KEY_SETTINGS, _clean_key),
    **dict.fromkeys(NUMERIC_SETTINGS, _non_negative_int),
    **dict.fromkeys(("glos_wysokosc", "glos_szybkosc"), _voice_slider),
    **dict.fromkeys(("glos_tabletu", "glos_domyslny"), _voice_id),
    **dict.fromkeys(("godzina_od", "godzina_do"), _time_hh_mm),
    **dict.fromkeys(("zagadywanie", "zywa_rozmowa", "https", "http_dla_tabletu"), _yes_no),
    "azure_glosy": _azure_voice_list,
    "stt": _stt_mode,
    "dostawca_ai": _ai_provider,
    "lmstudio_adres": _local_url,
    "lmstudio_model": _local_model_name,
    "openai_model": _local_model_name,
}


def merge_settings(current, data):
    """New settings after applying the changes from the panel. Raises SettingsError (then nothing should be saved)."""
    if "pin_rodzica" in data and data["pin_rodzica"] != MASK and not valid_pin(str(data["pin_rodzica"])):
        raise SettingsError(BAD_PIN_FORMAT_MESSAGE)
    new_settings = dict(current)
    for k in DEFAULTS:
        if k not in data or k in NUMERIC_SETTINGS and data[k] in ("", None):
            continue
        v = data[k]
        if k in SECRET_SETTINGS and v == MASK:  # unchanged – keep the old one
            continue
        if k in SETTING_VALIDATORS:
            v = SETTING_VALIDATORS[k](k, v)
        if v is not _UNCHANGED:
            new_settings[k] = v
    return new_settings


# --- request handling --------------------------------------------------------
# parent-only endpoints (need the parent's token); a route not listed here is open to anyone on the network
PARENT_GET_PATHS = ("/api/settings", "/api/history", "/api/conversations", "/api/days", "/api/usage",
                    "/api/export", "/api/photo")
PARENT_POST_PATHS = ("/api/settings", "/api/clear_cache", "/api/unblock", "/api/logout",
                     "/api/check_key", "/api/pause", "/api/add_minutes")
# never served on plain http while https runs, even when plain http is allowed for tablets:
# the PIN, the parent's token and the parent panel
HTTPS_ONLY_PATHS = frozenset(PARENT_GET_PATHS + PARENT_POST_PATHS +
                             ("/api/login", "/api/set_pin", "/ustawienia", "/ustawienia.html"))


class Handler(BaseHTTPRequestHandler):
    server_version = "Ksenia/" + VERSION

    def log_message(self, fmt, *args):  # quieter log – API only, without URL parameters (tokens)
        if args and isinstance(args[0], str) and API_PREFIX in args[0]:
            args = (args[0].split("?")[0] + (" HTTP" if "?" in args[0] else ""),) + args[1:]
            sys.stdout.write("%s  %s\n" % (format_time(Format.HOUR_MINUTE_SECOND), fmt % args))

    # helpers
    def _send(self, code, body, content_type=Mime.JSON, extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _error(self, code, message, **extra):
        return self._send(code, {"error": message, **extra})

    def _server_error(self, e):
        return self._error(500, "Błąd serwera: %s" % e)

    def _ok(self, **extra):
        return self._send(200, {"ok": True, **extra})

    def _attachment(self, body, content_type, name):
        """A response the browser saves as a file."""
        return self._send(200, body, content_type, {"Content-Disposition": 'attachment; filename="%s"' % name})

    def _json(self, limit=MAX_REQUEST):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("Za duże zapytanie")
        return json.loads(self.rfile.read(n) or b"{}")

    # --- parent access: PIN → session token (the PIN never travels in URLs or logs) ---
    def _token(self, q=None, data=None):
        t = self.headers.get("X-Token") or ""
        if not t and q:
            t = q.get("t", [""])[0]
        if not t and isinstance(data, dict):
            t = str(data.get("token") or "")
        return t

    def _parent(self, q=None, data=None):
        """True if the request has a valid parent token. Otherwise sends 403 and returns False."""
        if token_valid(self._token(q, data)):
            return True
        self._error(403, "Zaloguj się PIN-em rodzica.", login=True, set_pin=not SETTINGS.get("pin_rodzica"))
        return False

    # GET
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in (CERT_INSTALL_PATH, CERT_INSTALL_PATH + ".html"):
            return self._file("instaluj-certyfikat.html")
        if u.path in ("/ksenia-ca.crt", "/api/certificate.crt"):
            if not CERT.get("ca_der"):
                return self._error(404, "HTTPS jest wyłączone.")
            return self._attachment(CERT["ca_der"], Mime.CERTIFICATE, "ksenia-ca.crt")
        if u.path == "/api/certificate":
            return self._send(200, self._cert_info())
        if u.path == CONNECT_PATH:
            return self._send(200, connect_html(), Mime.HTML)
        if self._refuse_api_over_http(u) or self._redirect_to_https(u):
            return
        if u.path in ("/", "/index.html"):
            return self._file("ksenia.html")
        if u.path in ("/ustawienia", "/ustawienia.html"):
            return self._file("ustawienia.html")
        if u.path == "/api/status":
            self._remember_tablet()
            return self._send(200, tablet_status())
        if u.path == "/api/voices":
            return self._send(200, {"voices": list_voices(), "domyslny": SETTINGS.get("glos_domyslny", "")})
        if u.path == "/api/models":
            return self._send(200, MODELS)
        if u.path in PARENT_GET_PATHS and not self._parent(q):
            return
        if u.path == "/api/settings":
            shown = {k: (MASK if k in SECRET_SETTINGS and v else v) for k, v in SETTINGS.items()}
            return self._send(200, shown)
        if u.path == "/api/history":
            limit = _clamp(int(q.get("limit", [""])[0] or DEFAULT_HISTORY), 1, MAX_HISTORY)
            with db() as con:
                rows = con.execute("SELECT czas, tekst, glos, z_pamieci FROM historia "
                                   "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return self._send(200, [{"czas": stamp, "tekst": text, "glos": voice, "z_pamieci": bool(from_cache)}
                                    for stamp, text, voice, from_cache in rows])
        if u.path == "/api/conversations":
            return self._send(200, parent_messages(q.get("day", [""])[0] or None,
                                                   int(q.get("limit", [""])[0] or DEFAULT_MESSAGES)))
        if u.path == "/api/days":
            return self._send(200, chat_days())
        if u.path == "/api/usage":
            return self._send(200, usage_report())
        if u.path == "/api/export":
            date_from, date_to = q.get("from", [""])[0], q.get("to", [""])[0]
            html = export_html(date_from or None, date_to or None)
            return self._attachment(html, Mime.HTML, "ksenia-rozmowy-%s.html" % format_time(Format.DATE))
        if u.path == "/api/photo":
            p = photo_path(q.get("file", [""])[0])
            if not p:
                return self._error(404, "Nie ma takiego zdjęcia.")
            with open(p, "rb") as f:
                return self._send(200, f.read(), Mime.JPEG)
        name = os.path.basename(u.path)
        if name and www_file(name):
            return self._file(name)
        self._error(404, "Nie ma takiej strony.")

    def _remember_tablet(self):
        ip = self.client_address[0]
        if not ip.startswith(LOOPBACK_PREFIX) and ip != lan_address():
            TABLET.update(ip=ip, time=time.time())

    def _host(self):
        host = (self.headers.get("Host") or "").strip()
        if host.startswith("["):                       # bracketed IPv6
            return host.split("]")[0] + "]"
        return host.rsplit(":", 1)[0] if host else lan_address()

    def _https_url(self):
        port = CERT.get("port")
        return "https://%s%s" % (self._host(), "" if port == DEFAULT_HTTPS_PORT else ":%d" % port)

    def _cert_info(self):
        if not CERT:
            return {"https": False}
        return {"https": True, "secure_connection": bool(getattr(self.server, "secure", False)),
                "https_url": self._https_url() + "/",
                "tablet_http": bool(setting("http_dla_tabletu")),
                "http_url": "http://%s:%d" % (self._host(), int_setting("port")), "fingerprint": CERT.get("fingerprint"),
                "valid_until": CERT.get("ca_valid_until"), "addresses": CERT.get("ips"), "names": CERT.get("hosts")}

    def _plain_http_with_https(self):
        """True for a request on the plain http port while https is running – unless the parent allowed plain
        http for tablets (tablets under Family Link cannot install the certificate; Chrome then treats the http
        address as secure via chrome://flags). The parent's PIN, tokens and panel stay on https only."""
        if not (bool(CERT) and not getattr(self.server, "secure", False)):
            return False
        if setting("http_dla_tabletu"):
            return urlparse(self.path).path in HTTPS_ONLY_PATHS
        return True

    def _refuse_api_over_http(self, u):
        """While https is running, the API (PIN login, tokens, conversations) is refused on plain http, where anyone
        on the network could read it. Not a redirect: a POST body must not be resent. The certificate endpoints
        are answered earlier, in do_GET, because the tablet needs them before it trusts the certificate."""
        if not (self._plain_http_with_https() and u.path.startswith(API_PREFIX)):
            return False
        self._error(403, "To połączenie nie jest szyfrowane. Otwórz Ksenię przez https: " + self._https_url() + "/")
        return True

    def _redirect_to_https(self, u):
        """On plain http, Ksenia's pages are moved to https (microphone and camera require it)."""
        if not self._plain_http_with_https() or u.path.startswith(API_PREFIX):
            return False
        target = self._https_url() + u.path + ("?" + u.query if u.query else "")
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def _file(self, name):
        p = www_file(name)
        if not p:
            return self._error(404, "Brak pliku " + name)
        with open(p, "rb") as f:
            data = f.read()
        self._send(200, data, CONTENT_TYPES.get(os.path.splitext(name)[1].lower(), Mime.BINARY))

    # POST
    def do_POST(self):
        u = urlparse(self.path)
        if self._refuse_api_over_http(u):
            return
        if u.path == "/api/stt":
            return self._stt()
        try:
            data = self._json(MAX_PHOTO_REQUEST if u.path == "/api/chat" else MAX_REQUEST)
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            return self._error(400, "Niepoprawne dane.")

        if u.path == "/api/tts":
            text = str(data.get("tekst", "")).strip()[:MAX_TTS_TEXT]
            voice = str(data.get("glos", "")) or SETTINGS.get("glos_domyslny", "")
            if not text:
                return self._error(400, "Pusty tekst.")
            try:
                pitch = float(data.get("wysokosc", NEUTRAL_VOICE))
                rate = float(data.get("szybkosc", NEUTRAL_VOICE))
                pitch, rate = _clamp(pitch, VOICE_MIN, VOICE_MAX), _clamp(rate, VOICE_MIN, VOICE_MAX)
                audio, from_cache = synthesize(text, voice, pitch, rate)
            except VoiceError as e:
                return self._error(502, str(e))
            except Exception as e:
                return self._server_error(e)
            save_history(text, voice, from_cache)
            return self._send(200, audio, Mime.MP3, {"X-From-Cache": "1" if from_cache else "0"})

        if u.path == "/api/chat":
            try:
                b64 = photo_file = None
                if data.get("zdjecie"):
                    if not check_availability()["available"]:
                        b64 = None              # she will not chat anyway – do not save the photo
                    else:
                        b64, photo_file = save_photo(data["zdjecie"])
                mode = Mode.PHOTO if photo_file else str(data.get("tryb") or Mode.CHAT)
                result = chat(str(data.get("tekst") or ""), mode, photo_b64=b64, photo_file=photo_file,
                              new=bool(data.get("new")))
            except ChatError as e:
                record_error(str(e))
                return self._error(502, str(e))
            except Exception as e:
                import traceback
                traceback.print_exc()
                record_error("Błąd serwera: %r" % e)
                return self._server_error(e)
            return self._send(200, result)

        if u.path in ("/api/presence", "/api/chat", "/api/tts"):
            self._remember_tablet()

        if u.path == "/api/presence":
            # every minute the tablet reports that Ksenia's screen is on – it counts towards play time
            s = check_availability(activity=True)
            return self._send(200, s)

        if u.path == "/api/new_conversation":
            end_sessions()
            return self._ok()

        if u.path == "/api/login":
            ip = self.client_address[0]
            wait_s = pin_lock_remaining(ip)
            if wait_s:
                return self._error(429, "Za dużo błędnych prób. Spróbuj za %d s." % wait_s)
            if not SETTINGS.get("pin_rodzica"):
                return self._error(403, "Najpierw ustaw PIN rodzica.", set_pin=True)
            if not hmac.compare_digest(str(data.get("pin") or ""), str(SETTINGS["pin_rodzica"])):
                record_bad_pin(ip)
                return self._error(403, "Zły PIN rodzica.")
            record_good_pin(ip)
            return self._send(200, {"token": new_token()})

        if u.path == "/api/set_pin":
            # only on first run, while there is no PIN yet
            if SETTINGS.get("pin_rodzica"):
                return self._error(403, "PIN jest już ustawiony. Zmienisz go po zalogowaniu.")
            pin = str(data.get("pin") or "")
            if not valid_pin(pin):
                return self._error(400, BAD_PIN_FORMAT_MESSAGE)
            SETTINGS["pin_rodzica"] = pin
            save_settings(SETTINGS)
            return self._send(200, {"token": new_token()})

        if u.path in PARENT_POST_PATHS and not self._parent(data=data):
            return

        if u.path == "/api/pause":
            # break set by the parent: a number of minutes or "tomorrow"
            m = data.get("minutes")
            try:
                minutes = None if m in (None, "", TOMORROW) else _clamp(int(m), 1, MAX_PARENT_PAUSE_MIN)
            except (TypeError, ValueError):
                return self._error(400, "Podaj liczbę minut.")
            paused_until = pause(minutes)
            return self._ok(until=format_time(Format.HOUR_MINUTE, paused_until), availability=check_availability())

        if u.path == "/api/add_minutes":
            try:
                minutes = int(data.get("minutes"))
                if minutes < 1:
                    raise ValueError
            except (TypeError, ValueError):
                return self._error(400, "Podaj liczbę minut (co najmniej 1).")
            return self._ok(availability=add_minutes(minutes))

        if u.path == "/api/check_key" and data.get("provider") == AiProvider.OPENAI:
            key = str(data.get("key") or "").strip()
            if not key or MASK_CHAR in key:
                key = SETTINGS.get("openai_klucz") or ""
            try:
                return self._ok(message=check_openai(key, str(data.get("model") or setting("openai_model")).strip()))
            except ChatError as e:
                return self._error(400, str(e))

        if u.path == "/api/check_key" and data.get("provider") == AiProvider.LM_STUDIO:
            try:
                url = _local_url("lmstudio_adres", data.get("url") or setting("lmstudio_adres"))
                return self._ok(message=check_local_model(url, _local_model_name("", data.get("model") or "")))
            except (ChatError, SettingsError) as e:
                return self._error(400, str(e))

        if u.path == "/api/check_key":
            key = str(data.get("key") or "").strip()
            if not key or key == MASK:
                key = SETTINGS.get("anthropic_klucz") or ""
            model = str(data.get("model") or setting("model"))
            try:
                return self._ok(message=check_anthropic_key(key, model))
            except ChatError as e:
                return self._error(400, str(e))

        if u.path == "/api/logout":
            TOKENS.pop(self._token(data=data), None)
            return self._ok()

        if u.path == "/api/unblock":
            # the parent ends a forced break early
            resume()
            return self._ok(availability=check_availability())

        if u.path == "/api/settings":
            try:
                new_settings = merge_settings(SETTINGS, data)
            except SettingsError as e:
                return self._error(400, str(e))
            SETTINGS.clear()
            SETTINGS.update(new_settings)
            save_settings(SETTINGS)
            _eleven_cache["time"] = 0
            return self._ok()

        if u.path == "/api/clear_cache":
            n = 0
            for f in os.listdir(CACHE_DIR):
                try:
                    os.remove(os.path.join(CACHE_DIR, f)); n += 1
                except OSError:
                    pass
            return self._ok(removed=n)

        self._error(404, "Nieznane polecenie.")

    def _stt(self):
        """WAV recording from the tablet → text (Azure). Used when Chrome cannot recognise speech itself."""
        n = int(self.headers.get("Content-Length") or 0)
        if n <= Wav.HEADER_B or n > MAX_RECORDING_B:
            self.rfile.read(min(n, MAX_RECORDING_B))
            return self._error(400, "Nagranie jest puste albo za długie (najwyżej %d sekund)." % MAX_RECORDING_S)
        wav = self.rfile.read(n)
        if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            return self._error(400, "To nie jest nagranie WAV.")
        try:
            text = azure_stt(wav)
        except VoiceError as e:
            return self._error(502, str(e))
        except Exception as e:
            return self._server_error(e)
        add_usage(Usage.STT_AZURE_S, round(wav_duration(wav)))
        return self._send(200, {"tekst": text})


LOOPBACK_PREFIX = "127."
ALL_INTERFACES = "0.0.0.0"
DEFAULT_HTTPS_PORT = 443
FALLBACK_HTTPS_PORTS = (8444, 9443, 10443, 18443, 28443)
WINDOWS_PORT_BUSY = (10048, 10013)       # WSAEADDRINUSE, WSAEACCES
TLS_HANDSHAKE_TIMEOUT_S = 15
TLS_REQUEST_TIMEOUT_S = 60
MAX_LOG_B = 1_000_000


def lan_address():
    try:
        return outbound_address()
    except Exception:
        return LOOPBACK_IP


class HttpServer(ThreadingHTTPServer):
    """On Windows SO_REUSEADDR lets two Ksenias take the same port – the second window should report an error."""
    allow_reuse_address = os.name != "nt"


class HttpsServer(HttpServer):
    """HTTPS server: encryption is negotiated in the request thread so a slow tablet does not block others."""
    secure = True

    def __init__(self, address, handler, ssl_context):
        super().__init__(address, handler)
        self.ssl_context = ssl_context

    def finish_request(self, request, client_address):
        request.settimeout(TLS_HANDSHAKE_TIMEOUT_S)
        try:
            secure_sock = self.ssl_context.wrap_socket(request, server_side=True)
        except (OSError, ValueError):       # e.g. the tablet does not trust the certificate yet
            return
        try:
            secure_sock.settimeout(TLS_REQUEST_TIMEOUT_S)
            self.RequestHandlerClass(secure_sock, client_address, self)
        except OSError:
            pass
        finally:
            try:
                secure_sock.close()
            except OSError:
                pass


def start_https(https_port, directory=None):
    """Prepares the certificates and returns the HTTPS server (or None when that is impossible)."""
    import ssl
    try:
        import certificates
    except ImportError:
        print("  Brak biblioteki cryptography – HTTPS wyłączone.")
        return None
    info = certificates.prepare(directory or CERT_DIR)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(info["cert"], info["key"])
    # Windows (Hyper-V, WSL, Docker) may reserve port 8443 – then we try the next ones
    srv, errors = None, []
    ports = [0] if https_port == 0 else list(dict.fromkeys((https_port, *FALLBACK_HTTPS_PORTS)))
    for p in ports:
        try:
            srv = HttpsServer((ALL_INTERFACES, p), Handler, ctx)
            break
        except OSError as e:
            errors.append("%d: %s" % (p, e))
    if srv is None:
        raise OSError("żaden port HTTPS nie jest wolny (%s)" % "; ".join(errors))
    if errors:
        print("  Port %d był zajęty lub zablokowany przez Windows – HTTPS działa na porcie %d."
              % (https_port, srv.server_address[1]))
    CERT.clear()
    CERT.update(info)
    CERT["port"] = srv.server_address[1]
    return srv


LOG_FILE = os.path.join(DATA_DIR, "ksenia.log")


def log_to_file():
    """Without a console window messages go to dane/ksenia.log (old log > 1 MB → ksenia.log.1)."""
    previous_log = LOG_FILE + ".1"
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > MAX_LOG_B:
            os.replace(LOG_FILE, previous_log)
        if os.path.exists(LOG_FILE):
            with open(LOG_FILE, "rb") as old:
                if old.read(len(codecs.BOM_UTF8)) != codecs.BOM_UTF8:     # old log without the marker – set it aside
                    old.close()
                    os.replace(LOG_FILE, previous_log)
        # utf-8-sig: a BOM at the start of the file so that Notepad shows Polish characters
        f = open(LOG_FILE, "a", encoding="utf-8-sig", buffering=1, errors="replace")
        sys.stdout = sys.stderr = f
        print("\n--- %s ---" % format_time(Format.DATE_TIME))
    except OSError:
        pass


def start_servers():
    """Starts http and https. Returns (srv_http, srv_https or None). Raises OSError when the port is taken."""
    port = http_port()
    https_port = int(setting("port_https"))
    srv = HttpServer((ALL_INTERFACES, port), Handler)
    srv_https = None
    if not SETTINGS.get("https", True):
        HTTPS_ERROR["text"] = 'wyłączone w ustawieniach: "https": false w dane\\ustawienia.json'
        print("  Uwaga: HTTPS jest wyłączone w ustawieniach (\"https\": false).")
    else:
        try:
            srv_https = start_https(https_port)
            if not srv_https:
                HTTPS_ERROR["text"] = "brak biblioteki cryptography"
            elif srv_https.server_address[1] != https_port:
                # remember the working port so the address on the tablet does not change on every start
                SETTINGS["port_https"] = srv_https.server_address[1]
                save_settings(SETTINGS)
                https_port = srv_https.server_address[1]
        except Exception as e:
            import traceback
            traceback.print_exc()
            HTTPS_ERROR["text"] = ("port %d jest zajęty przez inny program" % https_port
                                   if isinstance(e, OSError) and getattr(e, "winerror", None) in WINDOWS_PORT_BUSY
                                   else str(e))
            print("  Uwaga: HTTPS nie wystartowało (%s). Mikrofon i aparat nie zadziałają." % HTTPS_ERROR["text"])
    ip = lan_address()
    print("=" * 64)
    print("  Ksenia – serwer działa (wersja %s)" % VERSION)
    if srv_https:
        print("  Na tablecie otwórz:   https://%s:%d" % (ip, https_port))
        print("  Ustawienia rodzica:   https://%s:%d/ustawienia" % (ip, https_port))
        print("  Pierwszy raz? Certyfikat dla tabletu:")
        print("                        http://%s:%d%s" % (ip, port, CERT_INSTALL_PATH))
        if CERT.get("new_ca"):
            print("  (Utworzono nowy domowy urząd certyfikacji – zainstaluj go na tablecie.)")
        elif CERT.get("renewed"):
            print("  (Odnowiono certyfikat serwera – tabletu nie trzeba ruszać.)")
    else:
        print("  Na tablecie otwórz:   http://%s:%d" % (ip, port))
        print("  Ustawienia rodzica:   http://%s:%d/ustawienia" % (ip, port))
    print("  Dane:                 %s" % DATA_DIR)
    print("=" * 64)
    if uses_local_model():
        print("  Rozmowa: lokalny model w LM Studio (%s)." % setting("lmstudio_adres"))
    elif uses_openai():
        print("  Rozmowa: OpenAI (%s)." % setting("openai_model"))
    elif not SETTINGS.get("anthropic_klucz"):
        print("  Brak klucza Anthropic – Ksenia tylko powtarza wpisane zdania.")
    if not (SETTINGS["azure_klucz"] or SETTINGS["elevenlabs_klucz"]):
        print("  Brak kluczy do głosów w chmurze – Ksenia użyje głosu tabletu.")
    for s in (srv, srv_https):
        if s:
            threading.Thread(target=s.serve_forever, daemon=True).start()
    return srv, srv_https


def message_box(text, title="Ksenia"):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)
    except Exception:
        print(text)


def main():
    """By default: tray icon, no console window. With --konsola: a window with messages."""
    console = "--konsola" in sys.argv or sys.stdout is not None and not getattr(sys, "frozen", False)
    use_tray = not console
    if use_tray:
        try:
            import tray as tray_module
        except ImportError:
            use_tray = False
    if use_tray or sys.stdout is None:
        log_to_file()
    else:
        try:   # messages visible in the window immediately, Polish characters without mojibake
            sys.stdout.reconfigure(line_buffering=True, errors="replace")
        except Exception:
            pass
    try:
        srv, srv_https = start_servers()
    except OSError as e:
        print("Nie mogę uruchomić serwera: %s" % e)
        if use_tray or sys.stdin is None:
            message_box("Ksenia już działa – jej ikonka (piesek) jest w zasobniku obok zegara.\n\n"
                        "Jeśli jej tam nie ma, inny program zajął port Kseni.")
        else:
            print("Najczęściej oznacza to, że Ksenia już działa w innym oknie.")
            input("Naciśnij Enter, aby zamknąć…")
        return
    if use_tray:
        tray_module.run(srv, srv_https)              # blocks until „Zakończ” in the icon menu
        return
    print("  Zamknij to okno, aby wyłączyć serwer.")
    try:
        while True:
            time.sleep(Time.SECONDS_PER_HOUR)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    # the exe/script runs as module __main__; the tray does „import ksenia_server” – it must get THE SAME
    # module (same certificates, tokens, tablet state), not a second, empty copy
    sys.modules["ksenia_server"] = sys.modules[__name__]
    main()
