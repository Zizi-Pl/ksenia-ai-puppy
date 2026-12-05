"""Folders: the program folder and the data folder (a Paths object, owned by the AppContext)."""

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


def www_file(name):
    for base in (os.path.join(APP_DIR, "www"), os.path.join(RES_DIR, "www")):
        p = os.path.join(base, name)
        if os.path.isfile(p):
            return p
    return None
