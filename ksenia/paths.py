"""Folders: the program folder and the data folder (a Paths object built by init())."""

import os
import sys
from dataclasses import dataclass

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the repository root
    RES_DIR = APP_DIR


@dataclass(frozen=True)
class Paths:
    """Locations inside the data folder. Building one does not create or read anything."""

    data_dir: str
    cache_dir: str
    cert_dir: str
    settings_file: str
    db_file: str
    photos_dir: str
    log_file: str

    @classmethod
    def for_data_dir(cls, data_dir: str | None = None) -> "Paths":
        """Without an argument: KSENIA_DANE, else dane/ next to the program."""
        base = data_dir or os.environ.get("KSENIA_DANE") or os.path.join(APP_DIR, "dane")
        return cls(
            data_dir=base,
            cache_dir=os.path.join(base, "cache_glosu"),
            cert_dir=os.path.join(base, "certyfikaty"),
            settings_file=os.path.join(base, "ustawienia.json"),
            db_file=os.path.join(base, "ksenia.db"),
            photos_dir=os.path.join(base, "zdjecia"),
            log_file=os.path.join(base, "ksenia.log"),
        )


# Stays None until init() picks the folder, so that importing this module never creates or reads
# anything (the tests and the demo choose a temporary folder).
_current: Paths | None = None


def init(data_dir: str | None = None) -> Paths:
    """Chooses the data folder (it does not create anything) and returns its Paths."""
    global _current
    _current = Paths.for_data_dir(data_dir)
    return _current


def current() -> Paths:
    """The Paths chosen by init(); fails clearly if init() has not run yet."""
    if _current is None:
        raise RuntimeError("the data folder is not chosen yet – call init() first")
    return _current


def is_initialized() -> bool:
    return _current is not None


def www_file(name):
    for base in (os.path.join(APP_DIR, "www"), os.path.join(RES_DIR, "www")):
        p = os.path.join(base, name)
        if os.path.isfile(p):
            return p
    return None
