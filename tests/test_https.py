"""HTTPS tests: home certificate authority, server certificate, redirect from http."""

import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402,F401  (chooses the temporary data folder)
from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402

import certificates  # noqa: E402
from ksenia import app, handler  # noqa: E402

handler.Handler.log_message = lambda *a: None


class TestCertificates(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="ksenia_cert_")

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def _cert(self, name):
        with open(os.path.join(self.directory, name), "rb") as f:
            return x509.load_pem_x509_certificate(f.read())

    def test_creates_ca_and_certificate(self):
        info = certificates.prepare(
            self.directory, ips=["192.168.1.10", "127.0.0.1"], hosts=["domowy-pc", "localhost"]
        )
        self.assertTrue(info["new_ca"])
        for p in ("ca.key", "ca.crt", "serwer.key", "serwer.crt"):
            self.assertTrue(os.path.isfile(os.path.join(self.directory, p)), p)
        ca = self._cert("ca.crt")
        self.assertTrue(ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        nc = ca.extensions.get_extension_for_class(x509.NameConstraints)
        self.assertTrue(nc.critical)  # CA limited to the home network
        allowed = {str(n.value) for n in nc.value.permitted_subtrees}
        self.assertIn("192.168.0.0/16", allowed)
        self.assertNotIn("0.0.0.0/0", allowed)
        srv = self._cert("serwer.crt")
        san = srv.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        self.assertEqual(
            {str(a) for a in san.get_values_for_type(x509.IPAddress)}, {"192.168.1.10", "127.0.0.1"}
        )
        self.assertIn("domowy-pc", san.get_values_for_type(x509.DNSName))
        self.assertEqual(srv.issuer, ca.subject)
        self.assertEqual(len(info["ca_der"]) > 100, True)
        self.assertEqual(info["fingerprint"].count(":"), 31)

    def test_no_needless_renewal(self):
        certificates.prepare(self.directory, ips=["192.168.1.10"], hosts=["domowy-pc"])
        info = certificates.prepare(self.directory, ips=["192.168.1.10"], hosts=["domowy-pc"])
        self.assertFalse(info["new_ca"])
        self.assertFalse(info["renewed"])

    def test_ip_change_renews_only_server(self):
        old_info = certificates.prepare(self.directory, ips=["192.168.1.10"], hosts=["domowy-pc"])
        new_info = certificates.prepare(self.directory, ips=["192.168.1.200"], hosts=["domowy-pc"])
        self.assertFalse(new_info["new_ca"])  # the tablet needs no changes
        self.assertTrue(new_info["renewed"])
        self.assertEqual(old_info["fingerprint"], new_info["fingerprint"])
        san = (
            self._cert("serwer.crt")
            .extensions.get_extension_for_class(x509.SubjectAlternativeName)
            .value
        )
        self.assertIn("192.168.1.200", {str(a) for a in san.get_values_for_type(x509.IPAddress)})

    def _handshake(self, info, address):
        """A real TLS handshake (in memory) – the client trusts only Ksenia's CA, like the tablet."""
        srv = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv.load_cert_chain(info["cert"], info["key"])
        client = ssl.create_default_context(cafile=info["ca"])
        to_server, to_client = ssl.MemoryBIO(), ssl.MemoryBIO()
        sides = [
            client.wrap_bio(to_client, to_server, server_hostname=address),
            srv.wrap_bio(to_server, to_client, server_side=True),
        ]
        for _ in range(10):
            done = 0
            for side in sides:
                try:
                    side.do_handshake()
                    done += 1
                except ssl.SSLWantReadError:
                    pass
            if done == 2:
                return
        self.fail("TLS nie zestawił się")

    def test_computer_rename_keeps_https_working(self):
        old_info = certificates.prepare(
            self.directory, ips=["192.168.1.10"], hosts=["mac.lan", "localhost"]
        )
        self._handshake(old_info, "mac.lan")
        new_info = certificates.prepare(
            self.directory, ips=["192.168.1.10"], hosts=["mac.home", "localhost"]
        )
        self.assertFalse(new_info["new_ca"])  # the tablet needs no changes
        self._handshake(new_info, "192.168.1.10")
        self._handshake(new_info, "localhost")
        self.assertEqual(
            new_info["hosts"], ["localhost"]
        )  # names outside the CA do not reach the certificate
        again = certificates.prepare(
            self.directory, ips=["192.168.1.10"], hosts=["mac.home", "localhost"]
        )
        self.assertFalse(again["renewed"])

    def test_repairs_certificate_with_name_outside_ca(self):
        info = certificates.prepare(self.directory, ips=["192.168.1.10"], hosts=["mac.lan"])
        with open(os.path.join(self.directory, "ca.key"), "rb") as f:
            ca_key = serialization.load_pem_private_key(f.read(), password=None)
        certificates.create_server_certificate(
            self.directory, ca_key, self._cert("ca.crt"), ["192.168.1.10"], ["mac.home", "mac.lan"]
        )
        with self.assertRaises(ssl.SSLCertVerificationError):
            self._handshake(info, "192.168.1.10")
        new_info = certificates.prepare(self.directory, ips=["192.168.1.10"], hosts=["mac.lan"])
        self.assertTrue(new_info["renewed"])
        self._handshake(new_info, "192.168.1.10")

    def test_on_mac_name_does_not_depend_on_network(self):
        result = subprocess.CompletedProcess([], 0, stdout="Domowy-Mac\n")
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(subprocess, "run", return_value=result),
            mock.patch.object(socket, "gethostname", return_value="inna-nazwa.lan"),
        ):
            self.assertEqual(
                certificates.host_names(), ["domowy-mac", "domowy-mac.local", "localhost"]
            )

    def test_on_mac_without_scutil_system_name_is_used(self):
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.object(subprocess, "run", side_effect=OSError),
            mock.patch.object(socket, "gethostname", return_value="Komputer"),
        ):
            self.assertEqual(certificates.host_names(), ["komputer", "komputer.local", "localhost"])


class TestHttpAndHttpsServers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.mkdtemp(prefix="ksenia_cert_")
        cls.ctx = isolation.new_context()
        cls.https = app.start_https(cls.ctx, 0, directory=cls.directory)
        cls.http = app.HttpServer(("127.0.0.1", 0), handler.Handler, cls.ctx)
        for s in (cls.https, cls.http):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        cls.https_port_number = cls.https.server_address[1]
        cls.port = cls.http.server_address[1]

    @classmethod
    def tearDownClass(cls):
        for s in (cls.https, cls.http):
            s.shutdown()
            s.server_close()
        shutil.rmtree(cls.directory, ignore_errors=True)

    def _http(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path)
        r = c.getresponse()
        result = r.status, r.read(), r.getheader("Location"), r.getheader("Content-Type")
        c.close()
        return result

    def test_https_with_trusted_ca(self):
        ctx = ssl.create_default_context(cafile=os.path.join(self.directory, "ca.crt"))
        c = http.client.HTTPSConnection(
            "127.0.0.1", self.https_port_number, context=ctx, timeout=10
        )
        c.request("GET", "/api/status")
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        r.read()
        c.request("GET", "/")  # child page over https – no redirect
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        self.assertIn(b"Ksenia", r.read())
        c.close()

    def test_https_without_ca_rejected(self):
        ctx = ssl.create_default_context()  # tablet without the certificate installed
        c = http.client.HTTPSConnection(
            "127.0.0.1", self.https_port_number, context=ctx, timeout=10
        )
        with self.assertRaises(ssl.SSLError):
            c.request("GET", "/api/status")
        c.close()

    def test_http_redirects_pages(self):
        code, _, location, _ = self._http("/ustawienia")
        self.assertEqual(code, 302)
        self.assertEqual(location, "https://127.0.0.1:%d/ustawienia" % self.https_port_number)

    def test_http_certificate_page_and_file(self):
        code, body, _, content_type = self._http("/instaluj-certyfikat")
        self.assertEqual(code, 200)
        self.assertIn(b"Zainstaluj", body)
        code, der, _, content_type = self._http("/ksenia-ca.crt")
        self.assertEqual((code, content_type), (200, "application/x-x509-ca-cert"))
        x509.load_der_x509_certificate(der)  # a valid DER certificate for Android
        code, body, _, _ = self._http(
            "/api/certificate"
        )  # certificate info stays open for the install page
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["https"])
        code, _, _, _ = self._http("/api/certificate.crt")
        self.assertEqual(code, 200)
        code, body, _, _ = self._http("/polacz")  # connection page stays open too
        self.assertEqual(code, 200)

    def test_http_allowed_for_family_link_tablets(self):
        self.ctx.settings.values["pin_rodzica"] = "1234"
        self.ctx.settings.values["http_dla_tabletu"] = True
        try:
            code, body, location, _ = self._http("/")  # child's screen without redirect
            self.assertEqual((code, location), (200, None))
            self.assertIn(b"Ksenia", body)
            self.assertEqual(self._http("/api/status")[0], 200)  # the child's API works over http
            # the parent panel, PIN and parent data stay on https only
            self.assertEqual(self._http("/ustawienia")[0], 302)
            self.assertEqual(self._http_post("/api/login", {"pin": "1234"})[0], 403)
            self.assertEqual(self._http("/api/settings")[0], 403)
            self.assertEqual(self._http("/api/conversations")[0], 403)
            info = json.loads(self._http("/api/certificate")[1])
            self.assertTrue(info["tablet_http"])
            self.assertEqual(info["http_url"], "http://127.0.0.1:%d" % self.ctx.settings.http_port)
        finally:
            self.ctx.settings.values.pop("pin_rodzica", None)
            self.ctx.settings.values["http_dla_tabletu"] = False

    def _http_post(self, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        r = c.getresponse()
        result = r.status, r.read()
        c.close()
        return result

    def test_http_refuses_api(self):
        self.ctx.settings.values["pin_rodzica"] = "1234"
        try:
            code, body = self._http_post(
                "/api/login", {"pin": "1234"}
            )  # the PIN must not be accepted over http
            self.assertEqual(code, 403)
            self.assertNotIn("token", json.loads(body))
            self.assertIn(
                "https://127.0.0.1:%d/" % self.https_port_number, json.loads(body)["error"]
            )
            for path in ("/api/status", "/api/settings", "/api/history"):
                code, _, location, _ = self._http(path)
                self.assertEqual((code, location), (403, None), path)
            self.assertEqual(self._http_post("/api/chat", {"tekst": "cześć"})[0], 403)
        finally:
            self.ctx.settings.values.pop("pin_rodzica", None)

    def test_https_login_works(self):
        self.ctx.settings.values["pin_rodzica"] = "1234"
        try:
            ctx = ssl.create_default_context(cafile=os.path.join(self.directory, "ca.crt"))
            c = http.client.HTTPSConnection(
                "127.0.0.1", self.https_port_number, context=ctx, timeout=10
            )
            c.request(
                "POST",
                "/api/login",
                json.dumps({"pin": "1234"}),
                {"Content-Type": "application/json"},
            )
            r = c.getresponse()
            self.assertEqual(r.status, 200)
            r.read()
            c.close()
        finally:
            self.ctx.settings.values.pop("pin_rodzica", None)

    def test_fallback_https_port(self):
        import socket

        busy = socket.socket()
        busy.bind(("0.0.0.0", 0))
        busy.listen(1)
        port = busy.getsockname()[1]
        saved = dict(self.ctx.connection.cert)
        saved_port = saved.get("port")
        try:
            srv = app.start_https(
                self.ctx, port, directory=self.directory
            )  # port taken → server on a fallback one
            try:
                self.assertNotEqual(srv.server_address[1], port)
                self.assertIn(srv.server_address[1], (8444, 9443, 10443, 18443, 28443))
            finally:
                srv.server_close()
        finally:
            busy.close()
            self.ctx.connection.set_cert(saved, saved_port)

    def test_certificate_info(self):
        import json

        code, body, _, _ = self._http("/api/certificate")
        d = json.loads(body)
        self.assertTrue(d["https"])
        self.assertFalse(d["secure_connection"])
        self.assertEqual(d["https_url"], "https://127.0.0.1:%d/" % self.https_port_number)


if __name__ == "__main__":
    unittest.main()
