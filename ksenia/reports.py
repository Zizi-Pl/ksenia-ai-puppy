"""Parent panel data: conversations by day, usage and cost report."""

from typing import Any

from constants import Format, Time, Usage
from ksenia import conversation, limits, openai_compat, settings
from ksenia.context import AppContext
from utils import clamp, format_time

# --- parent panel: conversations, usage, export ------------------------------
MAX_MESSAGES = 5000  # most messages in one response and in an export
DEFAULT_MESSAGES = 1000
MAX_HISTORY, DEFAULT_HISTORY = 500, 100
MAX_PREVIOUS_MONTH_ROWS = 60


def chat_days(ctx: AppContext):
    return [
        {
            "dzien": d.day,
            "messages": d.messages,
            "photos": d.photos,
            "conversations": d.conversations,
            "from": d.first_time,
            "to": d.last_time,
        }
        for d in ctx.database.chat_days()
    ]


def history_entries(ctx: AppContext, limit):
    """The recently read-aloud texts, newest first (the limit is clamped to 1..MAX_HISTORY)."""
    entries = ctx.database.history(clamp(limit, 1, MAX_HISTORY))
    return [
        {"czas": e.time, "tekst": e.text, "glos": e.voice, "z_pamieci": e.from_cache}
        for e in entries
    ]


def parent_messages(
    ctx: AppContext, day=None, limit=DEFAULT_MESSAGES, date_from=None, date_to=None
):
    """Messages in time order (for a day or a range of days)."""
    limit = clamp(limit, 1, MAX_MESSAGES)
    return [
        {
            "id": m.id,
            "sesja": m.session_id,
            "czas": m.time,
            "rola": m.role,
            "tekst": m.text,
            "tryb": m.mode,
            "emocja": m.emotion,
            "zdjecie": m.photo,
        }
        for m in ctx.database.messages(day, date_from, date_to, limit)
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


def usage_report(ctx: AppContext):
    month = format_time(Format.MONTH)
    u = ctx.database.usage_of_month(month)
    price = model_price(ctx.settings.get("model"), settings.MODELS[0]["price"])
    by_model, earlier = ctx.database.usage_report_rows(month, MAX_PREVIOUS_MONTH_ROWS)
    cost = 0.0
    for usage in by_model:
        price_in, price_out = model_price(usage.model, price)
        tokens_in, cache_read, cache_write = (
            usage.tokens_in or 0,
            usage.cache_read or 0,
            usage.cache_write or 0,
        )
        regular = max(0, tokens_in - cache_read - cache_write)
        input_cost_tokens = (
            regular + CACHE_WRITE_MULTIPLIER * cache_write + CACHE_READ_MULTIPLIER * cache_read
        )
        cost += (
            input_cost_tokens / TOKENS_PER_PRICE * price_in
            + (usage.tokens_out or 0) / TOKENS_PER_PRICE * price_out
        )
    previous_months: dict[str, dict[str, Any]] = {}
    for row in earlier:
        previous_months.setdefault(row.month, {})[row.kind] = row.amount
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
        "messages_today": limits.messages_today(ctx),
        "limit_dzienny": ctx.settings.int_setting("limit_dzienny"),
        # all bones ever earned (the tablet shows the spendable balance, bones_balance, instead)
        "kosteczki": conversation.bone_count(ctx),
        "availability": limits.check_availability(ctx).to_dict(),
        "last_error": dict(ctx.last_error) if ctx.last_error["time"] else None,
        "previous": [
            {"miesiac": earlier_month, **v}
            for earlier_month, v in sorted(previous_months.items(), reverse=True)
        ],
    }
