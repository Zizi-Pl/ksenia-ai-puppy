"""
Ksenia's icon in the Windows tray (next to the clock). Ksenia runs without a console window;
she can only be closed from this icon's menu.
"""

import os
import sys
import threading
import time
import webbrowser
from typing import Any

import pystray
from PIL import Image, ImageDraw

from constants import Format, Reason, Time
from utils import format_time

AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "Ksenia"
BLUE = (37, 99, 235, 255)
LIGHT_BLUE = (96, 165, 250, 255)
ORANGE = (249, 115, 22, 255)
WHITE = (255, 255, 255, 255)
CREAM = (250, 240, 222, 255)
TRANSPARENT = (0, 0, 0, 0)

# The running server module. run() sets it, so the icon shares the state (tokens, CERT, TABLET) of the
# server that started it instead of importing a second copy of it.
ks: Any = None

NAME = "Ksenia"  # icon name and notification title
ICON_SIZE = 256
TRAY_ICON_SIZE = 64
MAX_TOOLTIP = 127  # Windows shows at most this many characters in the tooltip
TABLET_CONNECTED_S = 2 * Time.SECONDS_PER_MINUTE
REFRESH_S = 20

# reason for unavailability → menu text; {back_at} is the return time (not every text uses it)
UNAVAILABLE_TEXTS = {
    Reason.PAUSE: "⏸️ Przerwa do {back_at}",
    Reason.BREAK: "☕ Przerwa po zabawie do {back_at}",
    Reason.HOURS: "🌙 Poza godzinami (od {back_at})",
    Reason.LIMIT: "🔒 Limit na dziś wyczerpany",
}


# --- icon -------------------------------------------------------------------
def _dog_image():
    for base in (ks.RES_DIR, ks.APP_DIR):
        p = os.path.join(base, "icon.ico")
        if os.path.exists(p):
            im = Image.open(p)
            im.size = (ICON_SIZE, ICON_SIZE)
            return im.convert("RGBA")
    return None


def draw_icon(paused=False, size=ICON_SIZE):
    """A blue circle with Ksenia's head; during a break a small orange pause badge."""
    s = size
    im = Image.new("RGBA", (s, s), TRANSPARENT)
    d = ImageDraw.Draw(im)
    d.ellipse((4, 4, s - 4, s - 4), fill=BLUE, outline=LIGHT_BLUE, width=max(2, s // 40))
    dog = _dog_image()
    if dog:
        w = int(s * 0.80)
        scaled_dog = dog.resize((w, w), Image.LANCZOS)
        # cream background under the semi-transparent curls so the fur does not turn blue
        mask = scaled_dog.getchannel("A").point(lambda a: 255 if a > 24 else 0)
        backing = Image.new("RGBA", (w, w), CREAM)
        layer = Image.new("RGBA", (w, w), TRANSPARENT)
        layer.paste(backing, (0, 0), mask)
        layer.alpha_composite(scaled_dog)
        # crop to the icon's circle
        circle = Image.new("L", (s, s), 0)
        ImageDraw.Draw(circle).ellipse((6, 6, s - 6, s - 6), fill=255)
        full = Image.new("RGBA", (s, s), TRANSPARENT)
        full.alpha_composite(layer, ((s - w) // 2, int(s * 0.12)))
        full.putalpha(Image.composite(full.getchannel("A"), Image.new("L", (s, s), 0), circle))
        im.alpha_composite(full)
    if paused:
        r = int(s * 0.36)
        x0, y0 = s - r - 2, s - r - 2
        d.ellipse((x0, y0, x0 + r, y0 + r), fill=ORANGE, outline=WHITE, width=max(2, s // 64))
        bw, bh = r // 6, r // 2
        cx, cy = x0 + r // 2, y0 + r // 2
        for dx in (-bw - bw // 2, bw // 2):
            d.rectangle((cx + dx, cy - bh // 2, cx + dx + bw, cy + bh // 2), fill=WHITE)
    return im


# --- autostart with Windows (current user's registry) --------------------------
def _startup_command():
    if getattr(sys, "frozen", False):
        return '"%s"' % sys.executable
    return '"%s" "%s"' % (
        sys.executable.replace("python.exe", "pythonw.exe"),
        os.path.abspath(ks.__file__),
    )


def autostart_enabled():
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as k:
            return bool(winreg.QueryValueEx(k, AUTOSTART_NAME)[0])
    except OSError:
        return False


def set_autostart(enable):
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enable:
            winreg.SetValueEx(k, AUTOSTART_NAME, 0, winreg.REG_SZ, _startup_command())
        else:
            try:
                winreg.DeleteValue(k, AUTOSTART_NAME)
            except FileNotFoundError:
                pass


# --- status texts for the menu ----------------------------------------------
def _tablet_connected():
    return bool(ks.TABLET["time"]) and time.time() - ks.TABLET["time"] < TABLET_CONNECTED_S


def _tablet_last_seen():
    return "Tablet: ostatnio %s" % format_time(Format.HOUR_MINUTE, ks.TABLET["time"])


def tablet_text():
    if not ks.TABLET["time"]:
        return "📱 Tablet: jeszcze się nie łączył"
    return "📱 " + ("Tablet: połączony" if _tablet_connected() else _tablet_last_seen())


def status_text():
    s = ks.check_availability()
    if s["available"]:
        return "🟢 Ksenia dostępna"
    text = UNAVAILABLE_TEXTS.get(s["reason"], "Niedostępna {back_at}")
    return text.format(back_at=s.get("back_at") or "").strip()


def messages_text():
    limit = ks.int_setting("limit_dzienny")
    n = ks.messages_today()
    return "💬 Wiadomości dziś: %d%s" % (n, " / %d" % limit if limit else "")


def tooltip():
    """Tooltip shown on hovering the icon: status, tablet, server address."""
    status = status_text().split(" ", 1)[1]
    if _tablet_connected():
        tablet = "Tablet: połączony (%s)" % ks.TABLET["ip"]
    elif ks.TABLET["time"]:
        tablet = _tablet_last_seen()
    else:
        tablet = "Tablet: nie połączony"
    ip = ks.lan_address()
    if ks.CERT.get("port"):
        server = "Serwer: %s:%d (https), :%d (http)" % (ip, ks.CERT["port"], ks.http_port())
    else:
        server = "Serwer: %s:%d (bez https!)" % (ip, ks.http_port())
    return ("Ksenia – %s\n%s\n%s" % (status, tablet, server))[:MAX_TOOLTIP]


# --- menu actions -----------------------------------------------------------
def _local_url(path=""):
    if ks.CERT.get("port"):
        return "https://localhost:%d/%s" % (ks.CERT["port"], path)
    return "http://localhost:%d/%s" % (ks.http_port(), path)


def open_ksenia(*_):
    webbrowser.open(_local_url())


def open_panel(*_):
    # from the parent's computer the panel opens at once – without typing the PIN (token in the # part of the URL,
    # which reaches neither the server nor the log)
    webbrowser.open(_local_url("ustawienia#t=" + ks.new_token()))


def open_connect(*_):
    webbrowser.open("http://localhost:%d%s" % (ks.http_port(), ks.CONNECT_PATH))


def open_folder(*_):
    os.startfile(ks.DATA_DIR)


def open_log(*_):
    if os.path.exists(ks.LOG_FILE):
        os.startfile(ks.LOG_FILE)


class Tray:
    def __init__(self, srv, srv_https):
        self.servers = [s for s in (srv, srv_https) if s]
        self.icons = {p: draw_icon(p, TRAY_ICON_SIZE) for p in (False, True)}
        self.icon = pystray.Icon(NAME, self.icons[False], NAME, menu=self.menu())
        self._stop_event = threading.Event()

    def notify(self, text):
        self.icon.notify(text, NAME)

    def pause(self, minutes):
        def action(*_):
            until = ks.pause(minutes)
            self.refresh()
            self.notify("Ksenia ma przerwę do %s." % format_time(Format.HOUR_MINUTE, until))

        return action

    def resume(self, *_):
        ks.resume()
        self.refresh()
        self.notify("Ksenia znów może się bawić.")

    def toggle_autostart(self, *_):
        try:
            set_autostart(not autostart_enabled())
        except OSError as e:
            self.notify("Nie udało się zmienić autostartu: %s" % e)
        self.refresh()

    def quit_app(self, *_):
        self._stop_event.set()
        for s in self.servers:
            try:
                s.shutdown()
                s.server_close()
            except Exception:
                pass
        self.icon.stop()

    def menu(self):
        M, Sep = pystray.MenuItem, pystray.Menu.SEPARATOR
        inactive = dict(enabled=False)
        return pystray.Menu(
            M("⚙️ Panel rodzica (bez PIN-u)", open_panel, default=True),
            M("🐶 Otwórz Ksenię", open_ksenia),
            M("📱 Połącz tablet (kod QR)", open_connect),
            Sep,
            M(lambda _: status_text(), None, **inactive),
            M(lambda _: tablet_text(), None, **inactive),
            M(lambda _: messages_text(), None, **inactive),
            Sep,
            M(
                "⏸️ Przerwa dla dziecka",
                pystray.Menu(
                    M("15 minut", self.pause(15)),
                    M("30 minut", self.pause(30)),
                    M("1 godzina", self.pause(60)),
                    M("Do jutra", self.pause(None)),
                    Sep,
                    M("▶️ Wznów teraz", self.resume),
                ),
            ),
            Sep,
            M("📁 Folder danych", open_folder),
            M("📄 Dziennik", open_log),
            M(
                "🚀 Uruchamiaj razem z Windows",
                self.toggle_autostart,
                checked=lambda _: autostart_enabled(),
            ),
            Sep,
            M("❌ Zakończ Ksenię", self.quit_app),
        )

    def refresh(self):
        paused = not ks.check_availability()["available"]
        self.icon.icon = self.icons[paused]
        self.icon.title = tooltip()
        self.icon.update_menu()

    def _refresh_loop(self):
        while not self._stop_event.wait(REFRESH_S):
            try:
                self.refresh()
            except Exception as e:
                print("Zasobnik:", e)

    def _start(self, icon):
        icon.visible = True
        self.refresh()
        ksenia, cert = ks.ksenia_urls()
        print(
            "Zasobnik: ikonka gotowa, Ksenia pod %s%s"
            % (ksenia, "" if cert else " (bez https: %s)" % ks.HTTPS_ERROR["text"])
        )
        if cert:
            self.notify("Ksenia działa. Na tablecie: %s" % ksenia)
        else:
            self.notify(
                "Ksenia działa, ale bez https (%s) – mikrofon i aparat nie zadziałają. Zajrzyj do dziennika."
                % (ks.HTTPS_ERROR["text"] or "wyłączone")
            )
        threading.Thread(target=self._refresh_loop, daemon=True).start()

    def run(self):
        self.icon.run(setup=self._start)


def run(app, srv, srv_https):
    """app: the running server module (ksenia_server)."""
    global ks
    ks = app
    Tray(srv, srv_https).run()


if __name__ == "__main__":  # icon preview
    draw_icon(False).save("icon-tray.png")
    draw_icon(True).save("icon-tray-pause.png")
