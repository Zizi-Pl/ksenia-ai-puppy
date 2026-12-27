"""The chat flow: sessions, context, storing replies, photos, and the tablet status."""

import hashlib
import os
import time
from typing import Any, NamedTuple

from constants import Format, Mime, Mode, Role, StateKey, Time
from ksenia import VERSION, bones, claude, database, limits, progress, settings
from ksenia.context import AppContext
from utils import format_time


def current_session(ctx: AppContext, tx, now, new=False):
    idle_limit = int(ctx.settings.setting("nowa_rozmowa_po_min")) * Time.SECONDS_PER_MINUTE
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


def context_messages(ctx: AppContext, tx, session_id):
    """The stored messages of the session that go to Claude (from a stable start, see context_start)."""
    n = max(claude.MIN_CONTEXT, int(ctx.settings.setting("kontekst_wiadomosci")))
    rows = tx.session_messages(session_id)
    return rows[context_start(len(rows), n) :]


def build_context(ctx: AppContext, tx, session_id):
    """Session messages for Claude, photos as a description."""
    rows = context_messages(ctx, tx, session_id)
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


def bone_count(ctx: AppContext):
    return ctx.database.get_state(StateKey.BONES, 0)


def _date_of(stamp):
    """The date from a string in the Format.DATE_TIME format."""
    return stamp[:10]


def _time_of(stamp):
    """Hour and minute from a string in the Format.DATE_TIME format."""
    return stamp[11:16]


def chat_configured(ctx: AppContext):
    """Whether the chosen AI can answer (Claude/OpenAI need a key, LM Studio does not)."""
    return ctx.provider().is_configured()


class Message(NamedTuple):
    """What the child's turn is stored as and sent to the AI as."""

    mode: str
    role: str
    text: str


def check_allowed(ctx: AppContext, now):
    """None when chatting is allowed now, else the reply dictionary for the tablet."""
    availability = limits.check_availability(ctx, now, activity=True)
    if availability.available:
        return None
    return {
        "ok": False,
        "unavailable": True,
        **claude.ksenia_reply(availability.message),
        "availability": availability.to_dict(),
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


def build_system_prompt(ctx: AppContext, session, now):
    """The prompt with the parent's instructions, today's bones and the child's progress."""
    with ctx.database.transaction() as tx:
        rows = context_messages(ctx, tx, session)
    return claude.system_prompt(
        ctx.settings.get("dodatkowe_instrukcje"),
        bones.can_award_today(ctx, now),
        progress.summary(ctx, session, rows[0].time if rows else None, now),
    )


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


def store_reply(ctx: AppContext, session, day, mode, parsed, result, model):
    """Saves Ksenia's answer with its token counts."""
    with ctx.database.transaction() as tx:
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


def record_usage(ctx: AppContext, provider, result, now):
    """Adds the call's tokens to the usage counters the provider uses."""
    keys = provider.usage_keys
    ctx.database.usage_add(keys.tokens_in, result.tokens_in, now)
    ctx.database.usage_add(keys.tokens_out, result.tokens_out, now)
    if keys.cache_read:
        ctx.database.usage_add(keys.cache_read, result.cache_read, now)
    if keys.cache_write:
        ctx.database.usage_add(keys.cache_write, result.cache_write, now)


def award_bone(ctx: AppContext, bone, now=None) -> bones.Award:
    """Counts a new bone when Ksenia gave one and today's limit allows it."""
    return bones.award(ctx, bone, now)


def chat(
    ctx: AppContext, text, mode=Mode.CHAT, photo_b64=None, photo_file=None, new=False, now=None
):
    """The main chat logic. Returns a dictionary to send to the tablet."""
    now = now or time.time()
    provider = ctx.provider()
    if not provider.is_configured():
        raise claude.ChatError(provider.missing_message)
    unavailable = check_allowed(ctx, now)
    if unavailable:
        return unavailable
    message = prepare_message(text, mode, photo_b64)

    day = _date_of(format_time(Format.DATE_TIME, now))
    with ctx.database.transaction() as tx:
        session = current_session(ctx, tx, now, new)
        messages = merge_user_message(build_context(ctx, tx, session), message, photo_b64)
        store_question(tx, session, message, photo_file, now)

    result = provider.ask(build_system_prompt(ctx, session, now), messages)
    parsed = claude.parse_reply(result.reply)
    store_reply(ctx, session, day, message.mode, parsed, result, provider.model_label(result.model))
    record_usage(ctx, provider, result, now)
    progress.record(ctx, session, parsed, now)
    award = award_bone(ctx, parsed.kosteczka, now)
    return {
        "ok": True,
        **parsed.model_dump(exclude=claude.DIARY_FIELDS),
        "kosteczka": award.awarded,
        "kosteczki": award.total,
        "bones_balance": bones.balance(ctx, now).balance,
        "sesja": session,
        "availability": limits.check_availability(ctx).to_dict(),
    }


MAX_PHOTO = 4_000_000
JPEG_HEADER = b"\xff\xd8\xff"


def chat_from_request(ctx: AppContext, data):
    """The /api/chat request body → one chat turn: saves the photo (unless she may not chat now) and
    picks the mode."""
    b64 = photo_file = None
    if data.get("zdjecie"):
        if not limits.check_availability(ctx).available:
            b64 = None  # she will not chat anyway – do not save the photo
        else:
            b64, photo_file = save_photo(ctx, data["zdjecie"])
    mode = Mode.PHOTO if photo_file else str(data.get("tryb") or Mode.CHAT)
    return chat(
        ctx,
        str(data.get("tekst") or ""),
        mode,
        photo_b64=b64,
        photo_file=photo_file,
        new=bool(data.get("new")),
    )


def save_photo(ctx: AppContext, b64, now=None):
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
    os.makedirs(os.path.join(ctx.paths.photos_dir, day), exist_ok=True)
    with open(os.path.join(ctx.paths.photos_dir, day, name), "wb") as f:
        f.write(data)
    return base64.b64encode(data).decode("ascii"), day + "/" + name


def photo_path(ctx: AppContext, relative):
    """Safe path to a photo in dane/zdjecia (without leaving the folder)."""
    p = os.path.realpath(os.path.join(ctx.paths.photos_dir, str(relative or "")))
    base = os.path.realpath(ctx.paths.photos_dir)
    if not p.startswith(base + os.sep) or not p.lower().endswith(".jpg") or not os.path.isfile(p):
        return None
    return p


def record_error(ctx: AppContext, text):
    ctx.last_error.update(time=format_time(Format.DATE_TIME), text=text)
    print("%s  Błąd rozmowy: %s" % (format_time(Format.HOUR_MINUTE_SECOND), text))


def end_sessions(ctx: AppContext):
    ctx.database.close_sessions()


def tablet_status(ctx: AppContext):
    values = ctx.settings.values
    s = limits.check_availability(ctx).to_dict()
    s.update(
        {
            "version": VERSION,
            "chat": chat_configured(ctx),
            "cloud_voices": bool(values["azure_klucz"] or values["elevenlabs_klucz"]),
            "pin": bool(values.get("pin_rodzica")),
            "zagadywanie": bool(values.get("zagadywanie")),
            "stt": ctx.settings.setting("stt"),
            "stt_azure": bool(values["azure_klucz"]),
            "zywa_rozmowa": bool(values.get("zywa_rozmowa")),
            "glos": values.get("glos_tabletu") or "",
            "wysokosc": values.get("glos_wysokosc", settings.DEFAULTS["glos_wysokosc"]),
            "szybkosc": values.get("glos_szybkosc", settings.DEFAULTS["glos_szybkosc"]),
            **bones.balance(ctx).to_dict(),
            "wardrobe_worn": bones.worn(ctx),
            "messages_today": limits.messages_today(ctx),
            "limit_dzienny": ctx.settings.int_setting("limit_dzienny"),
        }
    )
    return s
