"""The route table: every endpoint, who may call it (Access) and what it does."""

import hmac
import os
from collections.abc import Callable
from dataclasses import dataclass

from constants import AiProvider, Format, Mime, Mode, Usage, Wav
from ksenia import (
    auth,
    claude,
    conversation,
    database,
    limits,
    local_model,
    network,
    pages,
    paths,
    reports,
    settings,
    settings_form,
    voice,
)
from utils import format_time

MAX_REQUEST = 100_000
MAX_PHOTO_REQUEST = 6_000_000
MAX_TTS_TEXT = 400

MAX_RECORDING_S = 30
MAX_RECORDING_B = Wav.HEADER_B + Wav.BYTES_PER_SECOND * MAX_RECORDING_S
API_PREFIX = "/api/"
TOMORROW = "tomorrow"  # /api/pause: break until tomorrow instead of a number of minutes


class Access:
    """Who may call a route. Every route declares one, so a new route is never open by accident."""

    OPEN = (
        "open"  # no login (the child's tablet); on plain http the API is refused, pages redirected
    )
    PARENT = "parent"  # needs the parent's session token
    PLAIN_HTTP = "plain_http"  # no login, and also served on plain http (certificate set-up)


@dataclass(frozen=True)
class Route:
    handler: Callable
    access: str
    tablet: bool = False  # the request shows where the tablet is (tray icon)
    raw_body: bool = False  # POST: the handler reads the body itself instead of JSON
    max_body: int = MAX_REQUEST  # POST: largest JSON body


GET_ROUTES: dict[str, Route] = {}
POST_ROUTES: dict[str, Route] = {}


def _register(table, urls, access, **options):
    def decorator(fn):
        for path in urls:
            if path in table:
                raise ValueError("route declared twice: " + path)
            table[path] = Route(fn, access, **options)
        return fn

    return decorator


def get(*urls, access, **options):
    """Registers fn(handler, query) for GET. `query` is the parsed URL query."""
    return _register(GET_ROUTES, urls, access, **options)


def post(*urls, access, **options):
    """Registers fn(handler, data) for POST. `data` is the JSON body (None for raw_body routes)."""
    return _register(POST_ROUTES, urls, access, **options)


# --- pages and certificate set-up ---------------------------------------------
@get(pages.CERT_INSTALL_PATH, pages.CERT_INSTALL_PATH + ".html", access=Access.PLAIN_HTTP)
def certificate_page(h, q):
    h._file("instaluj-certyfikat.html")


@get("/ksenia-ca.crt", "/api/certificate.crt", access=Access.PLAIN_HTTP)
def certificate_file(h, q):
    if not network.CERT.get("ca_der"):
        return h._error(404, "HTTPS jest wyłączone.")
    return h._attachment(network.CERT["ca_der"], Mime.CERTIFICATE, "ksenia-ca.crt")


@get("/api/certificate", access=Access.PLAIN_HTTP)
def certificate_info(h, q):
    h._send(200, h._cert_info())


@get(pages.CONNECT_PATH, access=Access.PLAIN_HTTP)
def connect_page(h, q):
    h._send(200, pages.connect_html(), Mime.HTML)


@get("/", "/index.html", access=Access.OPEN)
def child_page(h, q):
    h._file("ksenia.html")


@get("/ustawienia", "/ustawienia.html", access=Access.OPEN)
def parent_page(h, q):
    h._file("ustawienia.html")


# Never served on plain http while https runs, even when plain http is allowed for tablets
# (http_dla_tabletu): the PIN, the parent's token and the parent panel.
EXTRA_HTTPS_ONLY = frozenset({"/api/login", "/api/set_pin", "/ustawienia", "/ustawienia.html"})


def https_only(path):
    """True for a path that must stay on https even when plain http is allowed for tablets."""
    if path in EXTRA_HTTPS_ONLY:
        return True
    return any(
        (r := table.get(path)) is not None and r.access == Access.PARENT
        for table in (GET_ROUTES, POST_ROUTES)
    )


# --- the child's tablet ---------------------------------------------------------
@get("/api/status", access=Access.OPEN, tablet=True)
def status(h, q):
    h._send(200, conversation.tablet_status())


@get("/api/voices", access=Access.OPEN)
def voices(h, q):
    h._send(
        200, {"voices": voice.list_voices(), "domyslny": settings.SETTINGS.get("glos_domyslny", "")}
    )


@get("/api/models", access=Access.OPEN)
def models(h, q):
    h._send(200, settings.MODELS)


@post("/api/tts", access=Access.OPEN, tablet=True)
def tts(h, data):
    text = str(data.get("tekst", "")).strip()[:MAX_TTS_TEXT]
    voice_name = str(data.get("glos", "")) or settings.SETTINGS.get("glos_domyslny", "")
    if not text:
        return h._error(400, "Pusty tekst.")
    try:
        pitch = float(data.get("wysokosc", voice.NEUTRAL_VOICE))
        rate = float(data.get("szybkosc", voice.NEUTRAL_VOICE))
        pitch, rate = (
            voice._clamp(pitch, voice.VOICE_MIN, voice.VOICE_MAX),
            voice._clamp(rate, voice.VOICE_MIN, voice.VOICE_MAX),
        )
        audio, from_cache = voice.synthesize(text, voice_name, pitch, rate)
    except voice.VoiceError as e:
        return h._error(502, str(e))
    except Exception as e:
        return h._server_error(e)
    database.save_history(text, voice_name, from_cache)
    h._send(200, audio, Mime.MP3, {"X-From-Cache": "1" if from_cache else "0"})


@post("/api/stt", access=Access.OPEN, raw_body=True)
def stt(h, data):
    """WAV recording from the tablet → text (Azure). Used when Chrome cannot recognise speech itself."""
    n = int(h.headers.get("Content-Length") or 0)
    if n <= Wav.HEADER_B or n > MAX_RECORDING_B:
        h.rfile.read(min(n, MAX_RECORDING_B))
        return h._error(
            400, "Nagranie jest puste albo za długie (najwyżej %d sekund)." % MAX_RECORDING_S
        )
    wav = h.rfile.read(n)
    if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        return h._error(400, "To nie jest nagranie WAV.")
    try:
        text = voice.azure_stt(wav)
    except voice.VoiceError as e:
        return h._error(502, str(e))
    except Exception as e:
        return h._server_error(e)
    database.add_usage(Usage.STT_AZURE_S, round(voice.wav_duration(wav)))
    h._send(200, {"tekst": text})


@post("/api/chat", access=Access.OPEN, tablet=True, max_body=MAX_PHOTO_REQUEST)
def chat_endpoint(h, data):
    try:
        b64 = photo_file = None
        if data.get("zdjecie"):
            if not limits.check_availability()["available"]:
                b64 = None  # she will not chat anyway – do not save the photo
            else:
                b64, photo_file = conversation.save_photo(data["zdjecie"])
        mode = Mode.PHOTO if photo_file else str(data.get("tryb") or Mode.CHAT)
        result = conversation.chat(
            str(data.get("tekst") or ""),
            mode,
            photo_b64=b64,
            photo_file=photo_file,
            new=bool(data.get("new")),
        )
    except claude.ChatError as e:
        conversation.record_error(str(e))
        return h._error(502, str(e))
    except Exception as e:
        import traceback

        traceback.print_exc()
        conversation.record_error("Błąd serwera: %r" % e)
        return h._server_error(e)
    h._send(200, result)


@post("/api/presence", access=Access.OPEN, tablet=True)
def presence(h, data):
    # every minute the tablet reports that Ksenia's screen is on – it counts towards play time
    h._send(200, limits.check_availability(activity=True))


@post("/api/new_conversation", access=Access.OPEN)
def new_conversation(h, data):
    conversation.end_sessions()
    h._ok()


# --- parent: login ----------------------------------------------------------------
@post("/api/login", access=Access.OPEN)
def login(h, data):
    ip = h.client_address[0]
    wait_s = auth.pin_lock_remaining(ip)
    if wait_s:
        return h._error(429, "Za dużo błędnych prób. Spróbuj za %d s." % wait_s)
    if not settings.SETTINGS.get("pin_rodzica"):
        return h._error(403, "Najpierw ustaw PIN rodzica.", set_pin=True)
    if not hmac.compare_digest(str(data.get("pin") or ""), str(settings.SETTINGS["pin_rodzica"])):
        auth.record_bad_pin(ip)
        return h._error(403, "Zły PIN rodzica.")
    auth.record_good_pin(ip)
    h._send(200, {"token": auth.new_token()})


@post("/api/set_pin", access=Access.OPEN)
def set_pin(h, data):
    # only on first run, while there is no PIN yet
    if settings.SETTINGS.get("pin_rodzica"):
        return h._error(403, "PIN jest już ustawiony. Zmienisz go po zalogowaniu.")
    pin = str(data.get("pin") or "")
    if not auth.valid_pin(pin):
        return h._error(400, auth.BAD_PIN_FORMAT_MESSAGE)
    settings.SETTINGS["pin_rodzica"] = pin
    settings.save_settings(settings.SETTINGS)
    h._send(200, {"token": auth.new_token()})


@post("/api/logout", access=Access.PARENT)
def logout(h, data):
    auth.TOKENS.pop(h._token(data=data), None)
    h._ok()


# --- parent: reading ----------------------------------------------------------------
@get("/api/settings", access=Access.PARENT)
def get_settings(h, q):
    h._send(
        200,
        {
            k: (settings.MASK if k in settings.SECRET_SETTINGS and v else v)
            for k, v in settings.SETTINGS.items()
        },
    )


@get("/api/history", access=Access.PARENT)
def history(h, q):
    limit = h._limit(q, reports.DEFAULT_HISTORY)
    if limit is None:
        return
    limit = voice._clamp(limit, 1, reports.MAX_HISTORY)
    with database.db() as con:
        rows = con.execute(
            "SELECT czas, tekst, glos, z_pamieci FROM historia ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    h._send(
        200,
        [
            {"czas": stamp, "tekst": text, "glos": voice, "z_pamieci": bool(from_cache)}
            for stamp, text, voice, from_cache in rows
        ],
    )


@get("/api/conversations", access=Access.PARENT)
def conversations(h, q):
    limit = h._limit(q, reports.DEFAULT_MESSAGES)
    if limit is None:
        return
    h._send(200, reports.parent_messages(q.get("day", [""])[0] or None, limit))


@get("/api/days", access=Access.PARENT)
def days(h, q):
    h._send(200, reports.chat_days())


@get("/api/usage", access=Access.PARENT)
def usage(h, q):
    h._send(200, reports.usage_report())


@get("/api/export", access=Access.PARENT)
def export(h, q):
    date_from, date_to = q.get("from", [""])[0], q.get("to", [""])[0]
    html = pages.export_html(date_from or None, date_to or None)
    h._attachment(html, Mime.HTML, "ksenia-rozmowy-%s.html" % format_time(Format.DATE))


@get("/api/photo", access=Access.PARENT)
def photo(h, q):
    p = conversation.photo_path(q.get("file", [""])[0])
    if not p:
        return h._error(404, "Nie ma takiego zdjęcia.")
    with open(p, "rb") as f:
        h._send(200, f.read(), Mime.JPEG)


# --- parent: changes ------------------------------------------------------------------
@post("/api/pause", access=Access.PARENT)
def pause_endpoint(h, data):
    # break set by the parent: a number of minutes or "tomorrow"
    m = data.get("minutes")
    try:
        minutes = (
            None
            if m in (None, "", TOMORROW)
            else voice._clamp(int(m), 1, limits.MAX_PARENT_PAUSE_MIN)
        )
    except (TypeError, ValueError):
        return h._error(400, "Podaj liczbę minut.")
    paused_until = limits.pause(minutes)
    h._ok(
        until=format_time(Format.HOUR_MINUTE, paused_until),
        availability=limits.check_availability(),
    )


@post("/api/add_minutes", access=Access.PARENT)
def add_minutes_endpoint(h, data):
    try:
        minutes = int(data.get("minutes"))
        if minutes < 1:
            raise ValueError
    except (TypeError, ValueError):
        return h._error(400, "Podaj liczbę minut (co najmniej 1).")
    h._ok(availability=limits.add_minutes(minutes))


@post("/api/unblock", access=Access.PARENT)
def unblock(h, data):
    # the parent ends a forced break early
    limits.resume()
    h._ok(availability=limits.check_availability())


@post("/api/check_key", access=Access.PARENT)
def check_key(h, data):
    if data.get("provider") == AiProvider.OPENAI:
        key = str(data.get("key") or "").strip()
        if not key or settings.MASK_CHAR in key:
            key = settings.SETTINGS.get("openai_klucz") or ""
        model = str(data.get("model") or settings.setting("openai_model")).strip()
        try:
            return h._ok(message=local_model.check_openai(key, model))
        except claude.ChatError as e:
            return h._error(400, str(e))
    if data.get("provider") == AiProvider.LM_STUDIO:
        try:
            url = local_model.local_url(data.get("url") or settings.setting("lmstudio_adres"))
            model = str(data.get("model") or "").strip()[: local_model.MAX_URL_LENGTH]
            return h._ok(message=local_model.check_local_model(url, model))
        except (claude.ChatError, ValueError) as e:
            return h._error(400, str(e))
    key = str(data.get("key") or "").strip()
    if not key or key == settings.MASK:
        key = settings.SETTINGS.get("anthropic_klucz") or ""
    model = str(data.get("model") or settings.setting("model"))
    try:
        h._ok(message=claude.check_anthropic_key(key, model))
    except claude.ChatError as e:
        h._error(400, str(e))


@post("/api/settings", access=Access.PARENT)
def save_settings_endpoint(h, data):
    try:
        new_settings = settings_form.merge_settings(settings.SETTINGS, data)
    except settings_form.SettingsError as e:
        return h._error(400, str(e))
    settings.SETTINGS.clear()
    settings.SETTINGS.update(new_settings)
    settings.save_settings(settings.SETTINGS)
    voice._eleven_cache["time"] = 0
    h._ok()


@post("/api/clear_cache", access=Access.PARENT)
def clear_cache(h, data):
    n = 0
    for f in os.listdir(paths.required(paths.CACHE_DIR)):
        try:
            os.remove(os.path.join(paths.required(paths.CACHE_DIR), f))
            n += 1
        except OSError:
            pass
    h._ok(removed=n)
