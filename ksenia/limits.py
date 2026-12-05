"""Parental limits: opening hours, daily message limit, play time, pauses and extra minutes."""

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from constants import Format, Reason, StateKey, Time
from ksenia import settings
from utils import clamp, format_time

if TYPE_CHECKING:  # type only: the context sits above this module
    from ksenia.context import AppContext

# --- limits: hours, daily limit, play time ----------------------------------
MAX_PARENT_PAUSE_MIN = Time.MINUTES_PER_DAY
MAX_EXTRA_MIN = 10 * Time.MINUTES_PER_HOUR
MIN_NATURAL_BREAK_S = 5 * Time.SECONDS_PER_MINUTE  # a shorter silence never resets the play counter


def _minutes_of_day(hhmm):
    try:
        h, m = str(hhmm).split(":")
        return int(h) * Time.MINUTES_PER_HOUR + int(m)
    except Exception:
        return None


def messages_today(ctx: "AppContext", now=None):
    day = format_time(Format.DATE, now or time.time())
    return ctx.database.messages_today(day)


def _empty_play():
    """Play state: since when it lasts, when the last activity was and until when the break lasts."""
    return {"start": None, "ostatnio": None, "przerwa_do": None}


def _play_state(ctx: "AppContext"):
    return ctx.database.get_state(StateKey.PLAY, _empty_play())


@dataclass
class Availability:
    """Whether Ksenia may chat now: reason is a constant from Reason (None when available), back_at the time she
    returns, play_left_min the minutes of play left (only when a play limit runs)."""

    available: bool = True
    reason: str | None = None
    message: str = ""
    back_at: str | None = None
    play_left_min: int | None = None

    def block(self, reason, message, back_at=None):
        self.available = False
        self.reason = reason
        self.message = message
        self.back_at = back_at

    def block_for_break(self, until):
        """The break that follows playing for too long."""
        when = format_time(Format.HOUR_MINUTE, until)
        self.block(
            Reason.BREAK,
            "Bawimy się już długo, więc idę na krótki spacer. Wróć do mnie o %s! Hau!" % when,
            when,
        )

    def to_dict(self):
        """The JSON form (play_left_min only when set)."""
        data: dict[str, object] = {
            "available": self.available,
            "reason": self.reason,
            "message": self.message,
            "back_at": self.back_at,
        }
        if self.play_left_min is not None:
            data["play_left_min"] = self.play_left_min
        return data


TOMORROW = "tomorrow"  # /api/pause: break until tomorrow instead of a number of minutes


def parse_pause_minutes(value):
    """Minutes of the parent's break from a request (None = until tomorrow). Raises ValueError/TypeError
    when it is not a number."""
    if value in (None, "", TOMORROW):
        return None
    return clamp(int(value), 1, MAX_PARENT_PAUSE_MIN)


def parse_added_minutes(value):
    """Minutes to add to the play time from a request. Raises ValueError/TypeError if not at least 1."""
    minutes = int(value)
    if minutes < 1:
        raise ValueError(minutes)
    return minutes


def pause(ctx: "AppContext", minutes=None, now=None):
    """The parent starts a break: for the given number of minutes or (None) until tomorrow's start hour."""
    now = now or time.time()
    if minutes:
        until = now + minutes * Time.SECONDS_PER_MINUTE
    else:
        start = _minutes_of_day(ctx.settings.get("godzina_od"))
        if start is None:  # 0 is a valid start hour (midnight)
            start = _minutes_of_day(settings.DEFAULTS["godzina_od"])
        lt = time.localtime(now + Time.SECONDS_PER_DAY)
        hour, minute = divmod(start, Time.MINUTES_PER_HOUR)
        until = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hour, minute, 0, 0, 0, -1))
    ctx.database.set_state(StateKey.PARENT_PAUSE, until)
    return until


def resume(ctx: "AppContext"):
    ctx.database.set_state(StateKey.PARENT_PAUSE, None)
    ctx.database.set_state(StateKey.PLAY, _empty_play())


def add_minutes(ctx: "AppContext", minutes, now=None):
    """The parent grants extra play minutes: ends the break and leaves (at least) that many minutes until the next one."""
    now = now or time.time()
    minutes = clamp(int(minutes), 1, MAX_EXTRA_MIN)
    ctx.database.set_state(StateKey.PARENT_PAUSE, None)
    play_s = ctx.settings.int_setting("zabawa_max_min") * Time.SECONDS_PER_MINUTE
    play = _play_state(ctx)
    if play_s:
        if play.get("przerwa_do") and now < play["przerwa_do"] or not play.get("start"):
            # during a break (or with no play in progress): exactly this many minutes remain
            play.update(
                start=now - play_s + minutes * Time.SECONDS_PER_MINUTE,
                ostatnio=now,
                przerwa_do=None,
            )
        else:
            play["start"] = (
                play["start"] + minutes * Time.SECONDS_PER_MINUTE
            )  # during play: move the end by this many minutes
            play["ostatnio"] = now
        ctx.database.set_state(StateKey.PLAY, play)
    return check_availability(ctx, now)


def check_availability(ctx: "AppContext", now=None, activity=False) -> Availability:
    """Whether Ksenia may chat now. activity=True counts this moment as play time.

    Returns an Availability.
    """
    now = now or time.time()
    config = ctx.settings.values
    result = Availability()

    # 0. break set by the parent (from the tray icon)
    paused_until = ctx.database.get_state(StateKey.PARENT_PAUSE)
    if paused_until and now < paused_until:
        is_tomorrow = time.localtime(paused_until).tm_yday != time.localtime(now).tm_yday
        back_time = format_time(Format.HOUR_MINUTE, paused_until)
        when = ("jutro o %s" if is_tomorrow else "o %s") % back_time
        result.block(
            Reason.PAUSE, "Teraz mam przerwę i odpoczywam. Wrócę %s! Hau!" % when, back_time
        )
        return result

    # 1. availability hours
    start, end = (
        _minutes_of_day(config.get("godzina_od")),
        _minutes_of_day(config.get("godzina_do")),
    )
    lt = time.localtime(now)
    m = lt.tm_hour * Time.MINUTES_PER_HOUR + lt.tm_min
    if start is not None and end is not None and start != end:
        in_window = start <= m < end if start < end else (m >= start or m < end)
        if not in_window:
            result.block(
                Reason.HOURS,
                "Teraz śpię i odpoczywam. Przyjdź do mnie o %s! Hau!" % config["godzina_od"],
                config["godzina_od"],
            )
            return result

    # 2. daily message limit
    limit = ctx.settings.int_setting("limit_dzienny")
    if limit and messages_today(ctx, now) >= limit:
        result.block(Reason.LIMIT, "Na dzisiaj już się nagadałyśmy. Pobawimy się jutro! Hau!")
        return result

    # 3. continuous play time and break
    play_s = ctx.settings.int_setting("zabawa_max_min") * Time.SECONDS_PER_MINUTE
    break_s = ctx.settings.int_setting("przerwa_min") * Time.SECONDS_PER_MINUTE
    play = _play_state(ctx)
    if play.get("przerwa_do") and now < play["przerwa_do"]:
        result.block_for_break(play["przerwa_do"])
        return result
    if play_s and activity:
        # a longer natural break (at least as long as the required one) resets the play counter
        if (
            not play.get("start")
            or not play.get("ostatnio")
            or now - play["ostatnio"] >= max(break_s, MIN_NATURAL_BREAK_S)
        ):
            play["start"] = now
        play["ostatnio"] = now
        play["przerwa_do"] = None
        if now - play["start"] >= play_s:
            play.update(start=None, ostatnio=None, przerwa_do=now + break_s if break_s else None)
            ctx.database.set_state(StateKey.PLAY, play)
            if break_s:
                result.block_for_break(play["przerwa_do"])
                return result
        ctx.database.set_state(StateKey.PLAY, play)
    if play_s and play.get("start"):
        result.play_left_min = max(
            0, round((play["start"] + play_s - now) / Time.SECONDS_PER_MINUTE)
        )
    return result
