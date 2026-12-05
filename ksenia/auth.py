"""Parent access: PIN format, and per app the in-memory session tokens and PIN lockout."""

import hmac
import secrets
import threading
import time
from typing import TYPE_CHECKING

from constants import Time

if TYPE_CHECKING:  # type only: the context sits above this module
    from ksenia.context import AppContext

# --- parent panel: PIN login ------------------------------------------------
TOKEN_TTL_S = 12 * Time.SECONDS_PER_HOUR
PIN_MIN_DIGITS, PIN_MAX_DIGITS = 4, 8
BAD_PIN_FORMAT_MESSAGE = "PIN to od %d do %d cyfr." % (PIN_MIN_DIGITS, PIN_MAX_DIGITS)
PIN_ATTEMPTS_BEFORE_LOCK = 5  # the lock starts at this many bad attempts
PIN_FIRST_LOCK_S = Time.SECONDS_PER_MINUTE  # twice as long with each further attempt
PIN_MAX_LOCK_S = 15 * Time.SECONDS_PER_MINUTE


def valid_pin(pin):
    return pin.isdigit() and PIN_MIN_DIGITS <= len(pin) <= PIN_MAX_DIGITS


class LoginError(Exception):
    """A refused login or first PIN. `status` is the HTTP code, `extra` fields for the response body."""

    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status = status
        self.extra = extra


class Auth:
    """Session tokens and bad-PIN counters of one app. In memory only: a restart logs everyone out."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tokens: dict[str, float] = {}  # token → valid until (time)
        self._pin_attempts: dict[str, tuple[int, float]] = {}  # ip → (bad attempts, locked until)

    def new_token(self):
        now = time.time()
        with self._lock:
            for t, until in list(self._tokens.items()):
                if until < now:
                    self._tokens.pop(t, None)
            t = secrets.token_urlsafe(24)
            self._tokens[t] = now + TOKEN_TTL_S
            return t

    def token_valid(self, t):
        return bool(t) and self._tokens.get(t, 0) > time.time()

    def revoke(self, t):
        with self._lock:
            self._tokens.pop(t, None)

    def pin_lock_remaining(self, ip):
        """How many more seconds the lock after bad PIN attempts lasts (0 = not locked)."""
        _, until = self._pin_attempts.get(ip, (0, 0))
        return max(0, int(until - time.time() + 0.999))

    def record_bad_pin(self, ip):
        with self._lock:
            n, _ = self._pin_attempts.get(ip, (0, 0))
            n += 1
            # after 5 bad attempts a 1 minute pause, then longer and longer (up to 15 minutes)
            until = 0
            if n >= PIN_ATTEMPTS_BEFORE_LOCK:
                until = time.time() + min(
                    PIN_MAX_LOCK_S, PIN_FIRST_LOCK_S * 2 ** (n - PIN_ATTEMPTS_BEFORE_LOCK)
                )
            self._pin_attempts[ip] = (n, until)

    def record_good_pin(self, ip):
        with self._lock:
            self._pin_attempts.pop(ip, None)


def login(ctx: "AppContext", ip, pin):
    """Checks the PIN typed from `ip` and returns a new session token. Raises LoginError."""
    wait_s = ctx.auth.pin_lock_remaining(ip)
    if wait_s:
        raise LoginError(429, "Za dużo błędnych prób. Spróbuj za %d s." % wait_s)
    if not ctx.settings.get("pin_rodzica"):
        raise LoginError(403, "Najpierw ustaw PIN rodzica.", set_pin=True)
    if not hmac.compare_digest(str(pin or ""), str(ctx.settings.values["pin_rodzica"])):
        ctx.auth.record_bad_pin(ip)
        raise LoginError(403, "Zły PIN rodzica.")
    ctx.auth.record_good_pin(ip)
    return ctx.auth.new_token()


def set_first_pin(ctx: "AppContext", pin):
    """Sets the parent PIN on first run, while there is none, and returns a session token. Raises LoginError."""
    if ctx.settings.get("pin_rodzica"):
        raise LoginError(403, "PIN jest już ustawiony. Zmienisz go po zalogowaniu.")
    pin = str(pin or "")
    if not valid_pin(pin):
        raise LoginError(400, BAD_PIN_FORMAT_MESSAGE)
    ctx.settings.values["pin_rodzica"] = pin
    ctx.settings.save()
    return ctx.auth.new_token()
