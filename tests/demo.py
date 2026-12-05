# -*- coding: utf-8 -*-
"""Demo mode: Ksenia's server with a fake Claude (no key and no cost).

Run:  python tests\\demo.py   →  http://localhost:8799
Data goes to a temporary folder, so Ksenia's real data is safe.
"""
import itertools
import os
import sys
import tempfile

os.environ["KSENIA_DANE"] = tempfile.mkdtemp(prefix="ksenia_demo_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ksenia_server as ks  # noqa: E402

REPLIES = itertools.cycle([
    ("Liście żółkną, bo jesienią drzewo przestaje robić zielony chlorofil. Wtedy widać żółte barwniki, które były w liściu cały czas.", "zamyslenie", False, True),
    ("Zgadza się, siedem razy osiem to pięćdziesiąt sześć. Kosteczka dla ciebie.", "duma", True, True),
    ("Ojej, naprawdę? Tego się nie spodziewałam!", "zdziwienie", False, True),
    ("Hau hau! Ale super zabawa!", "radosc", False, False),
    ("Szkoda, że jest ci smutno. Może przytulisz się do mamy?", "smutek", False, False),
])


def fake_claude(system, messages, model, key):
    text, emotion, bone, awaits = next(REPLIES)
    return {"tekst": text, "emocja": emotion, "kosteczka": bone, "czeka_na_odpowiedz": awaits}, 100, 20


ks.ask_claude = fake_claude
ks.SETTINGS.update({"anthropic_klucz": "demo", "port": int(os.environ.get("KSENIA_PORT", "8799")),
                    "godzina_od": "00:00", "godzina_do": "00:00", "https": False})
ks.main()
