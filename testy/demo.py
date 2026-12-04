# -*- coding: utf-8 -*-
"""Tryb pokazowy: serwer Kseni z udawanym Claude (bez klucza i bez kosztów).

Uruchomienie:  python testy\\demo.py   →  http://localhost:8799
Dane trafiają do folderu tymczasowego, więc prawdziwe dane Kseni są bezpieczne.
"""
import itertools
import os
import sys
import tempfile

os.environ["KSENIA_DANE"] = tempfile.mkdtemp(prefix="ksenia_demo_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ksenia_serwer as ks  # noqa: E402

ODPOWIEDZI = itertools.cycle([
    ("Hau! To świetne pytanie. Jak myślisz, skąd AI wie tak dużo?", "zamyslenie", False, True),
    ("Brawo! Siedem razy osiem to pięćdziesiąt sześć. Dostajesz kosteczkę!", "duma", True, True),
    ("Ojej, naprawdę? Tego się nie spodziewałam!", "zdziwienie", False, True),
    ("Hau hau! Ale super zabawa!", "radosc", False, False),
    ("Szkoda, że jest ci smutno. Może przytulisz się do mamy?", "smutek", False, False),
])


def udawany_claude(system, wiadomosci, model, klucz):
    tekst, emocja, kosteczka, czeka = next(ODPOWIEDZI)
    return {"tekst": tekst, "emocja": emocja, "kosteczka": kosteczka, "czeka_na_odpowiedz": czeka}, 100, 20


ks.zapytaj_claude = udawany_claude
ks.USTAWIENIA.update({"anthropic_klucz": "demo", "port": int(os.environ.get("KSENIA_PORT", "8799")),
                      "godzina_od": "00:00", "godzina_do": "00:00", "https": False})
ks.main()
