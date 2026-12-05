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
    limits,
    openai_compat,
    pages,
    providers,
    reports,
    settings,
    settings_form,
    voice,
)
from ksenia.context import AppContext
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
    ca_der = h.ctx.connection.cert.get("ca_der")
    if not ca_der:
        return h._error(404, "HTTPS jest wyłączone.")
    return h._attachment(ca_der, Mime.CERTIFICATE, "ksenia-ca.crt")


@get("/api/certificate", access=Access.PLAIN_HTTP)
def certificate_info(h, q):
    h._send(200, h._cert_info())


@get(pages.CONNECT_PATH, access=Access.PLAIN_HTTP)
def connect_page(h, q):
    h._send(200, pages.connect_html(h.ctx), Mime.HTML)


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
    h._send(200, conversation.tablet_status(h.ctx))


@get("/api/voices", access=Access.OPEN)
def voices(h, q):
    h._send(
        200,
        {"voices": voice.list_voices(h.ctx), "domyslny": h.ctx.settings.get("glos_domyslny", "")},
    )


@get("/api/models", access=Access.OPEN)
def models(h, q):
    h._send(200, settings.MODELS)


@post("/api/tts", access=Access.OPEN, tablet=True)
def tts(h, data):
    text = str(data.get("tekst", "")).strip()[:MAX_TTS_TEXT]
    voice_name = str(data.get("glos", "")) or h.ctx.settings.get("glos_domyslny", "")
    if not text:
        return h._error(400, "Pusty tekst.")
    try:
        pitch = float(data.get("wysokosc", voice.NEUTRAL_VOICE))
        rate = float(data.get("szybkosc", voice.NEUTRAL_VOICE))
        pitch, rate = (
            voice._clamp(pitch, voice.VOICE_MIN, voice.VOICE_MAX),
            voice._clamp(rate, voice.VOICE_MIN, voice.VOICE_MAX),
        )
        audio, from_cache = voice.synthesize(h.ctx, text, voice_name, pitch, rate)
    except voice.VoiceError as e:
        return h._error(502, str(e))
    except Exception as e:
        return h._server_error(e)
    h.ctx.database.save_history(text, voice_name, from_cache)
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
        text = voice.azure_stt(h.ctx, wav)
    except voice.VoiceError as e:
        return h._error(502, str(e))
    except Exception as e:
        return h._server_error(e)
    h.ctx.database.usage_add(Usage.STT_AZURE_S, round(voice.wav_duration(wav)))
    h._send(200, {"tekst": text})


@post("/api/chat", access=Access.OPEN, tablet=True, max_body=MAX_PHOTO_REQUEST)
def chat_endpoint(h, data):
    try:
        b64 = photo_file = None
        if data.get("zdjecie"):
            if not limits.check_availability(h.ctx)["available"]:
                b64 = None  # she will not chat anyway – do not save the photo
            else:
                b64, photo_file = conversation.save_photo(h.ctx, data["zdjecie"])
        mode = Mode.PHOTO if photo_file else str(data.get("tryb") or Mode.CHAT)
        result = conversation.chat(
            h.ctx,
            str(data.get("tekst") or ""),
            mode,
            photo_b64=b64,
            photo_file=photo_file,
            new=bool(data.get("new")),
        )
    except claude.ChatError as e:
        conversation.record_error(h.ctx, str(e))
        return h._error(502, str(e))
    except Exception as e:
        import traceback

        traceback.print_exc()
        conversation.record_error(h.ctx, "Błąd serwera: %r" % e)
        return h._server_error(e)
    h._send(200, result)


@post("/api/presence", access=Access.OPEN, tablet=True)
def presence(h, data):
    # every minute the tablet reports that Ksenia's screen is on – it counts towards play time
    h._send(200, limits.check_availability(h.ctx, activity=True))


@post("/api/new_conversation", access=Access.OPEN)
def new_conversation(h, data):
    conversation.end_sessions(h.ctx)
    h._ok()


# --- parent: login ----------------------------------------------------------------
@post("/api/login", access=Access.OPEN)
def login(h, data):
    ip = h.client_address[0]
    ctx = h.ctx
    wait_s = ctx.auth.pin_lock_remaining(ip)
    if wait_s:
        return h._error(429, "Za dużo błędnych prób. Spróbuj za %d s." % wait_s)
    if not ctx.settings.get("pin_rodzica"):
        return h._error(403, "Najpierw ustaw PIN rodzica.", set_pin=True)
    if not hmac.compare_digest(str(data.get("pin") or ""), str(ctx.settings.values["pin_rodzica"])):
        ctx.auth.record_bad_pin(ip)
        return h._error(403, "Zły PIN rodzica.")
    ctx.auth.record_good_pin(ip)
    h._send(200, {"token": ctx.auth.new_token()})


@post("/api/set_pin", access=Access.OPEN)
def set_pin(h, data):
    # only on first run, while there is no PIN yet
    ctx = h.ctx
    if ctx.settings.get("pin_rodzica"):
        return h._error(403, "PIN jest już ustawiony. Zmienisz go po zalogowaniu.")
    pin = str(data.get("pin") or "")
    if not auth.valid_pin(pin):
        return h._error(400, auth.BAD_PIN_FORMAT_MESSAGE)
    ctx.settings.values["pin_rodzica"] = pin
    ctx.settings.save()
    h._send(200, {"token": ctx.auth.new_token()})


@post("/api/logout", access=Access.PARENT)
def logout(h, data):
    h.ctx.auth.revoke(h._token(data=data))
    h._ok()


# --- parent: reading ----------------------------------------------------------------
@get("/api/settings", access=Access.PARENT)
def get_settings(h, q):
    h._send(
        200,
        h.ctx.settings.masked(),
    )


@get("/api/history", access=Access.PARENT)
def history(h, q):
    limit = h._limit(q, reports.DEFAULT_HISTORY)
    if limit is None:
        return
    limit = voice._clamp(limit, 1, reports.MAX_HISTORY)
    entries = h.ctx.database.history(limit)
    h._send(
        200,
        [
            {"czas": e.time, "tekst": e.text, "glos": e.voice, "z_pamieci": e.from_cache}
            for e in entries
        ],
    )


@get("/api/conversations", access=Access.PARENT)
def conversations(h, q):
    limit = h._limit(q, reports.DEFAULT_MESSAGES)
    if limit is None:
        return
    h._send(200, reports.parent_messages(h.ctx, q.get("day", [""])[0] or None, limit))


@get("/api/days", access=Access.PARENT)
def days(h, q):
    h._send(200, reports.chat_days(h.ctx))


@get("/api/usage", access=Access.PARENT)
def usage(h, q):
    h._send(200, reports.usage_report(h.ctx))


@get("/api/export", access=Access.PARENT)
def export(h, q):
    date_from, date_to = q.get("from", [""])[0], q.get("to", [""])[0]
    html = pages.export_html(h.ctx, date_from or None, date_to or None)
    h._attachment(html, Mime.HTML, "ksenia-rozmowy-%s.html" % format_time(Format.DATE))


@get("/api/photo", access=Access.PARENT)
def photo(h, q):
    p = conversation.photo_path(h.ctx, q.get("file", [""])[0])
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
    paused_until = limits.pause(h.ctx, minutes)
    h._ok(
        until=format_time(Format.HOUR_MINUTE, paused_until),
        availability=limits.check_availability(h.ctx),
    )


@post("/api/add_minutes", access=Access.PARENT)
def add_minutes_endpoint(h, data):
    try:
        minutes = int(data.get("minutes"))
        if minutes < 1:
            raise ValueError
    except (TypeError, ValueError):
        return h._error(400, "Podaj liczbę minut (co najmniej 1).")
    h._ok(availability=limits.add_minutes(h.ctx, minutes))


@post("/api/unblock", access=Access.PARENT)
def unblock(h, data):
    # the parent ends a forced break early
    limits.resume(h.ctx)
    h._ok(availability=limits.check_availability(h.ctx))


@post("/api/check_key", access=Access.PARENT)
def check_key(h, data):
    try:
        provider = _provider_to_check(h.ctx, data)
        return h._ok(message=provider.check())
    except (claude.ChatError, ValueError) as e:
        return h._error(400, str(e))


def _provider_to_check(ctx: AppContext, data):
    """The provider named in the request, built from the values typed in the form (or the saved ones)."""
    name = data.get("provider")
    if name == AiProvider.OPENAI:
        key = str(data.get("key") or "").strip()
        if not key or settings.MASK_CHAR in key:
            key = ctx.settings.get("openai_klucz") or ""
        return openai_compat.OpenAIProvider(
            key, str(data.get("model") or ctx.settings.setting("openai_model")).strip()
        )
    if name == AiProvider.LM_STUDIO:
        url = openai_compat.local_url(data.get("url") or ctx.settings.setting("lmstudio_adres"))
        model = str(data.get("model") or "").strip()[: openai_compat.MAX_URL_LENGTH]
        return openai_compat.LMStudioProvider(url, model)
    key = str(data.get("key") or "").strip()
    if not key or key == settings.MASK:
        key = ctx.settings.get("anthropic_klucz") or ""
    return providers.ClaudeProvider(key, str(data.get("model") or ctx.settings.setting("model")))


@post("/api/settings", access=Access.PARENT)
def save_settings_endpoint(h, data):
    try:
        new_settings = settings_form.merge_settings(h.ctx.settings.values, data)
    except settings_form.SettingsError as e:
        return h._error(400, str(e))
    h.ctx.settings.replace(new_settings)
    h.ctx.voice_cache.expire()
    h._ok()


@post("/api/clear_cache", access=Access.PARENT)
def clear_cache(h, data):
    n = 0
    for f in os.listdir(h.ctx.paths.cache_dir):
        try:
            os.remove(os.path.join(h.ctx.paths.cache_dir, f))
            n += 1
        except OSError:
            pass
    h._ok(removed=n)
