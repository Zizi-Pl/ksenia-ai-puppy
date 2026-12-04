# -*- coding: utf-8 -*-
"""Drobne funkcje wspólne dla modułów Kseni. Tylko biblioteka standardowa."""
import os
import socket
import time
from contextlib import contextmanager

IP_PETLI_ZWROTNEJ = "127.0.0.1"
_ADRES_DO_SONDOWANIA = ("10.255.255.255", 1)     # nic tam nie wysyłamy – system tylko wybiera kartę sieciową


def adres_wyjsciowy():
    """Adres IPv4, z którego ten komputer łączy się z siecią. Rzuca OSError, gdy sieci nie ma."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(_ADRES_DO_SONDOWANIA)
        return s.getsockname()[0]


@contextmanager
def zapis_atomowy(sciezka, tryb="wb", **opcje):
    """Pisze do pliku tymczasowego i dopiero po udanym zapisie podmienia nim plik docelowy."""
    tmp = sciezka + ".tmp"
    with open(tmp, tryb, **opcje) as f:
        yield f
    os.replace(tmp, sciezka)


def sformatuj_czas(format_, ts=None):
    """Czas lokalny jako napis; ts=None oznacza teraz."""
    return time.strftime(format_, time.localtime(ts))
