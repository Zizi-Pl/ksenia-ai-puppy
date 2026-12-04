# -*- coding: utf-8 -*-
"""
Wspólne stałe Kseni. Klasy są zwykłymi zbiorami nazwanych napisów i liczb (nie Enum), więc wartości
trafiają do JSON-a, bazy i komunikatów dokładnie tak, jak są tu zapisane.

Te napisy są zapisane w bazie, w ustawieniach albo odczytywane przez stronę w www/ – zmiana wartości
wymaga zmian także tam.
"""

# początek wiadomości od aplikacji (nie od dziecka); PROMPT_SYSTEMOWY wymienia go dosłownie
PREFIKS_NOTATKI = "[Notatka]"


class Rola:
    """Kto jest autorem wiadomości (kolumna wiadomosci.rola)."""
    DZIECKO = "dziecko"
    KSENIA = "ksenia"
    NOTATKA = "notatka"                      # od aplikacji
    OD_DZIECKA = (DZIECKO, NOTATKA)          # liczą się do dziennego limitu


class Tryb:
    """Rodzaj rozmowy: zwykła, gra albo zdarzenie z aplikacji (kolumna wiadomosci.tryb)."""
    ROZMOWA = "rozmowa"
    ZAGADKA = "zagadka"
    QUIZ_AI = "quiz_ai"
    PRAWDA_FALSZ = "prawda_falsz"
    HISTORIA = "historia"
    MATEMATYKA = "matematyka"
    TABLICZKA = "tabliczka"
    ANGIELSKI = "angielski"
    RYMY = "rymy"
    CIEKAWOSTKI = "ciekawostki"
    ZAGADUJE = "zagaduje"                    # Ksenia sama zagaduje, gdy jest cisza
    ZDJECIE = "zdjecie"


class Emocja:
    RADOSC = "radosc"
    ZAMYSLENIE = "zamyslenie"
    ZDZIWIENIE = "zdziwienie"
    DUMA = "duma"
    SMUTEK = "smutek"
    SPOKOJ = "spokoj"
    WSZYSTKIE = (RADOSC, ZAMYSLENIE, ZDZIWIENIE, DUMA, SMUTEK, SPOKOJ)


class Powod:
    """Dlaczego Ksenia jest teraz niedostępna."""
    PAUZA = "pauza"                          # przerwa ustawiona przez rodzica
    GODZINY = "godziny"
    LIMIT = "limit"
    PRZERWA = "przerwa"                      # po zbyt długiej zabawie


class KluczStanu:
    """Klucze w tabeli stan."""
    PAUZA_RODZICA = "pauza_rodzica"
    ZABAWA = "zabawa"
    KOSTECZKI = "kosteczki"


class Dostawca:
    """Dostawcy głosu w chmurze – pierwsza część identyfikatora głosu "dostawca:nazwa"."""
    AZURE = "azure"
    ELEVEN = "eleven"
    SEPARATOR = ":"


class Stt:
    """Sposób rozpoznawania mowy (ustawienie "stt")."""
    PRZEGLADARKA = "przegladarka"
    AZURE = "azure"
    WSZYSTKIE = (PRZEGLADARKA, AZURE)


class Zuzycie:
    """Rodzaje liczników miesięcznych (kolumna zuzycie.rodzaj)."""
    PREFIKS_TTS = "tts_"                     # + dostawca głosu
    TTS_AZURE = PREFIKS_TTS + Dostawca.AZURE
    TTS_ELEVEN = PREFIKS_TTS + Dostawca.ELEVEN
    STT_AZURE_S = "stt_azure_s"
    CLAUDE_WE = "claude_we"
    CLAUDE_WY = "claude_wy"
    CLAUDE_CACHE_ODCZYT = "claude_cache_odczyt"
    CLAUDE_CACHE_ZAPIS = "claude_cache_zapis"


class Model:
    """Identyfikatory modeli Claude."""
    HAIKU = "claude-haiku-5-5"
    SONNET = "claude-sonnet-5-5"
    OPUS = "claude-opus-5-5"


class Format:
    """Formaty daty i czasu dla strftime."""
    DATA = "%Y-%m-%d"
    DATA_CZAS = "%Y-%m-%d %H:%M:%S"
    DATA_GODZINA = "%Y-%m-%d %H:%M"
    MIESIAC = "%Y-%m"
    GODZINA = "%H:%M"
    GODZINA_SEKUNDY = "%H:%M:%S"
    GODZINA_W_NAZWIE_PLIKU = "%H%M%S"


class Czas:
    SEKUND_W_MINUCIE = 60
    MINUT_W_GODZINIE = 60
    MINUT_W_DOBIE = 24 * 60
    SEKUND_W_GODZINIE = 60 * 60
    SEKUND_W_DOBIE = 24 * 60 * 60


class Wav:
    """Nagranie z tabletu: PCM 16 kHz, 16 bitów, mono."""
    NAGLOWEK_B = 44
    PROBKOWANIE_HZ = 16000
    BAJTOW_NA_SEKUNDE = PROBKOWANIE_HZ * 2


class Mime:
    JSON = "application/json; charset=utf-8"
    JSON_BEZ_KODOWANIA = "application/json"
    HTML = "text/html; charset=utf-8"
    JAVASCRIPT = "text/javascript; charset=utf-8"
    CSS = "text/css; charset=utf-8"
    MANIFEST = "application/manifest+json; charset=utf-8"
    PNG = "image/png"
    JPEG = "image/jpeg"
    IKONA = "image/x-icon"
    SVG = "image/svg+xml"
    MP3 = "audio/mpeg"
    SSML = "application/ssml+xml"
    CERTYFIKAT = "application/x-x509-ca-cert"
    BINARNY = "application/octet-stream"
