"""The child's progress diary: questions Ksenia asked, how the child did, and the summary the AI gets."""

import datetime
import re
from typing import TYPE_CHECKING

from constants import Format, Grade
from ksenia import claude, database
from utils import format_time

if TYPE_CHECKING:  # type only: the context sits above this module
    from ksenia.context import AppContext

REPEAT_AFTER_DAYS = 3  # a question is not repeated earlier; then the wrong ones come back
# the summary goes with every message, so it is kept short (the newest questions stay)
MAX_RECENT, MAX_TO_REPEAT, MAX_KNOWN = 40, 10, 40
MAX_REPORT_ENTRIES = 200


def _question_key(entry):
    """The same question written a little differently (case, spaces, punctuation at the end) is one question."""
    text = re.sub(r"\s+", " ", entry.question).strip(" .?!").casefold()
    return entry.topic, text


def record(ctx: "AppContext", session, reply, now):
    """Notes down what Ksenia's reply says: the grade of the previous answer and the new question."""
    with ctx.database.write_transaction() as tx:
        last = tx.last_progress(session)
        # only the first answer counts: a question solved after a hint still comes back in a few days
        if last and last.grade == Grade.NONE and reply.ocena != Grade.NONE:
            tx.set_progress_grade(last.id, reply.ocena)
        if not reply.pytanie:
            return
        stamp = format_time(Format.DATE_TIME, now)
        new = database.ProgressEntry(0, session, stamp, reply.temat, reply.pytanie, Grade.NONE)
        if last is None or _question_key(last) != _question_key(new):
            tx.add_progress(new)


def _latest(entries):
    """The newest entry of every question, newest first; an unanswered one gives way to an older answer."""
    latest: dict[tuple, database.ProgressEntry] = {}
    for entry in entries:
        known = latest.get(_question_key(entry))
        if known is None or (known.grade == Grade.NONE and entry.grade != Grade.NONE):
            latest[_question_key(entry)] = entry
    return list(latest.values())


def _repeat_day(now):
    """Questions asked on this day or earlier may come back."""
    day = datetime.date.fromtimestamp(now) - datetime.timedelta(days=REPEAT_AFTER_DAYS)
    return day.isoformat()


def _split(entries, now):
    """(recent, to repeat, known) questions, each newest first."""
    limit = _repeat_day(now)
    recent_keys = {_question_key(e) for e in entries if e.day > limit}
    latest = _latest(entries)
    older = [e for e in latest if _question_key(e) not in recent_keys]
    return (
        [e for e in latest if _question_key(e) in recent_keys],
        [e for e in older if e.grade == Grade.BAD],
        [e for e in older if e.grade == Grade.GOOD],
    )


def _listed(entries, limit):
    return "; ".join(
        "%s: %s" % (claude.MODE_NAMES.get(e.topic, e.topic), e.question) for e in entries[:limit]
    )


def summary(ctx: "AppContext", session, since, now):
    """The part of the prompt about the child's progress ("" when there is nothing to say).

    Questions of the current conversation asked from `since` on are left out: the AI sees them in the
    messages, and a prompt changing on every message would never be read from its cache.
    """
    entries = [
        e
        for e in ctx.database.progress()
        if e.session_id != session or (since is not None and e.time < since)
    ]
    recent, to_repeat, known = _split(entries, now)
    lines = [
        title + _listed(group, limit) + "."
        for title, group, limit in (
            ("- Nie pytaj teraz o to (było w ostatnich dniach): ", recent, MAX_RECENT),
            (
                "- Do powtórki (dziecko się pomyliło; wpleć po jednym, gdy trwa pasująca gra): ",
                to_repeat,
                MAX_TO_REPEAT,
            ),
            (
                "- Dziecko już umie (wybieraj raczej coś nowego albo trochę trudniejszego, "
                "a zagadek i ciekawostek stąd nie powtarzaj): ",
                known,
                MAX_KNOWN,
            ),
        )
        if group
    ]
    if not lines:
        return ""
    return "\n".join(
        [
            "POSTĘPY DZIECKA (notatki z poprzednich rozmów; nie czytaj ich na głos i nie wypominaj błędów)",
            *lines,
        ]
    )


def parent_report(ctx: "AppContext"):
    """The diary for the parent panel: counts per topic, questions to repeat and the newest entries."""
    entries = ctx.database.progress()
    topics: dict[str, dict] = {}
    for e in entries:
        row = topics.setdefault(e.topic, {"topic": e.topic, "asked": 0, "good": 0, "bad": 0})
        row["asked"] += 1
        row["good"] += e.grade == Grade.GOOD
        row["bad"] += e.grade == Grade.BAD
    return {
        "repeat_after_days": REPEAT_AFTER_DAYS,
        "topics": list(topics.values()),
        "to_repeat": [
            {"topic": e.topic, "question": e.question}
            for e in _latest(entries)
            if e.grade == Grade.BAD
        ],
        "entries": [
            {"time": e.time, "topic": e.topic, "question": e.question, "grade": e.grade}
            for e in entries[:MAX_REPORT_ENTRIES]
        ],
    }


def clear(ctx: "AppContext"):
    """Forgets the child's progress; the conversations and bones stay."""
    ctx.database.clear_progress()
