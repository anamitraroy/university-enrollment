"""Password hashing and policy.

Hashing uses scrypt (memory-hard, in the standard library, an OWASP-recommended choice) with a
per-password random salt. Stored format, self-describing so parameters can be raised later and
old hashes upgraded on the next successful login:

    scrypt$<log2 N>$<r>$<p>$<salt b64>$<hash b64>
"""

import base64
import hashlib
import hmac
import secrets
from functools import lru_cache

SCHEME = "scrypt"
LOG2_N, R, P = 14, 8, 1          # N=16384: about 16 MiB of memory per hash
KEY_LEN, SALT_LEN = 32, 16
MIN_LENGTH, MAX_LENGTH = 12, 128

# A short sample of the most common passwords; a production system would check a breach corpus.
COMMON = {
    "password1234", "123456789012", "qwertyuiop12", "letmein12345", "welcome12345", "administrator",
    "iloveyou1234", "password12345", "changemenow1", "university123", "enrollment123",
}


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _derive(password: str, salt: bytes, log2_n: int, r: int, p: int) -> bytes:
    n = 1 << log2_n
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=KEY_LEN,
                          maxmem=256 * n * r)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(SALT_LEN)
    return f"{SCHEME}${LOG2_N}${R}${P}${_b64(salt)}${_b64(_derive(password, salt, LOG2_N, R, P))}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, log2_n, r, p, salt, expected = stored.split("$")
        if scheme != SCHEME:
            return False
        actual = _derive(password, base64.b64decode(salt), int(log2_n), int(r), int(p))
        return hmac.compare_digest(actual, base64.b64decode(expected))
    except (ValueError, TypeError):
        return False


def needs_rehash(stored: str) -> bool:
    return not stored.startswith(f"{SCHEME}${LOG2_N}${R}${P}$")


@lru_cache(maxsize=1)
def dummy_hash() -> str:
    """Verified against when the account does not exist, so response time doesn't reveal which emails exist."""
    return hash_password(secrets.token_urlsafe(16))


def password_problems(password: str, email: str = "") -> list[str]:
    """Length-first rules (NIST SP 800-63B): long passphrases, no composition rules, block the obvious."""
    problems = []
    if len(password) < MIN_LENGTH:
        problems.append(f"must be at least {MIN_LENGTH} characters")
    if len(password) > MAX_LENGTH:
        problems.append(f"must be at most {MAX_LENGTH} characters")
    lowered = password.lower()
    local_part = email.split("@")[0].lower() if email else ""
    if lowered in COMMON:
        problems.append("is too common")
    if local_part and len(local_part) >= 4 and local_part in lowered:
        problems.append("must not contain your email name")
    if password and len(set(password)) <= 2:
        problems.append("must not be one or two repeated characters")
    return problems
