"""One HTTP request as the routes see it: the app, the client, the body and the response helpers.

Routes receive a `Request` and never touch the `Handler` (socket, headers, `send_response`), so HTTP
details stay in this module and in `handler.py`."""

import json
import os
from typing import TYPE_CHECKING

from constants import Mime
from ksenia import network, paths

if TYPE_CHECKING:  # type only: the context sits above this module
    from http.server import BaseHTTPRequestHandler

    from ksenia.context import AppContext

MAX_REQUEST = 100_000  # largest JSON body unless a route says otherwise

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
    ".webp": Mime.WEBP,
}


class Request:
    """Wraps the `Handler` serving one request."""

    def __init__(self, handler: "BaseHTTPRequestHandler"):
        self._handler = handler

    # --- the request ---
    @property
    def ctx(self) -> "AppContext":
        """The app this server belongs to (every server sets `ctx`, see app.HttpServer)."""
        return self._handler.server.ctx  # type: ignore[attr-defined]

    @property
    def client_ip(self) -> str:
        return self._handler.client_address[0]

    @property
    def secure(self) -> bool:
        """True on the https server."""
        return bool(getattr(self._handler.server, "secure", False))

    @property
    def content_length(self) -> int:
        return int(self._handler.headers.get("Content-Length") or 0)

    def read(self, n: int) -> bytes:
        """The next `n` bytes of the body."""
        return self._handler.rfile.read(n)

    def json(self, limit=MAX_REQUEST):
        """The JSON body. Raises ValueError when it is larger than `limit`."""
        n = self.content_length
        if n > limit:
            raise ValueError("Za duże zapytanie")
        return json.loads(self.read(n) or b"{}")

    def token(self, query=None, data=None) -> str:
        """The parent's session token: header, then URL query, then JSON body."""
        t = self._handler.headers.get("X-Token") or ""
        if not t and query:
            t = query.get("t", [""])[0]
        if not t and isinstance(data, dict):
            t = str(data.get("token") or "")
        return t

    def int_param(self, query, name, default):
        """A whole-number URL parameter, or the default if absent. Sends 400 and returns None if it is not
        a whole number."""
        try:
            return int(query.get(name, [""])[0] or default)
        except ValueError:
            self.error(400, "Parametr %s musi być liczbą całkowitą." % name)
            return None

    # --- where the client reached us ---
    def host(self) -> str:
        host = (self._handler.headers.get("Host") or "").strip()
        if host.startswith("["):  # bracketed IPv6
            return host.split("]")[0] + "]"
        return host.rsplit(":", 1)[0] if host else network.lan_address()

    def https_url(self) -> str:
        port = self.ctx.connection.https_port
        return "https://%s%s" % (
            self.host(),
            "" if port in (None, network.DEFAULT_HTTPS_PORT) else ":%d" % port,
        )

    def cert_info(self) -> dict:
        connection = self.ctx.connection
        if not connection.https_running:
            return {"https": False}
        return {
            "https": True,
            "secure_connection": self.secure,
            "https_url": self.https_url() + "/",
            "tablet_http": self.ctx.settings.http_for_tablet,
            "http_url": "http://%s:%d" % (self.host(), self.ctx.settings.http_port),
            "fingerprint": connection.cert.get("fingerprint"),
            "valid_until": connection.cert.get("ca_valid_until"),
            "addresses": connection.cert.get("ips"),
            "names": connection.cert.get("hosts"),
        }

    # --- the response ---
    def send(self, code, body, content_type=Mime.JSON, extra=None):
        h = self._handler
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        h.send_response(code)
        h.send_header("Content-Type", content_type)
        h.send_header("Content-Length", str(len(body)))
        h.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            h.send_header(k, v)
        h.end_headers()
        h.wfile.write(body)

    def error(self, code, message, **extra):
        return self.send(code, {"error": message, **extra})

    def server_error(self, e):
        return self.error(500, "Błąd serwera: %s" % e)

    def ok(self, **extra):
        return self.send(200, {"ok": True, **extra})

    def attachment(self, body, content_type, name):
        """A response the browser saves as a file."""
        return self.send(
            200, body, content_type, {"Content-Disposition": 'attachment; filename="%s"' % name}
        )

    def redirect(self, target):
        h = self._handler
        h.send_response(302)
        h.send_header("Location", target)
        h.send_header("Content-Length", "0")
        h.end_headers()

    def file(self, name):
        """A file from www/."""
        p = paths.www_file(name)
        if not p:
            return self.error(404, "Brak pliku " + name)
        with open(p, "rb") as f:
            data = f.read()
        self.send(200, data, CONTENT_TYPES.get(os.path.splitext(name)[1].lower(), Mime.BINARY))
