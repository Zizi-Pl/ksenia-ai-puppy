"""The chat flow: sessions, context, storing replies, photos, and the tablet status."""

import hashlib
import os
import time
from typing import Any, NamedTuple

from constants import Format, Mime, Mode, Role, StateKey, Time
from ksenia import VERSION, claude, database, limits, paths, providers, settings
from utils import format_time


def current_session(tx, now, new=False):
    idle_limit = int(settings.setting("nowa_rozmowa_po_min")) * Time.SECONDS_PER_MINUTE
    return tx.current_session(now, idle_limit, new)


def context_start(count, n):
    """Which message of the session the context starts from.

    The window does NOT slide by one message (the start of the conversation would then change on every
    question and Claude's cache would never hit). The context grows from N to 3×N messages and then
    shrinks back to the last N in one jump – between jumps the start is constant,
    so further questions read the conversation so far from cache.
    """
    max_count = claude.CONTEXT_MULTIPLIER * n
    if count <= max_count:
        return 0
    step = max_count - n
    return ((count - n) // step) * step


def build_context(tx, session_id):
    """Session messages for Claude (from a stable start, see context_start), photos as a description."""
    n = max(claude.MIN_CONTEXT, int(settings.setting("kontekst_wiadomosci")))
    rows = tx.session_messages(session_id)
    rows = rows[context_start(len(rows), n) :]
    result: list[dict[str, Any]] = []
    for row in rows:
        text = row.text
        r = "assistant" if row.role == Role.KSENIA else "user"
        if row.role == Role.CHILD:
            text = claude.for_claude(text, row.mode)
        if row.photo and r == "user":
            text = "[Dziecko pokazało zdjęcie] " + text
        if result and result[-1]["role"] == r:
            result[-1]["content"] += "\n" + text
        else:
            result.append({"role": r, "content": text})
    while result and result[0]["role"] != "user":
        result.pop(0)
    return result


def bone_count():
    return database.get_state(StateKey.BONES, 0)


def _date_of(stamp):
    """The date from a string in the Format.DATE_TIME format."""
    return stamp[:10]


def _time_of(stamp):
    """Hour and minute from a string in the Format.DATE_TIME format."""
    return stamp[11:16]


def chat_configured():
    """Whether the chosen AI can answer (Claude/OpenAI need a key, LM Studio does not)."""
    return providers.provider_for().is_configured()


class Message(NamedTuple):
    """What the child's turn is stored as and sent to the AI as."""

    mode: str
    role: str
    text: str


def check_allowed(now):
    """None when chatting is allowed now, else the reply dictionary for the tablet."""
    availability = limits.check_availability(now, activity=True)
    if availability["available"]:
        return None
    return {
        "ok": False,
        "unavailable": True,
        **claude.ksenia_reply(availability["message"]),
        "availability": availability,
    }


def prepare_message(text, mode, photo_b64):
    """Normalizes the input: the mode, the role (child or app note) and the text to store."""
    mode = mode if mode in claude.MODE_NAMES else Mode.CHAT
    text = (text or "").strip()[: claude.MAX_CHILD_TEXT]
    role = Role.CHILD
    if mode == Mode.NUDGE:
        role = Role.NOTE
        text = claude.note(
            "Dziecko od dłuższej chwili nic nie mówi. Zagadnij je krótko: zapytaj, czego chciałoby się dowiedzieć, "
            "albo zaproponuj zagadkę, ciekawostkę o AI albo którąś z gier."
        )
    elif claude.MODES.get(mode) and not text:
        role = Role.NOTE
        text = claude.note("Dziecko wybrało grę: %s. Zacznij ją." % claude.MODES[mode])
    elif photo_b64 and not text:
        text = claude.PHOTO_QUESTION
    if not text:
        raise claude.ChatError("Pusta wiadomość.")
    return Message(mode, role, text)


def merge_user_message(messages, message, photo_b64):
    """Appends the new user turn to the context; merges it into an unanswered previous user turn."""
    sent = (
        claude.for_claude(message.text, message.mode)
        if message.role == Role.CHILD
        else message.text
    )
    content_now: Any = sent
    if photo_b64:
        content_now = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": Mime.JPEG, "data": photo_b64},
            },
            {"type": "text", "text": sent},
        ]
    if messages and messages[-1]["role"] == "user":
        # the previous message got no answer (e.g. network error) – merge
        previous = messages.pop()["content"]
        if isinstance(content_now, list):
            content_now[1]["text"] = previous + "\n" + sent
        else:
            content_now = previous + "\n" + sent
    messages.append({"role": "user", "content": content_now})
    return messages


def store_question(tx, session, message, photo_file, now):
    stamp = format_time(Format.DATE_TIME, now)
    tx.add_message(
        database.NewMessage(
            session_id=session,
            time=stamp,
            day=_date_of(stamp),
            role=message.role,
            text=message.text,
            mode=message.mode,
            photo=photo_file,
        )
    )
    tx.touch_session(session, now)


def store_reply(session, day, mode, parsed, result, model):
    """Saves Ksenia's answer with its token counts."""
    with database.current().transaction() as tx:
        tx.add_message(
            database.NewMessage(
                session_id=session,
                time=format_time(Format.DATE_TIME),
                day=day,
                role=Role.KSENIA,
                text=parsed.tekst,
                mode=mode,
                emotion=parsed.emocja,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                model=model,
                cache_read=result.cache_read,
                cache_write=result.cache_write,
            )
        )
        tx.touch_session(session, time.time())


def record_usage(provider, result, now):
    """Adds the call's tokens to the usage counters the provider uses."""
    keys = provider.usage_keys
    database.add_usage(keys.tokens_in, result.tokens_in, now)
    database.add_usage(keys.tokens_out, result.tokens_out, now)
    if keys.cache_read:
        database.add_usage(keys.cache_read, result.cache_read, now)
    if keys.cache_write:
        database.add_usage(keys.cache_write, result.cache_write, now)


def award_bone(bone):
    """Counts a new bone when Ksenia gave one. Returns the total."""
    if bone:
        return database.current().increment_state(StateKey.BONES)  # atomic
    return bone_count()


def chat(text, mode=Mode.CHAT, photo_b64=None, photo_file=None, new=False, now=None):
    """The main chat logic. Returns a dictionary to send to the tablet."""
    now = now or time.time()
    provider = providers.provider_for()
    if not provider.is_configured():
        raise claude.ChatError(provider.missing_message)
    unavailable = check_allowed(now)
    if unavailable:
        return unavailable
    message = prepare_message(text, mode, photo_b64)

    day = _date_of(format_time(Format.DATE_TIME, now))
    with database.current().transaction() as tx:
        session = current_session(tx, now, new)
        messages = merge_user_message(build_context(tx, session), message, photo_b64)
        store_question(tx, session, message, photo_file, now)

    result = provider.ask(claude.system_prompt(), messages)
    parsed = claude.parse_reply(result.reply)
    store_reply(session, day, message.mode, parsed, result, provider.model_label(result.model))
    record_usage(provider, result, now)
    bones = award_bone(parsed.kosteczka)
    return {
        "ok": True,
        **claude.ksenia_reply(
            parsed.tekst, parsed.emocja, parsed.kosteczka, parsed.czeka_na_odpowiedz
        ),
        "kosteczki": bones,
        "sesja": session,
        "availability": limits.check_availability(),
    }


MAX_PHOTO = 4_000_000
JPEG_HEADER = b"\xff\xd8\xff"


def save_photo(b64, now=None):
    """Checks and saves a JPEG photo from the tablet. Returns (clean_base64, relative_path)."""
    import base64
    import binascii

    if not isinstance(b64, str):
        raise claude.ChatError("Niepoprawne zdjęcie.")
    if b64.startswith("data:"):
        b64 = b64.split(",", 1)[-1]
    try:
        data = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise claude.ChatError("Niepoprawne zdjęcie.")
    if not data.startswith(JPEG_HEADER):
        raise claude.ChatError("Zdjęcie musi być w formacie JPEG.")
    if len(data) > MAX_PHOTO:
        raise claude.ChatError("Zdjęcie jest za duże.")
    when = now or time.time()
    day = format_time(Format.DATE, when)
    name = "%s_%s.jpg" % (
        format_time(Format.FILENAME_TIME, when),
        hashlib.sha256(data).hexdigest()[:8],
    )
    os.makedirs(os.path.join(paths.required(paths.PHOTOS_DIR), day), exist_ok=True)
    with open(os.path.join(paths.required(paths.PHOTOS_DIR), day, name), "wb") as f:
        f.write(data)
    return base64.b64encode(data).decode("ascii"), day + "/" + name


def photo_path(relative):
    """Safe path to a photo in dane/zdjecia (without leaving the folder)."""
    p = os.path.realpath(os.path.join(paths.required(paths.PHOTOS_DIR), str(relative or "")))
    base = os.path.realpath(paths.required(paths.PHOTOS_DIR))
    if not p.startswith(base + os.sep) or not p.lower().endswith(".jpg") or not os.path.isfile(p):
        return None
    return p


LAST_ERROR = {
    "time": None,
    "text": "",
}  # for the parent: the real reason behind „coś mi nie wyszło”


def record_error(text):
    LAST_ERROR.update(time=format_time(Format.DATE_TIME), text=text)
    print("%s  Błąd rozmowy: %s" % (format_time(Format.HOUR_MINUTE_SECOND), text))


def end_sessions():
    database.current().close_sessions()


def tablet_status():
    s = limits.check_availability()
    s.update(
        {
            "version": VERSION,
            "chat": chat_configured(),
            "cloud_voices": bool(
                settings.SETTINGS["azure_klucz"] or settings.SETTINGS["elevenlabs_klucz"]
            ),
            "pin": bool(settings.SETTINGS.get("pin_rodzica")),
            "zagadywanie": bool(settings.SETTINGS.get("zagadywanie")),
            "stt": settings.setting("stt"),
            "stt_azure": bool(settings.SETTINGS["azure_klucz"]),
            "zywa_rozmowa": bool(settings.SETTINGS.get("zywa_rozmowa")),
            "glos": settings.SETTINGS.get("glos_tabletu") or "",
            "wysokosc": settings.SETTINGS.get("glos_wysokosc", settings.DEFAULTS["glos_wysokosc"]),
            "szybkosc": settings.SETTINGS.get("glos_szybkosc", settings.DEFAULTS["glos_szybkosc"]),
            "kosteczki": bone_count(),
            "messages_today": limits.messages_today(),
            "limit_dzienny": settings.int_setting("limit_dzienny"),
        }
    )
    return s
