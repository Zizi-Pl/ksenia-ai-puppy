"""Small helpers shared by Ksenia's modules. Standard library only."""

import os
import socket
import time
from contextlib import contextmanager

LOOPBACK_IP = "127.0.0.1"
_PROBE_ADDRESS = (
    "10.255.255.255",
    1,
)  # nothing is sent there – the system only picks a network interface


def outbound_address():
    """The IPv4 address this computer uses to reach the network. Raises OSError when there is no network."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(_PROBE_ADDRESS)
        return s.getsockname()[0]


@contextmanager
def atomic_write(path, mode="wb", **options):
    """Writes to a temporary file and only after a successful write replaces the target file with it."""
    tmp = path + ".tmp"
    with open(tmp, mode, **options) as f:
        yield f
    os.replace(tmp, path)


def format_time(format_, ts=None):
    """Local time as a string; ts=None means now."""
    return time.strftime(format_, time.localtime(ts))


def clamp[Number: (int, float)](value: Number, low: Number, high: Number) -> Number:
    """value limited to the range low..high."""
    return min(high, max(low, value))
