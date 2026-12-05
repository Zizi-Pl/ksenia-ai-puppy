"""Runtime connection state: certificate information, why HTTPS did not start, this computer's LAN address."""

from utils import LOOPBACK_IP, outbound_address

CERT: dict = {}  # certificate information while HTTPS is running (filled in by start_https)

HTTPS_ERROR = {"text": ""}  # why HTTPS did not start (shown to the parent)

LOOPBACK_PREFIX = "127."

DEFAULT_HTTPS_PORT = 443


def lan_address():
    try:
        return outbound_address()
    except Exception:
        return LOOPBACK_IP
