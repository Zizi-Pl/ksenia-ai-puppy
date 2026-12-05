"""Parent access: PIN checks with lockout, and in-memory session tokens."""

import secrets
import time

from constants import Time

# --- parent panel: PIN login ------------------------------------------------
TOKENS: dict = {}  # token → valid until (time); in memory only, a restart logs out
TOKEN_TTL_S = 12 * Time.SECONDS_PER_HOUR
_pin_attempts: dict = {}  # ip → [number of bad attempts, locked until]
PIN_MIN_DIGITS, PIN_MAX_DIGITS = 4, 8
BAD_PIN_FORMAT_MESSAGE = "PIN to od %d do %d cyfr." % (PIN_MIN_DIGITS, PIN_MAX_DIGITS)
PIN_ATTEMPTS_BEFORE_LOCK = 5  # the lock starts at this many bad attempts
PIN_FIRST_LOCK_S = Time.SECONDS_PER_MINUTE  # twice as long with each further attempt
PIN_MAX_LOCK_S = 15 * Time.SECONDS_PER_MINUTE


def valid_pin(pin):
    return pin.isdigit() and PIN_MIN_DIGITS <= len(pin) <= PIN_MAX_DIGITS


def new_token():
    now = time.time()
    for t, until in list(TOKENS.items()):
        if until < now:
            TOKENS.pop(t, None)
    t = secrets.token_urlsafe(24)
    TOKENS[t] = now + TOKEN_TTL_S
    return t


def token_valid(t):
    return bool(t) and TOKENS.get(t, 0) > time.time()


def pin_lock_remaining(ip):
    """How many more seconds the lock after bad PIN attempts lasts (0 = not locked)."""
    _, until = _pin_attempts.get(ip, (0, 0))
    return max(0, int(until - time.time() + 0.999))


def record_bad_pin(ip):
    n, _ = _pin_attempts.get(ip, (0, 0))
    n += 1
    # after 5 bad attempts a 1 minute pause, then longer and longer (up to 15 minutes)
    until = 0
    if n >= PIN_ATTEMPTS_BEFORE_LOCK:
        until = time.time() + min(
            PIN_MAX_LOCK_S, PIN_FIRST_LOCK_S * 2 ** (n - PIN_ATTEMPTS_BEFORE_LOCK)
        )
    _pin_attempts[ip] = (n, until)


def record_good_pin(ip):
    _pin_attempts.pop(ip, None)
