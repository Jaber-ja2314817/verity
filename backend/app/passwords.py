"""Password hashing with scrypt from the standard library.

Stored form: scrypt$<log2 n>$<r>$<p>$<salt>$<hash>. The cost is part of it, so it can be raised
later without breaking existing passwords.
"""

import asyncio
import base64
import hashlib
import hmac
import secrets
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import cache

LOG_N, R, P = 14, 8, 5  # 16 MB of memory and about 0.1-0.2 s per password (OWASP's setting)
MIN_CHARS, MAX_CHARS = 10, 200

# Its own two threads: each hash holds 16 MB for a moment, so many sign-ins at once must queue,
# and they must not take the threads the database uses.
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="password")


def _scrypt(password: str, salt: bytes, log_n: int, r: int, p: int) -> bytes:
    text = unicodedata.normalize("NFKC", password).encode()  # the same on every keyboard
    n = 2**log_n
    return hashlib.scrypt(text, salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def hash_now(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, LOG_N, R, P)
    parts = (base64.b64encode(x).decode() for x in (salt, digest))
    return "$".join(["scrypt", str(LOG_N), str(R), str(P), *parts])


def matches_now(password: str, stored: str) -> bool:
    try:
        scheme, log_n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        found = _scrypt(password, base64.b64decode(salt), int(log_n), int(r), int(p))
        return hmac.compare_digest(found, base64.b64decode(digest))
    except ValueError:  # not one of our hashes
        return False


@cache
def _nobody() -> str:
    """Compared when an address has no account, so the answer takes as long as for one that has."""
    return hash_now(secrets.token_urlsafe(16))


async def _in_pool[T](fn: Callable[[], T]) -> T:
    return await asyncio.get_running_loop().run_in_executor(_pool, fn)


async def hash_password(password: str) -> str:
    return await _in_pool(lambda: hash_now(password))


async def password_matches(password: str, stored: str | None) -> bool:
    """False for stored=None (no such account), after the same amount of work."""
    ok = await _in_pool(lambda: matches_now(password, stored or _nobody()))
    return ok and stored is not None


def password_problem(password: str, email: str) -> str | None:
    if len(password) < MIN_CHARS:
        return f"Use a password with at least {MIN_CHARS} characters."
    if len(password) > MAX_CHARS:
        return f"Use a password with at most {MAX_CHARS} characters."
    if password.strip().lower() == email or len(set(password)) < 4:
        return "That password is too easy to guess."
    return None
