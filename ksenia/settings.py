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


# --- settings --------------------------------------------------------------
# Initial instructions from the parent – plain text the parent may freely change or clear in the panel.
# The parent enters a particular child's interests in the panel – we do not keep them in the code.
# A file dane/instrukcje_startowe.txt may also be provided – it is used on first run.
INITIAL_INSTRUCTIONS = (
    "Dziecko uczy się matematyki, tabliczki mnożenia i angielskiego. Chętnie nawiązuj do jego "
    "zainteresowań (rodzic może je tu dopisać), a zadania z treścią układaj o rzeczach, które lubi."
)


class Settings:
    """The settings of one data folder: the values (keys stay Polish, as in ustawienia.json),
    reading and saving the file, and typed accessors for the values used most.

    `values` is the live dict; it is also what the module-level `SETTINGS` points to.
    """

    def __init__(self, paths_: paths.Paths, values: dict | None = None):
        self.paths = paths_
        self.values: dict = {} if values is None else values
        self._lock = threading.Lock()

    # --- access ---
    def get(self, key, default=None):
        return self.values.get(key, default)

    def setting(self, key):
        """Value of a setting, or the default from DEFAULTS when it is empty (missing, "", 0, None)."""
        return self.values.get(key) or DEFAULTS[key]

    def int_setting(self, key):
        """A setting as an integer; empty means 0 (e.g. “no limit”)."""
        return int(self.values.get(key) or 0)

    @property
    def daily_limit(self) -> int:
        return self.int_setting("limit_dzienny")

    @property
    def ai_provider(self) -> str:
        return self.setting("dostawca_ai")

    @property
    def model(self) -> str:
        return self.setting("model")

    @property
    def parent_pin(self) -> str:
        return self.get("pin_rodzica") or ""

    @property
    def http_port(self) -> int:
        return int(self.setting("port"))

    @property
    def https_enabled(self) -> bool:
        return bool(self.get("https", True))

    @property
    def http_for_tablet(self) -> bool:
        return bool(self.get("http_dla_tabletu"))

    def masked(self) -> dict:
        """A copy for the parent panel: secret values that are set are replaced by MASK."""
        return {k: (MASK if k in SECRET_SETTINGS and v else v) for k, v in self.values.items()}

    def replace(self, new_values: dict, save=True) -> None:
        """Swaps in new values (the dict object stays the same) and by default saves them."""
        self.values.clear()
        self.values.update(new_values)
        if save:
            self.save()

    # --- the file ---
    def initial_instructions(self):
        p = os.path.join(self.paths.data_dir, "instrukcje_startowe.txt")
        try:
            with open(p, encoding="utf-8-sig") as f:
                return f.read().strip() or INITIAL_INSTRUCTIONS
        except OSError:
            return INITIAL_INSTRUCTIONS

    def read_or_create(self) -> dict:
        """The settings file merged over DEFAULTS. WRITES TO DISK: creates the file or completes it
        (the initial instructions) when needed. Returns a new dict; it does not change `values`."""
        file = self.paths.settings_file
        data = dict(DEFAULTS)
        if os.path.exists(file):
            try:
                with open(file, encoding="utf-8") as f:
                    data.update(json.load(f))
            except Exception as e:
                print("Uwaga: nie udało się odczytać ustawień:", e)
        # fill in the initial instructions once (the parent may later change or delete them)
        if not data.get("instrukcje_startowe_wpisane"):
            if not str(data.get("dodatkowe_instrukcje") or "").strip():
                data["dodatkowe_instrukcje"] = self.initial_instructions()
            data["instrukcje_startowe_wpisane"] = True
            self.save(data)
        elif not os.path.exists(file):
            self.save(data)
        return data

    def save(self, data: dict | None = None) -> None:
        """Writes `data` (default: the current values) to the settings file."""
        with (
            self._lock,
            atomic_write(self.paths.settings_file, "w", encoding="utf-8") as f,
        ):
            json.dump(self.values if data is None else data, f, ensure_ascii=False, indent=2)


SETTINGS: dict = {}  # the values of the current Settings; the same dict object for the whole run
_current: Settings | None = None


def current() -> Settings:
    """The Settings built by init(); fails clearly if init() has not run yet."""
    if _current is None:
        raise RuntimeError("the data folder is not chosen yet – call init() first")
    return _current


# Thin wrappers over the current Settings, kept so existing call sites and tests keep working.
def initial_instructions():
    return current().initial_instructions()


def load_settings():
    return current().read_or_create()


def save_settings(data):
    current().save(data)


def setting(key):
    """Value of a setting, or the default from DEFAULTS when it is empty (missing, "", 0, None)."""
    return current().setting(key)


def int_setting(key):
    """A setting as an integer; empty means 0 (e.g. “no limit”)."""
    return current().int_setting(key)


def http_port():
    return current().http_port


def is_initialized() -> bool:
    """True once init() has completed (paths and settings both)."""
    return _current is not None


def init(data_dir=None):
    """Chooses the data folder, creates it and loads the settings. Called once by main() (or a test).

    Without an argument: KSENIA_DANE, else dane/ next to the program.
    """
    global _current
    folder = paths.init(data_dir)
    os.makedirs(folder.cache_dir, exist_ok=True)
    database.reset()
    _current = Settings(folder, SETTINGS)
    _current.replace(_current.read_or_create(), save=False)
