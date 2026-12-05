"""HTTP plumbing: response helpers, the HTTPS redirect, parent token check and dispatch to routes."""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from constants import Format, Mime
from ksenia import VERSION, network, paths, routes
from ksenia.context import AppContext
from utils import format_time

CONTENT_TYPES = {
    ".html": Mime.HTML,
    ".js": Mime.JAVASCRIPT,
    ".css": Mime.CSS,
    ".png": Mime.PNG,
    ".ico": Mime.ICON,
    ".svg": Mime.SVG,
    ".json": Mime.JSON,
    ".webmanifest": Mime.MANIFEST,
    ".jpg": Mime.JPEG,
}


class Handler(BaseHTTPRequestHandler):
    """HTTP plumbing: helpers, access checks and dispatch through the route table (routes.py)."""

    server_version = "Ksenia/" + VERSION

    @property
    def ctx(self) -> AppContext:
        """The app this server belongs to (every server sets `ctx`, see app.HttpServer)."""
        return self.server.ctx  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):  # quieter log – API only, without URL parameters (tokens)
        if args and isinstance(args[0], str) and routes.API_PREFIX in args[0]:
            args = (args[0].split("?")[0] + (" HTTP" if "?" in args[0] else ""),) + args[1:]
            sys.stdout.write("%s  %s\n" % (format_time(Format.HOUR_MINUTE_SECOND), fmt % args))

    # helpers
    def _send(self, code, body, content_type=Mime.JSON, extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _error(self, code, message, **extra):
        return self._send(code, {"error": message, **extra})

    def _server_error(self, e):
        return self._error(500, "Błąd serwera: %s" % e)

    def _ok(self, **extra):
        return self._send(200, {"ok": True, **extra})

    def _attachment(self, body, content_type, name):
        """A response the browser saves as a file."""
        return self._send(
            200, body, content_type, {"Content-Disposition": 'attachment; filename="%s"' % name}
        )

    def _json(self, limit=routes.MAX_REQUEST):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("Za duże zapytanie")
        return json.loads(self.rfile.read(n) or b"{}")

    def _limit(self, q, default):
        """The "limit" URL parameter, or the default if absent. If it is not an integer, sends 400 and returns None."""
        try:
            return int(q.get("limit", [""])[0] or default)
        except ValueError:
            self._error(400, "Parametr limit musi być liczbą całkowitą.")
            return None

    # --- parent access: PIN → session token (the PIN never travels in URLs or logs) ---
    def _token(self, q=None, data=None):
        t = self.headers.get("X-Token") or ""
        if not t and q:
            t = q.get("t", [""])[0]
        if not t and isinstance(data, dict):
            t = str(data.get("token") or "")
        return t

    def _parent(self, q=None, data=None):
        """True if the request has a valid parent token. Otherwise sends 403 and returns False."""
        if self.ctx.auth.token_valid(self._token(q, data)):
            return True
        self._error(
            403,
            "Zaloguj się PIN-em rodzica.",
            login=True,
            set_pin=not self.ctx.settings.parent_pin,
        )
        return False

    def _remember_tablet(self):
        ip = self.client_address[0]
        if not ip.startswith(network.LOOPBACK_PREFIX) and ip != network.lan_address():
            self.ctx.tablet.seen(ip)

    def _host(self):
        host = (self.headers.get("Host") or "").strip()
        if host.startswith("["):  # bracketed IPv6
            return host.split("]")[0] + "]"
        return host.rsplit(":", 1)[0] if host else network.lan_address()

    def _https_url(self):
        port = self.ctx.connection.https_port
        return "https://%s%s" % (
            self._host(),
            "" if port in (None, network.DEFAULT_HTTPS_PORT) else ":%d" % port,
        )

    def _cert_info(self):
        connection = self.ctx.connection
        if not connection.https_running:
            return {"https": False}
        return {
            "https": True,
            "secure_connection": bool(getattr(self.server, "secure", False)),
            "https_url": self._https_url() + "/",
            "tablet_http": self.ctx.settings.http_for_tablet,
            "http_url": "http://%s:%d" % (self._host(), self.ctx.settings.http_port),
            "fingerprint": connection.cert.get("fingerprint"),
            "valid_until": connection.cert.get("ca_valid_until"),
            "addresses": connection.cert.get("ips"),
            "names": connection.cert.get("hosts"),
        }

    def _plain_http_with_https(self, path=None):
        """True for a request on the plain http port while https is running. Unless the parent allowed plain
        http for tablets (Family Link tablets cannot install the certificate): then only the https-only
        paths (parent routes, PIN login, the parent panel) count. `path` is the request path."""
        if not (self.ctx.connection.https_running and not getattr(self.server, "secure", False)):
            return False
        if self.ctx.settings.http_for_tablet and path is not None:
            return routes.https_only(path)
        return True

    def _refuse_api_over_http(self, u):
        """While https is running, the API (PIN login, tokens, conversations) is refused on plain http, where anyone
        on the network could read it. Not a redirect: a POST body must not be resent. Routes with
        Access.PLAIN_HTTP (the certificate endpoints and pages) skip this check: the tablet needs them
        before it trusts the certificate."""
        if not (self._plain_http_with_https(u.path) and u.path.startswith(routes.API_PREFIX)):
            return False
        self._error(
            403,
            "To połączenie nie jest szyfrowane. Otwórz Ksenię przez https: "
            + self._https_url()
            + "/",
        )
        return True

    def _redirect_to_https(self, u):
        """On plain http, Ksenia's pages are moved to https (microphone and camera require it)."""
        if not self._plain_http_with_https(u.path) or u.path.startswith(routes.API_PREFIX):
            return False
        target = self._https_url() + u.path + ("?" + u.query if u.query else "")
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def _file(self, name):
        p = paths.www_file(name)
        if not p:
            return self._error(404, "Brak pliku " + name)
        with open(p, "rb") as f:
            data = f.read()
        self._send(200, data, CONTENT_TYPES.get(os.path.splitext(name)[1].lower(), Mime.BINARY))

    def _refused_on_plain_http(self, u, route):
        """True if the request was answered here: refused (API) or redirected (page) on plain http."""
        if route is not None and route.access == routes.Access.PLAIN_HTTP:
            return False
        return self._refuse_api_over_http(u) or self._redirect_to_https(u)

    # --- dispatch: every endpoint is declared in the route table (routes.py) ---
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        route = routes.GET_ROUTES.get(u.path)
        if self._refused_on_plain_http(u, route):
            return
        if route is None:
            name = os.path.basename(u.path)
            if name and paths.www_file(name):
                return self._file(name)
            return self._error(404, "Nie ma takiej strony.")
        if route.tablet:
            self._remember_tablet()
        if route.access == routes.Access.PARENT and not self._parent(q):
            return
        route.handler(self, q)

    def do_POST(self):
        u = urlparse(self.path)
        route = routes.POST_ROUTES.get(u.path)
        if self._refused_on_plain_http(u, route):
            return
        data = None
        if route is None or not route.raw_body:
            try:
                data = self._json(route.max_body if route else routes.MAX_REQUEST)
                if not isinstance(data, dict):
                    raise ValueError
            except Exception:
                return self._error(400, "Niepoprawne dane.")
        if route is None:
            return self._error(404, "Nieznane polecenie.")
        if route.tablet:
            self._remember_tablet()
        if route.access == routes.Access.PARENT and not self._parent(data=data):
            return
        route.handler(self, data)
