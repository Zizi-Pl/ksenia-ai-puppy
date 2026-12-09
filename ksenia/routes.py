"""The route table: every endpoint, who may call it (Access) and what it does."""

from collections.abc import Callable
from dataclasses import dataclass

from constants import Format, Mime, Wav
from ksenia import (
    auth,
    bones,
    claude,
    conversation,
    limits,
    pages,
    providers,
    reports,
    request,
    settings,
    settings_form,
    voice,
)
from utils import format_time

MAX_REQUEST = request.MAX_REQUEST
MAX_PHOTO_REQUEST = 6_000_000
MAX_TTS_TEXT = 400

MAX_RECORDING_S = 30
MAX_RECORDING_B = Wav.HEADER_B + Wav.BYTES_PER_SECOND * MAX_RECORDING_S
API_PREFIX = "/api/"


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
    """Registers fn(req, query) for GET, where `req` is a request.Request. `query` is the parsed URL query."""
    return _register(GET_ROUTES, urls, access, **options)


def post(*urls, access, **options):
    """Registers fn(req, data) for POST. `data` is the JSON body (None for raw_body routes)."""
    return _register(POST_ROUTES, urls, access, **options)


# --- pages and certificate set-up ---------------------------------------------
@get(pages.CERT_INSTALL_PATH, pages.CERT_INSTALL_PATH + ".html", access=Access.PLAIN_HTTP)
def certificate_page(req, q):
    req.file("instaluj-certyfikat.html")


@get("/ksenia-ca.crt", "/api/certificate.crt", access=Access.PLAIN_HTTP)
def certificate_file(req, q):
    ca_der = req.ctx.connection.cert.get("ca_der")
    if not ca_der:
        return req.error(404, "HTTPS jest wyłączone.")
    return req.attachment(ca_der, Mime.CERTIFICATE, "ksenia-ca.crt")


@get("/api/certificate", access=Access.PLAIN_HTTP)
def certificate_info(req, q):
    req.send(200, req.cert_info())


@get(pages.CONNECT_PATH, access=Access.PLAIN_HTTP)
def connect_page(req, q):
    req.send(200, pages.connect_html(req.ctx), Mime.HTML)


@get("/", "/index.html", access=Access.OPEN)
def child_page(req, q):
    req.file("ksenia.html")


@get("/ustawienia", "/ustawienia.html", access=Access.OPEN)
def parent_page(req, q):
    req.file("ustawienia.html")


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
def status(req, q):
    req.send(200, conversation.tablet_status(req.ctx))


@get("/api/voices", access=Access.OPEN)
def voices(req, q):
    req.send(
        200,
        {
            "voices": voice.list_voices(req.ctx),
            "domyslny": req.ctx.settings.get("glos_domyslny", ""),
        },
    )


@get("/api/models", access=Access.OPEN)
def models(req, q):
    req.send(200, settings.MODELS)


@post("/api/tts", access=Access.OPEN, tablet=True)
def tts(req, data):
    text = str(data.get("tekst", "")).strip()[:MAX_TTS_TEXT]
    voice_name = str(data.get("glos", "")) or req.ctx.settings.get("glos_domyslny", "")
    if not text:
        return req.error(400, "Pusty tekst.")
    try:
        audio, from_cache = voice.speak(
            req.ctx,
            text,
            voice_name,
            data.get("wysokosc", voice.NEUTRAL_VOICE),
            data.get("szybkosc", voice.NEUTRAL_VOICE),
        )
    except voice.VoiceError as e:
        return req.error(502, str(e))
    except Exception as e:
        import traceback

        traceback.print_exc()
        return req.server_error(e)
    req.send(200, audio, Mime.MP3, {"X-From-Cache": "1" if from_cache else "0"})


@post("/api/stt", access=Access.OPEN, raw_body=True)
def stt(req, data):
    """WAV recording from the tablet → text (Azure). Used when Chrome cannot recognise speech itself."""
    n = req.content_length
    if n <= Wav.HEADER_B or n > MAX_RECORDING_B:
        req.read(min(n, MAX_RECORDING_B))
        return req.error(
            400, "Nagranie jest puste albo za długie (najwyżej %d sekund)." % MAX_RECORDING_S
        )
    wav = req.read(n)
    if not voice.is_wav(wav):
        return req.error(400, "To nie jest nagranie WAV.")
    try:
        text = voice.transcribe(req.ctx, wav)
    except voice.VoiceError as e:
        return req.error(502, str(e))
    except Exception as e:
        import traceback

        traceback.print_exc()
        return req.server_error(e)
    req.send(200, {"tekst": text})


@post("/api/chat", access=Access.OPEN, tablet=True, max_body=MAX_PHOTO_REQUEST)
def chat_endpoint(req, data):
    try:
        result = conversation.chat_from_request(req.ctx, data)
    except claude.ChatError as e:
        conversation.record_error(req.ctx, str(e))
        return req.error(502, str(e))
    except Exception as e:
        import traceback

        traceback.print_exc()
        conversation.record_error(req.ctx, "Błąd serwera: %r" % e)
        return req.server_error(e)
    req.send(200, result)


@post("/api/presence", access=Access.OPEN, tablet=True)
def presence(req, data):
    # every minute the tablet reports that Ksenia's screen is on – it counts towards play time
    req.send(200, limits.check_availability(req.ctx, activity=True).to_dict())


@post("/api/new_conversation", access=Access.OPEN)
def new_conversation(req, data):
    conversation.end_sessions(req.ctx)
    req.ok()


# --- the child's tablet: spending bones -------------------------------------------------
def _shop_call(req, fn, *args):
    """Runs a bones service; its ShopError becomes an error response, None becomes {"ok": true}."""
    try:
        result = fn(req.ctx, *args)
    except bones.ShopError as e:
        return req.error(e.status, str(e))
    if result is None:
        return req.ok()
    req.send(200, result)


@get("/api/shop", access=Access.OPEN)
def shop(req, q):
    req.send(200, bones.shop(req.ctx))


@post("/api/shop/buy", access=Access.OPEN)
def shop_buy(req, data):
    _shop_call(req, bones.buy, data.get("item"))


@post("/api/shop/wear", access=Access.OPEN)
def shop_wear(req, data):
    _shop_call(req, bones.wear, data.get("item"), data.get("on"))


@post("/api/shop/trick", access=Access.OPEN)
def shop_trick(req, data):
    _shop_call(req, bones.trick, data.get("trick"))


@post("/api/shop/order", access=Access.OPEN)
def shop_order(req, data):
    _shop_call(req, bones.order, data.get("reward"))


# --- parent: login ----------------------------------------------------------------
@post("/api/login", access=Access.OPEN)
def login(req, data):
    try:
        token = auth.login(req.ctx, req.client_ip, data.get("pin"))
    except auth.LoginError as e:
        return req.error(e.status, str(e), **e.extra)
    req.send(200, {"token": token})


@post("/api/set_pin", access=Access.OPEN)
def set_pin(req, data):
    # only on first run, while there is no PIN yet
    try:
        token = auth.set_first_pin(req.ctx, data.get("pin"))
    except auth.LoginError as e:
        return req.error(e.status, str(e), **e.extra)
    req.send(200, {"token": token})


@post("/api/logout", access=Access.PARENT)
def logout(req, data):
    req.ctx.auth.revoke(req.token(data=data))
    req.ok()


# --- parent: reading ----------------------------------------------------------------
@get("/api/settings", access=Access.PARENT)
def get_settings(req, q):
    req.send(200, req.ctx.settings.masked())


@get("/api/history", access=Access.PARENT)
def history(req, q):
    limit = req.int_param(q, "limit", reports.DEFAULT_HISTORY)
    if limit is None:
        return
    req.send(200, reports.history_entries(req.ctx, limit))


@get("/api/conversations", access=Access.PARENT)
def conversations(req, q):
    limit = req.int_param(q, "limit", reports.DEFAULT_MESSAGES)
    if limit is None:
        return
    req.send(200, reports.parent_messages(req.ctx, q.get("day", [""])[0] or None, limit))


@get("/api/days", access=Access.PARENT)
def days(req, q):
    req.send(200, reports.chat_days(req.ctx))


@get("/api/usage", access=Access.PARENT)
def usage(req, q):
    req.send(200, reports.usage_report(req.ctx))


@get("/api/bones", access=Access.PARENT)
def bones_report(req, q):
    req.send(200, bones.parent_report(req.ctx))


@get("/api/export", access=Access.PARENT)
def export(req, q):
    date_from, date_to = q.get("from", [""])[0], q.get("to", [""])[0]
    html = pages.export_html(req.ctx, date_from or None, date_to or None)
    req.attachment(html, Mime.HTML, "ksenia-rozmowy-%s.html" % format_time(Format.DATE))


@get("/api/photo", access=Access.PARENT)
def photo(req, q):
    p = conversation.photo_path(req.ctx, q.get("file", [""])[0])
    if not p:
        return req.error(404, "Nie ma takiego zdjęcia.")
    with open(p, "rb") as f:
        req.send(200, f.read(), Mime.JPEG)


# --- parent: changes ------------------------------------------------------------------
@post("/api/pause", access=Access.PARENT)
def pause_endpoint(req, data):
    # break set by the parent: a number of minutes or "tomorrow"
    try:
        minutes = limits.parse_pause_minutes(data.get("minutes"))
    except (TypeError, ValueError):
        return req.error(400, "Podaj liczbę minut.")
    paused_until = limits.pause(req.ctx, minutes)
    req.ok(
        until=format_time(Format.HOUR_MINUTE, paused_until),
        availability=limits.check_availability(req.ctx).to_dict(),
    )


@post("/api/add_minutes", access=Access.PARENT)
def add_minutes_endpoint(req, data):
    try:
        minutes = limits.parse_added_minutes(data.get("minutes"))
    except (TypeError, ValueError):
        return req.error(400, "Podaj liczbę minut (co najmniej 1).")
    req.ok(availability=limits.add_minutes(req.ctx, minutes).to_dict())


@post("/api/unblock", access=Access.PARENT)
def unblock(req, data):
    # the parent ends a forced break early
    limits.resume(req.ctx)
    req.ok(availability=limits.check_availability(req.ctx).to_dict())


@post("/api/rewards/add", access=Access.PARENT)
def reward_add(req, data):
    try:
        reward_id = bones.add_reward(req.ctx, data.get("name"), data.get("price"))
    except bones.ShopError as e:
        return req.error(e.status, str(e))
    req.ok(id=reward_id)


@post("/api/rewards/remove", access=Access.PARENT)
def reward_remove(req, data):
    _shop_call(req, bones.remove_reward, data.get("id"))


@post("/api/orders/hand_over", access=Access.PARENT)
def order_hand_over(req, data):
    _shop_call(req, bones.settle_order, data.get("id"), True)


@post("/api/prices/set", access=Access.PARENT)
def price_set(req, data):
    _shop_call(req, bones.set_price, data.get("id"), data.get("price"))


@post("/api/purchases/undo", access=Access.PARENT)
def purchase_undo(req, data):
    _shop_call(req, bones.undo_purchase, data.get("id"))


@post("/api/orders/cancel", access=Access.PARENT)
def order_cancel(req, data):
    _shop_call(req, bones.settle_order, data.get("id"), False)


@post("/api/check_key", access=Access.PARENT)
def check_key(req, data):
    try:
        provider = providers.provider_to_check(req.ctx, data)
        return req.ok(message=provider.check())
    except (claude.ChatError, ValueError) as e:
        return req.error(400, str(e))


@post("/api/settings", access=Access.PARENT)
def save_settings_endpoint(req, data):
    try:
        settings_form.save(req.ctx, data)
    except settings_form.SettingsError as e:
        return req.error(400, str(e))
    req.ok()


@post("/api/clear_cache", access=Access.PARENT)
def clear_cache(req, data):
    req.ok(removed=voice.clear_cache(req.ctx))
