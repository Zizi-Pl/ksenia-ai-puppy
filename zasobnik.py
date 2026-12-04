# -*- coding: utf-8 -*-
"""
Ikonka Kseni w zasobniku Windows (obok zegara). Ksenia działa bez okna konsoli;
zamknąć ją można tylko z menu tej ikonki.
"""
import os
import sys
import threading
import time
import webbrowser

import pystray
from PIL import Image, ImageDraw

import ksenia_serwer as ks

AUTOSTART_KLUCZ = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAZWA = "Ksenia"
NIEBIESKI = (37, 99, 235, 255)
NIEBIESKI_JASNY = (96, 165, 250, 255)


# --- ikonka -----------------------------------------------------------------
def _pies():
    for baza in (ks.RES_DIR, ks.APP_DIR):
        p = os.path.join(baza, "ikona.ico")
        if os.path.exists(p):
            im = Image.open(p)
            im.size = (256, 256)
            return im.convert("RGBA")
    return None


def narysuj_ikone(pauza=False, rozmiar=256):
    """Niebieskie kółko z głową Kseni; przy przerwie mały pomarańczowy znak pauzy."""
    s = rozmiar
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((4, 4, s - 4, s - 4), fill=NIEBIESKI, outline=NIEBIESKI_JASNY, width=max(2, s // 40))
    pies = _pies()
    if pies:
        w = int(s * 0.80)
        p = pies.resize((w, w), Image.LANCZOS)
        # pod półprzezroczystymi loczkami kremowe tło, żeby futerko nie robiło się niebieskie
        maska = p.getchannel("A").point(lambda a: 255 if a > 24 else 0)
        podklad = Image.new("RGBA", (w, w), (250, 240, 222, 255))
        warstwa = Image.new("RGBA", (w, w), (0, 0, 0, 0))
        warstwa.paste(podklad, (0, 0), maska)
        warstwa.alpha_composite(p)
        # przytnij do koła ikonki
        kolo = Image.new("L", (s, s), 0)
        ImageDraw.Draw(kolo).ellipse((6, 6, s - 6, s - 6), fill=255)
        pelna = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        pelna.alpha_composite(warstwa, ((s - w) // 2, int(s * 0.12)))
        pelna.putalpha(Image.composite(pelna.getchannel("A"), Image.new("L", (s, s), 0), kolo))
        im.alpha_composite(pelna)
    if pauza:
        r = int(s * 0.36)
        x0, y0 = s - r - 2, s - r - 2
        d.ellipse((x0, y0, x0 + r, y0 + r), fill=(249, 115, 22, 255), outline=(255, 255, 255, 255), width=max(2, s // 64))
        bw, bh = r // 6, r // 2
        cx, cy = x0 + r // 2, y0 + r // 2
        for dx in (-bw - bw // 2, bw // 2):
            d.rectangle((cx + dx, cy - bh // 2, cx + dx + bw, cy + bh // 2), fill=(255, 255, 255, 255))
    return im


# --- autostart z Windows (rejestr bieżącego użytkownika) ----------------------
def _polecenie_startu():
    if getattr(sys, "frozen", False):
        return '"%s"' % sys.executable
    return '"%s" "%s"' % (sys.executable.replace("python.exe", "pythonw.exe"), os.path.abspath(ks.__file__))


def autostart_wlaczony():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KLUCZ) as k:
            return bool(winreg.QueryValueEx(k, AUTOSTART_NAZWA)[0])
    except OSError:
        return False


def ustaw_autostart(wlacz):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KLUCZ, 0, winreg.KEY_SET_VALUE) as k:
        if wlacz:
            winreg.SetValueEx(k, AUTOSTART_NAZWA, 0, winreg.REG_SZ, _polecenie_startu())
        else:
            try:
                winreg.DeleteValue(k, AUTOSTART_NAZWA)
            except FileNotFoundError:
                pass


# --- teksty stanu do menu ---------------------------------------------------
def tekst_tabletu():
    if not ks.TABLET["czas"]:
        return "📱 Tablet: jeszcze się nie łączył"
    minut = int((time.time() - ks.TABLET["czas"]) // 60)
    if minut < 2:
        return "📱 Tablet: połączony"
    return "📱 Tablet: ostatnio %s" % (time.strftime("%H:%M", time.localtime(ks.TABLET["czas"])))


def tekst_stanu():
    s = ks.sprawdz_dostepnosc()
    if s["dostepna"]:
        return "🟢 Ksenia dostępna"
    return {"pauza": "⏸️ Przerwa do %s", "przerwa": "☕ Przerwa po zabawie do %s",
            "godziny": "🌙 Poza godzinami (od %s)", "limit": "🔒 Limit na dziś wyczerpany"}.get(
        s["powod"], "Niedostępna %s") % (s.get("wroc_o") or "")


def tekst_wiadomosci():
    limit = int(ks.USTAWIENIA.get("limit_dzienny") or 0)
    n = ks.wiadomosci_dzis()
    return "💬 Wiadomości dziś: %d%s" % (n, " / %d" % limit if limit else "")


def dymek():
    """Podpowiedź po najechaniu na ikonkę: stan, tablet, adres serwera (Windows pokazuje do 127 znaków)."""
    stan = tekst_stanu().split(" ", 1)[1]
    if ks.TABLET["czas"] and time.time() - ks.TABLET["czas"] < 120:
        tablet = "Tablet: połączony (%s)" % ks.TABLET["ip"]
    elif ks.TABLET["czas"]:
        tablet = "Tablet: ostatnio %s" % time.strftime("%H:%M", time.localtime(ks.TABLET["czas"]))
    else:
        tablet = "Tablet: nie połączony"
    ip = ks.adres_lan()
    if ks.CERT.get("port"):
        serwer = "Serwer: %s:%d (https), :%d (http)" % (ip, ks.CERT["port"], int(ks.USTAWIENIA.get("port") or 8765))
    else:
        serwer = "Serwer: %s:%d (bez https!)" % (ip, int(ks.USTAWIENIA.get("port") or 8765))
    return ("Ksenia – %s\n%s\n%s" % (stan, tablet, serwer))[:127]


# --- działania z menu -------------------------------------------------------
def _adres_lokalny(sciezka=""):
    if ks.CERT.get("port"):
        return "https://localhost:%d/%s" % (ks.CERT["port"], sciezka)
    return "http://localhost:%d/%s" % (int(ks.USTAWIENIA.get("port") or 8765), sciezka)


def otworz_kseni(*_):
    webbrowser.open(_adres_lokalny())


def otworz_panel(*_):
    # z komputera rodzica panel otwiera się od razu – bez wpisywania PIN-u (token w części # adresu,
    # która nie trafia do serwera ani do dziennika)
    webbrowser.open(_adres_lokalny("ustawienia#t=" + ks.nowy_token()))


def otworz_polacz(*_):
    port = int(ks.USTAWIENIA.get("port") or 8765)
    webbrowser.open("http://localhost:%d/polacz" % port)


def otworz_folder(*_):
    os.startfile(ks.DATA_DIR)


def otworz_dziennik(*_):
    if os.path.exists(ks.LOG_FILE):
        os.startfile(ks.LOG_FILE)


class Zasobnik:
    def __init__(self, srv, srv_https):
        self.serwery = [s for s in (srv, srv_https) if s]
        self.ikony = {False: narysuj_ikone(False, 64), True: narysuj_ikone(True, 64)}
        self.icon = pystray.Icon("Ksenia", self.ikony[False], "Ksenia", menu=self.menu())
        self._koniec = threading.Event()

    def pauza(self, minuty):
        def akcja(*_):
            do = ks.wstrzymaj(minuty)
            self.odswiez()
            self.icon.notify("Ksenia ma przerwę do %s." % time.strftime("%H:%M", time.localtime(do)), "Ksenia")
        return akcja

    def wznow(self, *_):
        ks.wznow()
        self.odswiez()
        self.icon.notify("Ksenia znów może się bawić.", "Ksenia")

    def przelacz_autostart(self, *_):
        try:
            ustaw_autostart(not autostart_wlaczony())
        except OSError as e:
            self.icon.notify("Nie udało się zmienić autostartu: %s" % e, "Ksenia")
        self.odswiez()

    def zakoncz(self, *_):
        self._koniec.set()
        for s in self.serwery:
            try:
                s.shutdown()
                s.server_close()
            except Exception:
                pass
        self.icon.stop()

    def menu(self):
        M, Sep = pystray.MenuItem, pystray.Menu.SEPARATOR
        nieaktywne = dict(enabled=False)
        return pystray.Menu(
            M("⚙️ Panel rodzica (bez PIN-u)", otworz_panel, default=True),
            M("🐶 Otwórz Ksenię", otworz_kseni),
            M("📱 Połącz tablet (kod QR)", otworz_polacz),
            Sep,
            M(lambda _: tekst_stanu(), None, **nieaktywne),
            M(lambda _: tekst_tabletu(), None, **nieaktywne),
            M(lambda _: tekst_wiadomosci(), None, **nieaktywne),
            Sep,
            M("⏸️ Przerwa dla dziecka", pystray.Menu(
                M("15 minut", self.pauza(15)),
                M("30 minut", self.pauza(30)),
                M("1 godzina", self.pauza(60)),
                M("Do jutra", self.pauza(None)),
                Sep,
                M("▶️ Wznów teraz", self.wznow),
            )),
            Sep,
            M("📁 Folder danych", otworz_folder),
            M("📄 Dziennik", otworz_dziennik),
            M("🚀 Uruchamiaj razem z Windows", self.przelacz_autostart,
              checked=lambda _: autostart_wlaczony()),
            Sep,
            M("❌ Zakończ Ksenię", self.zakoncz),
        )

    def odswiez(self):
        pauza = not ks.sprawdz_dostepnosc()["dostepna"]
        self.icon.icon = self.ikony[pauza]
        self.icon.title = dymek()
        self.icon.update_menu()

    def _petla(self):
        while not self._koniec.wait(20):
            try:
                self.odswiez()
            except Exception as e:
                print("Zasobnik:", e)

    def _start(self, icon):
        icon.visible = True
        self.odswiez()
        ksenia, cert = ks.adresy_kseni()
        print("Zasobnik: ikonka gotowa, Ksenia pod %s%s" % (ksenia, "" if cert else " (bez https: %s)" % ks.BLAD_HTTPS["tekst"]))
        if cert:
            icon.notify("Ksenia działa. Na tablecie: %s" % ksenia, "Ksenia")
        else:
            icon.notify("Ksenia działa, ale bez https (%s) – mikrofon i aparat nie zadziałają. Zajrzyj do dziennika."
                        % (ks.BLAD_HTTPS["tekst"] or "wyłączone"), "Ksenia")
        threading.Thread(target=self._petla, daemon=True).start()

    def run(self):
        self.icon.run(setup=self._start)


def uruchom(srv, srv_https):
    Zasobnik(srv, srv_https).run()


if __name__ == "__main__":       # podgląd ikonek
    narysuj_ikone(False).save("ikona-zasobnik.png")
    narysuj_ikone(True).save("ikona-zasobnik-pauza.png")
