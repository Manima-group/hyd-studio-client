import hashlib
import hmac
import secrets
import string
import threading

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from hyd.config import get_settings

_ph = PasswordHasher()
# One password check needs 64 MB for a moment. Two at a time per process keep a morning rush of sign-ins inside the
# memory of a small server; the others wait a few hundredths of a second.
_hashing = threading.BoundedSemaphore(2)

MIN_PASSWORD_LENGTH = 12


def hash_password(raw: str) -> str:
    with _hashing:
        return _ph.hash(raw)


def verify_password(hashed: str | None, raw: str) -> bool:
    if not hashed:
        # Spend comparable time so missing users are not distinguishable by timing.
        hash_password(raw)
        return False
    try:
        with _hashing:
            return _ph.verify(hashed, raw)
    except (VerifyMismatchError, InvalidHashError):
        return False


def password_problems(raw: str) -> list[str]:
    problems = []
    if len(raw) < MIN_PASSWORD_LENGTH:
        problems.append(f"at least {MIN_PASSWORD_LENGTH} characters")
    classes = sum(
        [any(c.islower() for c in raw), any(c.isupper() for c in raw), any(c.isdigit() for c in raw),
         any(not c.isalnum() for c in raw)]
    )
    if classes < 3:
        problems.append("three of: lowercase, uppercase, digit, symbol")
    return problems


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def new_code(length: int) -> str:
    """Human-friendly secret code (no ambiguous characters)."""
    alphabet = "".join(c for c in string.ascii_uppercase + string.digits if c not in "O0I1L")
    return "".join(secrets.choice(alphabet) for _ in range(length))


def token_hash(token: str) -> str:
    """Keyed hash for tokens/codes stored at rest (HMAC-SHA256 with the server pepper)."""
    key = get_settings().require_secret().encode()
    return hmac.new(key, token.encode(), hashlib.sha256).hexdigest()


def constant_eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def new_totp_secret() -> str:
    return pyotp.random_base32()


def verify_totp(secret: str, code: str) -> bool:
    return pyotp.TOTP(secret).verify(code.strip(), valid_window=1)


def totp_uri(secret: str, account: str, issuer: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=account, issuer_name=issuer)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
