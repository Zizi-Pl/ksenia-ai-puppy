# -*- coding: utf-8 -*-
"""Testy serwera Kseni. Usługi Claude i TTS są podstawione – nie trzeba kluczy ani internetu.

Uruchomienie:  python -m unittest discover -s testy -v
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

TMP = tempfile.mkdtemp(prefix="ksenia_test_")
os.environ["KSENIA_DANE"] = TMP
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ksenia_serwer as ks  # noqa: E402

ks.Obsluga.log_message = lambda *a: None   # cisza w logu testów
ORYG_CLAUDE = ks.zapytaj_claude
atexit.register(shutil.rmtree, ks.DATA_DIR, True)   # sprzątanie po wszystkich testach


class PodstawionyClaude:
    """Udaje Claude: zapamiętuje zapytania i zwraca przygotowaną odpowiedź."""

    def __init__(self):
        self.wywolania = []
        self.odpowiedz = {"tekst": "Hau! Cześć!", "emocja": "radosc", "kosteczka": False,
                          "czeka_na_odpowiedz": True}

    def __call__(self, system, wiadomosci, model, klucz):
        self.wywolania.append({"system": system, "wiadomosci": json.loads(json.dumps(wiadomosci)),
                               "model": model, "klucz": klucz})
        return dict(self.odpowiedz), 120, 30


class TestSerwer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ks.ThreadingHTTPServer(("127.0.0.1", 0), ks.Obsluga)
        cls.url = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.tts_wywolania = []

        def tts(tekst, glos, wys, szy):
            cls.tts_wywolania.append(tekst)
            return b"ID3-udawane-mp3-" + tekst.encode("utf-8")
        ks.DOSTAWCY["azure"] = tts

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        ks.zapytaj_claude = ORYG_CLAUDE

    def setUp(self):
        ks.USTAWIENIA.clear()
        ks.USTAWIENIA.update(dict(ks.DOMYSLNE))
        ks.USTAWIENIA.update({"anthropic_klucz": "sk-test", "azure_klucz": "az-test",
                              "godzina_od": "00:00", "godzina_do": "00:00"})   # cała doba
        with ks.db() as con:
            for t in ("wiadomosci", "sesje", "zuzycie", "stan", "historia"):
                con.execute("DELETE FROM " + t)
        self.claude = PodstawionyClaude()
        ks.zapytaj_claude = self.claude
        self.tts_wywolania.clear()

    # pomocnicze
    def get(self, sciezka, token=None):
        req = urllib.request.Request(self.url + sciezka, headers={"X-Token": token} if token else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def zaloguj(self, pin="1234"):
        ks.USTAWIENIA["pin_rodzica"] = pin
        kod, d = self.post_json("/api/zaloguj", {"pin": pin})
        self.assertEqual(kod, 200, d)
        return d["token"]

    def post(self, sciezka, dane, token=None):
        nagl = {"Content-Type": "application/json"}
        if token:
            nagl["X-Token"] = token
        req = urllib.request.Request(self.url + sciezka, data=json.dumps(dane).encode("utf-8"),
                                     headers=nagl, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def post_json(self, sciezka, dane, token=None):
        kod, tresc, _ = self.post(sciezka, dane, token)
        return kod, json.loads(tresc)

    # --- strony i status ---
    def test_strony(self):
        for s in ("/", "/ustawienia"):
            kod, tresc, nagl = self.get(s)
            self.assertEqual(kod, 200)
            self.assertIn("text/html", nagl["Content-Type"])
        kod, tresc, _ = self.get("/api/status")
        d = json.loads(tresc)
        self.assertTrue(d["rozmowa"])
        self.assertTrue(d["dostepna"])

    def test_pwa(self):
        kod, tresc, nagl = self.get("/manifest.webmanifest")
        self.assertEqual(kod, 200)
        self.assertIn("manifest+json", nagl["Content-Type"])
        m = json.loads(tresc)
        self.assertEqual(m["display"], "fullscreen")
        for ikona in m["icons"]:
            kod, png, nagl = self.get(ikona["src"])
            self.assertEqual((kod, nagl["Content-Type"], png[:4]), (200, "image/png", b"\x89PNG"))
        kod, js, nagl = self.get("/sw.js")
        self.assertEqual(kod, 200)
        self.assertIn("javascript", nagl["Content-Type"])

    def test_status_nie_zdradza_kluczy(self):
        kod, tresc, _ = self.get("/api/status")
        self.assertNotIn(b"sk-test", tresc)
        self.assertNotIn(b"az-test", tresc)

    # --- TTS ---
    def test_tts_i_cache(self):
        kod, audio, nagl = self.post("/api/tts", {"tekst": "Hau hau", "glos": "azure:pl-PL-ZofiaNeural"})
        self.assertEqual(kod, 200)
        self.assertEqual(nagl["X-Z-Pamieci"], "0")
        kod, audio2, nagl = self.post("/api/tts", {"tekst": "Hau hau", "glos": "azure:pl-PL-ZofiaNeural"})
        self.assertEqual(nagl["X-Z-Pamieci"], "1")
        self.assertEqual(audio, audio2)
        self.assertEqual(self.tts_wywolania, ["Hau hau"])
        self.assertEqual(ks.zuzycie_miesiac().get("tts_azure"), 7)   # z pamięci się nie liczy

    # --- rozmowa ---
    def test_rozmowa_podstawowa(self):
        kod, d = self.post_json("/api/rozmowa", {"tekst": "Co to jest AI?"})
        self.assertEqual(kod, 200, d)
        self.assertEqual(d["tekst"], "Hau! Cześć!")
        self.assertEqual(d["emocja"], "radosc")
        w = self.claude.wywolania[0]
        self.assertEqual(w["model"], "claude-haiku-5-5")
        self.assertEqual(w["klucz"], "sk-test")
        self.assertIn("Ksenią", w["system"])
        self.assertEqual(w["wiadomosci"], [{"role": "user", "content": "Co to jest AI?"}])
        u = ks.zuzycie_miesiac()
        self.assertEqual((u["claude_we"], u["claude_wy"]), (120, 30))

    def test_kontekst_i_sesje(self):
        self.post_json("/api/rozmowa", {"tekst": "Pierwsze"})
        self.claude.odpowiedz["tekst"] = "Druga odpowiedź"
        self.post_json("/api/rozmowa", {"tekst": "Drugie"})
        role = [m["role"] for m in self.claude.wywolania[1]["wiadomosci"]]
        self.assertEqual(role, ["user", "assistant", "user"])
        # nowa rozmowa = czysty kontekst
        self.post_json("/api/nowa_rozmowa", {})
        self.post_json("/api/rozmowa", {"tekst": "Trzecie"})
        self.assertEqual(len(self.claude.wywolania[2]["wiadomosci"]), 1)
        with ks.db() as con:
            self.assertEqual(con.execute("SELECT COUNT(DISTINCT sesja_id) FROM wiadomosci").fetchone()[0], 2)

    def test_kontekst_ograniczony_do_n(self):
        ks.USTAWIENIA["kontekst_wiadomosci"] = 4
        for i in range(8):
            self.post_json("/api/rozmowa", {"tekst": "Pytanie %d" % i})
        ost = self.claude.wywolania[-1]["wiadomosci"]
        self.assertLessEqual(len(ost), 13)                # najwyżej 3×N wiadomości + bieżące
        self.assertGreaterEqual(len(ost), 4)
        ks.USTAWIENIA["kontekst_wiadomosci"] = 4
        self.post_json("/api/rozmowa", {"tekst": "Pytanie 8"})
        ost = self.claude.wywolania[-1]["wiadomosci"]
        self.assertEqual(ost[-1]["content"], "Pytanie 8")

    def test_poczatek_kontekstu_skacze_a_nie_przesuwa_sie(self):
        # przy N=10 kontekst rośnie do 30, potem skacze do ostatnich 10 i znowu rośnie
        starts = [ks.poczatek_kontekstu(ile, 10) for ile in range(1, 80)]
        self.assertEqual(starts[:30], [0] * 30)
        for ile in range(1, 80):
            s = ks.poczatek_kontekstu(ile, 10)
            self.assertGreaterEqual(ile - s, 10 if ile >= 10 else ile)
            self.assertLessEqual(ile - s, 30)
        # początek zmienia się rzadko (co 20 wiadomości), więc prefiks rozmowy trafia w cache
        self.assertLessEqual(len(set(starts)), 4)

    def test_kontekst_staly_prefiks(self):
        ks.USTAWIENIA["kontekst_wiadomosci"] = 4            # maks. 12 wiadomości w kontekście
        for i in range(8):
            self.post_json("/api/rozmowa", {"tekst": "Pytanie %d" % i})
        w = self.claude.wywolania
        for a, b in zip(w[:5], w[1:6]):                      # dopóki nie ma skoku – stary kontekst jest prefiksem
            self.assertEqual(b["wiadomosci"][:len(a["wiadomosci"])], a["wiadomosci"])
        self.assertLessEqual(max(len(x["wiadomosci"]) for x in w), 13)   # 3×N z historii + bieżące

    def test_liczniki_cache(self):
        tok = self.zaloguj()
        self.claude_zwraca_cache = True
        oryg = self.claude.__class__.__call__
        def z_cache(slf, system, wiadomosci, model, klucz):
            d, we, wy = oryg(slf, system, wiadomosci, model, klucz)
            return d, 1000, 30, {"zapis": 100, "odczyt": 800}
        self.claude.__class__.__call__ = z_cache
        try:
            self.post_json("/api/rozmowa", {"tekst": "Cześć"})
        finally:
            self.claude.__class__.__call__ = oryg
        kod, tresc, _ = self.get("/api/zuzycie", tok)
        d = json.loads(tresc)
        self.assertEqual((d["claude_cache_odczyt"], d["claude_cache_zapis"]), (800, 100))
        oczekiwany = (100 + 1.25 * 100 + 0.1 * 800) / 1e6 * 0.10 + 30 / 1e6 * 0.50
        self.assertAlmostEqual(d["claude_koszt_usd"], oczekiwany, places=6)

    def test_nowa_sesja_po_przerwie(self):
        t = time.time()
        ks.rozmowa("Raz", teraz=t)
        ks.rozmowa("Dwa", teraz=t + 31 * 60)
        self.assertEqual(len(self.claude.wywolania[1]["wiadomosci"]), 1)

    def test_dodatkowe_instrukcje_rodzica(self):
        ks.USTAWIENIA["dodatkowe_instrukcje"] = "Dziecko lubi dinozaury."
        self.post_json("/api/rozmowa", {"tekst": "Cześć"})
        self.assertIn("Dziecko lubi dinozaury.", self.claude.wywolania[0]["system"])

    def test_gra_startuje_notatka(self):
        kod, d = self.post_json("/api/rozmowa", {"tryb": "tabliczka"})
        self.assertEqual(kod, 200)
        tresc = self.claude.wywolania[0]["wiadomosci"][-1]["content"]
        self.assertIn("Tabliczka mnożenia", tresc)
        self.assertTrue(tresc.startswith("[Notatka]"))

    def test_nowe_gry(self):
        for tryb, nazwa in (("angielski", "Angielski"), ("rymy", "Rymy hip-hop"), ("ciekawostki", "Ciekawostki")):
            self.post_json("/api/rozmowa", {"tryb": tryb})
            self.assertIn(nazwa, self.claude.wywolania[-1]["wiadomosci"][-1]["content"])
        self.assertIn("czytaj", ks.PROMPT_SYSTEMOWY)

    def test_instrukcje_startowe(self):
        plik, oryg = ks.SETTINGS_FILE, ks.SETTINGS_FILE
        try:
            ks.SETTINGS_FILE = plik = os.path.join(ks.DATA_DIR, "ustawienia_test.json")
            with open(plik, "w", encoding="utf-8") as f:
                json.dump({"dodatkowe_instrukcje": "", "pin_rodzica": "1234"}, f)
            u = ks.wczytaj_ustawienia()                       # istniejąca instalacja z pustymi instrukcjami
            self.assertEqual(u["dodatkowe_instrukcje"], ks.INSTRUKCJE_STARTOWE)
            self.assertTrue(u["instrukcje_startowe_wpisane"])
            u["dodatkowe_instrukcje"] = ""                    # rodzic świadomie wyczyścił
            ks.zapisz_ustawienia(u)
            self.assertEqual(ks.wczytaj_ustawienia()["dodatkowe_instrukcje"], "")
            with open(plik, "w", encoding="utf-8") as f:
                json.dump({"dodatkowe_instrukcje": "Własne"}, f)
            self.assertEqual(ks.wczytaj_ustawienia()["dodatkowe_instrukcje"], "Własne")   # nie nadpisuje
        finally:
            ks.SETTINGS_FILE = oryg

    def test_kosteczki(self):
        self.claude.odpowiedz["kosteczka"] = True
        self.post_json("/api/rozmowa", {"tekst": "56"})
        kod, d = self.post_json("/api/rozmowa", {"tekst": "42"})
        self.assertEqual(d["kosteczki"], 2)
        kod, tresc, _ = self.get("/api/status")
        self.assertEqual(json.loads(tresc)["kosteczki"], 2)

    def test_zla_emocja_zamieniona(self):
        self.claude.odpowiedz["emocja"] = "wsciekla"
        kod, d = self.post_json("/api/rozmowa", {"tekst": "x"})
        self.assertEqual(d["emocja"], "spokoj")

    def test_brak_klucza(self):
        ks.USTAWIENIA["anthropic_klucz"] = ""
        kod, d = self.post_json("/api/rozmowa", {"tekst": "x"})
        self.assertEqual(kod, 502)
        self.assertIn("klucza Anthropic", d["blad"])

    def test_blad_claude_nie_gubi_pytania(self):
        def zepsuty(*a):
            raise ks.BladRozmowy("Brak połączenia")
        ks.zapytaj_claude = zepsuty
        kod, d = self.post_json("/api/rozmowa", {"tekst": "Pierwsze pytanie"})
        self.assertEqual(kod, 502)
        ks.zapytaj_claude = self.claude
        self.post_json("/api/rozmowa", {"tekst": "Drugie pytanie"})
        w = self.claude.wywolania[0]["wiadomosci"]
        self.assertEqual(len(w), 1)
        self.assertIn("Pierwsze pytanie", w[0]["content"])
        self.assertIn("Drugie pytanie", w[0]["content"])

    # --- limity ---
    def test_godziny(self):
        ks.USTAWIENIA.update({"godzina_od": "07:00", "godzina_do": "20:00"})
        noc = time.mktime(time.strptime("2026-12-04 22:30", "%Y-%m-%d %H:%M"))
        d = ks.rozmowa("Hej", teraz=noc)
        self.assertFalse(d["ok"])
        self.assertEqual(d["stan"]["powod"], "godziny")
        self.assertIn("07:00", d["tekst"])
        self.assertEqual(self.claude.wywolania, [])
        dzien = time.mktime(time.strptime("2026-12-04 10:00", "%Y-%m-%d %H:%M"))
        self.assertTrue(ks.rozmowa("Hej", teraz=dzien)["ok"])

    def test_limit_dzienny(self):
        ks.USTAWIENIA["limit_dzienny"] = 2
        self.assertTrue(self.post_json("/api/rozmowa", {"tekst": "1"})[1]["ok"])
        self.assertTrue(self.post_json("/api/rozmowa", {"tekst": "2"})[1]["ok"])
        kod, d = self.post_json("/api/rozmowa", {"tekst": "3"})
        self.assertFalse(d["ok"])
        self.assertEqual(d["stan"]["powod"], "limit")
        self.assertEqual(len(self.claude.wywolania), 2)

    def test_czas_zabawy_i_przerwa(self):
        ks.USTAWIENIA.update({"zabawa_max_min": 30, "przerwa_min": 30})
        t = time.mktime(time.strptime("2026-12-04 10:00", "%Y-%m-%d %H:%M"))
        for minuta in range(0, 30, 5):                     # 25 minut zabawy – jeszcze można
            self.assertTrue(ks.sprawdz_dostepnosc(t + minuta * 60, aktywnosc=True)["dostepna"])
        s = ks.sprawdz_dostepnosc(t + 30 * 60, aktywnosc=True)
        self.assertFalse(s["dostepna"])
        self.assertEqual(s["powod"], "przerwa")
        self.assertEqual(s["wroc_o"], "11:00")
        self.assertFalse(ks.sprawdz_dostepnosc(t + 45 * 60)["dostepna"])
        self.assertTrue(ks.sprawdz_dostepnosc(t + 61 * 60, aktywnosc=True)["dostepna"])

    def test_naturalna_przerwa_zeruje_zabawe(self):
        ks.USTAWIENIA.update({"zabawa_max_min": 30, "przerwa_min": 30})
        t = time.time()
        ks.sprawdz_dostepnosc(t, aktywnosc=True)
        ks.sprawdz_dostepnosc(t + 20 * 60, aktywnosc=True)
        # 40 minut bez używania, potem znów 20 minut – bez przerwy wymuszonej
        self.assertTrue(ks.sprawdz_dostepnosc(t + 60 * 60, aktywnosc=True)["dostepna"])
        self.assertTrue(ks.sprawdz_dostepnosc(t + 80 * 60, aktywnosc=True)["dostepna"])

    def test_obecnosc(self):
        kod, d = self.post_json("/api/obecnosc", {})
        self.assertEqual(kod, 200)
        self.assertTrue(d["dostepna"])

    # --- ustawienia ---
    def test_ustawienia_pin_i_maski(self):
        tok = self.zaloguj()
        self.assertEqual(self.get("/api/ustawienia")[0], 403)               # bez logowania
        self.assertEqual(self.get("/api/ustawienia", "zly-token")[0], 403)
        kod, tresc, _ = self.get("/api/ustawienia", tok)
        d = json.loads(tresc)
        self.assertEqual(d["anthropic_klucz"], ks.MASKA)
        self.assertEqual(d["pin_rodzica"], ks.MASKA)
        self.assertNotIn(b"sk-test", tresc)
        kod, d = self.post_json("/api/ustawienia", {"anthropic_klucz": ks.MASKA, "pin_rodzica": ks.MASKA,
                                                    "limit_dzienny": "25", "godzina_od": "08:30",
                                                    "model": "claude-sonnet-5-5"}, tok)
        self.assertEqual(kod, 200, d)
        self.assertEqual(ks.USTAWIENIA["anthropic_klucz"], "sk-test")
        self.assertEqual(ks.USTAWIENIA["pin_rodzica"], "1234")
        self.assertEqual(ks.USTAWIENIA["limit_dzienny"], 25)
        self.assertEqual(ks.USTAWIENIA["model"], "claude-sonnet-5-5")
        self.assertEqual(self.post_json("/api/ustawienia", {"godzina_do": "dwudziesta"}, tok)[0], 400)
        self.assertEqual(self.post_json("/api/ustawienia", {"pin_rodzica": "12"}, tok)[0], 400)
        self.assertEqual(self.post_json("/api/ustawienia", {"limit_dzienny": "5"})[0], 403)

    def test_glos_zapisany_na_serwerze(self):
        tok = self.zaloguj()
        kod, d = self.post_json("/api/ustawienia", {"glos_tabletu": "cloud:azure:pl-PL-ZofiaNeural",
                                                    "glos_wysokosc": 1.6, "glos_szybkosc": "0.9"}, tok)
        self.assertEqual(kod, 200, d)
        kod, tresc, _ = self.get("/api/status")                  # każde urządzenie dostaje to samo
        s = json.loads(tresc)
        self.assertEqual((s["glos"], s["wysokosc"], s["szybkosc"]), ("cloud:azure:pl-PL-ZofiaNeural", 1.6, 0.9))
        self.assertEqual(self.post_json("/api/ustawienia", {"glos_wysokosc": 9}, tok)[0], 200)
        self.assertEqual(ks.USTAWIENIA["glos_wysokosc"], 2.0)    # przycięte do zakresu
        self.assertEqual(self.post_json("/api/ustawienia", {"glos_szybkosc": "szybko"}, tok)[0], 400)
        self.assertEqual(self.post_json("/api/ustawienia", {"glos_tabletu": "x"})[0], 403)   # bez PIN-u nie

    def test_zapis_klucza_anthropic(self):
        tok = self.zaloguj()
        # przeglądarka wpisała zapisany PIN w pole klucza – nie nadpisujemy klucza
        kod, d = self.post_json("/api/ustawienia", {"anthropic_klucz": "1234"}, tok)
        self.assertEqual(kod, 400)
        self.assertIn("sk-ant-", d["blad"])
        self.assertEqual(ks.USTAWIENIA["anthropic_klucz"], "sk-test")
        # spacje i entery z kopiowania znikają
        kod, d = self.post_json("/api/ustawienia", {"anthropic_klucz": "  sk-ant-api03-abc\n def "}, tok)
        self.assertEqual(kod, 200, d)
        self.assertEqual(ks.USTAWIENIA["anthropic_klucz"], "sk-ant-api03-abcdef")
        # kropki z pola maski nie zastępują klucza
        self.post_json("/api/ustawienia", {"anthropic_klucz": "•••••"}, tok)
        self.assertEqual(ks.USTAWIENIA["anthropic_klucz"], "sk-ant-api03-abcdef")
        # klucz wklejony za kropkami maski – zapisuje się sam klucz
        kod, d = self.post_json("/api/ustawienia", {"anthropic_klucz": ks.MASKA + "sk-ant-api03-nowy"}, tok)
        self.assertEqual(kod, 200, d)
        self.assertEqual(ks.USTAWIENIA["anthropic_klucz"], "sk-ant-api03-nowy")

    def test_sprawdz_klucz(self):
        tok = self.zaloguj()
        self.assertEqual(self.post_json("/api/sprawdz_klucz", {"klucz": "x"})[0], 403)
        kod, d = self.post_json("/api/sprawdz_klucz", {"klucz": "zly"}, tok)
        self.assertEqual(kod, 400)
        oryg = ks.sprawdz_klucz_anthropic
        ks.sprawdz_klucz_anthropic = lambda k, m: "OK %s %s" % (k, m)
        try:
            kod, d = self.post_json("/api/sprawdz_klucz", {"klucz": ks.MASKA, "model": "claude-haiku-5-5"}, tok)
            self.assertEqual(d["komunikat"], "OK sk-test claude-haiku-5-5")      # maska = zapisany klucz
        finally:
            ks.sprawdz_klucz_anthropic = oryg

    def test_pierwszy_pin(self):
        ks.USTAWIENIA["pin_rodzica"] = ""
        kod, d = self.post_json("/api/zaloguj", {"pin": ""})
        self.assertTrue(d.get("ustaw_pin"))
        self.assertEqual(self.post_json("/api/ustaw_pin", {"pin": "abc"})[0], 400)
        kod, d = self.post_json("/api/ustaw_pin", {"pin": "2468"})
        self.assertEqual(kod, 200)
        self.assertEqual(self.get("/api/ustawienia", d["token"])[0], 200)
        self.assertEqual(self.post_json("/api/ustaw_pin", {"pin": "1111"})[0], 403)   # drugi raz nie wolno
        self.assertEqual(ks.USTAWIENIA["pin_rodzica"], "2468")

    def test_blokada_po_zlych_pinach(self):
        ks.USTAWIENIA["pin_rodzica"] = "1234"
        ks._proby_pin.clear()
        for _ in range(5):
            self.assertEqual(self.post_json("/api/zaloguj", {"pin": "0000"})[0], 403)
        kod, d = self.post_json("/api/zaloguj", {"pin": "1234"})             # nawet dobry PIN czeka
        self.assertEqual(kod, 429)
        ks._proby_pin.clear()
        self.assertEqual(self.post_json("/api/zaloguj", {"pin": "1234"})[0], 200)

    def test_wyloguj(self):
        tok = self.zaloguj()
        self.assertEqual(self.post_json("/api/wyloguj", {}, tok)[0], 200)
        self.assertEqual(self.get("/api/ustawienia", tok)[0], 403)

    # --- mówienie (Azure STT przez serwer) ---
    def _wav(self, sekundy=1.0):
        import struct
        dane = b"\x00\x00" * int(16000 * sekundy)
        return (b"RIFF" + struct.pack("<I", 36 + len(dane)) + b"WAVEfmt " +
                struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) + b"data" +
                struct.pack("<I", len(dane)) + dane)

    def _post_wav(self, dane):
        req = urllib.request.Request(self.url + "/api/stt", data=dane, method="POST",
                                     headers={"Content-Type": "audio/wav"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_stt_azure(self):
        oryg = ks.azure_stt
        nagrania = []
        ks.azure_stt = lambda wav: nagrania.append(wav) or "Ile to siedem razy osiem?"
        try:
            kod, d = self._post_wav(self._wav(2))
            self.assertEqual(kod, 200, d)
            self.assertEqual(d["tekst"], "Ile to siedem razy osiem?")
            self.assertEqual(len(nagrania), 1)
            self.assertEqual(ks.zuzycie_miesiac().get("stt_azure_s"), 2)
            kod, d = self._post_wav(b"to nie jest wav, tylko tekst udajacy nagranie" * 3)
            self.assertEqual(kod, 400)
            kod, d = self._post_wav(b"")
            self.assertEqual(kod, 400)
        finally:
            ks.azure_stt = oryg

    def test_stt_bez_klucza(self):
        ks.USTAWIENIA["azure_klucz"] = ""
        kod, d = self._post_wav(self._wav(1))
        self.assertEqual(kod, 502)
        self.assertIn("Azure", d["blad"])

    def test_status_mowa(self):
        kod, tresc, _ = self.get("/api/status")
        d = json.loads(tresc)
        self.assertEqual(d["stt"], "przegladarka")
        self.assertTrue(d["stt_azure"])
        self.assertTrue(d["zywa_rozmowa"])
        tok = self.zaloguj()
        self.assertEqual(self.post_json("/api/ustawienia", {"stt": "google"}, tok)[0], 400)
        self.assertEqual(self.post_json("/api/ustawienia", {"stt": "azure", "zywa_rozmowa": False}, tok)[0], 200)
        self.assertEqual(ks.USTAWIENIA["stt"], "azure")
        self.assertFalse(ks.USTAWIENIA["zywa_rozmowa"])

    # --- zdjęcia ---
    JPEG = b"\xff\xd8\xff\xe0" + b"udawany-jpeg" * 50 + b"\xff\xd9"

    def test_zdjecie_do_claude_i_dla_rodzica(self):
        import base64
        tok = self.zaloguj()
        b64 = "data:image/jpeg;base64," + base64.b64encode(self.JPEG).decode()
        kod, d = self.post_json("/api/rozmowa", {"zdjecie": b64})
        self.assertEqual(kod, 200, d)
        tresc = self.claude.wywolania[0]["wiadomosci"][-1]["content"]
        self.assertEqual(tresc[0]["type"], "image")
        self.assertEqual(tresc[0]["source"]["media_type"], "image/jpeg")
        self.assertEqual(base64.b64decode(tresc[0]["source"]["data"]), self.JPEG)
        self.assertEqual(tresc[1], {"type": "text", "text": "Co to jest?"})
        # zdjęcie zapisane i widoczne dla rodzica przy rozmowie
        kod, tresc, _ = self.get("/api/rozmowy", tok)
        wpis = [w for w in json.loads(tresc) if w["rola"] == "dziecko"][0]
        self.assertEqual(wpis["tryb"], "zdjecie")
        self.assertTrue(wpis["zdjecie"].endswith(".jpg"))
        self.assertTrue(os.path.isfile(os.path.join(ks.DATA_DIR, "zdjecia", wpis["zdjecie"])))
        # obrazek w panelu: token w adresie (znacznik <img> nie wysyła nagłówków)
        kod, jpg, nagl = self.get("/api/zdjecie?t=%s&plik=%s" % (tok, wpis["zdjecie"]))
        self.assertEqual((kod, jpg, nagl["Content-Type"]), (200, self.JPEG, "image/jpeg"))
        self.assertEqual(self.get("/api/zdjecie?t=zly&plik=" + wpis["zdjecie"])[0], 403)
        # eksport zawiera zdjęcie wbudowane w plik
        kod, html, nagl = self.get("/api/eksport", tok)
        self.assertEqual(kod, 200)
        self.assertIn("attachment", nagl["Content-Disposition"])
        self.assertIn(base64.b64encode(self.JPEG), html)
        # w kolejnym pytaniu zdjęcie nie jest wysyłane drugi raz
        self.post_json("/api/rozmowa", {"tekst": "Czy to kot?"})
        hist = self.claude.wywolania[1]["wiadomosci"]
        self.assertIsInstance(hist[0]["content"], str)
        self.assertIn("zdjęcie", hist[0]["content"])

    def test_zdjecie_z_pytaniem(self):
        import base64
        self.post_json("/api/rozmowa", {"zdjecie": base64.b64encode(self.JPEG).decode(), "tekst": "Jaki to ptak?"})
        self.assertEqual(self.claude.wywolania[0]["wiadomosci"][-1]["content"][1]["text"], "Jaki to ptak?")

    def test_zdjecie_zle(self):
        import base64
        kod, d = self.post_json("/api/rozmowa", {"zdjecie": base64.b64encode(b"GIF89a....").decode()})
        self.assertEqual(kod, 502)
        self.assertIn("JPEG", d["blad"])
        kod, d = self.post_json("/api/rozmowa", {"zdjecie": "@@@ to nie base64 @@@"})
        self.assertEqual(kod, 502)
        self.assertEqual(self.claude.wywolania, [])

    def test_zdjecie_bez_wychodzenia_z_folderu(self):
        tok = self.zaloguj()
        for zla in ("../ustawienia.json", "..\\ksenia.db", "C:/Windows/win.ini", "../../ksenia_serwer.py"):
            self.assertEqual(self.get("/api/zdjecie?plik=" + urllib.request.quote(zla), tok)[0], 404, zla)

    def test_rozmowy_dla_rodzica(self):
        tok = self.zaloguj()
        self.post_json("/api/rozmowa", {"tekst": "Ile to siedem razy osiem?"})
        kod, tresc, _ = self.get("/api/rozmowy", tok)
        d = json.loads(tresc)
        self.assertEqual([w["rola"] for w in d], ["dziecko", "ksenia"])
        self.assertEqual(self.get("/api/rozmowy")[0], 403)

    def test_dni_i_rozmowy_dnia(self):
        tok = self.zaloguj()
        wczoraj = time.time() - 86400
        ks.rozmowa("Wczorajsze", teraz=wczoraj)
        self.post_json("/api/rozmowa", {"tekst": "Dzisiejsze"})
        kod, tresc, _ = self.get("/api/dni", tok)
        dni = json.loads(tresc)
        self.assertEqual([d["dzien"] for d in dni], [time.strftime("%Y-%m-%d"),
                                                     time.strftime("%Y-%m-%d", time.localtime(wczoraj))])
        self.assertEqual(dni[0]["wiadomosci"], 1)
        kod, tresc, _ = self.get("/api/rozmowy?dzien=" + dni[1]["dzien"], tok)
        self.assertEqual([w["tekst"] for w in json.loads(tresc)][0], "Wczorajsze")
        kod, html, _ = self.get("/api/eksport?od=%s&do=%s" % (dni[0]["dzien"], dni[0]["dzien"]), tok)
        self.assertIn("Dzisiejsze".encode(), html)
        self.assertNotIn("Wczorajsze".encode(), html)

    def test_eksport_ucieka_html(self):
        tok = self.zaloguj()
        self.post_json("/api/rozmowa", {"tekst": "<script>alert(1)</script>"})
        kod, html, _ = self.get("/api/eksport", tok)
        self.assertNotIn(b"<script>alert", html)
        self.assertIn(b"&lt;script&gt;", html)

    def test_zuzycie(self):
        tok = self.zaloguj()
        self.post_json("/api/rozmowa", {"tekst": "Cześć"})
        self.post("/api/tts", {"tekst": "Liczę znaki %f" % time.time(), "glos": "azure:pl-PL-ZofiaNeural"})
        kod, tresc, _ = self.get("/api/zuzycie", tok)
        d = json.loads(tresc)
        self.assertEqual((d["claude_we"], d["claude_wy"]), (120, 30))
        self.assertGreater(d["tts_azure_znaki"], 10)
        self.assertEqual(d["tts_azure_limit"], 500000)
        self.assertAlmostEqual(d["claude_koszt_usd"], 120 / 1e6 * 0.10 + 30 / 1e6 * 0.50, places=6)

    def test_odblokuj_przerwe(self):
        tok = self.zaloguj()
        ks.stan_zapisz("zabawa", {"start": None, "ostatnio": None, "przerwa_do": time.time() + 600})
        self.assertFalse(ks.sprawdz_dostepnosc()["dostepna"])
        self.assertEqual(self.post_json("/api/odblokuj", {})[0], 403)
        kod, d = self.post_json("/api/odblokuj", {}, tok)
        self.assertTrue(d["stan"]["dostepna"])


class TestPrawdziwyClaudeBezSieci(unittest.TestCase):
    """Sprawdza, że prawdziwa funkcja buduje poprawne zapytanie do SDK (SDK podstawione)."""

    def test_parametry_zapytania(self):
        import types
        zlapane = {}

        class Odp:
            stop_reason = "end_turn"
            usage = types.SimpleNamespace(input_tokens=10, output_tokens=5, cache_creation_input_tokens=0,
                                          cache_read_input_tokens=90)
            content = [types.SimpleNamespace(type="text", text=json.dumps(
                {"tekst": "Hau", "emocja": "radosc", "kosteczka": False, "czeka_na_odpowiedz": False}))]

        class Msg:
            def create(self, **kw):
                zlapane.update(kw)
                return Odp()

        class Klient:
            def __init__(self, **kw):
                zlapane["klient"] = kw
                self.messages = Msg()
                self.beta = types.SimpleNamespace(messages=Msg())

        import anthropic
        oryg = anthropic.Anthropic
        anthropic.Anthropic = Klient
        try:
            dane, we, wy, cache = ORYG_CLAUDE("system", [{"role": "user", "content": "x"}],
                                                  "claude-haiku-5-5", "sk-x")
            self.assertEqual(dane["tekst"], "Hau")
            self.assertEqual((we, wy), (100, 5))
            self.assertEqual(cache, {"zapis": 0, "odczyt": 90})
            self.assertEqual(zlapane["cache_control"], {"type": "ephemeral"})
            self.assertEqual(zlapane["klient"]["api_key"], "sk-x")
            self.assertEqual(zlapane["output_config"]["format"]["type"], "json_schema")
            self.assertNotIn("fallbacks", zlapane)
            zlapane.clear()
            ORYG_CLAUDE("s", [{"role": "user", "content": "x"}], "claude-opus-5-5", "k")
            self.assertEqual(zlapane["fallbacks"], "default")
            Odp.stop_reason = "refusal"
            dane = ORYG_CLAUDE("s", [{"role": "user", "content": "x"}], "claude-haiku-5-5", "k")[0]
            self.assertIn("mamą", dane["tekst"])
        finally:
            anthropic.Anthropic = oryg


if __name__ == "__main__":
    unittest.main()

