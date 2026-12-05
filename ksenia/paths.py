"""Folders: the program folder and, once init() has chosen it, the data folder and the files inside."""

import os
import sys

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the repository root
    RES_DIR = APP_DIR

# Locations inside the data folder. They stay None until init() picks the folder, so that importing
# this module never creates or reads anything (the tests and the demo choose a temporary folder).
DATA_DIR: str | None = None
CACHE_DIR: str | None = None
CERT_DIR: str | None = None
SETTINGS_FILE: str | None = None
DB_FILE: str | None = None
PHOTOS_DIR: str | None = None
LOG_FILE: str | None = None


def required(value: str | None) -> str:
    """Returns a location inside the data folder, failing clearly if init() has not run yet."""
    if value is None:
        raise RuntimeError("the data folder is not chosen yet – call init() first")
    return value


def require_init():
    if DATA_DIR is None:
        raise RuntimeError("the data folder is not chosen yet – call init() first")


def www_file(name):
    for base in (os.path.join(APP_DIR, "www"), os.path.join(RES_DIR, "www")):
        p = os.path.join(base, name)
        if os.path.isfile(p):
            return p
    return None


def choose_data_dir(data_dir=None):
    """Sets every location inside the data folder (it does not create anything)."""
    global DATA_DIR, CACHE_DIR, CERT_DIR, SETTINGS_FILE, DB_FILE, PHOTOS_DIR, LOG_FILE
    DATA_DIR = data_dir or os.environ.get("KSENIA_DANE") or os.path.join(APP_DIR, "dane")
    CACHE_DIR = os.path.join(DATA_DIR, "cache_glosu")
    CERT_DIR = os.path.join(DATA_DIR, "certyfikaty")
    SETTINGS_FILE = os.path.join(DATA_DIR, "ustawienia.json")
    DB_FILE = os.path.join(DATA_DIR, "ksenia.db")
    PHOTOS_DIR = os.path.join(DATA_DIR, "zdjecia")
    LOG_FILE = os.path.join(DATA_DIR, "ksenia.log")
