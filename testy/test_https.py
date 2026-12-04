# -*- coding: utf-8 -*-
"""Testy HTTPS: domowy urząd certyfikacji, certyfikat serwera, przekierowanie z http."""
import http.client
import os
import shutil
import ssl
import sys
import tempfile
import threading
import unittest

os.environ.setdefault("KSENIA_DANE", tempfile.mkdtemp(prefix="ksenia_test_"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import certyfikaty  # noqa: E402
import ksenia_serwer as ks  # noqa: E402
from cryptography import x509  # noqa: E402

ks.Obsluga.log_message = lambda *a: None


class TestCertyfikaty(unittest.TestCase):
    def setUp(self):
        self.kat = tempfile.mkdtemp(prefix="ksenia_cert_")

    def tearDown(self):
        shutil.rmtree(self.kat, ignore_errors=True)

    def _cert(self, nazwa):
        with open(os.path.join(self.kat, nazwa), "rb") as f:
            return x509.load_pem_x509_certificate(f.read())

    def test_tworzy_urzad_i_certyfikat(self):
        info = certyfikaty.przygotuj(self.kat, ips=["192.168.1.10", "127.0.0.1"], hosty=["domowy-pc", "localhost"])
        self.assertTrue(info["nowy_ca"])
        for p in ("ca.key", "ca.crt", "serwer.key", "serwer.crt"):
            self.assertTrue(os.path.isfile(os.path.join(self.kat, p)), p)
        ca = self._cert("ca.crt")
        self.assertTrue(ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        nc = ca.extensions.get_extension_for_class(x509.NameConstraints)
        self.assertTrue(nc.critical)                         # urząd ograniczony do sieci domowej
        dozwolone = {str(n.value) for n in nc.value.permitted_subtrees}
        self.assertIn("192.168.0.0/16", dozwolone)
        self.assertNotIn("0.0.0.0/0", dozwolone)
        srv = self._cert("serwer.crt")
        san = srv.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        self.assertEqual({str(a) for a in san.get_values_for_type(x509.IPAddress)}, {"192.168.1.10", "127.0.0.1"})
        self.assertIn("domowy-pc", san.get_values_for_type(x509.DNSName))
        self.assertEqual(srv.issuer, ca.subject)
        self.assertEqual(len(info["ca_der"]) > 100, True)
        self.assertEqual(info["odcisk"].count(":"), 31)

    def test_nie_odnawia_bez_potrzeby(self):
        certyfikaty.przygotuj(self.kat, ips=["192.168.1.10"], hosty=["domowy-pc"])
        info = certyfikaty.przygotuj(self.kat, ips=["192.168.1.10"], hosty=["domowy-pc"])
        self.assertFalse(info["nowy_ca"])
        self.assertFalse(info["odnowiony"])

    def test_dane_skopiowane_z_innego_komputera(self):
        # urząd powstał na „domowy-pc”, a serwer działa teraz na „inny-pc”
        certyfikaty.przygotuj(self.kat, ips=["192.168.1.10"], hosty=["domowy-pc", "localhost"])
        info = certyfikaty.przygotuj(self.kat, ips=["192.168.1.172"], hosty=["inny-pc", "inny-pc.local", "localhost"])
        self.assertFalse(info["nowy_ca"])                    # tablet z zainstalowanym urzędem dalej działa
        srv = self._cert("serwer.crt")
        san = srv.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        self.assertNotIn("inny-pc", san.get_values_for_type(x509.DNSName))
        self.assertIn("192.168.1.172", {str(a) for a in san.get_values_for_type(x509.IPAddress)})
        # i certyfikat naprawdę przechodzi weryfikację z ograniczeniami nazw
        import ssl
        ctx = ssl.create_default_context(cafile=os.path.join(self.kat, "ca.crt"))
        ctx.check_hostname = False
        srv_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv_ssl.load_cert_chain(os.path.join(self.kat, "serwer.crt"), os.path.join(self.kat, "serwer.key"))
        import socket
        import threading
        lsock = socket.socket(); lsock.bind(("127.0.0.1", 0)); lsock.listen(1)
        port = lsock.getsockname()[1]
        def serwuj():
            c, _ = lsock.accept()
            try:
                srv_ssl.wrap_socket(c, server_side=True).close()
            except Exception:
                c.close()
        t = threading.Thread(target=serwuj, daemon=True); t.start()
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
                ctx.wrap_socket(s, server_hostname="127.0.0.1").close()   # bez „permitted subtree violation”
        finally:
            t.join(5); lsock.close()

    def test_zmiana_ip_odnawia_tylko_serwer(self):
        stary = certyfikaty.przygotuj(self.kat, ips=["192.168.1.10"], hosty=["domowy-pc"])
        nowy = certyfikaty.przygotuj(self.kat, ips=["192.168.1.200"], hosty=["domowy-pc"])
        self.assertFalse(nowy["nowy_ca"])                    # tabletu nie trzeba ruszać
        self.assertTrue(nowy["odnowiony"])
        self.assertEqual(stary["odcisk"], nowy["odcisk"])
        san = self._cert("serwer.crt").extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        self.assertIn("192.168.1.200", {str(a) for a in san.get_values_for_type(x509.IPAddress)})


class TestSerweryHttpIHttps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kat = tempfile.mkdtemp(prefix="ksenia_cert_")
        cls.https = ks.uruchom_https(0, katalog=cls.kat)
        cls.http = ks.ThreadingHTTPServer(("127.0.0.1", 0), ks.Obsluga)
        for s in (cls.https, cls.http):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        cls.port_s = cls.https.server_address[1]
        cls.port = cls.http.server_address[1]

    @classmethod
    def tearDownClass(cls):
        for s in (cls.https, cls.http):
            s.shutdown()
            s.server_close()
        ks.CERT.clear()                                     # nie wpływaj na inne testy
        shutil.rmtree(cls.kat, ignore_errors=True)

    def _http(self, sciezka):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", sciezka)
        r = c.getresponse()
        wynik = r.status, r.read(), r.getheader("Location"), r.getheader("Content-Type")
        c.close()
        return wynik

    def test_https_z_zaufanym_urzedem(self):
        ctx = ssl.create_default_context(cafile=os.path.join(self.kat, "ca.crt"))
        c = http.client.HTTPSConnection("127.0.0.1", self.port_s, context=ctx, timeout=10)
        c.request("GET", "/api/status")
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        r.read()
        c.request("GET", "/")                               # strona dziecka po https – bez przekierowania
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        self.assertIn(b"Ksenia", r.read())
        c.close()

    def test_https_bez_urzedu_odrzucone(self):
        ctx = ssl.create_default_context()                  # tablet bez zainstalowanego certyfikatu
        c = http.client.HTTPSConnection("127.0.0.1", self.port_s, context=ctx, timeout=10)
        with self.assertRaises(ssl.SSLError):
            c.request("GET", "/api/status")
        c.close()

    def test_http_przekierowuje_strony(self):
        kod, _, gdzie, _ = self._http("/ustawienia")
        self.assertEqual(kod, 302)
        self.assertEqual(gdzie, "https://127.0.0.1:%d/ustawienia" % self.port_s)

    def test_http_strona_certyfikatu_i_plik(self):
        kod, tresc, _, typ = self._http("/instaluj-certyfikat")
        self.assertEqual(kod, 200)
        self.assertIn("Zainstaluj".encode("utf-8"), tresc)
        kod, der, _, typ = self._http("/ksenia-ca.crt")
        self.assertEqual((kod, typ), (200, "application/x-x509-ca-cert"))
        x509.load_der_x509_certificate(der)                 # poprawny certyfikat DER dla Androida
        kod, tresc, _, _ = self._http("/api/status")         # API nie jest przekierowywane
        self.assertEqual(kod, 200)

    def test_zapasowy_port_https(self):
        import socket
        zajety = socket.socket()
        zajety.bind(("0.0.0.0", 0))
        zajety.listen(1)
        port = zajety.getsockname()[1]
        zapis = dict(ks.CERT)
        try:
            srv = ks.uruchom_https(port, katalog=self.kat)    # port zajęty → serwer na zapasowym
            try:
                self.assertNotEqual(srv.server_address[1], port)
                self.assertIn(srv.server_address[1], (8444, 9443, 10443, 18443, 28443))
            finally:
                srv.server_close()
        finally:
            zajety.close()
            ks.CERT.clear(); ks.CERT.update(zapis)

    def test_info_certyfikatu(self):
        import json
        kod, tresc, _, _ = self._http("/api/certyfikat")
        d = json.loads(tresc)
        self.assertTrue(d["https"])
        self.assertFalse(d["bezpieczne_polaczenie"])
        self.assertEqual(d["adres_https"], "https://127.0.0.1:%d/" % self.port_s)


if __name__ == "__main__":
    unittest.main()
