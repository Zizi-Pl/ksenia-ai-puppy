"""Settings file (ustawienia.json): defaults, loading, saving and init(), which chooses the data folder."""

import json
import os
import threading

from constants import AiProvider, Model, Stt
from ksenia import database, paths
from utils import atomic_write

MODELS = [
    {"id": Model.HAIKU, "name": "Haiku 5.5 – szybki i najtańszy", "price": [0.10, 0.50]},
    {
        "id": Model.SONNET,
        "name": "Sonnet 5.5 – mądrzejszy, ok. 20× droższy",
        "price": [2.00, 10.00],
    },
    {"id": Model.OPUS, "name": "Opus 5.5 – najmądrzejszy, ok. 40× droższy", "price": [4.00, 20.00]},
]

DEFAULTS = {
    "port": 8765,  # plain http – certificate page and redirect to https
    "port_https": 8443,
    "https": True,
    # tablets that cannot install the certificate (e.g. Family Link) may use plain http for the child's screen
    # (Chrome: chrome://flags -> "Insecure origins treated as secure"); the parent panel stays https-only
    "http_dla_tabletu": False,
    "pin_rodzica": "",
    "azure_klucz": "",
    "azure_region": "westeurope",
    "azure_glosy": ["pl-PL-ZofiaNeural", "pl-PL-AgnieszkaNeural", "pl-PL-MarekNeural"],
    "elevenlabs_klucz": "",
    "elevenlabs_model": "eleven_multilingual_v2",
    "glos_domyslny": "",
    # voice chosen on the tablet – kept on the server so it survives a change of address/browser
    "glos_tabletu": "",  # e.g. "cloud:azure:pl-PL-ZofiaNeural" or "tab:<tablet voice>"
    "glos_wysokosc": 1.35,
    "glos_szybkosc": 1.0,
    # chatting with Claude
    "anthropic_klucz": "",
    "model": Model.HAIKU,
    # who answers: Claude (internet) or a local model in LM Studio on this computer
    "dostawca_ai": AiProvider.CLAUDE,
    "lmstudio_adres": "http://localhost:1234/v1",
    "lmstudio_model": "",  # empty = the model currently loaded in LM Studio
    "openai_klucz": "",
    "openai_model": "gpt-4o-mini",
    "dodatkowe_instrukcje": "",  # empty = INITIAL_INSTRUCTIONS on first run
    "kontekst_wiadomosci": 10,  # how many recent messages of the conversation go to Claude
    "nowa_rozmowa_po_min": 30,  # after a gap this long a new conversation starts
    # parental limits
    "godzina_od": "07:00",
    "godzina_do": "20:00",
    "limit_dzienny": 40,  # child's messages per day (0 = no limit)
    "zabawa_max_min": 30,  # continuous play, then a break (0 = no limit)
    "przerwa_min": 30,
    "zagadywanie": True,  # Ksenia starts talking by herself when it is quiet
    # talking to Ksenia
    "stt": Stt.BROWSER,  # 'przegladarka' (Web Speech in Chrome) or 'azure' (through the server)
    "zywa_rozmowa": True,  # after Ksenia asks a question the microphone listens for the answer by itself
}
SECRET_SETTINGS = (
    "azure_klucz",
    "elevenlabs_klucz",
    "pin_rodzica",
    "anthropic_klucz",
    "openai_klucz",
)
API_KEY_SETTINGS = ("anthropic_klucz", "azure_klucz", "elevenlabs_klucz", "openai_klucz")
MASK_CHAR = "•"
MASK = MASK_CHAR * 8
NUMERIC_SETTINGS = (
    "port",
    "port_https",
    "kontekst_wiadomosci",
    "nowa_rozmowa_po_min",
    "limit_dzienny",
    "zabawa_max_min",
    "przerwa_min",
)

_lock = threading.Lock()


# --- settings --------------------------------------------------------------
# Initial instructions from the parent – plain text the parent may freely change or clear in the panel.
# The parent enters a particular child's interests in the panel – we do not keep them in the code.
# A file dane/instrukcje_startowe.txt may also be provided – it is used on first run.
INITIAL_INSTRUCTIONS = (
    "Dziecko uczy się matematyki, tabliczki mnożenia i angielskiego. Chętnie nawiązuj do jego "
    "zainteresowań (rodzic może je tu dopisać), a zadania z treścią układaj o rzeczach, które lubi."
)


def initial_instructions():
    paths.require_init()
    p = os.path.join(paths.required(paths.DATA_DIR), "instrukcje_startowe.txt")
    try:
        with open(p, encoding="utf-8-sig") as f:
            return f.read().strip() or INITIAL_INSTRUCTIONS
    except OSError:
        return INITIAL_INSTRUCTIONS


def load_settings():
    data = dict(DEFAULTS)
    if os.path.exists(paths.required(paths.SETTINGS_FILE)):
        try:
            with open(paths.required(paths.SETTINGS_FILE), encoding="utf-8") as f:
                data.update(json.load(f))
        except Exception as e:
            print("Uwaga: nie udało się odczytać ustawień:", e)
    # fill in the initial instructions once (the parent may later change or delete them)
    if not data.get("instrukcje_startowe_wpisane"):
        if not str(data.get("dodatkowe_instrukcje") or "").strip():
            data["dodatkowe_instrukcje"] = initial_instructions()
        data["instrukcje_startowe_wpisane"] = True
        save_settings(data)
    elif not os.path.exists(paths.required(paths.SETTINGS_FILE)):
        save_settings(data)
    return data


def save_settings(data):
    paths.require_init()
    with _lock, atomic_write(paths.required(paths.SETTINGS_FILE), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


SETTINGS: dict = {}  # filled in by init(); the same dict object for the whole run


def setting(key):
    """Value of a setting, or the default from DEFAULTS when it is empty (missing, "", 0, None)."""
    return SETTINGS.get(key) or DEFAULTS[key]


def int_setting(key):
    """A setting as an integer; empty means 0 (e.g. “no limit”)."""
    return int(SETTINGS.get(key) or 0)


def http_port():
    return int(setting("port"))


def init(data_dir=None):
    """Chooses the data folder, creates it and loads the settings. Called once by main() (or a test).

    Without an argument: KSENIA_DANE, else dane/ next to the program.
    """
    paths.choose_data_dir(data_dir)
    os.makedirs(paths.required(paths.CACHE_DIR), exist_ok=True)
    database._schema_ready.clear()
    loaded = load_settings()
    SETTINGS.clear()
    SETTINGS.update(loaded)
