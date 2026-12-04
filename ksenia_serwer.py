# -*- coding: utf-8 -*-
"""
Serwer Kseni – wirtualnego pieska dla dziecka.

Działa jako jeden przenośny plik .exe. Wszystkie dane trzyma w folderze
"dane" obok exe:
  dane/ustawienia.json  – klucze do usług głosowych, PIN rodzica, port
  dane/ksenia.db        – historia wypowiedzi
  dane/cache_glosu/     – zapisane nagrania (te same zdania nie są pobierane drugi raz)
  www/                  – (opcjonalnie) własna wersja strony; jeśli jest, ma pierwszeństwo

Używa tylko biblioteki standardowej Pythona.
"""
import hashlib
import json
import os
import socket
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from xml.sax.saxutils import escape

WERSJA = "1.0"

# --- ścieżki ---------------------------------------------------------------
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    RES_DIR = APP_DIR

DATA_DIR = os.path.join(APP_DIR, "dane")
CACHE_DIR = os.path.join(DATA_DIR, "cache_glosu")
SETTINGS_FILE = os.path.join(DATA_DIR, "ustawienia.json")
DB_FILE = os.path.join(DATA_DIR, "ksenia.db")
os.makedirs(CACHE_DIR, exist_ok=True)

DOMYSLNE = {
    "port": 8765,
    "pin_rodzica": "",
    "azure_klucz": "",
    "azure_region": "westeurope",
    "azure_glosy": ["pl-PL-ZofiaNeural", "pl-PL-AgnieszkaNeural", "pl-PL-MarekNeural"],
    "elevenlabs_klucz": "",
    "elevenlabs_model": "eleven_multilingual_v2",
    "glos_domyslny": "",
}
TAJNE = ("azure_klucz", "elevenlabs_klucz", "pin_rodzica")
MASKA = "••••••••"

_lock = threading.Lock()


# --- ustawienia ------------------------------------------------------------
def wczytaj_ustawienia():
    dane = dict(DOMYSLNE)
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                dane.update(json.load(f))
        except Exception as e:
            print("Uwaga: nie udało się odczytać ustawień:", e)
    else:
        zapisz_ustawienia(dane)
    return dane


def zapisz_ustawienia(dane):
    with _lock:
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dane, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_FILE)


USTAWIENIA = wczytaj_ustawienia()


# --- baza ------------------------------------------------------------------
def db():
    con = sqlite3.connect(DB_FILE)
    con.execute("""CREATE TABLE IF NOT EXISTS historia (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        czas TEXT NOT NULL,
        tekst TEXT NOT NULL,
        glos TEXT,
        z_pamieci INTEGER DEFAULT 0)""")
    return con


def zapisz_historie(tekst, glos, z_pamieci):
    try:
        with db() as con:
            con.execute("INSERT INTO historia (czas, tekst, glos, z_pamieci) VALUES (?,?,?,?)",
                        (time.strftime("%Y-%m-%d %H:%M:%S"), tekst, glos, 1 if z_pamieci else 0))
    except Exception as e:
        print("Błąd zapisu historii:", e)


# --- dostawcy głosu --------------------------------------------------------
class BladGlosu(Exception):
    pass


def _http(req, timeout=30):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        tresc = e.read().decode("utf-8", "replace")[:300]
        if e.code in (401, 403):
            raise BladGlosu("Zły klucz lub brak dostępu (%s). Sprawdź klucz w ustawieniach." % e.code)
        raise BladGlosu("Usługa głosu zwróciła błąd %s: %s" % (e.code, tresc))
    except urllib.error.URLError as e:
        raise BladGlosu("Brak połączenia z usługą głosu: %s" % e.reason)


def azure_tts(tekst, glos, wysokosc, szybkosc):
    klucz, region = USTAWIENIA["azure_klucz"], USTAWIENIA["azure_region"]
    if not klucz:
        raise BladGlosu("Brak klucza Azure w ustawieniach.")
    # suwak 1.0 = naturalnie; 1.35 ≈ +18% wyżej
    pitch = "%+d%%" % round((wysokosc - 1.0) * 50)
    rate = "%+d%%" % round((szybkosc - 1.0) * 100)
    ssml = ("<speak version='1.0' xml:lang='pl-PL'><voice name='%s'>"
            "<prosody pitch='%s' rate='%s'>%s</prosody></voice></speak>"
            % (escape(glos, {"'": "&apos;"}), pitch, rate, escape(tekst)))
    req = urllib.request.Request(
        "https://%s.tts.speech.microsoft.com/cognitiveservices/v1" % region,
        data=ssml.encode("utf-8"), method="POST",
        headers={"Ocp-Apim-Subscription-Key": klucz,
                 "Content-Type": "application/ssml+xml",
                 "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
                 "User-Agent": "KseniaSerwer"})
    return _http(req)


def eleven_tts(tekst, glos, wysokosc, szybkosc):
    klucz = USTAWIENIA["elevenlabs_klucz"]
    if not klucz:
        raise BladGlosu("Brak klucza ElevenLabs w ustawieniach.")
    body = json.dumps({"text": tekst, "model_id": USTAWIENIA["elevenlabs_model"]}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.elevenlabs.io/v1/text-to-speech/%s?output_format=mp3_44100_128" % glos,
        data=body, method="POST",
        headers={"xi-api-key": klucz, "Content-Type": "application/json", "Accept": "audio/mpeg"})
    return _http(req, timeout=60)


DOSTAWCY = {"azure": azure_tts, "eleven": eleven_tts}

_eleven_cache = {"czas": 0, "lista": []}


def lista_glosow():
    glosy = []
    if USTAWIENIA["azure_klucz"]:
        for g in USTAWIENIA["azure_glosy"]:
            nazwa = g.replace("pl-PL-", "").replace("Neural", "")
            glosy.append({"id": "azure:" + g, "nazwa": nazwa + " (Azure)", "wysokosc": True})
    if USTAWIENIA["elevenlabs_klucz"]:
        if time.time() - _eleven_cache["czas"] > 600:
            try:
                req = urllib.request.Request("https://api.elevenlabs.io/v1/voices",
                                             headers={"xi-api-key": USTAWIENIA["elevenlabs_klucz"]})
                dane = json.loads(_http(req, timeout=15))
                _eleven_cache["lista"] = [{"id": "eleven:" + v["voice_id"], "nazwa": v["name"] + " (ElevenLabs)",
                                           "wysokosc": False} for v in dane.get("voices", [])]
                _eleven_cache["czas"] = time.time()
            except Exception as e:
                print("ElevenLabs – nie pobrano listy głosów:", e)
        glosy.extend(_eleven_cache["lista"])
    return glosy


def mow(tekst, glos, wysokosc, szybkosc):
    """Zwraca (mp3, czy_z_pamieci)."""
    if ":" not in glos:
        raise BladGlosu("Nieznany głos.")
    dostawca, nazwa = glos.split(":", 1)
    if dostawca not in DOSTAWCY:
        raise BladGlosu("Nieznany dostawca głosu.")
    if dostawca == "eleven":          # ElevenLabs nie zmienia wysokości – nie dziel cache
        wysokosc = szybkosc = 1.0
    klucz = hashlib.sha256(json.dumps([tekst, glos, round(wysokosc, 2), round(szybkosc, 2)])
                           .encode("utf-8")).hexdigest()
    plik = os.path.join(CACHE_DIR, klucz + ".mp3")
    if os.path.exists(plik):
        with open(plik, "rb") as f:
            return f.read(), True
    audio = DOSTAWCY[dostawca](tekst, nazwa, wysokosc, szybkosc)
    if not audio:
        raise BladGlosu("Usługa zwróciła puste nagranie.")
    with open(plik + ".tmp", "wb") as f:
        f.write(audio)
    os.replace(plik + ".tmp", plik)
    return audio, False


# --- serwer HTTP -----------------------------------------------------------
def plik_www(nazwa):
    for baza in (os.path.join(APP_DIR, "www"), os.path.join(RES_DIR, "www")):
        p = os.path.join(baza, nazwa)
        if os.path.isfile(p):
            return p
    return None


TYPY = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon",
        ".svg": "image/svg+xml", ".json": "application/json; charset=utf-8"}


class Obsluga(BaseHTTPRequestHandler):
    server_version = "Ksenia/" + WERSJA

    def log_message(self, fmt, *args):  # cichszy log – tylko API
        if "/api/" in (args[0] if args else ""):
            sys.stdout.write("%s  %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # pomocnicze
    def _wyslij(self, kod, tresc, typ="application/json; charset=utf-8", extra=None):
        if isinstance(tresc, (dict, list)):
            tresc = json.dumps(tresc, ensure_ascii=False).encode("utf-8")
        elif isinstance(tresc, str):
            tresc = tresc.encode("utf-8")
        self.send_response(kod)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(tresc)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(tresc)

    def _json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100_000:
            raise ValueError("Za duże zapytanie")
        return json.loads(self.rfile.read(n) or b"{}")

    def _pin_ok(self, pin):
        wymagany = USTAWIENIA.get("pin_rodzica") or ""
        return not wymagany or str(pin or "") == wymagany

    # GET
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._plik("ksenia.html")
        if u.path in ("/ustawienia", "/ustawienia.html"):
            return self._plik("ustawienia.html")
        if u.path == "/api/status":
            return self._wyslij(200, {"wersja": WERSJA, "glosy_w_chmurze": bool(
                USTAWIENIA["azure_klucz"] or USTAWIENIA["elevenlabs_klucz"]),
                "pin": bool(USTAWIENIA.get("pin_rodzica"))})
        if u.path == "/api/glosy":
            return self._wyslij(200, {"glosy": lista_glosow(), "domyslny": USTAWIENIA.get("glos_domyslny", "")})
        if u.path == "/api/ustawienia":
            if not self._pin_ok(q.get("pin", [""])[0]):
                return self._wyslij(403, {"blad": "Zły PIN rodzica."})
            pokaz = {k: (MASKA if k in TAJNE and v else v) for k, v in USTAWIENIA.items()}
            return self._wyslij(200, pokaz)
        if u.path == "/api/historia":
            if not self._pin_ok(q.get("pin", [""])[0]):
                return self._wyslij(403, {"blad": "Zły PIN rodzica."})
            ile = max(1, min(500, int(q.get("ile", ["100"])[0] or 100)))
            with db() as con:
                wiersze = con.execute("SELECT czas, tekst, glos, z_pamieci FROM historia "
                                      "ORDER BY id DESC LIMIT ?", (ile,)).fetchall()
            return self._wyslij(200, [{"czas": c, "tekst": t, "glos": g, "z_pamieci": bool(z)}
                                      for c, t, g, z in wiersze])
        nazwa = os.path.basename(u.path)
        if nazwa and plik_www(nazwa):
            return self._plik(nazwa)
        self._wyslij(404, {"blad": "Nie ma takiej strony."})

    def _plik(self, nazwa):
        p = plik_www(nazwa)
        if not p:
            return self._wyslij(404, {"blad": "Brak pliku " + nazwa})
        with open(p, "rb") as f:
            dane = f.read()
        self._wyslij(200, dane, TYPY.get(os.path.splitext(nazwa)[1].lower(), "application/octet-stream"))

    # POST
    def do_POST(self):
        u = urlparse(self.path)
        try:
            dane = self._json()
        except Exception:
            return self._wyslij(400, {"blad": "Niepoprawne dane."})

        if u.path == "/api/tts":
            tekst = str(dane.get("tekst", "")).strip()[:400]
            glos = str(dane.get("glos", "")) or USTAWIENIA.get("glos_domyslny", "")
            if not tekst:
                return self._wyslij(400, {"blad": "Pusty tekst."})
            try:
                wys = float(dane.get("wysokosc", 1.0)); szy = float(dane.get("szybkosc", 1.0))
                wys = min(2.0, max(0.5, wys)); szy = min(2.0, max(0.5, szy))
                audio, z_pamieci = mow(tekst, glos, wys, szy)
            except BladGlosu as e:
                return self._wyslij(502, {"blad": str(e)})
            except Exception as e:
                return self._wyslij(500, {"blad": "Błąd serwera: %s" % e})
            zapisz_historie(tekst, glos, z_pamieci)
            return self._wyslij(200, audio, "audio/mpeg", {"X-Z-Pamieci": "1" if z_pamieci else "0"})

        if u.path == "/api/ustawienia":
            if not self._pin_ok(dane.get("pin")):
                return self._wyslij(403, {"blad": "Zły PIN rodzica."})
            nowe = dict(USTAWIENIA)
            for k in DOMYSLNE:
                if k not in dane or k == "port" and dane[k] in ("", None):
                    continue
                v = dane[k]
                if k in TAJNE and v == MASKA:      # nie zmieniono – zostaw stare
                    continue
                if k == "azure_glosy":
                    v = [g.strip() for g in (v if isinstance(v, list) else str(v).split(",")) if g.strip()]
                if k == "port":
                    v = int(v)
                nowe[k] = v
            USTAWIENIA.clear(); USTAWIENIA.update(nowe)
            zapisz_ustawienia(USTAWIENIA)
            _eleven_cache["czas"] = 0
            return self._wyslij(200, {"ok": True})

        if u.path == "/api/wyczysc_pamiec":
            if not self._pin_ok(dane.get("pin")):
                return self._wyslij(403, {"blad": "Zły PIN rodzica."})
            n = 0
            for f in os.listdir(CACHE_DIR):
                try:
                    os.remove(os.path.join(CACHE_DIR, f)); n += 1
                except OSError:
                    pass
            return self._wyslij(200, {"ok": True, "usunieto": n})

        self._wyslij(404, {"blad": "Nieznane polecenie."})


def adres_lan():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def main():
    port = int(USTAWIENIA.get("port") or 8765)
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", port), Obsluga)
    except OSError as e:
        print("Nie mogę uruchomić serwera na porcie %d: %s" % (port, e))
        input("Naciśnij Enter, aby zamknąć…")
        return
    ip = adres_lan()
    print("=" * 56)
    print("  Ksenia – serwer działa (wersja %s)" % WERSJA)
    print("  Na tablecie otwórz:   http://%s:%d" % (ip, port))
    print("  Ustawienia rodzica:   http://%s:%d/ustawienia" % (ip, port))
    print("  Dane:                 %s" % DATA_DIR)
    print("  Zamknij to okno, aby wyłączyć serwer.")
    print("=" * 56)
    if not (USTAWIENIA["azure_klucz"] or USTAWIENIA["elevenlabs_klucz"]):
        print("  Brak kluczy do głosów w chmurze – Ksenia użyje głosu tabletu.")
        print("  Wpisz klucz na stronie ustawień.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
