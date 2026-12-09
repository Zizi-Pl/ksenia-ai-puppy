"""The route table: every route declares who may call it, and parent routes refuse a missing token."""

import os
import sys
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolation  # noqa: E402,F401  (chooses the temporary data folder)

from ksenia import app, handler, routes  # noqa: E402

handler.Handler.log_message = lambda *a: None  # keep the test log quiet

ACCESS_LEVELS = (routes.Access.OPEN, routes.Access.PARENT, routes.Access.PLAIN_HTTP)

# Parent-only routes. Adding a route to this list is a conscious decision: a new parent route that
# forgets Access.PARENT is caught by test_parent_routes_are_pinned.
PARENT_GET = {
    "/api/settings",
    "/api/history",
    "/api/conversations",
    "/api/days",
    "/api/usage",
    "/api/export",
    "/api/photo",
    "/api/bones",
}
PARENT_POST = {
    "/api/settings",
    "/api/clear_cache",
    "/api/unblock",
    "/api/logout",
    "/api/check_key",
    "/api/pause",
    "/api/add_minutes",
    "/api/rewards/add",
    "/api/rewards/remove",
    "/api/orders/hand_over",
    "/api/orders/cancel",
    "/api/purchases/undo",
    "/api/prices/set",
}


class TestRouteTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = isolation.new_context()
        cls.srv = app.HttpServer(("127.0.0.1", 0), handler.Handler, cls.ctx)
        cls.url = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def request(self, method, path):
        data = b"{}" if method == "POST" else None
        req = urllib.request.Request(self.url + path, data=data, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_every_route_declares_a_known_access_level(self):
        for table in (routes.GET_ROUTES, routes.POST_ROUTES):
            for path, route in table.items():
                self.assertIn(route.access, ACCESS_LEVELS, path)
                self.assertTrue(callable(route.handler), path)

    def test_parent_routes_are_pinned(self):
        parent_get = {p for p, r in routes.GET_ROUTES.items() if r.access == routes.Access.PARENT}
        parent_post = {p for p, r in routes.POST_ROUTES.items() if r.access == routes.Access.PARENT}
        self.assertEqual(parent_get, PARENT_GET)
        self.assertEqual(parent_post, PARENT_POST)

    def test_only_certificate_set_up_is_served_on_plain_http(self):
        plain = {
            p
            for table in (routes.GET_ROUTES, routes.POST_ROUTES)
            for p, r in table.items()
            if r.access == routes.Access.PLAIN_HTTP
        }
        self.assertEqual(
            plain,
            {
                "/instaluj-certyfikat",
                "/instaluj-certyfikat.html",
                "/ksenia-ca.crt",
                "/api/certificate.crt",
                "/api/certificate",
                "/polacz",
            },
        )

    def test_parent_routes_refuse_a_missing_token(self):
        self.ctx.settings.values["pin_rodzica"] = "1234"
        for path in sorted(PARENT_GET):
            self.assertEqual(self.request("GET", path), 403, path)
        for path in sorted(PARENT_POST):
            self.assertEqual(self.request("POST", path), 403, path)

    def test_https_only_paths_are_parent_routes_login_and_panel(self):
        for path in PARENT_GET | PARENT_POST:
            self.assertTrue(routes.https_only(path), path)
        for path in ("/api/login", "/api/set_pin", "/ustawienia", "/ustawienia.html"):
            self.assertTrue(routes.https_only(path), path)
        for path in ("/", "/api/status", "/api/chat", "/api/certificate"):
            self.assertFalse(routes.https_only(path), path)

    def test_unknown_paths(self):
        self.assertEqual(self.request("GET", "/api/nie-ma-takiego"), 404)
        self.assertEqual(self.request("GET", "/nie-ma-takiego.html"), 404)
        self.assertEqual(self.request("POST", "/api/nie-ma-takiego"), 404)

    def test_a_route_cannot_be_declared_twice(self):
        with self.assertRaises(ValueError):
            routes.get("/api/status", access=routes.Access.OPEN)(lambda h, q: None)


if __name__ == "__main__":
    unittest.main()
