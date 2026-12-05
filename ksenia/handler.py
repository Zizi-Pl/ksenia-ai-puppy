"""HTTP plumbing: the HTTPS redirect, parent token check and dispatch to routes (the response helpers are in request.py)."""

import os
import sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from constants import Format
from ksenia import VERSION, network, paths, request, routes
from ksenia.request import Request
from utils import format_time


class Handler(BaseHTTPRequestHandler):
    """HTTP plumbing: access checks and dispatch through the route table (routes.py)."""

    server_version = "Ksenia/" + VERSION

    def log_message(self, fmt, *args):  # quieter log – API only, without URL parameters (tokens)
        if args and isinstance(args[0], str) and routes.API_PREFIX in args[0]:
            args = (args[0].split("?")[0] + (" HTTP" if "?" in args[0] else ""),) + args[1:]
            sys.stdout.write("%s  %s\n" % (format_time(Format.HOUR_MINUTE_SECOND), fmt % args))

    # --- parent access: PIN → session token (the PIN never travels in URLs or logs) ---
    def _parent(self, req, q=None, data=None):
        """True if the request has a valid parent token. Otherwise sends 403 and returns False."""
        if req.ctx.auth.token_valid(req.token(q, data)):
            return True
        req.error(
            403,
            "Zaloguj się PIN-em rodzica.",
            login=True,
            set_pin=not req.ctx.settings.parent_pin,
        )
        return False

    def _remember_tablet(self, req):
        ip = req.client_ip
        if not ip.startswith(network.LOOPBACK_PREFIX) and ip != network.lan_address():
            req.ctx.tablet.seen(ip)

    def _plain_http_with_https(self, req, path=None):
        """True for a request on the plain http port while https is running. Unless the parent allowed plain
        http for tablets (Family Link tablets cannot install the certificate): then only the https-only
        paths (parent routes, PIN login, the parent panel) count. `path` is the request path."""
        if not (req.ctx.connection.https_running and not req.secure):
            return False
        if req.ctx.settings.http_for_tablet and path is not None:
            return routes.https_only(path)
        return True

    def _refuse_api_over_http(self, req, u):
        """While https is running, the API (PIN login, tokens, conversations) is refused on plain http, where anyone
        on the network could read it. Not a redirect: a POST body must not be resent. Routes with
        Access.PLAIN_HTTP (the certificate endpoints and pages) skip this check: the tablet needs them
        before it trusts the certificate."""
        if not (self._plain_http_with_https(req, u.path) and u.path.startswith(routes.API_PREFIX)):
            return False
        req.error(
            403,
            "To połączenie nie jest szyfrowane. Otwórz Ksenię przez https: "
            + req.https_url()
            + "/",
        )
        return True

    def _redirect_to_https(self, req, u):
        """On plain http, Ksenia's pages are moved to https (microphone and camera require it)."""
        if not self._plain_http_with_https(req, u.path) or u.path.startswith(routes.API_PREFIX):
            return False
        req.redirect(req.https_url() + u.path + ("?" + u.query if u.query else ""))
        return True

    def _refused_on_plain_http(self, req, u, route):
        """True if the request was answered here: refused (API) or redirected (page) on plain http."""
        if route is not None and route.access == routes.Access.PLAIN_HTTP:
            return False
        return self._refuse_api_over_http(req, u) or self._redirect_to_https(req, u)

    # --- dispatch: every endpoint is declared in the route table (routes.py) ---
    def do_GET(self):
        req = Request(self)
        u = urlparse(self.path)
        q = parse_qs(u.query)
        route = routes.GET_ROUTES.get(u.path)
        if self._refused_on_plain_http(req, u, route):
            return
        if route is None:
            name = os.path.basename(u.path)
            if name and paths.www_file(name):
                return req.file(name)
            return req.error(404, "Nie ma takiej strony.")
        if route.tablet:
            self._remember_tablet(req)
        if route.access == routes.Access.PARENT and not self._parent(req, q):
            return
        route.handler(req, q)

    def do_POST(self):
        req = Request(self)
        u = urlparse(self.path)
        route = routes.POST_ROUTES.get(u.path)
        if self._refused_on_plain_http(req, u, route):
            return
        data = None
        if route is None or not route.raw_body:
            try:
                data = req.json(route.max_body if route else request.MAX_REQUEST)
                if not isinstance(data, dict):
                    raise ValueError
            except Exception:
                return req.error(400, "Niepoprawne dane.")
        if route is None:
            return req.error(404, "Nieznane polecenie.")
        if route.tablet:
            self._remember_tablet(req)
        if route.access == routes.Access.PARENT and not self._parent(req, data=data):
            return
        route.handler(req, data)
