"""Runtime connection state of one app: certificate information, why HTTPS did not start, the last
tablet seen. Also this computer's LAN address."""

import threading
import time

from utils import LOOPBACK_IP, outbound_address

LOOPBACK_PREFIX = "127."

DEFAULT_HTTPS_PORT = 443


class Connection:
    """How this app is reachable: the certificate while HTTPS runs and the reason when it does not."""

    def __init__(self):
        self.cert: dict = {}  # certificate information while HTTPS is running (filled in by start_https)
        self.https_error = ""  # why HTTPS did not start (shown to the parent)

    @property
    def https_running(self) -> bool:
        return bool(self.cert)

    @property
    def https_port(self) -> int | None:
        return self.cert.get("port")

    def set_cert(self, info: dict, port: int) -> None:
        self.cert.clear()
        self.cert.update(info)
        self.cert["port"] = port


class TabletTracker:
    """The last tablet seen (for the tray icon). Written by request threads, read by the tray thread."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ip: str | None = None
        self._time = 0.0

    def seen(self, ip: str, now: float | None = None) -> None:
        with self._lock:
            self._ip, self._time = ip, now or time.time()

    def snapshot(self) -> tuple[str | None, float]:
        """The last tablet's address and time (0 = never), read together under the lock."""
        with self._lock:
            return self._ip, self._time

    @property
    def ip(self) -> str | None:
        return self._ip

    @property
    def time(self) -> float:
        """When a tablet was last seen (0 = never)."""
        return self._time


def lan_address():
    try:
        return outbound_address()
    except Exception:
        return LOOPBACK_IP
