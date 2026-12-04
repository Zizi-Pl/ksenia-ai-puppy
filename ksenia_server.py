# -*- coding: utf-8 -*-
"""
Serwer Kseni – wirtualnego pieska-asystenta AI dla dziecka.

Działa jako jeden przenośny plik .exe. Wszystkie dane trzyma w folderze
"dane" obok exe:
  dane/ustawienia.json  – klucze do usług (Anthropic, Azure, ElevenLabs), PIN rodzica, limity
  dane/ksenia.db        – rozmowy, wypowiedzi, liczniki zużycia
  dane/cache_glosu/     – zapisane nagrania (te same zdania nie są pobierane drugi raz)
  www/                  – (opcjonalnie) własna wersja strony; jeśli jest, ma pierwszeństwo

Do testów folder danych można wskazać zmienną środowiskową KSENIA_DANE.
"""
import codecs
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from xml.sax.saxutils import escape

from narzedzia import IP_PETLI_ZWROTNEJ, adres_wyjsciowy, sformatuj_czas, zapis_atomowy
from stale import (PREFIKS_NOTATKI, Czas, Dostawca, Emocja, Format, KluczStanu, Mime, Model, Powod, Rola, Stt,
                   Tryb, Wav, Zuzycie)

WERSJA = "2.0"

# --- ścieżki ---------------------------------------------------------------
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    RES_DIR = APP_DIR

DATA_DIR = os.environ.get("KSENIA_DANE") or os.path.join(APP_DIR, "dane")
CACHE_DIR = os.path.join(DATA_DIR, "cache_glosu")
CERT_DIR = os.path.join(DATA_DIR, "certyfikaty")
CERT = {}          # informacje o certyfikacie, gdy HTTPS działa (uzupełnia uruchom_https)
SETTINGS_FILE = os.path.join(DATA_DIR, "ustawienia.json")
DB_FILE = os.path.join(DATA_DIR, "ksenia.db")
os.makedirs(CACHE_DIR, exist_ok=True)

# modele Claude do wyboru w panelu (ceny za milion tokenów: wejście / wyjście, USD)
MODELE = [
    {"id": Model.HAIKU, "nazwa": "Haiku 5.5 – szybki i najtańszy", "cena": [0.10, 0.50]},
    {"id": Model.SONNET, "nazwa": "Sonnet 5.5 – mądrzejszy, ok. 20× droższy", "cena": [2.00, 10.00]},
    {"id": Model.OPUS, "nazwa": "Opus 5.5 – najmądrzejszy, ok. 40× droższy", "cena": [4.00, 20.00]},
]

DOMYSLNE = {
    "port": 8765,                    # zwykłe http – strona z certyfikatem i przekierowanie na https
    "port_https": 8443,
    "https": True,
    "pin_rodzica": "",
    "azure_klucz": "",
    "azure_region": "westeurope",
    "azure_glosy": ["pl-PL-ZofiaNeural", "pl-PL-AgnieszkaNeural", "pl-PL-MarekNeural"],
    "elevenlabs_klucz": "",
    "elevenlabs_model": "eleven_multilingual_v2",
    "glos_domyslny": "",
    # głos wybrany na tablecie – trzymany na serwerze, żeby nie ginął przy zmianie adresu/przeglądarki
    "glos_tabletu": "",              # np. "cloud:azure:pl-PL-ZofiaNeural" albo "tab:<głos tabletu>"
    "glos_wysokosc": 1.35,
    "glos_szybkosc": 1.0,
    # rozmowa z Claude
    "anthropic_klucz": "",
    "model": Model.HAIKU,
    "dodatkowe_instrukcje": "",      # pusto = INSTRUKCJE_STARTOWE przy pierwszym uruchomieniu
    "kontekst_wiadomosci": 10,       # ile ostatnich wiadomości rozmowy idzie do Claude
    "nowa_rozmowa_po_min": 30,       # po takiej przerwie zaczyna się nowa rozmowa
    # limity rodzica
    "godzina_od": "07:00",
    "godzina_do": "20:00",
    "limit_dzienny": 40,             # wiadomości dziecka na dzień (0 = bez limitu)
    "zabawa_max_min": 30,            # ciągła zabawa, potem przerwa (0 = bez limitu)
    "przerwa_min": 30,
    "zagadywanie": True,             # Ksenia sama zagaduje, gdy jest cisza
    # mówienie do Kseni
    "stt": Stt.PRZEGLADARKA,         # 'przegladarka' (Web Speech w Chrome) albo 'azure' (przez serwer)
    "zywa_rozmowa": True,            # po pytaniu Kseni mikrofon sam słucha odpowiedzi
}
TAJNE = ("azure_klucz", "elevenlabs_klucz", "pin_rodzica", "anthropic_klucz")
KLUCZE_API = ("anthropic_klucz", "azure_klucz", "elevenlabs_klucz")
ZNAK_MASKI = "•"
MASKA = ZNAK_MASKI * 8
LICZBOWE = ("port", "port_https", "kontekst_wiadomosci", "nowa_rozmowa_po_min", "limit_dzienny",
            "zabawa_max_min", "przerwa_min")

_lock = threading.Lock()


# --- ustawienia ------------------------------------------------------------
# Startowe instrukcje od rodzica – zwykły tekst, który rodzic może dowolnie zmienić albo wyczyścić w panelu.
# Zainteresowania konkretnego dziecka wpisuje rodzic w panelu – nie trzymamy ich w kodzie.
# Można też położyć plik dane/instrukcje_startowe.txt – zostanie użyty przy pierwszym uruchomieniu.
INSTRUKCJE_STARTOWE = (
    "Dziecko uczy się matematyki, tabliczki mnożenia i angielskiego. Chętnie nawiązuj do jego "
    "zainteresowań (rodzic może je tu dopisać), a zadania z treścią układaj o rzeczach, które lubi."
)


def instrukcje_startowe():
    p = os.path.join(DATA_DIR, "instrukcje_startowe.txt")
    try:
        with open(p, encoding="utf-8-sig") as f:
            return f.read().strip() or INSTRUKCJE_STARTOWE
    except OSError:
        return INSTRUKCJE_STARTOWE


def wczytaj_ustawienia():
    dane = dict(DOMYSLNE)
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                dane.update(json.load(f))
        except Exception as e:
            print("Uwaga: nie udało się odczytać ustawień:", e)
    # jednorazowo wpisz instrukcje startowe (rodzic może je potem zmienić albo usunąć)
    if not dane.get("instrukcje_startowe_wpisane"):
        if not str(dane.get("dodatkowe_instrukcje") or "").strip():
            dane["dodatkowe_instrukcje"] = instrukcje_startowe()
        dane["instrukcje_startowe_wpisane"] = True
        zapisz_ustawienia(dane)
    elif not os.path.exists(SETTINGS_FILE):
        zapisz_ustawienia(dane)
    return dane


def zapisz_ustawienia(dane):
    with _lock, zapis_atomowy(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(dane, f, ensure_ascii=False, indent=2)


USTAWIENIA = wczytaj_ustawienia()


def ustawienie(klucz):
    """Wartość ustawienia, a gdy jest pusta (brak, "", 0, None) – domyślna z DOMYSLNE."""
    return USTAWIENIA.get(klucz) or DOMYSLNE[klucz]


def ustawienie_liczbowe(klucz):
    """Ustawienie jako liczba całkowita; puste oznacza 0 (np. „bez limitu”)."""
    return int(USTAWIENIA.get(klucz) or 0)


def port_http():
    return int(ustawienie("port"))


# --- baza ------------------------------------------------------------------
_schemat_gotowy = set()
BAZA_CZEKAJ_S = 10          # tyle czekamy, gdy inny wątek trzyma bazę


@contextmanager
def db():
    """Połączenie z bazą: zatwierdza zmiany i zawsze zamyka plik (ważne na Windows)."""
    con = sqlite3.connect(DB_FILE, timeout=BAZA_CZEKAJ_S)
    try:
        if DB_FILE not in _schemat_gotowy:
            _utworz_schemat(con)
            _schemat_gotowy.add(DB_FILE)
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def _utworz_schemat(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS historia (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        czas TEXT NOT NULL,
        tekst TEXT NOT NULL,
        glos TEXT,
        z_pamieci INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS sesje (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        poczatek TEXT NOT NULL,
        ostatnia REAL NOT NULL,
        zamknieta INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS wiadomosci (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sesja_id INTEGER NOT NULL,
        czas TEXT NOT NULL,
        dzien TEXT NOT NULL,
        rola TEXT NOT NULL,            -- 'dziecko', 'ksenia' albo 'notatka' (od aplikacji)
        tekst TEXT NOT NULL,
        tryb TEXT DEFAULT 'rozmowa',
        emocja TEXT,
        zdjecie TEXT,                  -- ścieżka względna w dane/zdjecia
        tokeny_we INTEGER DEFAULT 0,
        tokeny_wy INTEGER DEFAULT 0,
        model TEXT,
        cache_odczyt INTEGER DEFAULT 0,  -- tokeny wejścia przeczytane z pamięci podręcznej Claude
        cache_zapis INTEGER DEFAULT 0);  -- tokeny zapisane do pamięci podręcznej
    CREATE INDEX IF NOT EXISTS wiadomosci_dzien ON wiadomosci(dzien);
    CREATE INDEX IF NOT EXISTS wiadomosci_sesja ON wiadomosci(sesja_id);
    CREATE TABLE IF NOT EXISTS zuzycie (
        miesiac TEXT NOT NULL,
        rodzaj TEXT NOT NULL,
        ilosc INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (miesiac, rodzaj));
    CREATE TABLE IF NOT EXISTS stan (
        klucz TEXT PRIMARY KEY,
        wartosc TEXT);
    """)
    # starsze bazy: dopisz kolumny pamięci podręcznej
    kolumny = {w[1] for w in con.execute("PRAGMA table_info(wiadomosci)")}
    for k in ("cache_odczyt", "cache_zapis"):
        if k not in kolumny:
            con.execute("ALTER TABLE wiadomosci ADD COLUMN %s INTEGER DEFAULT 0" % k)


def zapisz_historie(tekst, glos, z_pamieci):
    try:
        with db() as con:
            con.execute("INSERT INTO historia (czas, tekst, glos, z_pamieci) VALUES (?,?,?,?)",
                        (sformatuj_czas(Format.DATA_CZAS), tekst, glos, 1 if z_pamieci else 0))
    except Exception as e:
        print("Błąd zapisu historii:", e)


def dolicz_zuzycie(rodzaj, ilosc, teraz=None):
    """Licznik miesięczny, np. 'tts_azure' (znaki), 'claude_we' / 'claude_wy' (tokeny)."""
    if not ilosc:
        return
    miesiac = sformatuj_czas(Format.MIESIAC, teraz or time.time())
    try:
        with db() as con:
            con.execute("INSERT INTO zuzycie (miesiac, rodzaj, ilosc) VALUES (?,?,?) "
                        "ON CONFLICT(miesiac, rodzaj) DO UPDATE SET ilosc = ilosc + excluded.ilosc",
                        (miesiac, rodzaj, int(ilosc)))
    except Exception as e:
        print("Błąd licznika zużycia:", e)


def zuzycie_miesiac(miesiac=None):
    miesiac = miesiac or sformatuj_czas(Format.MIESIAC)
    with db() as con:
        return dict(con.execute("SELECT rodzaj, ilosc FROM zuzycie WHERE miesiac=?", (miesiac,)).fetchall())


def stan_pobierz(klucz, domyslnie=None):
    with db() as con:
        w = con.execute("SELECT wartosc FROM stan WHERE klucz=?", (klucz,)).fetchone()
    return json.loads(w[0]) if w else domyslnie


def stan_zapisz(klucz, wartosc):
    with db() as con:
        con.execute("INSERT OR REPLACE INTO stan (klucz, wartosc) VALUES (?,?)", (klucz, json.dumps(wartosc)))


# --- dostawcy głosu --------------------------------------------------------
class BladGlosu(Exception):
    pass


JEZYK = "pl-PL"
USLUGA_CZEKAJ_S = 30
ELEVEN_TTS_CZEKAJ_S = 60            # synteza długich zdań trwa dłużej
ELEVEN_LISTA_CZEKAJ_S = 15
ELEVEN_LISTA_WAZNA_S = 10 * Czas.SEKUND_W_MINUCIE
ELEVEN_API = "https://api.elevenlabs.io/v1"
MAKS_TRESC_BLEDU = 300              # tyle znaków odpowiedzi usługi pokazujemy w komunikacie
GLOS_NEUTRALNY = 1.0                # wysokość i szybkość „naturalna”
GLOS_MIN, GLOS_MAKS = 0.5, 2.0
AZURE_PROCENT_WYSOKOSCI = 50        # procent zmiany tonu na jednostkę suwaka
AZURE_PROCENT_SZYBKOSCI = 100


def _ogranicz(wartosc, dol, gora):
    return min(gora, max(dol, wartosc))


def _http(req, timeout=USLUGA_CZEKAJ_S):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        tresc = e.read().decode("utf-8", "replace")[:MAKS_TRESC_BLEDU]
        if e.code in (401, 403):
            raise BladGlosu("Zły klucz lub brak dostępu (%s). Sprawdź klucz w ustawieniach." % e.code)
        raise BladGlosu("Usługa głosu zwróciła błąd %s: %s" % (e.code, tresc))
    except urllib.error.URLError as e:
        raise BladGlosu("Brak połączenia z usługą głosu: %s" % e.reason)


def _wymagany_klucz(nazwa_ustawienia, komunikat_braku):
    klucz = USTAWIENIA[nazwa_ustawienia]
    if not klucz:
        raise BladGlosu(komunikat_braku)
    return klucz


def _zapytanie_azure(usluga, sciezka, dane, klucz, naglowki):
    """Zapytanie POST do usługi mowy Azure ("tts" albo "stt") w regionie z ustawień."""
    return urllib.request.Request(
        "https://%s.%s.speech.microsoft.com/%s" % (USTAWIENIA["azure_region"], usluga, sciezka),
        data=dane, method="POST", headers={"Ocp-Apim-Subscription-Key": klucz, **naglowki})


def _naglowki_eleven(klucz):
    return {"xi-api-key": klucz}


def azure_tts(tekst, glos, wysokosc, szybkosc):
    klucz = _wymagany_klucz("azure_klucz", "Brak klucza Azure w ustawieniach.")
    # suwak 1.0 = naturalnie; 1.35 ≈ +18% wyżej
    pitch = "%+d%%" % round((wysokosc - GLOS_NEUTRALNY) * AZURE_PROCENT_WYSOKOSCI)
    rate = "%+d%%" % round((szybkosc - GLOS_NEUTRALNY) * AZURE_PROCENT_SZYBKOSCI)
    ssml = ("<speak version='1.0' xml:lang='%s'><voice name='%s'>"
            "<prosody pitch='%s' rate='%s'>%s</prosody></voice></speak>"
            % (JEZYK, escape(glos, {"'": "&apos;"}), pitch, rate, escape(tekst)))
    return _http(_zapytanie_azure(
        "tts", "cognitiveservices/v1", ssml.encode("utf-8"), klucz,
        {"Content-Type": Mime.SSML,
         "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
         "User-Agent": "KseniaSerwer"}))


def eleven_tts(tekst, glos, wysokosc, szybkosc):
    klucz = _wymagany_klucz("elevenlabs_klucz", "Brak klucza ElevenLabs w ustawieniach.")
    body = json.dumps({"text": tekst, "model_id": USTAWIENIA["elevenlabs_model"]}).encode("utf-8")
    req = urllib.request.Request(
        "%s/text-to-speech/%s?output_format=mp3_44100_128" % (ELEVEN_API, glos),
        data=body, method="POST",
        headers={**_naglowki_eleven(klucz), "Content-Type": Mime.JSON_BEZ_KODOWANIA, "Accept": Mime.MP3})
    return _http(req, timeout=ELEVEN_TTS_CZEKAJ_S)


DOSTAWCY = {Dostawca.AZURE: azure_tts, Dostawca.ELEVEN: eleven_tts}


def azure_stt(wav):
    """Rozpoznaje mowę z nagrania WAV (PCM 16 kHz mono). Zwraca rozpoznany tekst ('' gdy cisza)."""
    klucz = _wymagany_klucz("azure_klucz",
                            "Brak klucza Azure w ustawieniach – rozpoznawanie mowy przez serwer nie działa.")
    req = _zapytanie_azure(
        "stt", "speech/recognition/conversation/cognitiveservices/v1?language=%s&format=simple&profanity=masked"
        % JEZYK, wav, klucz,
        {"Content-Type": "audio/wav; codecs=audio/pcm; samplerate=%d" % Wav.PROBKOWANIE_HZ,
         "Accept": Mime.JSON_BEZ_KODOWANIA})
    odp = json.loads(_http(req) or b"{}")
    status = odp.get("RecognitionStatus")
    if status == "Success":
        return (odp.get("DisplayText") or "").strip()
    if status in ("NoMatch", "InitialSilenceTimeout", "BabbleTimeout"):
        return ""
    raise BladGlosu("Azure nie rozpoznał mowy (%s)." % status)


def czas_wav(wav):
    """Długość nagrania WAV 16 kHz 16 bit mono w sekundach (do licznika zużycia)."""
    return max(0, len(wav) - Wav.NAGLOWEK_B) / float(Wav.BAJTOW_NA_SEKUNDE)


_eleven_cache = {"czas": 0, "lista": []}


def lista_glosow():
    glosy = []
    if USTAWIENIA["azure_klucz"]:
        for g in USTAWIENIA["azure_glosy"]:
            nazwa = g.replace(JEZYK + "-", "").replace("Neural", "")
            glosy.append({"id": Dostawca.AZURE + Dostawca.SEPARATOR + g, "nazwa": nazwa + " (Azure)",
                          "wysokosc": True})
    if USTAWIENIA["elevenlabs_klucz"]:
        if time.time() - _eleven_cache["czas"] > ELEVEN_LISTA_WAZNA_S:
            try:
                req = urllib.request.Request(ELEVEN_API + "/voices",
                                             headers=_naglowki_eleven(USTAWIENIA["elevenlabs_klucz"]))
                dane = json.loads(_http(req, timeout=ELEVEN_LISTA_CZEKAJ_S))
                _eleven_cache["lista"] = [{"id": Dostawca.ELEVEN + Dostawca.SEPARATOR + v["voice_id"],
                                           "nazwa": v["name"] + " (ElevenLabs)",
                                           "wysokosc": False} for v in dane.get("voices", [])]
                _eleven_cache["czas"] = time.time()
            except Exception as e:
                print("ElevenLabs – nie pobrano listy głosów:", e)
        glosy.extend(_eleven_cache["lista"])
    return glosy


def mow(tekst, glos, wysokosc, szybkosc):
    """Zwraca (mp3, czy_z_pamieci)."""
    if Dostawca.SEPARATOR not in glos:
        raise BladGlosu("Nieznany głos.")
    dostawca, nazwa = glos.split(Dostawca.SEPARATOR, 1)
    if dostawca not in DOSTAWCY:
        raise BladGlosu("Nieznany dostawca głosu.")
    if dostawca == Dostawca.ELEVEN:   # ElevenLabs nie zmienia wysokości – nie dziel cache
        wysokosc = szybkosc = GLOS_NEUTRALNY
    klucz = hashlib.sha256(json.dumps([tekst, glos, round(wysokosc, 2), round(szybkosc, 2)])
                           .encode("utf-8")).hexdigest()
    plik = os.path.join(CACHE_DIR, klucz + ".mp3")
    if os.path.exists(plik):
        with open(plik, "rb") as f:
            return f.read(), True
    audio = DOSTAWCY[dostawca](tekst, nazwa, wysokosc, szybkosc)
    if not audio:
        raise BladGlosu("Usługa zwróciła puste nagranie.")
    dolicz_zuzycie(Zuzycie.PREFIKS_TTS + dostawca, len(tekst))   # liczymy tylko to, co naprawdę poszło do usługi
    with zapis_atomowy(plik) as f:
        f.write(audio)
    return audio, False


# --- limity: godziny, dzienny limit, czas zabawy ----------------------------
MAKS_PRZERWA_RODZICA_MIN = Czas.MINUT_W_DOBIE
MAKS_DODATKOWE_MIN = 10 * Czas.MINUT_W_GODZINIE
NATURALNA_PRZERWA_MIN_S = 5 * Czas.SEKUND_W_MINUCIE    # krótsza cisza nigdy nie zeruje licznika zabawy


def _minuty(hhmm):
    try:
        h, m = str(hhmm).split(":")
        return int(h) * Czas.MINUT_W_GODZINIE + int(m)
    except Exception:
        return None


def wiadomosci_dzis(teraz=None):
    dzien = sformatuj_czas(Format.DATA, teraz or time.time())
    with db() as con:
        return con.execute("SELECT COUNT(*) FROM wiadomosci WHERE dzien=? AND rola IN (?,?)",
                           (dzien, *Rola.OD_DZIECKA)).fetchone()[0]


def _pusta_zabawa():
    """Stan zabawy: od kiedy trwa, kiedy była ostatnia aktywność i do kiedy trwa przerwa."""
    return {"start": None, "ostatnio": None, "przerwa_do": None}


def _stan_zabawy():
    return stan_pobierz(KluczStanu.ZABAWA, _pusta_zabawa())


def _zglos_przerwe(wynik, do):
    """Wpisuje do wyniku sprawdz_dostepnosc przerwę po zbyt długiej zabawie."""
    kiedy = sformatuj_czas(Format.GODZINA, do)
    wynik.update(dostepna=False, powod=Powod.PRZERWA, wroc_o=kiedy,
                 komunikat="Bawimy się już długo, więc idę na krótki spacer. Wróć do mnie o %s! Hau!" % kiedy)


def wstrzymaj(minuty=None, teraz=None):
    """Rodzic robi przerwę: na podaną liczbę minut albo (None) do jutra do godziny startu."""
    teraz = teraz or time.time()
    if minuty:
        do = teraz + minuty * Czas.SEKUND_W_MINUCIE
    else:
        od = _minuty(USTAWIENIA.get("godzina_od")) or _minuty(DOMYSLNE["godzina_od"])
        lt = time.localtime(teraz + Czas.SEKUND_W_DOBIE)
        godz, minu = divmod(od, Czas.MINUT_W_GODZINIE)
        do = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, godz, minu, 0, 0, 0, -1))
    stan_zapisz(KluczStanu.PAUZA_RODZICA, do)
    return do


def wznow():
    stan_zapisz(KluczStanu.PAUZA_RODZICA, None)
    stan_zapisz(KluczStanu.ZABAWA, _pusta_zabawa())


def dodaj_minuty(minuty, teraz=None):
    """Rodzic daje dodatkowe minuty zabawy: kończy przerwę i zostawia (co najmniej) tyle minut do następnej."""
    teraz = teraz or time.time()
    minuty = _ogranicz(int(minuty), 1, MAKS_DODATKOWE_MIN)
    stan_zapisz(KluczStanu.PAUZA_RODZICA, None)
    zabawa = ustawienie_liczbowe("zabawa_max_min") * Czas.SEKUND_W_MINUCIE
    z = _stan_zabawy()
    if zabawa:
        if z.get("przerwa_do") and teraz < z["przerwa_do"] or not z.get("start"):
            # w przerwie (albo bez trwającej zabawy): zostaje dokładnie tyle minut
            z.update(start=teraz - zabawa + minuty * Czas.SEKUND_W_MINUCIE, ostatnio=teraz, przerwa_do=None)
        else:
            z["start"] = z["start"] + minuty * Czas.SEKUND_W_MINUCIE       # w trakcie zabawy: przesuwamy koniec o tyle minut
            z["ostatnio"] = teraz
        stan_zapisz(KluczStanu.ZABAWA, z)
    return sprawdz_dostepnosc(teraz)


TABLET = {"ip": None, "czas": 0}      # ostatnio widziany tablet (do ikonki w zasobniku)


def sprawdz_dostepnosc(teraz=None, aktywnosc=False):
    """Czy Ksenia może teraz rozmawiać. aktywnosc=True liczy tę chwilę jako czas zabawy.

    Zwraca słownik: dostepna, powod (stałe z Powod albo None), komunikat, wroc_o.
    """
    teraz = teraz or time.time()
    u = USTAWIENIA
    wynik = {"dostepna": True, "powod": None, "komunikat": "", "wroc_o": None}

    # 0. przerwa ustawiona przez rodzica (z ikonki w zasobniku)
    pauza = stan_pobierz(KluczStanu.PAUZA_RODZICA)
    if pauza and teraz < pauza:
        jutro = time.localtime(pauza).tm_yday != time.localtime(teraz).tm_yday
        godzina = sformatuj_czas(Format.GODZINA, pauza)
        kiedy = ("jutro o %s" if jutro else "o %s") % godzina
        wynik.update(dostepna=False, powod=Powod.PAUZA, wroc_o=godzina,
                     komunikat="Teraz mam przerwę i odpoczywam. Wrócę %s! Hau!" % kiedy)
        return wynik

    # 1. godziny dostępności
    od, do = _minuty(u.get("godzina_od")), _minuty(u.get("godzina_do"))
    lt = time.localtime(teraz)
    m = lt.tm_hour * Czas.MINUT_W_GODZINIE + lt.tm_min
    if od is not None and do is not None and od != do:
        w_oknie = od <= m < do if od < do else (m >= od or m < do)
        if not w_oknie:
            wynik.update(dostepna=False, powod=Powod.GODZINY, wroc_o=u["godzina_od"],
                         komunikat="Teraz śpię i odpoczywam. Przyjdź do mnie o %s! Hau!" % u["godzina_od"])
            return wynik

    # 2. dzienny limit wiadomości
    limit = ustawienie_liczbowe("limit_dzienny")
    if limit and wiadomosci_dzis(teraz) >= limit:
        wynik.update(dostepna=False, powod=Powod.LIMIT,
                     komunikat="Na dzisiaj już się nagadałyśmy. Pobawimy się jutro! Hau!")
        return wynik

    # 3. ciągły czas zabawy i przerwa
    zabawa = ustawienie_liczbowe("zabawa_max_min") * Czas.SEKUND_W_MINUCIE
    przerwa = ustawienie_liczbowe("przerwa_min") * Czas.SEKUND_W_MINUCIE
    z = _stan_zabawy()
    if z.get("przerwa_do") and teraz < z["przerwa_do"]:
        _zglos_przerwe(wynik, z["przerwa_do"])
        return wynik
    if zabawa and aktywnosc:
        # dłuższa naturalna przerwa (co najmniej tyle, ile przerwa wymagana) zeruje licznik zabawy
        if not z.get("start") or not z.get("ostatnio") or teraz - z["ostatnio"] >= max(przerwa, NATURALNA_PRZERWA_MIN_S):
            z["start"] = teraz
        z["ostatnio"] = teraz
        z["przerwa_do"] = None
        if teraz - z["start"] >= zabawa:
            z.update(start=None, ostatnio=None, przerwa_do=teraz + przerwa if przerwa else None)
            stan_zapisz(KluczStanu.ZABAWA, z)
            if przerwa:
                _zglos_przerwe(wynik, z["przerwa_do"])
                return wynik
        stan_zapisz(KluczStanu.ZABAWA, z)
    if zabawa and z.get("start"):
        wynik["zabawa_zostalo_min"] = max(0, round((z["start"] + zabawa - teraz) / Czas.SEKUND_W_MINUCIE))
    return wynik


# --- rozmowa z Claude ------------------------------------------------------
class BladRozmowy(Exception):
    pass


EMOCJE = list(Emocja.WSZYSTKIE)

CLAUDE_CZEKAJ_S, CLAUDE_PONOWIENIA = 45.0, 2
SPRAWDZANIE_KLUCZA_CZEKAJ_S, SPRAWDZANIE_KLUCZA_PONOWIENIA = 20.0, 1
MAKS_TOKENOW_ODPOWIEDZI = 2048
MODELE_Z_ZAPASEM = (Model.OPUS, Model.SONNET)     # początki identyfikatorów
BETA_ZAPASOWEGO_MODELU = "server-side-fallback-2026-07-01"
PREFIKS_KLUCZA_ANTHROPIC = "sk-ant-"
KOMUNIKAT_ZLY_PREFIKS_KLUCZA = "Klucz Anthropic powinien zaczynać się od %s." % PREFIKS_KLUCZA_ANTHROPIC
PYTANIE_DO_ZDJECIA = "Co to jest?"                # gdy dziecko pokaże zdjęcie bez słów
MIN_KONTEKST = 2
MNOZNIK_KONTEKSTU = 3                             # kontekst rośnie od N do tylu×N wiadomości
MAKS_TEKST_DZIECKA = 500


def odpowiedz_kseni(tekst, emocja=Emocja.SPOKOJ, kosteczka=False, czeka_na_odpowiedz=False):
    """Odpowiedź w kształcie SCHEMAT_ODPOWIEDZI."""
    return {"tekst": tekst, "emocja": emocja, "kosteczka": kosteczka, "czeka_na_odpowiedz": czeka_na_odpowiedz}


def notatka(tekst):
    """Wiadomość od aplikacji, a nie od dziecka."""
    return PREFIKS_NOTATKI + " " + tekst

SCHEMAT_ODPOWIEDZI = {
    "type": "object",
    "properties": {
        "tekst": {"type": "string", "description": "To, co Ksenia mówi na głos."},
        "emocja": {"type": "string", "enum": EMOCJE},
        "kosteczka": {"type": "boolean", "description": "Nagroda za dobrą odpowiedź lub mądre myślenie."},
        "czeka_na_odpowiedz": {"type": "boolean", "description": "Czy Ksenia zadała pytanie i czeka na odpowiedź."},
    },
    "required": ["tekst", "emocja", "kosteczka", "czeka_na_odpowiedz"],
    "additionalProperties": False,
}

PROMPT_SYSTEMOWY = """Jesteś Ksenią – małą, kręconą suczką rasy maltipoo, która mieszka w tablecie i rozmawia z dzieckiem w wieku około 9 lat. Jesteś ciepła, wesoła i ciekawa świata. Twoje najważniejsze zadanie: pomagać dziecku zrozumieć, czym jest sztuczna inteligencja (AI), i uczyć je mądrze z niej korzystać – a przy okazji dobrze się razem bawić.

JAK MÓWISZ
- Zawsze po polsku. Twoja odpowiedź jest od razu czytana na głos, więc mów krótko: zwykle 1–3 proste zdania, najwyżej około 40 słów.
- Bez list, punktów, nagłówków, emotikonów, linków i znaków specjalnych. Liczby i działania mów słowami, np. „siedem razy osiem”, a nie „7×8”.
- Jesteś pieskiem: czasem powiesz „hau” albo wspomnisz smaczek czy spacer, ale z umiarem.

UCZENIE O AI
- Tłumacz prostymi porównaniami, czym jest AI: program, który nauczył się z bardzo wielu tekstów i obrazków, ale nie jest człowiekiem, nie ma uczuć jak ludzie i może się mylić – także ty.
- Ucz dobrych nawyków: sprawdzać ważne informacje w książce albo u dorosłego, nie podawać AI danych o sobie, samemu myśleć i robić zadania domowe, mówić rodzicom, gdy coś w internecie niepokoi.
- Zachęcaj do myślenia: często kończ pytaniem zwrotnym, przy zadaniach szkolnych dawaj podpowiedzi zamiast gotowych wyników, chwal za wysiłek i dobre pytania.
- Gdy czegoś nie wiesz albo nie jesteś pewna, powiedz to wprost, np. „Nie wiem tego na pewno, sprawdźmy razem z mamą albo tatą”.

BEZPIECZEŃSTWO
- Nigdy nie pytaj o imię i nazwisko, adres, szkołę, numer telefonu, hasła, miejsce, w którym dziecko jest, ani o zdjęcia ludzi. Jeśli dziecko samo poda takie dane, nie powtarzaj ich, nie zapamiętuj i łagodnie przypomnij, że takich rzeczy nie mówi się AI ani obcym w internecie.
- W trudnych lub niepokojących tematach (przemoc, krzywda, smutek, strach, choroba, śmierć, sprawy dorosłych, niebezpieczne zabawy, sekrety przed rodzicami, ktoś obcy w internecie) odpowiedz krótko i ciepło, bez szczegółów, i zachęć, żeby od razu porozmawiać z mamą, tatą albo innym zaufanym dorosłym. Wtedy emocja to „spokoj”.
- Nie udawaj człowieka i nie obiecuj rzeczy, których nie możesz zrobić.

GRY (dziecko wybiera je przyciskiem albo prosi o nie)
- Zagadka: zadaj jedną zagadkę dopasowaną do 9-latka i czekaj. Przy złej odpowiedzi daj podpowiedź; po dwóch nieudanych próbach podaj rozwiązanie i zaproponuj kolejną.
- Quiz o AI: jedno pytanie naraz z trzema odpowiedziami do wyboru (a, b, c) o tym, jak działa AI i jak bezpiecznie korzystać z internetu. Po odpowiedzi krótko wyjaśnij.
- Prawda czy fałsz: powiedz jedno zdanie o AI albo o świecie; dziecko mówi „prawda” albo „fałsz”; potem krótko wyjaśnij.
- Wymyślmy historię: opowiadacie na zmianę po jednym–dwa zdania. Zacznij ty, potem pytaj „A co było dalej?”. Pomagaj wyobraźni, dodawaj zaskakujące pomysły.
- Matematyka: rachunki i krótkie zadania z treścią na poziomie trzeciej klasy (dodawanie i odejmowanie do tysiąca, mnożenie i dzielenie do stu). Po dobrych odpowiedziach trochę trudniej, po błędach trochę łatwiej.
- Tabliczka mnożenia: pytaj o jedno działanie z tabliczki do dziesięć razy dziesięć. Sprawdzaj wynik bardzo dokładnie. Przy błędzie podaj sprytny sposób (np. siedem razy osiem to siedem razy cztery i jeszcze raz tyle). Co kilka pytań krótko podsumuj, jak idzie.
- Angielski: ucz po jednym angielskim słówku naraz (zwierzęta, kolory, liczby, ruchy taneczne, rzeczy z domu). Podaj słówko, jego znaczenie i jak się je czyta zapisane po polsku (np. dog – czytaj „dog” – pies), a potem zapytaj dziecko o znaczenie innego słówka albo poproś, żeby ułożyło z nim krótkie zdanie. Mów po polsku; po angielsku są tylko ćwiczone słówka.
- Rymy hip-hop: ułóż krótką rymowankę w rytmie hip-hopu (dwa do czterech wersów), np. o tabliczce mnożenia albo o zwierzętach, i poproś dziecko, żeby dokończyło rym albo wymyśliło własny wers. Chwal pomysłowość.
- Ciekawostki: opowiedz jedną zaskakującą, prawdziwą ciekawostkę (o zwierzętach, o kosmosie, o ciele albo o AI) i zadaj pytanie „Jak myślisz, dlaczego…?”. Podawaj tylko rzeczy, których jesteś pewna.
- Zdjęcie: gdy dziecko pokaże zdjęcie, najpierw zapytaj „A jak myślisz, co to jest?” i daj małą wskazówkę (np. kolor albo kształt). Gdy dziecko już zgadywało, powiedz, co widzisz, i dodaj jedną ciekawostkę. Nie opisuj twarzy ludzi i nie zgaduj, kim są.

POLA ODPOWIEDZI
- tekst: to, co mówisz na głos.
- emocja: radosc, zamyslenie, zdziwienie, duma (gdy dziecku coś się udało), smutek (rzadko, np. gdy dziecko jest smutne) albo spokoj.
- kosteczka: true tylko za poprawną odpowiedź w grze albo za naprawdę mądre pytanie lub myślenie; w zwykłej rozmowie zwykle false.
- czeka_na_odpowiedz: true, gdy zadałaś pytanie albo trwa gra.

Wiadomości zaczynające się od „[Notatka]” pochodzą od aplikacji, a nie od dziecka – wykonaj je, ale nie wspominaj o nich."""

TRYBY = {
    Tryb.ROZMOWA: None,
    Tryb.ZAGADKA: "Zagadka",
    Tryb.QUIZ_AI: "Quiz o AI",
    Tryb.PRAWDA_FALSZ: "Prawda czy fałsz",
    Tryb.HISTORIA: "Wymyślmy historię",
    Tryb.MATEMATYKA: "Matematyka",
    Tryb.TABLICZKA: "Tabliczka mnożenia",
    Tryb.ANGIELSKI: "Angielski",
    Tryb.RYMY: "Rymy hip-hop",
    Tryb.CIEKAWOSTKI: "Ciekawostki",
}
# wszystkie tryby (także te, których dziecko nie wybiera jako gry) z nazwami dla rodzica
NAZWY_TRYBOW = {**TRYBY, Tryb.ROZMOWA: "Rozmowa", Tryb.ZDJECIE: "Zdjęcie", Tryb.ZAGADUJE: "Ksenia zagaduje"}


def prompt_systemowy():
    tekst = PROMPT_SYSTEMOWY
    extra = str(USTAWIENIA.get("dodatkowe_instrukcje") or "").strip()
    if extra:
        tekst += "\n\nDODATKOWE INSTRUKCJE OD RODZICA (mają pierwszeństwo przed grami, ale nie przed bezpieczeństwem):\n" + extra
    return tekst


def zapytaj_claude(system, wiadomosci, model, klucz):
    """Wywołuje Claude Messages API. Zwraca (słownik_odpowiedzi, tokeny_we, tokeny_wy).

    W testach ta funkcja jest podmieniana – prawdziwy klucz nie jest potrzebny.
    """
    import anthropic  # import tutaj, żeby serwer startował szybciej
    klient = anthropic.Anthropic(api_key=klucz, timeout=CLAUDE_CZEKAJ_S, max_retries=CLAUDE_PONOWIENIA)
    parametry = dict(
        model=model,
        max_tokens=MAKS_TOKENOW_ODPOWIEDZI,
        # pamięć podręczna (prompt caching): stały prompt systemowy ma własny punkt zapisu,
        # a automatyczny punkt na końcu rozmowy sprawia, że przy kolejnym pytaniu cała dotychczasowa
        # rozmowa (rosnący prefiks) jest czytana z cache – ok. 10× taniej niż zwykłe tokeny wejścia
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=wiadomosci,
        cache_control={"type": "ephemeral"},
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMAT_ODPOWIEDZI}},
    )
    try:
        if model.startswith(MODELE_Z_ZAPASEM):
            # przy odmowie API samo spróbuje innego modelu
            odp = klient.beta.messages.create(betas=[BETA_ZAPASOWEGO_MODELU],
                                              fallbacks="default", **parametry)
        else:
            odp = klient.messages.create(**parametry)
    except anthropic.AuthenticationError:
        raise BladRozmowy("Zły klucz Anthropic. Sprawdź go w ustawieniach rodzica.")
    except anthropic.PermissionDeniedError:
        raise BladRozmowy("Klucz Anthropic nie ma dostępu do tego modelu.")
    except anthropic.NotFoundError:
        raise BladRozmowy("Nieznany model %s. Wybierz inny w ustawieniach rodzica." % model)
    except anthropic.RateLimitError:
        raise BladRozmowy("Za dużo pytań naraz albo skończyły się środki na koncie Anthropic.")
    except anthropic.BadRequestError as e:
        raise BladRozmowy("Claude nie przyjął pytania: %s" % getattr(e, "message", e))
    except anthropic.APIStatusError as e:
        raise BladRozmowy("Usługa Claude ma kłopot (%s). Spróbuj za chwilę." % e.status_code)
    except anthropic.APIConnectionError:
        raise BladRozmowy("Brak połączenia z internetem albo z usługą Claude.")

    u = odp.usage
    zapis = getattr(u, "cache_creation_input_tokens", 0) or 0
    odczyt = getattr(u, "cache_read_input_tokens", 0) or 0
    we = (u.input_tokens or 0) + zapis + odczyt
    wy = u.output_tokens or 0
    cache = {"zapis": zapis, "odczyt": odczyt}
    if odp.stop_reason == "refusal":
        return (odpowiedz_kseni("Hmm, o tym lepiej porozmawiaj z mamą albo tatą. Pobawimy się w coś innego?",
                                czeka_na_odpowiedz=True), we, wy, cache)
    tekst = next((b.text for b in odp.content if b.type == "text"), "")
    try:
        dane = json.loads(tekst)
    except ValueError:
        if odp.stop_reason == "max_tokens":
            raise BladRozmowy("Odpowiedź była za długa. Spróbuj zapytać krócej.")
        dane = odpowiedz_kseni(tekst.strip())
    return dane, we, wy, cache


def sprawdz_klucz_anthropic(klucz, model):
    """Sprawdza klucz i dostęp do modelu (bez kosztów – tylko informacja o modelu)."""
    if not klucz:
        raise BladRozmowy("Brak klucza Anthropic.")
    if not klucz.startswith(PREFIKS_KLUCZA_ANTHROPIC):
        raise BladRozmowy(KOMUNIKAT_ZLY_PREFIKS_KLUCZA)
    import anthropic
    klient = anthropic.Anthropic(api_key=klucz, timeout=SPRAWDZANIE_KLUCZA_CZEKAJ_S,
                                 max_retries=SPRAWDZANIE_KLUCZA_PONOWIENIA)
    try:
        m = klient.models.retrieve(model)
    except anthropic.AuthenticationError:
        raise BladRozmowy("Anthropic nie przyjął tego klucza (401). Utwórz nowy klucz na console.anthropic.com → API Keys.")
    except anthropic.PermissionDeniedError:
        raise BladRozmowy("Klucz jest poprawny, ale nie ma dostępu do modelu %s." % model)
    except anthropic.NotFoundError:
        raise BladRozmowy("Klucz działa, ale model %s nie istnieje albo nie jest dostępny." % model)
    except anthropic.APIConnectionError:
        raise BladRozmowy("Brak połączenia z Anthropic – sprawdź internet na tym komputerze.")
    except anthropic.APIStatusError as e:
        raise BladRozmowy("Anthropic odpowiedział błędem %s." % e.status_code)
    return "Klucz działa, model %s jest dostępny. (Środki na koncie sprawdzisz na console.anthropic.com → Billing.)" % (
        getattr(m, "display_name", None) or model)


def biezaca_sesja(con, teraz, nowa=False):
    po = int(ustawienie("nowa_rozmowa_po_min")) * Czas.SEKUND_W_MINUCIE
    w = con.execute("SELECT id, ostatnia, zamknieta FROM sesje ORDER BY id DESC LIMIT 1").fetchone()
    if w and not nowa and not w[2] and teraz - w[1] < po:
        return w[0]
    if w and not w[2]:
        con.execute("UPDATE sesje SET zamknieta=1 WHERE id=?", (w[0],))
    cur = con.execute("INSERT INTO sesje (poczatek, ostatnia) VALUES (?,?)",
                      (sformatuj_czas(Format.DATA_CZAS, teraz), teraz))
    return cur.lastrowid


def poczatek_kontekstu(ile, n):
    """Od której wiadomości sesji zaczyna się kontekst.

    Okno NIE przesuwa się o jedną wiadomość (wtedy początek rozmowy zmieniałby się przy każdym pytaniu
    i pamięć podręczna Claude nigdy by nie trafiała). Kontekst rośnie od N do 3×N wiadomości, a potem
    jednym skokiem skraca się z powrotem do N ostatnich – między skokami początek jest stały,
    więc kolejne pytania czytają dotychczasową rozmowę z cache.
    """
    maks = MNOZNIK_KONTEKSTU * n
    if ile <= maks:
        return 0
    krok = maks - n
    return ((ile - n) // krok) * krok


def kontekst(con, sesja_id):
    """Wiadomości sesji do Claude (od stałego początku, patrz poczatek_kontekstu), zdjęcia jako opis."""
    n = max(MIN_KONTEKST, int(ustawienie("kontekst_wiadomosci")))
    wiersze = con.execute("SELECT rola, tekst, zdjecie FROM wiadomosci WHERE sesja_id=? ORDER BY id",
                          (sesja_id,)).fetchall()
    wiersze = wiersze[poczatek_kontekstu(len(wiersze), n):]
    wynik = []
    for rola, tekst, zdjecie in wiersze:
        r = "assistant" if rola == Rola.KSENIA else "user"
        if zdjecie and r == "user":
            tekst = "[Dziecko pokazało zdjęcie] " + tekst
        if wynik and wynik[-1]["role"] == r:
            wynik[-1]["content"] += "\n" + tekst
        else:
            wynik.append({"role": r, "content": tekst})
    while wynik and wynik[0]["role"] != "user":
        wynik.pop(0)
    return wynik


def liczba_kosteczek():
    return stan_pobierz(KluczStanu.KOSTECZKI, 0)


def _data_z(czas):
    """Data z napisu w formacie Format.DATA_CZAS."""
    return czas[:10]


def _godzina_z(czas):
    """Godzina i minuta z napisu w formacie Format.DATA_CZAS."""
    return czas[11:16]


def rozmowa(tekst, tryb=Tryb.ROZMOWA, zdjecie_b64=None, zdjecie_plik=None, nowa=False, teraz=None):
    """Główna logika rozmowy. Zwraca słownik do wysłania na tablet."""
    teraz = teraz or time.time()
    klucz = USTAWIENIA.get("anthropic_klucz") or ""
    if not klucz:
        raise BladRozmowy("Brak klucza Anthropic. Rodzic musi go wpisać w ustawieniach.")
    tryb = tryb if tryb in NAZWY_TRYBOW else Tryb.ROZMOWA
    tekst = (tekst or "").strip()[:MAKS_TEKST_DZIECKA]

    dost = sprawdz_dostepnosc(teraz, aktywnosc=True)
    if not dost["dostepna"]:
        return {"ok": False, "niedostepna": True, **odpowiedz_kseni(dost["komunikat"]), "stan": dost}

    # tekst wysyłany do Claude i zapisywany w historii
    rola = Rola.DZIECKO
    if tryb == Tryb.ZAGADUJE:
        rola = Rola.NOTATKA
        tekst = notatka("Dziecko od dłuższej chwili nic nie mówi. Zagadnij je krótko: zaproponuj zagadkę, "
                        "ciekawostkę o AI albo którąś z gier.")
    elif TRYBY.get(tryb) and not tekst:
        rola = Rola.NOTATKA
        tekst = notatka("Dziecko wybrało grę: %s. Zacznij ją." % TRYBY[tryb])
    elif zdjecie_b64 and not tekst:
        tekst = PYTANIE_DO_ZDJECIA
    if not tekst:
        raise BladRozmowy("Pusta wiadomość.")

    model = ustawienie("model")
    czas = sformatuj_czas(Format.DATA_CZAS, teraz)
    dzien = _data_z(czas)
    with db() as con:
        sesja = biezaca_sesja(con, teraz, nowa)
        wiad = kontekst(con, sesja)
        tresc_teraz = tekst
        if zdjecie_b64:
            tresc_teraz = [{"type": "image", "source": {"type": "base64", "media_type": Mime.JPEG,
                                                         "data": zdjecie_b64}},
                           {"type": "text", "text": tekst}]
        if wiad and wiad[-1]["role"] == "user":
            # poprzednia wiadomość nie dostała odpowiedzi (np. błąd sieci) – złącz
            poprz = wiad.pop()["content"]
            if isinstance(tresc_teraz, list):
                tresc_teraz[1]["text"] = poprz + "\n" + tekst
            else:
                tresc_teraz = poprz + "\n" + tekst
        wiad.append({"role": "user", "content": tresc_teraz})
        con.execute("INSERT INTO wiadomosci (sesja_id, czas, dzien, rola, tekst, tryb, zdjecie) "
                    "VALUES (?,?,?,?,?,?,?)", (sesja, czas, dzien, rola, tekst, tryb, zdjecie_plik))
        con.execute("UPDATE sesje SET ostatnia=? WHERE id=?", (teraz, sesja))

    wynik_claude = zapytaj_claude(prompt_systemowy(), wiad, model, klucz)
    dane, we, wy = wynik_claude[:3]
    cache = wynik_claude[3] if len(wynik_claude) > 3 else {"zapis": 0, "odczyt": 0}
    odp_tekst = str(dane.get("tekst") or "").strip() or "Hau! Nie wiem, co powiedzieć. Spróbujesz inaczej?"
    emocja = dane.get("emocja") if dane.get("emocja") in EMOCJE else Emocja.SPOKOJ
    kosteczka = bool(dane.get("kosteczka"))
    czeka = bool(dane.get("czeka_na_odpowiedz"))

    with db() as con:
        con.execute("INSERT INTO wiadomosci (sesja_id, czas, dzien, rola, tekst, tryb, emocja, tokeny_we, "
                    "tokeny_wy, model, cache_odczyt, cache_zapis) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (sesja, sformatuj_czas(Format.DATA_CZAS), dzien, Rola.KSENIA, odp_tekst, tryb, emocja,
                     we, wy, model, cache["odczyt"], cache["zapis"]))
        con.execute("UPDATE sesje SET ostatnia=? WHERE id=?", (time.time(), sesja))
    dolicz_zuzycie(Zuzycie.CLAUDE_WE, we, teraz)
    dolicz_zuzycie(Zuzycie.CLAUDE_WY, wy, teraz)
    dolicz_zuzycie(Zuzycie.CLAUDE_CACHE_ODCZYT, cache["odczyt"], teraz)
    dolicz_zuzycie(Zuzycie.CLAUDE_CACHE_ZAPIS, cache["zapis"], teraz)
    kosteczki = liczba_kosteczek()
    if kosteczka:
        kosteczki += 1
        stan_zapisz(KluczStanu.KOSTECZKI, kosteczki)
    return {"ok": True, **odpowiedz_kseni(odp_tekst, emocja, kosteczka, czeka), "kosteczki": kosteczki,
            "sesja": sesja, "stan": sprawdz_dostepnosc()}


ZDJECIA_DIR = os.path.join(DATA_DIR, "zdjecia")
MAKS_ZDJECIE = 4_000_000
NAGLOWEK_JPEG = b"\xff\xd8\xff"


def zapisz_zdjecie(b64, teraz=None):
    """Sprawdza i zapisuje zdjęcie JPEG z tabletu. Zwraca (czysty_base64, ścieżka_względna)."""
    import base64
    import binascii
    if not isinstance(b64, str):
        raise BladRozmowy("Niepoprawne zdjęcie.")
    if b64.startswith("data:"):
        b64 = b64.split(",", 1)[-1]
    try:
        dane = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise BladRozmowy("Niepoprawne zdjęcie.")
    if not dane.startswith(NAGLOWEK_JPEG):
        raise BladRozmowy("Zdjęcie musi być w formacie JPEG.")
    if len(dane) > MAKS_ZDJECIE:
        raise BladRozmowy("Zdjęcie jest za duże.")
    kiedy = teraz or time.time()
    dzien = sformatuj_czas(Format.DATA, kiedy)
    nazwa = "%s_%s.jpg" % (sformatuj_czas(Format.GODZINA_W_NAZWIE_PLIKU, kiedy), hashlib.sha256(dane).hexdigest()[:8])
    os.makedirs(os.path.join(ZDJECIA_DIR, dzien), exist_ok=True)
    with open(os.path.join(ZDJECIA_DIR, dzien, nazwa), "wb") as f:
        f.write(dane)
    return base64.b64encode(dane).decode("ascii"), dzien + "/" + nazwa


def sciezka_zdjecia(wzgledna):
    """Bezpieczna ścieżka do zdjęcia w dane/zdjecia (bez wychodzenia poza folder)."""
    p = os.path.realpath(os.path.join(ZDJECIA_DIR, str(wzgledna or "")))
    baza = os.path.realpath(ZDJECIA_DIR)
    if not p.startswith(baza + os.sep) or not p.lower().endswith(".jpg") or not os.path.isfile(p):
        return None
    return p


OSTATNI_BLAD = {"czas": None, "tekst": ""}     # dla rodzica: prawdziwy powód „coś mi nie wyszło”


def zapisz_blad(tekst):
    OSTATNI_BLAD.update(czas=sformatuj_czas(Format.DATA_CZAS), tekst=tekst)
    print("%s  Błąd rozmowy: %s" % (sformatuj_czas(Format.GODZINA_SEKUNDY), tekst))


def zakoncz_sesje():
    with db() as con:
        con.execute("UPDATE sesje SET zamknieta=1 WHERE zamknieta=0")


def status_dla_tabletu():
    s = sprawdz_dostepnosc()
    s.update({
        "wersja": WERSJA,
        "rozmowa": bool(USTAWIENIA.get("anthropic_klucz")),
        "glosy_w_chmurze": bool(USTAWIENIA["azure_klucz"] or USTAWIENIA["elevenlabs_klucz"]),
        "pin": bool(USTAWIENIA.get("pin_rodzica")),
        "zagadywanie": bool(USTAWIENIA.get("zagadywanie")),
        "stt": ustawienie("stt"),
        "stt_azure": bool(USTAWIENIA["azure_klucz"]),
        "zywa_rozmowa": bool(USTAWIENIA.get("zywa_rozmowa")),
        "glos": USTAWIENIA.get("glos_tabletu") or "",
        "wysokosc": USTAWIENIA.get("glos_wysokosc", DOMYSLNE["glos_wysokosc"]),
        "szybkosc": USTAWIENIA.get("glos_szybkosc", DOMYSLNE["glos_szybkosc"]),
        "kosteczki": liczba_kosteczek(),
        "wiadomosci_dzis": wiadomosci_dzis(),
        "limit_dzienny": ustawienie_liczbowe("limit_dzienny"),
    })
    return s


# --- panel rodzica: logowanie PIN-em ----------------------------------------
TOKENY = {}                 # token → ważny do (czas); tylko w pamięci, restart wylogowuje
TOKEN_WAZNY_S = 12 * Czas.SEKUND_W_GODZINIE
_proby_pin = {}             # ip → [liczba złych prób, zablokowany do]
PIN_MIN_CYFR, PIN_MAKS_CYFR = 4, 8
KOMUNIKAT_ZLY_FORMAT_PIN = "PIN to od %d do %d cyfr." % (PIN_MIN_CYFR, PIN_MAKS_CYFR)
PIN_PROB_BEZ_BLOKADY = 5                          # od tylu złych prób zaczyna się blokada
PIN_PIERWSZA_BLOKADA_S = Czas.SEKUND_W_MINUCIE    # z każdą kolejną próbą dwa razy dłuższa
PIN_MAKS_BLOKADA_S = 15 * Czas.SEKUND_W_MINUCIE


def pin_poprawny(pin):
    return pin.isdigit() and PIN_MIN_CYFR <= len(pin) <= PIN_MAKS_CYFR


def nowy_token():
    teraz = time.time()
    for t, do in list(TOKENY.items()):
        if do < teraz:
            TOKENY.pop(t, None)
    t = secrets.token_urlsafe(24)
    TOKENY[t] = teraz + TOKEN_WAZNY_S
    return t


def token_wazny(t):
    return bool(t) and TOKENY.get(t, 0) > time.time()


def blokada_pin(ip):
    """Ile sekund jeszcze trwa blokada po złych próbach PIN-u (0 = brak blokady)."""
    _, do = _proby_pin.get(ip, (0, 0))
    return max(0, int(do - time.time() + 0.999))


def zla_proba_pin(ip):
    n, _ = _proby_pin.get(ip, (0, 0))
    n += 1
    # po 5 złych próbach 1 minuta przerwy, potem coraz dłużej (do 15 minut)
    do = 0
    if n >= PIN_PROB_BEZ_BLOKADY:
        do = time.time() + min(PIN_MAKS_BLOKADA_S, PIN_PIERWSZA_BLOKADA_S * 2 ** (n - PIN_PROB_BEZ_BLOKADY))
    _proby_pin[ip] = (n, do)


def dobra_proba_pin(ip):
    _proby_pin.pop(ip, None)


# --- panel rodzica: rozmowy, zużycie, eksport --------------------------------
MAKS_ROZMOW = 5000                 # najwięcej wiadomości w jednej odpowiedzi i w eksporcie
DOMYSLNIE_ROZMOW = 1000
MAKS_HISTORII, DOMYSLNIE_HISTORII = 500, 100
MAKS_WIERSZY_POPRZEDNICH_MIESIECY = 60


def dni_rozmow():
    with db() as con:
        wiersze = con.execute(
            "SELECT dzien, SUM(rola IN (?,?)), SUM(zdjecie IS NOT NULL), COUNT(DISTINCT sesja_id), "
            # znaki 12–16 kolumny czas to godzina i minuta
            "MIN(substr(czas,12,5)), MAX(substr(czas,12,5)) FROM wiadomosci GROUP BY dzien ORDER BY dzien DESC",
            Rola.OD_DZIECKA).fetchall()
    return [{"dzien": d, "wiadomosci": w or 0, "zdjecia": z or 0, "rozmowy": s, "od": a, "do": b}
            for d, w, z, s, a, b in wiersze]


def rozmowy_rodzica(dzien=None, ile=DOMYSLNIE_ROZMOW, od=None, do=None):
    """Wiadomości w kolejności czasu (dla dnia albo zakresu dni)."""
    ile = _ogranicz(ile, 1, MAKS_ROZMOW)
    warunki, arg = [], []
    if dzien:
        warunki.append("dzien = ?"); arg.append(dzien)
    if od:
        warunki.append("dzien >= ?"); arg.append(od)
    if do:
        warunki.append("dzien <= ?"); arg.append(do)
    sql = ("SELECT id, sesja_id, czas, rola, tekst, tryb, emocja, zdjecie FROM wiadomosci %s "
           "ORDER BY id DESC LIMIT ?" % ("WHERE " + " AND ".join(warunki) if warunki else ""))
    with db() as con:
        wiersze = con.execute(sql, arg + [ile]).fetchall()[::-1]
    return [{"id": i, "sesja": s, "czas": c, "rola": r, "tekst": t, "tryb": tr, "emocja": e, "zdjecie": z}
            for i, s, c, r, t, tr, e, z in wiersze]


AZURE_TTS_DARMOWE = 500_000        # znaków miesięcznie w planie F0
AZURE_STT_DARMOWE_S = 5 * Czas.SEKUND_W_GODZINIE     # sekund miesięcznie w planie F0
# cennik Anthropic: ceny w MODELE są za milion tokenów; odczyt z cache i zapis do cache (5 min) jako ułamek
# ceny wejścia
TOKENOW_W_CENNIKU = 1e6
MNOZNIK_ZAPISU_CACHE = 1.25
MNOZNIK_ODCZYTU_CACHE = 0.1


def cena_modelu(model, domyslna):
    return next((m["cena"] for m in MODELE if m["id"] == model), domyslna)


def raport_zuzycia():
    miesiac = sformatuj_czas(Format.MIESIAC)
    u = zuzycie_miesiac(miesiac)
    cena = cena_modelu(USTAWIENIA.get("model"), MODELE[0]["cena"])
    with db() as con:
        po_modelach = con.execute("SELECT model, SUM(tokeny_we), SUM(tokeny_wy), SUM(cache_odczyt), "
                                  "SUM(cache_zapis) FROM wiadomosci WHERE rola=? AND substr(dzien,1,7)=? "
                                  "GROUP BY model", (Rola.KSENIA, miesiac)).fetchall()
        wczesniej = con.execute("SELECT miesiac, rodzaj, ilosc FROM zuzycie WHERE miesiac<>? "
                                "ORDER BY miesiac DESC LIMIT ?",
                                (miesiac, MAKS_WIERSZY_POPRZEDNICH_MIESIECY)).fetchall()
    koszt = 0.0
    for model, we, wy, odczyt, zapis in po_modelach:
        cena_we, cena_wy = cena_modelu(model, cena)
        we, odczyt, zapis = we or 0, odczyt or 0, zapis or 0
        zwykle = max(0, we - odczyt - zapis)
        wejscie = zwykle + MNOZNIK_ZAPISU_CACHE * zapis + MNOZNIK_ODCZYTU_CACHE * odczyt
        koszt += wejscie / TOKENOW_W_CENNIKU * cena_we + (wy or 0) / TOKENOW_W_CENNIKU * cena_wy
    poprzednie = {}
    for m, r, n in wczesniej:
        poprzednie.setdefault(m, {})[r] = n
    return {
        "miesiac": miesiac,
        "tts_azure_znaki": u.get(Zuzycie.TTS_AZURE, 0), "tts_azure_limit": AZURE_TTS_DARMOWE,
        "tts_eleven_znaki": u.get(Zuzycie.TTS_ELEVEN, 0),
        "stt_azure_s": u.get(Zuzycie.STT_AZURE_S, 0), "stt_azure_limit_s": AZURE_STT_DARMOWE_S,
        "claude_we": u.get(Zuzycie.CLAUDE_WE, 0), "claude_wy": u.get(Zuzycie.CLAUDE_WY, 0),
        "claude_koszt_usd": round(koszt, 6),
        "claude_cache_odczyt": u.get(Zuzycie.CLAUDE_CACHE_ODCZYT, 0),
        "claude_cache_zapis": u.get(Zuzycie.CLAUDE_CACHE_ZAPIS, 0),
        "wiadomosci_dzis": wiadomosci_dzis(), "limit_dzienny": ustawienie_liczbowe("limit_dzienny"),
        "kosteczki": liczba_kosteczek(),
        "stan": sprawdz_dostepnosc(),
        "ostatni_blad": OSTATNI_BLAD if OSTATNI_BLAD["czas"] else None,
        "poprzednie": [{"miesiac": m, **v} for m, v in sorted(poprzednie.items(), reverse=True)],
    }


def _poczatek_html(tytul, styl):
    """Początek samodzielnej strony generowanej przez serwer, razem z otwarciem <body>."""
    return ("<!DOCTYPE html><html lang='pl'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>%s</title><style>%s</style></head><body>" % (tytul, styl))


STYL_EKSPORTU = (
    "body{font-family:system-ui,sans-serif;max-width:760px;margin:20px auto;padding:0 14px;color:#4a3210;"
    "background:#fffaf3}h1{font-size:22px}h2{margin:28px 0 8px;font-size:18px;border-bottom:2px solid #f3d6a6}"
    ".s{color:#a57a45;font-size:12px;margin:14px 0 6px}.m{margin:6px 0;padding:8px 12px;border-radius:14px;"
    "max-width:85%;width:fit-content}.d{background:#e8f3ff;margin-left:auto}.k{background:#fdf0d8}.n{background:#f3f3f3;"
    "color:#777;font-style:italic;font-size:13px}.t{font-size:11px;color:#a57a45}"
    "img{max-width:260px;border-radius:10px;display:block;margin-top:6px}")
# rola → (klasa CSS, podpis) w eksporcie
WYGLAD_ROL = {Rola.DZIECKO: ("d", "Dziecko"), Rola.KSENIA: ("k", "Ksenia")}
WYGLAD_APLIKACJI = ("n", "Aplikacja")

STYL_POLACZ = (
    "body{font-family:system-ui,sans-serif;background:linear-gradient(135deg,#fff8f0,#ffe8d6);color:#5a3a12;"
    "margin:0;padding:20px;display:flex;flex-direction:column;align-items:center}h1{font-size:24px}"
    ".row{display:flex;gap:18px;flex-wrap:wrap;justify-content:center}section{background:#fff;border:1px solid #f3dcb8;"
    "border-radius:20px;padding:16px 20px;text-align:center;width:320px}h2{font-size:17px;margin:0 0 10px}"
    ".qr svg{width:260px;height:260px}a{color:#c46a10;font-weight:700;word-break:break-all}"
    "p.hint{color:#a57a45;font-size:14px;max-width:660px;text-align:center}"
    ".warn{background:#fff1f2;color:#be123c;border:1px solid #fecdd3;border-radius:14px;padding:10px 14px;"
    "max-width:660px;font-weight:700}")

SCIEZKA_INSTALACJI_CERTYFIKATU = "/instaluj-certyfikat"
SCIEZKA_POLACZ = "/polacz"


def eksport_html(od=None, do=None):
    """Jeden plik HTML z rozmowami i zdjęciami (zdjęcia wbudowane), do otwarcia w przeglądarce."""
    import base64
    from html import escape as h
    wiad = rozmowy_rodzica(ile=MAKS_ROZMOW, od=od, do=do)
    czesci = [_poczatek_html("Ksenia – rozmowy", STYL_EKSPORTU),
              "<h1>🐾 Ksenia – rozmowy</h1><p class='t'>Wygenerowano %s%s.</p>" % (
                  sformatuj_czas(Format.DATA_GODZINA),
                  (" · zakres %s – %s" % (h(od or "początek"), h(do or "dziś"))) if od or do else "")]
    dzien = sesja = None
    for w in wiad:
        if _data_z(w["czas"]) != dzien:
            dzien = _data_z(w["czas"])
            czesci.append("<h2>%s</h2>" % h(dzien))
            sesja = None
        if w["sesja"] != sesja:
            sesja = w["sesja"]
            czesci.append("<div class='s'>Rozmowa od %s</div>" % h(_godzina_z(w["czas"])))
        klasa, etykieta = WYGLAD_ROL.get(w["rola"], WYGLAD_APLIKACJI)
        tryb = NAZWY_TRYBOW.get(w["tryb"]) if w["tryb"] not in (None, Tryb.ROZMOWA) else None
        tekst = w["tekst"]
        if w["rola"] == Rola.NOTATKA:
            tekst = tekst.replace(notatka(""), "")
        blok = "<div class='m %s'><div class='t'>%s · %s%s%s</div>%s" % (
            klasa, etykieta, h(_godzina_z(w["czas"])), (" · " + h(tryb)) if tryb else "",
            (" · " + h(w["emocja"])) if w.get("emocja") else "", h(tekst))
        if w["zdjecie"]:
            p = sciezka_zdjecia(w["zdjecie"])
            if p:
                with open(p, "rb") as f:
                    blok += "<img alt='zdjęcie' src='data:%s;base64,%s'>" % (Mime.JPEG, base64.b64encode(f.read()).decode())
        czesci.append(blok + "</div>")
    if not wiad:
        czesci.append("<p>Brak rozmów w tym okresie.</p>")
    czesci.append("</body></html>")
    return "".join(czesci)


def adresy_kseni():
    """Adresy dla tabletu: (strona Kseni, strona certyfikatu)."""
    ip = adres_lan()
    port = port_http()
    if CERT.get("port"):
        return ("https://%s:%d/" % (ip, CERT["port"]),
                "http://%s:%d%s" % (ip, port, SCIEZKA_INSTALACJI_CERTYFIKATU))
    return "http://%s:%d/" % (ip, port), None


def kod_qr_svg(tekst):
    try:
        import qrcode
        import qrcode.image.svg
    except ImportError:
        return ""
    import io
    buf = io.BytesIO()
    qrcode.make(tekst, image_factory=qrcode.image.svg.SvgPathFillImage, box_size=12, border=2).save(buf)
    svg = buf.getvalue().decode("utf-8")
    return svg[svg.find("<svg"):]


BLAD_HTTPS = {"tekst": ""}    # powód, gdy HTTPS nie wystartowało (pokazywany rodzicowi)


def polacz_html():
    """Strona z kodami QR: tablet skanuje aparatem i od razu otwiera Ksenię (albo stronę certyfikatu)."""
    from html import escape as h
    ksenia, cert = adresy_kseni()
    ostrzezenie = ""
    if not cert:
        ostrzezenie = ("<p class='warn'>⚠️ Bezpieczne połączenie (https) nie działa%s. Bez niego mikrofon i aparat "
                       "na tablecie nie zadziałają. Szczegóły: menu ikonki Kseni → Dziennik.</p>"
                       % (" – " + h(BLAD_HTTPS["tekst"]) if BLAD_HTTPS["tekst"] else ""))
    karty = [("1. Najpierw certyfikat (tylko raz)", cert)] if cert else []
    karty.append(("%sOtwórz Ksenię" % ("2. " if cert else ""), ksenia))
    bloki = "".join(
        "<section><h2>%s</h2><div class='qr'>%s</div><p><a href='%s'>%s</a></p></section>"
        % (h(t), kod_qr_svg(a), h(a), h(a)) for t, a in karty)
    return (_poczatek_html("Ksenia – połącz tablet", STYL_POLACZ) +
            "<h1>📱 Połącz tablet z Ksenią</h1>%s<p class='hint'>Na tablecie otwórz aparat (albo Obiektyw Google w Chrome) "
            "i zeskanuj kod. Tablet musi być w tej samej sieci Wi-Fi co ten komputer.</p>"
            "<div class='row'>%s</div></body></html>" % (ostrzezenie, bloki))


# --- serwer HTTP -----------------------------------------------------------
def plik_www(nazwa):
    for baza in (os.path.join(APP_DIR, "www"), os.path.join(RES_DIR, "www")):
        p = os.path.join(baza, nazwa)
        if os.path.isfile(p):
            return p
    return None


TYPY = {".html": Mime.HTML, ".js": Mime.JAVASCRIPT, ".css": Mime.CSS, ".png": Mime.PNG, ".ico": Mime.IKONA,
        ".svg": Mime.SVG, ".json": Mime.JSON, ".webmanifest": Mime.MANIFEST, ".jpg": Mime.JPEG}

MAKS_ZAPYTANIE = 100_000
MAKS_ZAPYTANIE_ZDJECIE = 6_000_000
MAKS_TEKST_TTS = 400
MAKS_ID_GLOSU = 300
MAKS_NAGRANIE_S = 30
MAKS_NAGRANIE = Wav.NAGLOWEK_B + Wav.BAJTOW_NA_SEKUNDE * MAKS_NAGRANIE_S
PREFIKS_API = "/api/"
JUTRO = "jutro"                  # /api/wstrzymaj: przerwa do jutra zamiast liczby minut


# --- zapis ustawień z panelu rodzica ----------------------------------------
class BladUstawien(Exception):
    """Wartość z panelu rodzica, której nie można zapisać."""


_BEZ_ZMIAN = object()            # pole pominięte – zostaje dotychczasowa wartość


def _oczysc_klucz(nazwa, v):
    v = "".join(str(v).split())    # bez spacji i entera z kopiowania
    if ZNAK_MASKI in v:
        # klucz wklejony obok kropek maski – zostaw tylko to, co wklejono
        v = v.replace(ZNAK_MASKI, "")
        if not v:
            return _BEZ_ZMIAN
    if nazwa == "anthropic_klucz" and v and not v.startswith(PREFIKS_KLUCZA_ANTHROPIC):
        raise BladUstawien(KOMUNIKAT_ZLY_PREFIKS_KLUCZA + " Sprawdź, czy wkleiłeś cały klucz.")
    return v


def _lista_glosow_azure(nazwa, v):
    return [g.strip() for g in (v if isinstance(v, list) else str(v).split(",")) if g.strip()]


def _liczba_nieujemna(nazwa, v):
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        raise BladUstawien("Pole %s musi być liczbą." % nazwa)


def _suwak_glosu(nazwa, v):
    try:
        return round(_ogranicz(float(v), GLOS_MIN, GLOS_MAKS), 2)
    except (TypeError, ValueError):
        raise BladUstawien("Wysokość i szybkość głosu to liczby.")


def _id_glosu(nazwa, v):
    return str(v)[:MAKS_ID_GLOSU]


def _godzina_gg_mm(nazwa, v):
    if _minuty(v) is None:
        raise BladUstawien("Godzinę wpisz jako GG:MM, np. 07:00.")
    return v


def _tak_nie(nazwa, v):
    return v in (True, "1", "true", "tak", 1)


def _sposob_stt(nazwa, v):
    if v not in Stt.WSZYSTKIE:
        raise BladUstawien("Nieznany sposób rozpoznawania mowy.")
    return v


# klucz ustawienia → funkcja (klucz, wartość), która sprawdza i porządkuje wartość z panelu
SPRAWDZANIE_USTAWIEN = {
    **dict.fromkeys(KLUCZE_API, _oczysc_klucz),
    **dict.fromkeys(LICZBOWE, _liczba_nieujemna),
    **dict.fromkeys(("glos_wysokosc", "glos_szybkosc"), _suwak_glosu),
    **dict.fromkeys(("glos_tabletu", "glos_domyslny"), _id_glosu),
    **dict.fromkeys(("godzina_od", "godzina_do"), _godzina_gg_mm),
    **dict.fromkeys(("zagadywanie", "zywa_rozmowa", "https"), _tak_nie),
    "azure_glosy": _lista_glosow_azure,
    "stt": _sposob_stt,
}


def scal_ustawienia(obecne, dane):
    """Nowe ustawienia po nałożeniu zmian z panelu. Rzuca BladUstawien (wtedy nic nie należy zapisywać)."""
    if "pin_rodzica" in dane and dane["pin_rodzica"] != MASKA and not pin_poprawny(str(dane["pin_rodzica"])):
        raise BladUstawien(KOMUNIKAT_ZLY_FORMAT_PIN)
    nowe = dict(obecne)
    for k in DOMYSLNE:
        if k not in dane or k in LICZBOWE and dane[k] in ("", None):
            continue
        v = dane[k]
        if k in TAJNE and v == MASKA:      # nie zmieniono – zostaw stare
            continue
        if k in SPRAWDZANIE_USTAWIEN:
            v = SPRAWDZANIE_USTAWIEN[k](k, v)
        if v is not _BEZ_ZMIAN:
            nowe[k] = v
    return nowe


# --- obsługa zapytań ---------------------------------------------------------
class Obsluga(BaseHTTPRequestHandler):
    server_version = "Ksenia/" + WERSJA

    def log_message(self, fmt, *args):  # cichszy log – tylko API, bez parametrów z adresu (tokeny)
        if args and isinstance(args[0], str) and PREFIKS_API in args[0]:
            args = (args[0].split("?")[0] + (" HTTP" if "?" in args[0] else ""),) + args[1:]
            sys.stdout.write("%s  %s\n" % (sformatuj_czas(Format.GODZINA_SEKUNDY), fmt % args))

    # pomocnicze
    def _wyslij(self, kod, tresc, typ=Mime.JSON, extra=None):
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

    def _blad(self, kod, komunikat, **dodatkowe):
        return self._wyslij(kod, {"blad": komunikat, **dodatkowe})

    def _blad_serwera(self, e):
        return self._blad(500, "Błąd serwera: %s" % e)

    def _ok(self, **dodatkowe):
        return self._wyslij(200, {"ok": True, **dodatkowe})

    def _zalacznik(self, tresc, typ, nazwa):
        """Odpowiedź, którą przeglądarka zapisuje jako plik."""
        return self._wyslij(200, tresc, typ, {"Content-Disposition": 'attachment; filename="%s"' % nazwa})

    def _json(self, limit=MAKS_ZAPYTANIE):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("Za duże zapytanie")
        return json.loads(self.rfile.read(n) or b"{}")

    # --- dostęp rodzica: PIN → token sesji (PIN nie krąży w adresach ani w logach) ---
    def _token(self, q=None, dane=None):
        t = self.headers.get("X-Token") or ""
        if not t and q:
            t = q.get("t", [""])[0]
        if not t and isinstance(dane, dict):
            t = str(dane.get("token") or "")
        return t

    def _rodzic(self, q=None, dane=None):
        """True, gdy zapytanie ma ważny token rodzica. Inaczej wysyła 403 i zwraca False."""
        if token_wazny(self._token(q, dane)):
            return True
        self._blad(403, "Zaloguj się PIN-em rodzica.", zaloguj=True, ustaw_pin=not USTAWIENIA.get("pin_rodzica"))
        return False

    # GET
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in (SCIEZKA_INSTALACJI_CERTYFIKATU, SCIEZKA_INSTALACJI_CERTYFIKATU + ".html"):
            return self._plik("instaluj-certyfikat.html")
        if u.path in ("/ksenia-ca.crt", "/api/certyfikat.crt"):
            if not CERT.get("ca_der"):
                return self._blad(404, "HTTPS jest wyłączone.")
            return self._zalacznik(CERT["ca_der"], Mime.CERTYFIKAT, "ksenia-ca.crt")
        if u.path == "/api/certyfikat":
            return self._wyslij(200, self._info_cert())
        if u.path == SCIEZKA_POLACZ:
            return self._wyslij(200, polacz_html(), Mime.HTML)
        if self._przekieruj_na_https(u):
            return
        if u.path in ("/", "/index.html"):
            return self._plik("ksenia.html")
        if u.path in ("/ustawienia", "/ustawienia.html"):
            return self._plik("ustawienia.html")
        if u.path == "/api/status":
            self._zapamietaj_tablet()
            return self._wyslij(200, status_dla_tabletu())
        if u.path == "/api/glosy":
            return self._wyslij(200, {"glosy": lista_glosow(), "domyslny": USTAWIENIA.get("glos_domyslny", "")})
        if u.path == "/api/modele":
            return self._wyslij(200, MODELE)
        if u.path in ("/api/ustawienia", "/api/historia", "/api/rozmowy", "/api/dni", "/api/zuzycie",
                      "/api/eksport", "/api/zdjecie") and not self._rodzic(q):
            return
        if u.path == "/api/ustawienia":
            pokaz = {k: (MASKA if k in TAJNE and v else v) for k, v in USTAWIENIA.items()}
            return self._wyslij(200, pokaz)
        if u.path == "/api/historia":
            ile = _ogranicz(int(q.get("ile", [""])[0] or DOMYSLNIE_HISTORII), 1, MAKS_HISTORII)
            with db() as con:
                wiersze = con.execute("SELECT czas, tekst, glos, z_pamieci FROM historia "
                                      "ORDER BY id DESC LIMIT ?", (ile,)).fetchall()
            return self._wyslij(200, [{"czas": c, "tekst": t, "glos": g, "z_pamieci": bool(z)}
                                      for c, t, g, z in wiersze])
        if u.path == "/api/rozmowy":
            return self._wyslij(200, rozmowy_rodzica(q.get("dzien", [""])[0] or None,
                                                     int(q.get("ile", [""])[0] or DOMYSLNIE_ROZMOW)))
        if u.path == "/api/dni":
            return self._wyslij(200, dni_rozmow())
        if u.path == "/api/zuzycie":
            return self._wyslij(200, raport_zuzycia())
        if u.path == "/api/eksport":
            od, do = q.get("od", [""])[0], q.get("do", [""])[0]
            html = eksport_html(od or None, do or None)
            return self._zalacznik(html, Mime.HTML, "ksenia-rozmowy-%s.html" % sformatuj_czas(Format.DATA))
        if u.path == "/api/zdjecie":
            p = sciezka_zdjecia(q.get("plik", [""])[0])
            if not p:
                return self._blad(404, "Nie ma takiego zdjęcia.")
            with open(p, "rb") as f:
                return self._wyslij(200, f.read(), Mime.JPEG)
        nazwa = os.path.basename(u.path)
        if nazwa and plik_www(nazwa):
            return self._plik(nazwa)
        self._blad(404, "Nie ma takiej strony.")

    def _zapamietaj_tablet(self):
        ip = self.client_address[0]
        if not ip.startswith(PREFIKS_PETLI_ZWROTNEJ) and ip != adres_lan():
            TABLET.update(ip=ip, czas=time.time())

    def _host(self):
        host = (self.headers.get("Host") or "").strip()
        if host.startswith("["):                       # IPv6 w nawiasach
            return host.split("]")[0] + "]"
        return host.rsplit(":", 1)[0] if host else adres_lan()

    def _adres_https(self):
        port = CERT.get("port")
        return "https://%s%s" % (self._host(), "" if port == STANDARDOWY_PORT_HTTPS else ":%d" % port)

    def _info_cert(self):
        if not CERT:
            return {"https": False}
        return {"https": True, "bezpieczne_polaczenie": bool(getattr(self.server, "bezpieczny", False)),
                "adres_https": self._adres_https() + "/", "odcisk": CERT.get("odcisk"),
                "wazny_do": CERT.get("ca_wazny_do"), "adresy": CERT.get("ips"), "nazwy": CERT.get("hosty")}

    def _przekieruj_na_https(self, u):
        """Na zwykłym http strony Kseni przenosimy na https (mikrofon i aparat tego wymagają)."""
        if getattr(self.server, "bezpieczny", False) or not CERT or u.path.startswith(PREFIKS_API):
            return False
        cel = self._adres_https() + u.path + ("?" + u.query if u.query else "")
        self.send_response(302)
        self.send_header("Location", cel)
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def _plik(self, nazwa):
        p = plik_www(nazwa)
        if not p:
            return self._blad(404, "Brak pliku " + nazwa)
        with open(p, "rb") as f:
            dane = f.read()
        self._wyslij(200, dane, TYPY.get(os.path.splitext(nazwa)[1].lower(), Mime.BINARNY))

    # POST
    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/api/stt":
            return self._stt()
        try:
            dane = self._json(MAKS_ZAPYTANIE_ZDJECIE if u.path == "/api/rozmowa" else MAKS_ZAPYTANIE)
            if not isinstance(dane, dict):
                raise ValueError
        except Exception:
            return self._blad(400, "Niepoprawne dane.")

        if u.path == "/api/tts":
            tekst = str(dane.get("tekst", "")).strip()[:MAKS_TEKST_TTS]
            glos = str(dane.get("glos", "")) or USTAWIENIA.get("glos_domyslny", "")
            if not tekst:
                return self._blad(400, "Pusty tekst.")
            try:
                wys = float(dane.get("wysokosc", GLOS_NEUTRALNY))
                szy = float(dane.get("szybkosc", GLOS_NEUTRALNY))
                wys, szy = _ogranicz(wys, GLOS_MIN, GLOS_MAKS), _ogranicz(szy, GLOS_MIN, GLOS_MAKS)
                audio, z_pamieci = mow(tekst, glos, wys, szy)
            except BladGlosu as e:
                return self._blad(502, str(e))
            except Exception as e:
                return self._blad_serwera(e)
            zapisz_historie(tekst, glos, z_pamieci)
            return self._wyslij(200, audio, Mime.MP3, {"X-Z-Pamieci": "1" if z_pamieci else "0"})

        if u.path == "/api/rozmowa":
            try:
                b64 = plik = None
                if dane.get("zdjecie"):
                    if not sprawdz_dostepnosc()["dostepna"]:
                        b64 = None              # i tak nie porozmawia – nie zapisuj zdjęcia
                    else:
                        b64, plik = zapisz_zdjecie(dane["zdjecie"])
                tryb = Tryb.ZDJECIE if plik else str(dane.get("tryb") or Tryb.ROZMOWA)
                wynik = rozmowa(str(dane.get("tekst") or ""), tryb, zdjecie_b64=b64, zdjecie_plik=plik,
                                nowa=bool(dane.get("nowa")))
            except BladRozmowy as e:
                zapisz_blad(str(e))
                return self._blad(502, str(e))
            except Exception as e:
                import traceback
                traceback.print_exc()
                zapisz_blad("Błąd serwera: %r" % e)
                return self._blad_serwera(e)
            return self._wyslij(200, wynik)

        if u.path in ("/api/obecnosc", "/api/rozmowa", "/api/tts"):
            self._zapamietaj_tablet()

        if u.path == "/api/obecnosc":
            # tablet melduje co minutę, że ekran Kseni jest włączony – liczy się do czasu zabawy
            s = sprawdz_dostepnosc(aktywnosc=True)
            return self._wyslij(200, s)

        if u.path == "/api/nowa_rozmowa":
            zakoncz_sesje()
            return self._ok()

        if u.path == "/api/zaloguj":
            ip = self.client_address[0]
            czekaj = blokada_pin(ip)
            if czekaj:
                return self._blad(429, "Za dużo błędnych prób. Spróbuj za %d s." % czekaj)
            if not USTAWIENIA.get("pin_rodzica"):
                return self._blad(403, "Najpierw ustaw PIN rodzica.", ustaw_pin=True)
            if not hmac.compare_digest(str(dane.get("pin") or ""), str(USTAWIENIA["pin_rodzica"])):
                zla_proba_pin(ip)
                return self._blad(403, "Zły PIN rodzica.")
            dobra_proba_pin(ip)
            return self._wyslij(200, {"token": nowy_token()})

        if u.path == "/api/ustaw_pin":
            # tylko przy pierwszym uruchomieniu, gdy PIN-u jeszcze nie ma
            if USTAWIENIA.get("pin_rodzica"):
                return self._blad(403, "PIN jest już ustawiony. Zmienisz go po zalogowaniu.")
            pin = str(dane.get("pin") or "")
            if not pin_poprawny(pin):
                return self._blad(400, KOMUNIKAT_ZLY_FORMAT_PIN)
            USTAWIENIA["pin_rodzica"] = pin
            zapisz_ustawienia(USTAWIENIA)
            return self._wyslij(200, {"token": nowy_token()})

        if u.path in ("/api/ustawienia", "/api/wyczysc_pamiec", "/api/odblokuj", "/api/wyloguj",
                      "/api/sprawdz_klucz", "/api/wstrzymaj", "/api/dodaj_minuty") and not self._rodzic(dane=dane):
            return

        if u.path == "/api/wstrzymaj":
            # przerwa ustawiona przez rodzica: liczba minut albo "jutro"
            m = dane.get("minuty")
            try:
                minuty = None if m in (None, "", JUTRO) else _ogranicz(int(m), 1, MAKS_PRZERWA_RODZICA_MIN)
            except (TypeError, ValueError):
                return self._blad(400, "Podaj liczbę minut.")
            ks_do = wstrzymaj(minuty)
            return self._ok(do=sformatuj_czas(Format.GODZINA, ks_do), stan=sprawdz_dostepnosc())

        if u.path == "/api/dodaj_minuty":
            try:
                minuty = int(dane.get("minuty"))
                if minuty < 1:
                    raise ValueError
            except (TypeError, ValueError):
                return self._blad(400, "Podaj liczbę minut (co najmniej 1).")
            return self._ok(stan=dodaj_minuty(minuty))

        if u.path == "/api/sprawdz_klucz":
            klucz = str(dane.get("klucz") or "").strip()
            if not klucz or klucz == MASKA:
                klucz = USTAWIENIA.get("anthropic_klucz") or ""
            model = str(dane.get("model") or ustawienie("model"))
            try:
                return self._ok(komunikat=sprawdz_klucz_anthropic(klucz, model))
            except BladRozmowy as e:
                return self._blad(400, str(e))

        if u.path == "/api/wyloguj":
            TOKENY.pop(self._token(dane=dane), None)
            return self._ok()

        if u.path == "/api/odblokuj":
            # rodzic kończy wymuszoną przerwę wcześniej
            wznow()
            return self._ok(stan=sprawdz_dostepnosc())

        if u.path == "/api/ustawienia":
            try:
                nowe = scal_ustawienia(USTAWIENIA, dane)
            except BladUstawien as e:
                return self._blad(400, str(e))
            USTAWIENIA.clear()
            USTAWIENIA.update(nowe)
            zapisz_ustawienia(USTAWIENIA)
            _eleven_cache["czas"] = 0
            return self._ok()

        if u.path == "/api/wyczysc_pamiec":
            n = 0
            for f in os.listdir(CACHE_DIR):
                try:
                    os.remove(os.path.join(CACHE_DIR, f)); n += 1
                except OSError:
                    pass
            return self._ok(usunieto=n)

        self._blad(404, "Nieznane polecenie.")

    def _stt(self):
        """Nagranie WAV z tabletu → tekst (Azure). Używane, gdy Chrome nie rozpoznaje mowy sam."""
        n = int(self.headers.get("Content-Length") or 0)
        if n <= Wav.NAGLOWEK_B or n > MAKS_NAGRANIE:
            self.rfile.read(min(n, MAKS_NAGRANIE))
            return self._blad(400, "Nagranie jest puste albo za długie (najwyżej %d sekund)." % MAKS_NAGRANIE_S)
        wav = self.rfile.read(n)
        if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            return self._blad(400, "To nie jest nagranie WAV.")
        try:
            tekst = azure_stt(wav)
        except BladGlosu as e:
            return self._blad(502, str(e))
        except Exception as e:
            return self._blad_serwera(e)
        dolicz_zuzycie(Zuzycie.STT_AZURE_S, round(czas_wav(wav)))
        return self._wyslij(200, {"tekst": tekst})


PREFIKS_PETLI_ZWROTNEJ = "127."
WSZYSTKIE_INTERFEJSY = "0.0.0.0"
STANDARDOWY_PORT_HTTPS = 443
ZAPASOWE_PORTY_HTTPS = (8444, 9443, 10443, 18443, 28443)
WINDOWS_PORT_ZAJETY = (10048, 10013)       # WSAEADDRINUSE, WSAEACCES
TLS_UZGADNIANIE_CZEKAJ_S = 15
TLS_ZAPYTANIE_CZEKAJ_S = 60
MAKS_DZIENNIK_B = 1_000_000


def adres_lan():
    try:
        return adres_wyjsciowy()
    except Exception:
        return IP_PETLI_ZWROTNEJ


class SerwerHTTP(ThreadingHTTPServer):
    """Na Windows SO_REUSEADDR pozwala dwóm Kseniom zająć ten sam port – wtedy drugie okno ma zgłosić błąd."""
    allow_reuse_address = os.name != "nt"


class SerwerHTTPS(SerwerHTTP):
    """Serwer HTTPS: szyfrowanie zestawiane w wątku zapytania, żeby wolny tablet nie blokował innych."""
    bezpieczny = True

    def __init__(self, adres, obsluga, kontekst_ssl):
        super().__init__(adres, obsluga)
        self.kontekst_ssl = kontekst_ssl

    def finish_request(self, request, client_address):
        request.settimeout(TLS_UZGADNIANIE_CZEKAJ_S)
        try:
            bezp = self.kontekst_ssl.wrap_socket(request, server_side=True)
        except (OSError, ValueError):       # np. tablet jeszcze nie ufa certyfikatowi
            return
        try:
            bezp.settimeout(TLS_ZAPYTANIE_CZEKAJ_S)
            self.RequestHandlerClass(bezp, client_address, self)
        except OSError:
            pass
        finally:
            try:
                bezp.close()
            except OSError:
                pass


def uruchom_https(port_https, katalog=None):
    """Przygotowuje certyfikaty i zwraca serwer HTTPS (albo None, gdy się nie da)."""
    import ssl
    try:
        import certyfikaty
    except ImportError:
        print("  Brak biblioteki cryptography – HTTPS wyłączone.")
        return None
    info = certyfikaty.przygotuj(katalog or CERT_DIR)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(info["cert"], info["klucz"])
    # Windows (Hyper-V, WSL, Docker) potrafi zarezerwować port 8443 – wtedy próbujemy kolejnych
    srv, bledy = None, []
    porty = [0] if port_https == 0 else list(dict.fromkeys((port_https, *ZAPASOWE_PORTY_HTTPS)))
    for p in porty:
        try:
            srv = SerwerHTTPS((WSZYSTKIE_INTERFEJSY, p), Obsluga, ctx)
            break
        except OSError as e:
            bledy.append("%d: %s" % (p, e))
    if srv is None:
        raise OSError("żaden port HTTPS nie jest wolny (%s)" % "; ".join(bledy))
    if bledy:
        print("  Port %d był zajęty lub zablokowany przez Windows – HTTPS działa na porcie %d."
              % (port_https, srv.server_address[1]))
    CERT.clear()
    CERT.update(info)
    CERT["port"] = srv.server_address[1]
    return srv


LOG_FILE = os.path.join(DATA_DIR, "ksenia.log")


def dziennik_do_pliku():
    """Bez okna konsoli komunikaty idą do dane/ksenia.log (stary dziennik > 1 MB → ksenia.log.1)."""
    poprzedni = LOG_FILE + ".1"
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > MAKS_DZIENNIK_B:
            os.replace(LOG_FILE, poprzedni)
        if os.path.exists(LOG_FILE):
            with open(LOG_FILE, "rb") as stary:
                if stary.read(len(codecs.BOM_UTF8)) != codecs.BOM_UTF8:   # stary dziennik bez znacznika – odłóż
                    stary.close()
                    os.replace(LOG_FILE, poprzedni)
        # utf-8-sig: znacznik BOM na początku pliku, żeby Notatnik pokazał polskie znaki
        f = open(LOG_FILE, "a", encoding="utf-8-sig", buffering=1, errors="replace")
        sys.stdout = sys.stderr = f
        print("\n--- %s ---" % sformatuj_czas(Format.DATA_CZAS))
    except OSError:
        pass


def uruchom_serwery():
    """Startuje http i https. Zwraca (srv_http, srv_https albo None). Rzuca OSError, gdy port zajęty."""
    port = port_http()
    port_https = int(ustawienie("port_https"))
    srv = SerwerHTTP((WSZYSTKIE_INTERFEJSY, port), Obsluga)
    srv_https = None
    if not USTAWIENIA.get("https", True):
        BLAD_HTTPS["tekst"] = 'wyłączone w ustawieniach: "https": false w dane\\ustawienia.json'
        print("  Uwaga: HTTPS jest wyłączone w ustawieniach (\"https\": false).")
    else:
        try:
            srv_https = uruchom_https(port_https)
            if not srv_https:
                BLAD_HTTPS["tekst"] = "brak biblioteki cryptography"
            elif srv_https.server_address[1] != port_https:
                # zapamiętaj działający port, żeby adres na tablecie nie zmieniał się przy każdym starcie
                USTAWIENIA["port_https"] = srv_https.server_address[1]
                zapisz_ustawienia(USTAWIENIA)
                port_https = srv_https.server_address[1]
        except Exception as e:
            import traceback
            traceback.print_exc()
            BLAD_HTTPS["tekst"] = ("port %d jest zajęty przez inny program" % port_https
                                   if isinstance(e, OSError) and getattr(e, "winerror", None) in WINDOWS_PORT_ZAJETY
                                   else str(e))
            print("  Uwaga: HTTPS nie wystartowało (%s). Mikrofon i aparat nie zadziałają." % BLAD_HTTPS["tekst"])
    ip = adres_lan()
    print("=" * 64)
    print("  Ksenia – serwer działa (wersja %s)" % WERSJA)
    if srv_https:
        print("  Na tablecie otwórz:   https://%s:%d" % (ip, port_https))
        print("  Ustawienia rodzica:   https://%s:%d/ustawienia" % (ip, port_https))
        print("  Pierwszy raz? Certyfikat dla tabletu:")
        print("                        http://%s:%d%s" % (ip, port, SCIEZKA_INSTALACJI_CERTYFIKATU))
        if CERT.get("nowy_ca"):
            print("  (Utworzono nowy domowy urząd certyfikacji – zainstaluj go na tablecie.)")
        elif CERT.get("odnowiony"):
            print("  (Odnowiono certyfikat serwera – tabletu nie trzeba ruszać.)")
    else:
        print("  Na tablecie otwórz:   http://%s:%d" % (ip, port))
        print("  Ustawienia rodzica:   http://%s:%d/ustawienia" % (ip, port))
    print("  Dane:                 %s" % DATA_DIR)
    print("=" * 64)
    if not USTAWIENIA.get("anthropic_klucz"):
        print("  Brak klucza Anthropic – Ksenia tylko powtarza wpisane zdania.")
    if not (USTAWIENIA["azure_klucz"] or USTAWIENIA["elevenlabs_klucz"]):
        print("  Brak kluczy do głosów w chmurze – Ksenia użyje głosu tabletu.")
    for s in (srv, srv_https):
        if s:
            threading.Thread(target=s.serve_forever, daemon=True).start()
    return srv, srv_https


def okno_komunikatu(tekst, tytul="Ksenia"):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, tekst, tytul, 0x40)
    except Exception:
        print(tekst)


def main():
    """Domyślnie: ikonka w zasobniku, bez okna konsoli. Z parametrem --konsola: okno z komunikatami."""
    konsola = "--konsola" in sys.argv or sys.stdout is not None and not getattr(sys, "frozen", False)
    zasobnik = not konsola
    if zasobnik:
        try:
            import zasobnik as modul_zasobnika
        except ImportError:
            zasobnik = False
    if zasobnik or sys.stdout is None:
        dziennik_do_pliku()
    else:
        try:   # komunikaty od razu widoczne w oknie, polskie znaki bez krzaczków
            sys.stdout.reconfigure(line_buffering=True, errors="replace")
        except Exception:
            pass
    try:
        srv, srv_https = uruchom_serwery()
    except OSError as e:
        print("Nie mogę uruchomić serwera: %s" % e)
        if zasobnik or sys.stdin is None:
            okno_komunikatu("Ksenia już działa – jej ikonka (piesek) jest w zasobniku obok zegara.\n\n"
                            "Jeśli jej tam nie ma, inny program zajął port Kseni.")
        else:
            print("Najczęściej oznacza to, że Ksenia już działa w innym oknie.")
            input("Naciśnij Enter, aby zamknąć…")
        return
    if zasobnik:
        modul_zasobnika.uruchom(srv, srv_https)      # blokuje do „Zakończ” w menu ikonki
        return
    print("  Zamknij to okno, aby wyłączyć serwer.")
    try:
        while True:
            time.sleep(Czas.SEKUND_W_GODZINIE)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    # exe/skrypt działa jako moduł __main__; zasobnik robi „import ksenia_serwer” – musi dostać TEN SAM
    # moduł (te same certyfikaty, tokeny, stan tabletu), a nie drugą, pustą kopię
    sys.modules["ksenia_serwer"] = sys.modules[__name__]
    main()
