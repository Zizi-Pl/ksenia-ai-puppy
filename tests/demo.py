"""Demo mode: Ksenia's server with a fake Claude (no key and no cost).

Run:  python tests\\demo.py   →  http://localhost:8799
Data goes to a temporary folder, so Ksenia's real data is safe.
"""

import itertools
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ksenia import app, claude, settings  # noqa: E402

settings.init(tempfile.mkdtemp(prefix="ksenia_demo_"))

REPLIES = itertools.cycle(
    [
        ("Hau! To świetne pytanie. Jak myślisz, skąd AI wie tak dużo?", "zamyslenie", False, True),
        (
            "Brawo! Siedem razy osiem to pięćdziesiąt sześć. Dostajesz kosteczkę!",
            "duma",
            True,
            True,
        ),
        ("Ojej, naprawdę? Tego się nie spodziewałam!", "zdziwienie", False, True),
        ("Hau hau! Ale super zabawa!", "radosc", False, False),
        ("Szkoda, że jest ci smutno. Może przytulisz się do mamy?", "smutek", False, False),
    ]
)


def fake_claude(system, messages, model, key):
    text, emotion, bone, awaits = next(REPLIES)
    return (
        {"tekst": text, "emocja": emotion, "kosteczka": bone, "czeka_na_odpowiedz": awaits},
        100,
        20,
    )


claude.ask_claude = fake_claude
settings.SETTINGS.update(
    {
        "anthropic_klucz": "demo",
        "port": int(os.environ.get("KSENIA_PORT", "8799")),
        "godzina_od": "00:00",
        "godzina_do": "00:00",
        "https": False,
    }
)
app.main()
