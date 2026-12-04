# -*- coding: utf-8 -*-
"""Testy funkcji używanych przez ikonkę w zasobniku: przerwa rodzica, strona QR, ikonki, stan."""
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("KSENIA_DANE", tempfile.mkdtemp(prefix="ksenia_test_"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ksenia_serwer as ks  # noqa: E402
import zasobnik  # noqa: E402


class TestZasobnik(unittest.TestCase):
    def setUp(self):
        ks.USTAWIENIA.clear()
        ks.USTAWIENIA.update(dict(ks.DOMYSLNE))
        ks.USTAWIENIA.update({"godzina_od": "00:00", "godzina_do": "00:00"})
        ks.wznow()

    def tearDown(self):
        ks.wznow()

    def test_przerwa_na_minuty_i_wznowienie(self):
        teraz = time.time()
        do = ks.wstrzymaj(30, teraz)
        self.assertAlmostEqual(do, teraz + 1800, delta=1)
        s = ks.sprawdz_dostepnosc(teraz + 60)
        self.assertFalse(s["dostepna"])
        self.assertEqual(s["powod"], "pauza")
        self.assertIn("Wrócę o", s["komunikat"])
        self.assertTrue(ks.sprawdz_dostepnosc(teraz + 1801)["dostepna"])
        ks.wstrzymaj(30, teraz)
        ks.wznow()
        self.assertTrue(ks.sprawdz_dostepnosc(teraz + 60)["dostepna"])

    def test_przerwa_do_jutra(self):
        ks.USTAWIENIA["godzina_od"] = "07:00"
        ks.USTAWIENIA["godzina_do"] = "23:59"
        teraz = time.mktime(time.strptime("2026-12-04 18:00", "%Y-%m-%d %H:%M"))
        do = ks.wstrzymaj(None, teraz)
        self.assertEqual(time.strftime("%Y-%m-%d %H:%M", time.localtime(do)), "2026-12-05 07:00")
        s = ks.sprawdz_dostepnosc(teraz + 60)
        self.assertIn("jutro o 07:00", s["komunikat"])

    def test_rozmowa_w_przerwie_nie_idzie_do_claude(self):
        wywolania = []
        oryg = ks.zapytaj_claude
        ks.zapytaj_claude = lambda *a: wywolania.append(a) or ({"tekst": "x", "emocja": "spokoj",
                                                                "kosteczka": False, "czeka_na_odpowiedz": False}, 1, 1)
        ks.USTAWIENIA["anthropic_klucz"] = "sk-test"
        try:
            ks.wstrzymaj(15)
            d = ks.rozmowa("Hej")
            self.assertFalse(d["ok"])
            self.assertEqual(wywolania, [])
        finally:
            ks.zapytaj_claude = oryg

    def test_dodatkowe_minuty(self):
        ks.USTAWIENIA.update({"zabawa_max_min": 30, "przerwa_min": 30})
        t = time.mktime(time.strptime("2026-12-04 10:00", "%Y-%m-%d %H:%M"))
        for minuta in range(0, 30, 5):
            ks.sprawdz_dostepnosc(t + minuta * 60, aktywnosc=True)
        self.assertFalse(ks.sprawdz_dostepnosc(t + 30 * 60, aktywnosc=True)["dostepna"])     # przerwa
        s = ks.dodaj_minuty(15, t + 31 * 60)                                                 # rodzic daje 15 min
        self.assertTrue(s["dostepna"])
        self.assertEqual(s["zabawa_zostalo_min"], 15)
        self.assertTrue(ks.sprawdz_dostepnosc(t + 40 * 60, aktywnosc=True)["dostepna"])
        self.assertFalse(ks.sprawdz_dostepnosc(t + 47 * 60, aktywnosc=True)["dostepna"])     # minęło 15 min
        # w trakcie zabawy: dodanie przesuwa koniec
        ks.wznow()
        ks.sprawdz_dostepnosc(t + 100 * 60, aktywnosc=True)
        s = ks.dodaj_minuty(10, t + 110 * 60)
        self.assertEqual(s["zabawa_zostalo_min"], 30)        # 20 zostało + 10
        # dodanie minut kończy też pauzę rodzica
        ks.wstrzymaj(60, t + 111 * 60)
        self.assertTrue(ks.dodaj_minuty(5, t + 112 * 60)["dostepna"])

    def test_strona_qr(self):
        html = ks.polacz_html()
        self.assertIn("<svg", html)
        self.assertIn(ks.adres_lan(), html)

    def test_ikonki(self):
        for pauza in (False, True):
            im = zasobnik.narysuj_ikone(pauza, 64)
            self.assertEqual(im.size, (64, 64))
            self.assertEqual(im.getpixel((32, 4))[2] > 150, True)      # niebieska obwódka u góry
        self.assertNotEqual(zasobnik.narysuj_ikone(False).tobytes(), zasobnik.narysuj_ikone(True).tobytes())

    def test_teksty_menu(self):
        self.assertIn("Ksenia dostępna", zasobnik.tekst_stanu())
        ks.wstrzymaj(15)
        self.assertIn("Przerwa do", zasobnik.tekst_stanu())
        self.assertIn("Wiadomości dziś", zasobnik.tekst_wiadomosci())
        ks.TABLET.update(ip="192.168.1.50", czas=time.time())
        self.assertEqual(zasobnik.tekst_tabletu(), "📱 Tablet: połączony")

    def test_dymek(self):
        ks.TABLET.update(ip="192.168.1.50", czas=time.time())
        d = zasobnik.dymek()
        self.assertLessEqual(len(d), 127)
        self.assertIn("Tablet: połączony (192.168.1.50)", d)
        self.assertIn(ks.adres_lan(), d)
        ks.CERT.update(port=8443)
        try:
            self.assertIn(":8443 (https)", zasobnik.dymek())
        finally:
            ks.CERT.clear()

    def test_strona_qr_jako_html(self):
        import http.client
        import threading
        srv = ks.ThreadingHTTPServer(("127.0.0.1", 0), ks.Obsluga)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request("GET", "/polacz")
            r = c.getresponse()
            self.assertEqual(r.getheader("Content-Type"), "text/html; charset=utf-8")
            self.assertIn("https) nie działa".encode(), r.read())          # bez https – ostrzeżenie
            c.close()
        finally:
            srv.shutdown(); srv.server_close()

    def test_polecenie_autostartu(self):
        self.assertIn("ksenia_serwer.py", zasobnik._polecenie_startu())


if __name__ == "__main__":
    unittest.main()
