"""Servers (http and https), logging to a file, and main()."""

import codecs
import io
import os
import sys
import threading
import time
from http.server import ThreadingHTTPServer

from constants import Format, Time
from ksenia import VERSION, handler, network, pages
from ksenia.context import AppContext
from utils import format_time

ALL_INTERFACES = "0.0.0.0"

FALLBACK_HTTPS_PORTS = (8444, 9443, 10443, 18443, 28443)
WINDOWS_PORT_BUSY = (10048, 10013)  # WSAEADDRINUSE, WSAEACCES
TLS_HANDSHAKE_TIMEOUT_S = 15
TLS_REQUEST_TIMEOUT_S = 60
MAX_LOG_B = 1_000_000


class HttpServer(ThreadingHTTPServer):
    """On Windows SO_REUSEADDR lets two Ksenias take the same port – the second window should report an error.

    `ctx` is the app the handlers serve (they read it as `self.server.ctx`)."""

    allow_reuse_address = os.name != "nt"

    def __init__(self, address, handler_class, ctx: AppContext):
        super().__init__(address, handler_class)
        self.ctx = ctx


class HttpsServer(HttpServer):
    """HTTPS server: encryption is negotiated in the request thread so a slow tablet does not block others."""

    secure = True

    def __init__(self, address, handler_class, ctx: AppContext, ssl_context):
        super().__init__(address, handler_class, ctx)
        self.ssl_context = ssl_context

    def finish_request(self, request, client_address):
        request.settimeout(TLS_HANDSHAKE_TIMEOUT_S)
        try:
            secure_sock = self.ssl_context.wrap_socket(request, server_side=True)
        except (OSError, ValueError):  # e.g. the tablet does not trust the certificate yet
            return
        try:
            secure_sock.settimeout(TLS_REQUEST_TIMEOUT_S)
            self.RequestHandlerClass(secure_sock, client_address, self)  # type: ignore[arg-type]
        except OSError:
            pass
        finally:
            try:
                secure_sock.close()
            except OSError:
                pass


def start_https(ctx: AppContext, https_port, directory=None):
    """Prepares the certificates and returns the HTTPS server (or None when that is impossible)."""
    import ssl

    try:
        import certificates
    except ImportError:
        print("  Brak biblioteki cryptography – HTTPS wyłączone.")
        return None
    info = certificates.prepare(directory or ctx.paths.cert_dir)
    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
    ssl_context.load_cert_chain(info["cert"], info["key"])
    # Windows (Hyper-V, WSL, Docker) may reserve port 8443 – then we try the next ones
    srv, errors = None, []
    ports = [0] if https_port == 0 else list(dict.fromkeys((https_port, *FALLBACK_HTTPS_PORTS)))
    for p in ports:
        try:
            srv = HttpsServer((ALL_INTERFACES, p), handler.Handler, ctx, ssl_context)
            break
        except OSError as e:
            errors.append("%d: %s" % (p, e))
    if srv is None:
        raise OSError("żaden port HTTPS nie jest wolny (%s)" % "; ".join(errors))
    if errors:
        print(
            "  Port %d był zajęty lub zablokowany przez Windows – HTTPS działa na porcie %d."
            % (https_port, srv.server_address[1])
        )
    ctx.connection.set_cert(info, srv.server_address[1])
    return srv


def log_to_file(ctx: AppContext):
    """Without a console window messages go to dane/ksenia.log (old log > 1 MB → ksenia.log.1)."""
    previous_log = ctx.paths.log_file + ".1"
    try:
        if os.path.exists(ctx.paths.log_file) and os.path.getsize(ctx.paths.log_file) > MAX_LOG_B:
            os.replace(ctx.paths.log_file, previous_log)
        if os.path.exists(ctx.paths.log_file):
            with open(ctx.paths.log_file, "rb") as old:
                if (
                    old.read(len(codecs.BOM_UTF8)) != codecs.BOM_UTF8
                ):  # old log without the marker – set it aside
                    old.close()
                    os.replace(ctx.paths.log_file, previous_log)
        # utf-8-sig: a BOM at the start of the file so that Notepad shows Polish characters
        f = open(ctx.paths.log_file, "a", encoding="utf-8-sig", buffering=1, errors="replace")
        sys.stdout = sys.stderr = f
        print("\n--- %s ---" % format_time(Format.DATE_TIME))
    except OSError:
        pass


def start_servers(ctx: AppContext):
    """Starts http and https. Returns (srv_http, srv_https or None). Raises OSError when the port is taken."""
    port = ctx.settings.http_port
    https_port = int(ctx.settings.setting("port_https"))
    srv = HttpServer((ALL_INTERFACES, port), handler.Handler, ctx)
    srv_https = None
    if not ctx.settings.https_enabled:
        ctx.connection.https_error = (
            'wyłączone w ustawieniach: "https": false w dane\\ustawienia.json'
        )
        print('  Uwaga: HTTPS jest wyłączone w ustawieniach ("https": false).')
    else:
        try:
            srv_https = start_https(ctx, https_port)
            if not srv_https:
                ctx.connection.https_error = "brak biblioteki cryptography"
            elif srv_https.server_address[1] != https_port:
                # remember the working port so the address on the tablet does not change on every start
                ctx.settings.values["port_https"] = srv_https.server_address[1]
                ctx.settings.save()
                https_port = srv_https.server_address[1]
        except Exception as e:
            import traceback

            traceback.print_exc()
            ctx.connection.https_error = (
                "port %d jest zajęty przez inny program" % https_port
                if isinstance(e, OSError) and getattr(e, "winerror", None) in WINDOWS_PORT_BUSY
                else str(e)
            )
            print(
                "  Uwaga: HTTPS nie wystartowało (%s). Mikrofon i aparat nie zadziałają."
                % ctx.connection.https_error
            )
    ip = network.lan_address()
    print("=" * 64)
    print("  Ksenia – serwer działa (wersja %s)" % VERSION)
    if srv_https:
        print("  Na tablecie otwórz:   https://%s:%d" % (ip, https_port))
        print("  Ustawienia rodzica:   https://%s:%d/ustawienia" % (ip, https_port))
        print("  Pierwszy raz? Certyfikat dla tabletu:")
        print("                        http://%s:%d%s" % (ip, port, pages.CERT_INSTALL_PATH))
        if ctx.connection.cert.get("new_ca"):
            print("  (Utworzono nowy domowy urząd certyfikacji – zainstaluj go na tablecie.)")
        elif ctx.connection.cert.get("renewed"):
            print("  (Odnowiono certyfikat serwera – tabletu nie trzeba ruszać.)")
    else:
        print("  Na tablecie otwórz:   http://%s:%d" % (ip, port))
        print("  Ustawienia rodzica:   http://%s:%d/ustawienia" % (ip, port))
    print("  Dane:                 %s" % ctx.paths.data_dir)
    print("=" * 64)
    banner = ctx.provider().banner()
    if banner:
        print("  " + banner)
    if not (ctx.settings.values["azure_klucz"] or ctx.settings.values["elevenlabs_klucz"]):
        print("  Brak kluczy do głosów w chmurze – Ksenia użyje głosu tabletu.")
    for s in (srv, srv_https):
        if s:
            threading.Thread(target=s.serve_forever, daemon=True).start()
    return srv, srv_https


def message_box(text, title="Ksenia"):
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)
    except Exception:
        print(text)


def main(ctx: AppContext | None = None):
    """By default: tray icon, no console window. With --konsola: a window with messages.

    `ctx`: the app to run; without it one is created for the default data folder (KSENIA_DANE, else dane/).
    """
    if ctx is None:
        ctx = AppContext.create()
    console = (
        "--konsola" in sys.argv or sys.stdout is not None and not getattr(sys, "frozen", False)
    )
    use_tray = not console
    if use_tray:
        try:
            import tray as tray_module
        except ImportError:
            use_tray = False
    if use_tray or sys.stdout is None:
        log_to_file(ctx)
    else:
        try:  # messages visible in the window immediately, Polish characters without mojibake
            if isinstance(sys.stdout, io.TextIOWrapper):
                sys.stdout.reconfigure(line_buffering=True, errors="replace")
        except Exception:
            pass
    try:
        srv, srv_https = start_servers(ctx)
    except OSError as e:
        print("Nie mogę uruchomić serwera: %s" % e)
        if use_tray or sys.stdin is None:
            message_box(
                "Ksenia już działa – jej ikonka (piesek) jest w zasobniku obok zegara.\n\n"
                "Jeśli jej tam nie ma, inny program zajął port Kseni."
            )
        else:
            print("Najczęściej oznacza to, że Ksenia już działa w innym oknie.")
            input("Naciśnij Enter, aby zamknąć…")
        return
    if use_tray:
        tray_module.run(ctx, srv, srv_https)  # blocks until „Zakończ” in the icon menu
        return
    print("  Zamknij to okno, aby wyłączyć serwer.")
    try:
        while True:
            time.sleep(Time.SECONDS_PER_HOUR)
    except KeyboardInterrupt:
        pass
