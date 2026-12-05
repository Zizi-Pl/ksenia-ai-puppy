"""Parent panel data: conversations by day, usage and cost report."""

from typing import Any

from constants import Format, Role, Time, Usage
from ksenia import conversation, database, limits, openai_compat, settings, voice
from utils import format_time

# --- parent panel: conversations, usage, export ------------------------------
MAX_MESSAGES = 5000  # most messages in one response and in an export
DEFAULT_MESSAGES = 1000
MAX_HISTORY, DEFAULT_HISTORY = 500, 100
MAX_PREVIOUS_MONTH_ROWS = 60


def chat_days():
    with database.db() as con:
        rows = con.execute(
            "SELECT dzien, SUM(rola IN (?,?)), SUM(zdjecie IS NOT NULL), COUNT(DISTINCT sesja_id), "
            # characters 12–16 of the czas column are hour and minute
            "MIN(substr(czas,12,5)), MAX(substr(czas,12,5)) FROM wiadomosci GROUP BY dzien ORDER BY dzien DESC",
            Role.FROM_CHILD,
        ).fetchall()
    return [
        {
            "dzien": day,
            "messages": message_count or 0,
            "photos": photo_count or 0,
            "conversations": session_count,
            "from": first_time,
            "to": last_time,
        }
        for day, message_count, photo_count, session_count, first_time, last_time in rows
    ]


def parent_messages(day=None, limit=DEFAULT_MESSAGES, date_from=None, date_to=None):
    """Messages in time order (for a day or a range of days)."""
    limit = voice._clamp(limit, 1, MAX_MESSAGES)
    conditions, args = [], []
    if day:
        conditions.append("dzien = ?")
        args.append(day)
    if date_from:
        conditions.append("dzien >= ?")
        args.append(date_from)
    if date_to:
        conditions.append("dzien <= ?")
        args.append(date_to)
    sql = (
        "SELECT id, sesja_id, czas, rola, tekst, tryb, emocja, zdjecie FROM wiadomosci %s "
        "ORDER BY id DESC LIMIT ?" % ("WHERE " + " AND ".join(conditions) if conditions else "")
    )
    with database.db() as con:
        rows = con.execute(sql, args + [limit]).fetchall()[::-1]
    return [
        {
            "id": message_id,
            "sesja": session_id,
            "czas": stamp,
            "rola": role,
            "tekst": text,
            "tryb": mode,
            "emocja": emotion,
            "zdjecie": photo,
        }
        for message_id, session_id, stamp, role, text, mode, emotion, photo in rows
    ]


AZURE_TTS_FREE = 500_000  # characters per month on the F0 plan
AZURE_STT_FREE_S = 5 * Time.SECONDS_PER_HOUR  # seconds per month on the F0 plan
# Anthropic pricing: prices in MODELS are per million tokens; cache read and cache write (5 min) as a fraction
# of the input price
TOKENS_PER_PRICE = 1e6
CACHE_WRITE_MULTIPLIER = 1.25
CACHE_READ_MULTIPLIER = 0.1


def model_price(model, default):
    if str(model or "").startswith(
        (openai_compat.LOCAL_MODEL_PREFIX, openai_compat.OPENAI_MODEL_PREFIX)
    ):
        # LM Studio costs nothing; OpenAI is billed on platform.openai.com (not part of the Claude cost)
        return [0.0, 0.0]
    return next((m["price"] for m in settings.MODELS if m["id"] == model), default)


def usage_report():
    month = format_time(Format.MONTH)
    u = database.monthly_usage(month)
    price = model_price(settings.SETTINGS.get("model"), settings.MODELS[0]["price"])
    with database.db() as con:
        by_model = con.execute(
            "SELECT model, SUM(tokeny_we), SUM(tokeny_wy), SUM(cache_odczyt), "
            "SUM(cache_zapis) FROM wiadomosci WHERE rola=? AND substr(dzien,1,7)=? "
            "GROUP BY model",
            (Role.KSENIA, month),
        ).fetchall()
        earlier = con.execute(
            "SELECT miesiac, rodzaj, ilosc FROM zuzycie WHERE miesiac<>? "
            "ORDER BY miesiac DESC LIMIT ?",
            (month, MAX_PREVIOUS_MONTH_ROWS),
        ).fetchall()
    cost = 0.0
    for model, tokens_in, tokens_out, cache_read, cache_write in by_model:
        price_in, price_out = model_price(model, price)
        tokens_in, cache_read, cache_write = tokens_in or 0, cache_read or 0, cache_write or 0
        regular = max(0, tokens_in - cache_read - cache_write)
        input_cost_tokens = (
            regular + CACHE_WRITE_MULTIPLIER * cache_write + CACHE_READ_MULTIPLIER * cache_read
        )
        cost += (
            input_cost_tokens / TOKENS_PER_PRICE * price_in
            + (tokens_out or 0) / TOKENS_PER_PRICE * price_out
        )
    previous_months: dict[str, dict[str, Any]] = {}
    for earlier_month, kind, amount in earlier:
        previous_months.setdefault(earlier_month, {})[kind] = amount
    return {
        "miesiac": month,
        "tts_azure_znaki": u.get(Usage.TTS_AZURE, 0),
        "tts_azure_limit": AZURE_TTS_FREE,
        "tts_eleven_znaki": u.get(Usage.TTS_ELEVEN, 0),
        "stt_azure_s": u.get(Usage.STT_AZURE_S, 0),
        "stt_azure_limit_s": AZURE_STT_FREE_S,
        "claude_we": u.get(Usage.CLAUDE_IN, 0),
        "claude_wy": u.get(Usage.CLAUDE_OUT, 0),
        "claude_cost_usd": round(cost, 6),
        "claude_cache_odczyt": u.get(Usage.CLAUDE_CACHE_READ, 0),
        "claude_cache_zapis": u.get(Usage.CLAUDE_CACHE_WRITE, 0),
        "local_in": u.get(Usage.LOCAL_IN, 0),
        "local_out": u.get(Usage.LOCAL_OUT, 0),
        "openai_in": u.get(Usage.OPENAI_IN, 0),
        "openai_out": u.get(Usage.OPENAI_OUT, 0),
        "messages_today": limits.messages_today(),
        "limit_dzienny": settings.int_setting("limit_dzienny"),
        "kosteczki": conversation.bone_count(),
        "availability": limits.check_availability(),
        "last_error": conversation.LAST_ERROR if conversation.LAST_ERROR["time"] else None,
        "previous": [
            {"miesiac": earlier_month, **v}
            for earlier_month, v in sorted(previous_months.items(), reverse=True)
        ],
    }
