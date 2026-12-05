"""Parent access: PIN format, and per app the in-memory session tokens and PIN lockout."""

import secrets
import threading
import time

from constants import Time

# --- parent panel: PIN login ------------------------------------------------
TOKEN_TTL_S = 12 * Time.SECONDS_PER_HOUR
PIN_MIN_DIGITS, PIN_MAX_DIGITS = 4, 8
BAD_PIN_FORMAT_MESSAGE = "PIN to od %d do %d cyfr." % (PIN_MIN_DIGITS, PIN_MAX_DIGITS)
PIN_ATTEMPTS_BEFORE_LOCK = 5  # the lock starts at this many bad attempts
PIN_FIRST_LOCK_S = Time.SECONDS_PER_MINUTE  # twice as long with each further attempt
PIN_MAX_LOCK_S = 15 * Time.SECONDS_PER_MINUTE


def valid_pin(pin):
    return pin.isdigit() and PIN_MIN_DIGITS <= len(pin) <= PIN_MAX_DIGITS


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
