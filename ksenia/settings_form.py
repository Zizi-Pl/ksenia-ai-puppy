"""Validating and merging settings saved from the parent panel."""

from typing import TYPE_CHECKING

from constants import AiProvider, Stt
from ksenia import auth, claude, limits, openai_compat, settings, voice
from utils import clamp

if TYPE_CHECKING:  # type only: the context sits above this module
    from ksenia.context import AppContext

MAX_VOICE_ID = 300


# --- saving settings from the parent panel ----------------------------------
class SettingsError(Exception):
    """A value from the parent panel that cannot be saved."""


_UNCHANGED = object()  # field omitted – the current value stays


def _clean_key(name, v):
    v = "".join(str(v).split())  # without spaces and newlines picked up when copying
    if settings.MASK_CHAR in v:
        # key pasted next to the mask dots – keep only what was pasted
        v = v.replace(settings.MASK_CHAR, "")
        if not v:
            return _UNCHANGED
    if name == "anthropic_klucz" and v and not v.startswith(claude.ANTHROPIC_KEY_PREFIX):
        raise SettingsError(claude.BAD_KEY_PREFIX_MESSAGE + " Sprawdź, czy wkleiłeś cały klucz.")
    return v


def _azure_voice_list(name, v):
    return [
        voice.strip()
        for voice in (v if isinstance(v, list) else str(v).split(","))
        if voice.strip()
    ]


def _non_negative_int(name, v):
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        raise SettingsError("Pole %s musi być liczbą." % name)


MAX_DAILY_BONES = 200  # the same as max= on the field in www/ustawienia.html


def _daily_bones(name, v):
    return min(MAX_DAILY_BONES, _non_negative_int(name, v))


def _voice_slider(name, v):
    try:
        return round(clamp(float(v), voice.VOICE_MIN, voice.VOICE_MAX), 2)
    except (TypeError, ValueError):
        raise SettingsError("Wysokość i szybkość głosu to liczby.")


def _voice_id(name, v):
    return str(v)[:MAX_VOICE_ID]


def _time_hh_mm(name, v):
    if limits._minutes_of_day(v) is None:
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
    try:
        return openai_compat.local_url(v)
    except ValueError as e:
        raise SettingsError(str(e))


def _local_model_name(name, v):
    return str(v).strip()[: openai_compat.MAX_URL_LENGTH]


# setting key → function (key, value) that checks and tidies a value from the panel
SETTING_VALIDATORS = {
    **dict.fromkeys(settings.API_KEY_SETTINGS, _clean_key),
    **dict.fromkeys(settings.NUMERIC_SETTINGS, _non_negative_int),
    **dict.fromkeys(("glos_wysokosc", "glos_szybkosc"), _voice_slider),
    **dict.fromkeys(("glos_tabletu", "glos_domyslny"), _voice_id),
    **dict.fromkeys(("godzina_od", "godzina_do"), _time_hh_mm),
    **dict.fromkeys(
        ("zagadywanie", "zywa_rozmowa", "sprawdz_przed_wyslaniem", "https", "http_dla_tabletu"),
        _yes_no,
    ),
    "kosteczki_dziennie": _daily_bones,
    "azure_glosy": _azure_voice_list,
    "stt": _stt_mode,
    "dostawca_ai": _ai_provider,
    "lmstudio_adres": _local_url,
    "lmstudio_model": _local_model_name,
    "openai_model": _local_model_name,
}


def merge_settings(current, data):
    """New settings after applying the changes from the panel. Raises SettingsError (then nothing should be saved)."""
    if (
        "pin_rodzica" in data
        and data["pin_rodzica"] != settings.MASK
        and not auth.valid_pin(str(data["pin_rodzica"]))
    ):
        raise SettingsError(auth.BAD_PIN_FORMAT_MESSAGE)
    new_settings = dict(current)
    for k in settings.DEFAULTS:
        if k not in data or k in settings.NUMERIC_SETTINGS and data[k] in ("", None):
            continue
        v = data[k]
        if k in settings.SECRET_SETTINGS and v == settings.MASK:  # unchanged – keep the old one
            continue
        if k in SETTING_VALIDATORS:
            v = SETTING_VALIDATORS[k](k, v)
        if v is not _UNCHANGED:
            new_settings[k] = v
    return new_settings


def save(ctx: "AppContext", data):
    """Validates the panel's changes and saves them. Raises SettingsError (then nothing is saved)."""
    ctx.settings.replace(merge_settings(ctx.settings.values, data))
    ctx.voice_cache.expire()
