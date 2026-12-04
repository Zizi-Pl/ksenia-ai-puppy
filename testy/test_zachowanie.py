# -*- coding: utf-8 -*-
"""Testy utrwalające szczegóły zachowania: walidacja ustawień, zapytania do usług głosu, teksty z aplikacji.

Usługi są podstawione – nie trzeba kluczy ani internetu.
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402,F401  (must precede ksenia_serwer)
import ksenia_serwer as ks  # noqa: E402
import narzedzia  # noqa: E402

ks.Obsluga.log_message = lambda *a: None


def ustawienia_testowe(**zmiany):
    ks.USTAWIENIA.clear()
    ks.USTAWIENIA.update(dict(ks.DOMYSLNE))
    ks.USTAWIENIA.update({"anthropic_klucz": "sk-test", "godzina_od": "00:00", "godzina_do": "00:00"})
    ks.USTAWIENIA.update(zmiany)


def wyczysc_baze():
    with ks.db() as con:
        for t in ("wiadomosci", "sesje", "zuzycie", "stan", "historia"):
            con.execute("DELETE FROM " + t)


class TestZapisUstawien(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ks.ThreadingHTTPServer(("127.0.0.1", 0), ks.Obsluga)
        cls.url = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        ustawienia_testowe(pin_rodzica="1234", azure_klucz="az-stary")
        self.token = ks.nowy_token()

    def zapisz(self, dane):
        req = urllib.request.Request(self.url + "/api/ustawienia", data=json.dumps(dane).encode("utf-8"),
                                     headers={"X-Token": self.token}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_przeksztalcenia_wartosci(self):
        kod, d = self.zapisz({
            "azure_glosy": " a , ,b ", "limit_dzienny": -5, "przerwa_min": "", "zabawa_max_min": None,
            "port": "9000", "zagadywanie": "tak", "zywa_rozmowa": "nie", "https": 1,
            "glos_domyslny": "g" * 400, "glos_tabletu": 12, "glos_wysokosc": "0.1", "glos_szybkosc": 1.234,
            "azure_klucz": " ab c\n", "elevenlabs_klucz": "••xy z", "nieznane": "x"})
        self.assertEqual((kod, d), (200, {"ok": True}))
        u = ks.USTAWIENIA
        self.assertEqual(u["azure_glosy"], ["a", "b"])
        self.assertEqual((u["limit_dzienny"], u["przerwa_min"], u["zabawa_max_min"], u["port"]), (0, 30, 30, 9000))
        self.assertIs(u["zagadywanie"], True)
        self.assertIs(u["zywa_rozmowa"], False)
        self.assertIs(u["https"], True)
        self.assertEqual(u["glos_domyslny"], "g" * 300)
        self.assertEqual(u["glos_tabletu"], "12")
        self.assertEqual((u["glos_wysokosc"], u["glos_szybkosc"]), (0.5, 1.23))
        self.assertEqual((u["azure_klucz"], u["elevenlabs_klucz"]), ("abc", "xyz"))
        self.assertNotIn("nieznane", u)
        with open(ks.SETTINGS_FILE, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["azure_klucz"], "abc")
        self.assertFalse(os.path.exists(ks.SETTINGS_FILE + ".tmp"))

    def test_lista_glosow_i_maska(self):
        self.zapisz({"azure_glosy": ["x ", "", 5 * "y"], "azure_klucz": ks.MASKA})
        self.assertEqual(ks.USTAWIENIA["azure_glosy"], ["x", "yyyyy"])
        self.assertEqual(ks.USTAWIENIA["azure_klucz"], "az-stary")

    def test_komunikaty_bledow(self):
        for dane, komunikat in (
                ({"pin_rodzica": "123456789"}, "PIN to od 4 do 8 cyfr."),
                ({"pin_rodzica": "abcd"}, "PIN to od 4 do 8 cyfr."),
                ({"anthropic_klucz": "zly"},
                 "Klucz Anthropic powinien zaczynać się od sk-ant-. Sprawdź, czy wkleiłeś cały klucz."),
                ({"limit_dzienny": "dużo"}, "Pole limit_dzienny musi być liczbą."),
                ({"glos_wysokosc": []}, "Wysokość i szybkość głosu to liczby."),
                ({"godzina_od": "7"}, "Godzinę wpisz jako GG:MM, np. 07:00."),
                ({"stt": "x"}, "Nieznany sposób rozpoznawania mowy.")):
            self.assertEqual(self.zapisz(dane), (400, {"blad": komunikat}), dane)

    def test_kolejnosc_bledow_i_brak_czesciowego_zapisu(self):
        przed = dict(ks.USTAWIENIA)
        # PIN sprawdzany najpierw, potem pola w kolejności DOMYSLNE
        self.assertEqual(self.zapisz({"port": "x", "pin_rodzica": "1"})[1]["blad"], "PIN to od 4 do 8 cyfr.")
        self.assertEqual(self.zapisz({"stt": "x", "godzina_od": "x", "port": "x", "model": "m"})[1]["blad"],
                         "Pole port musi być liczbą.")
        self.assertEqual(self.zapisz({"stt": "x", "godzina_od": "x", "model": "m"})[1]["blad"],
                         "Godzinę wpisz jako GG:MM, np. 07:00.")
        self.assertEqual(ks.USTAWIENIA, przed)


class TestUslugiGlosu(unittest.TestCase):
    def setUp(self):
        ustawienia_testowe(azure_klucz="az", elevenlabs_klucz="el")
        self.zapytania = []
        self.odpowiedz = b"mp3"

    def _http(self, req, timeout=30):
        self.zapytania.append((req, timeout))
        return self.odpowiedz

    def test_azure_tts(self):
        with mock.patch.object(ks, "_http", self._http):
            self.assertEqual(ks.azure_tts("a<b", "pl-PL-ZofiaNeural", 1.35, 0.9), b"mp3")
        req, czas = self.zapytania[0]
        self.assertEqual(req.full_url, "https://westeurope.tts.speech.microsoft.com/cognitiveservices/v1")
        self.assertEqual((req.get_method(), czas), ("POST", 30))
        self.assertEqual(req.data.decode("utf-8"),
                         "<speak version='1.0' xml:lang='pl-PL'><voice name='pl-PL-ZofiaNeural'>"
                         "<prosody pitch='+18%' rate='-10%'>a&lt;b</prosody></voice></speak>")
        self.assertEqual(dict(req.header_items()), {
            "Ocp-apim-subscription-key": "az", "Content-type": "application/ssml+xml",
            "X-microsoft-outputformat": "audio-24khz-48kbitrate-mono-mp3", "User-agent": "KseniaSerwer"})

    def test_eleven_tts(self):
        with mock.patch.object(ks, "_http", self._http):
            ks.eleven_tts("Hau", "glos1", 1.0, 1.0)
        req, czas = self.zapytania[0]
        self.assertEqual(req.full_url,
                         "https://api.elevenlabs.io/v1/text-to-speech/glos1?output_format=mp3_44100_128")
        self.assertEqual((req.get_method(), czas), ("POST", 60))
        self.assertEqual(json.loads(req.data), {"text": "Hau", "model_id": "eleven_multilingual_v2"})
        self.assertEqual(dict(req.header_items()),
                         {"Xi-api-key": "el", "Content-type": "application/json", "Accept": "audio/mpeg"})

    def test_azure_stt(self):
        self.odpowiedz = b'{"RecognitionStatus": "Success", "DisplayText": " Hej "}'
        with mock.patch.object(ks, "_http", self._http):
            self.assertEqual(ks.azure_stt(b"wav"), "Hej")
            self.odpowiedz = b'{"RecognitionStatus": "NoMatch"}'
            self.assertEqual(ks.azure_stt(b"wav"), "")
            self.odpowiedz = b""
            with self.assertRaisesRegex(ks.BladGlosu, r"Azure nie rozpoznał mowy \(None\)\."):
                ks.azure_stt(b"wav")
        req, czas = self.zapytania[0]
        self.assertEqual(req.full_url,
                         "https://westeurope.stt.speech.microsoft.com/speech/recognition/conversation/"
                         "cognitiveservices/v1?language=pl-PL&format=simple&profanity=masked")
        self.assertEqual((req.data, czas), (b"wav", 30))
        self.assertEqual(dict(req.header_items()), {
            "Ocp-apim-subscription-key": "az", "Accept": "application/json",
            "Content-type": "audio/wav; codecs=audio/pcm; samplerate=16000"})

    def test_brak_kluczy(self):
        ks.USTAWIENIA.update(azure_klucz="", elevenlabs_klucz="")
        for wywolanie, komunikat in (
                (lambda: ks.azure_tts("a", "g", 1, 1), "Brak klucza Azure w ustawieniach."),
                (lambda: ks.eleven_tts("a", "g", 1, 1), "Brak klucza ElevenLabs w ustawieniach."),
                (lambda: ks.azure_stt(b""),
                 "Brak klucza Azure w ustawieniach – rozpoznawanie mowy przez serwer nie działa.")):
            with self.assertRaises(ks.BladGlosu) as blad:
                wywolanie()
            self.assertEqual(str(blad.exception), komunikat)

    def test_lista_glosow(self):
        ks.USTAWIENIA["azure_glosy"] = ["pl-PL-ZofiaNeural"]
        self.odpowiedz = b'{"voices": [{"voice_id": "v1", "name": "Ala"}]}'
        ks._eleven_cache["czas"] = 0
        try:
            with mock.patch.object(ks, "_http", self._http):
                self.assertEqual(ks.lista_glosow(), [
                    {"id": "azure:pl-PL-ZofiaNeural", "nazwa": "Zofia (Azure)", "wysokosc": True},
                    {"id": "eleven:v1", "nazwa": "Ala (ElevenLabs)", "wysokosc": False}])
                ks.lista_glosow()
        finally:
            ks._eleven_cache.update(czas=0, lista=[])
        self.assertEqual(len(self.zapytania), 1)                     # druga lista z pamięci
        req, czas = self.zapytania[0]
        self.assertEqual((req.full_url, czas), ("https://api.elevenlabs.io/v1/voices", 15))
        self.assertEqual(dict(req.header_items()), {"Xi-api-key": "el"})

    def test_eleven_nie_zalezy_od_wysokosci(self):
        wyczysc_baze()
        wywolania = []
        with mock.patch.dict(ks.DOSTAWCY, {"eleven": lambda *a: wywolania.append(a) or b"x"}):
            tekst = "Wspólny cache %f" % time.time()
            self.assertEqual(ks.mow(tekst, "eleven:v", 1.5, 0.7), (b"x", False))
            self.assertEqual(ks.mow(tekst, "eleven:v", 1.0, 1.0), (b"x", True))
        self.assertEqual(wywolania, [(tekst, "v", 1.0, 1.0)])
        self.assertEqual(ks.zuzycie_miesiac()["tts_eleven"], len(tekst))
        self.assertEqual([f for f in os.listdir(ks.CACHE_DIR) if f.endswith(".tmp")], [])


class TestTekstyAplikacji(unittest.TestCase):
    def setUp(self):
        ustawienia_testowe()
        wyczysc_baze()
        self.wiadomosci = []
        oryg = ks.zapytaj_claude
        self.addCleanup(setattr, ks, "zapytaj_claude", oryg)
        ks.zapytaj_claude = lambda s, w, m, k: self.wiadomosci.append(w) or ({"tekst": " ", "emocja": "x"}, 1, 1)

    def test_notatki_i_odpowiedz_domyslna(self):
        d = ks.rozmowa("", "zagaduje")
        self.assertEqual(self.wiadomosci[0][-1]["content"],
                         "[Notatka] Dziecko od dłuższej chwili nic nie mówi. Zagadnij je krótko: "
                         "zaproponuj zagadkę, ciekawostkę o AI albo którąś z gier.")
        self.assertEqual(list(d), ["ok", "tekst", "emocja", "kosteczka", "czeka_na_odpowiedz", "kosteczki",
                                   "sesja", "stan"])
        self.assertEqual((d["tekst"], d["emocja"], d["kosteczka"], d["czeka_na_odpowiedz"]),
                         ("Hau! Nie wiem, co powiedzieć. Spróbujesz inaczej?", "spokoj", False, False))
        ks.rozmowa("", "zagadka", nowa=True)
        self.assertEqual(self.wiadomosci[1][-1]["content"], "[Notatka] Dziecko wybrało grę: Zagadka. Zacznij ją.")
        html = ks.eksport_html()
        self.assertIn("<div class='m n'><div class='t'>Aplikacja · ", html)
        self.assertIn(" · Ksenia zagaduje</div>Dziecko od dłuższej chwili", html)
        self.assertIn("<div class='m k'><div class='t'>Ksenia · ", html)
        self.assertNotIn("[Notatka]", html)
        self.assertEqual([w["rola"] for w in ks.rozmowy_rodzica()], ["notatka", "ksenia", "notatka", "ksenia"])
        self.assertEqual(ks.dni_rozmow()[0]["wiadomosci"], 2)
        self.assertEqual(ks.wiadomosci_dzis(), 2)

    def test_odpowiedz_gdy_niedostepna(self):
        t = time.time()
        ks.stan_zapisz("zabawa", {"start": None, "ostatnio": None, "przerwa_do": t + 600})
        d = ks.rozmowa("Hej")
        wroc = time.strftime("%H:%M", time.localtime(t + 600))
        komunikat = "Bawimy się już długo, więc idę na krótki spacer. Wróć do mnie o %s! Hau!" % wroc
        self.assertEqual(list(d), ["ok", "niedostepna", "tekst", "emocja", "kosteczka", "czeka_na_odpowiedz",
                                   "stan"])
        self.assertEqual((d["tekst"], d["emocja"], d["stan"]["wroc_o"]), (komunikat, "spokoj", wroc))

    def test_przerwa_po_zabawie_i_wznowienie(self):
        ks.USTAWIENIA.update(zabawa_max_min=1, przerwa_min=10)
        t = time.time()
        ks.sprawdz_dostepnosc(t, aktywnosc=True)
        s = ks.sprawdz_dostepnosc(t + 61, aktywnosc=True)
        wroc = time.strftime("%H:%M", time.localtime(t + 661))
        self.assertEqual((s["powod"], s["komunikat"]),
                         ("przerwa", "Bawimy się już długo, więc idę na krótki spacer. Wróć do mnie o %s! Hau!" % wroc))
        ks.wznow()
        self.assertEqual(ks.stan_pobierz("zabawa"), {"start": None, "ostatnio": None, "przerwa_do": None})

    def test_dlugosci_blokady_pin(self):
        ks._proby_pin.clear()
        self.addCleanup(ks._proby_pin.clear)
        with mock.patch.object(time, "time", return_value=1000.0):
            czasy = []
            for _ in range(10):
                ks.zla_proba_pin("ip")
                czasy.append(ks.blokada_pin("ip"))
        self.assertEqual(czasy, [0, 0, 0, 0, 60, 120, 240, 480, 900, 900])


class TestNarzedzia(unittest.TestCase):
    def test_zapis_atomowy_nie_psuje_pliku_przy_bledzie(self):
        folder = tempfile.TemporaryDirectory(prefix="ksenia_zapis_")
        self.addCleanup(folder.cleanup)
        sciezka = os.path.join(folder.name, "plik")
        with narzedzia.zapis_atomowy(sciezka) as f:
            f.write(b"stare")
        with self.assertRaises(RuntimeError):
            with narzedzia.zapis_atomowy(sciezka) as f:
                f.write(b"pol")
                raise RuntimeError
        with open(sciezka, "rb") as f:
            self.assertEqual(f.read(), b"stare")

    def test_adres_lan_bez_sieci(self):
        with mock.patch.object(ks, "adres_wyjsciowy", side_effect=OSError):
            self.assertEqual(ks.adres_lan(), "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
