"""Password hashes with scrypt, from the standard library."""

import base64
import hashlib
import hmac
import secrets

COST = 2**15  # about 0.1 seconds and 32 MB for each try


def _scrypt(password: str, salt: bytes, cost: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=cost, r=8, p=1, maxmem=2**27)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    parts = (base64.b64encode(part).decode() for part in (salt, _scrypt(password, salt, COST)))
    return "$".join(["scrypt", str(COST), *parts])


def matches(password: str, stored: str | None) -> bool:
    """Takes as long for a name that does not exist, so that the time gives nothing away."""
    _, cost, salt, expected = (stored or f"scrypt${COST}$AAAA$AAAA").split("$")
    found = _scrypt(password, base64.b64decode(salt), int(cost))
    return hmac.compare_digest(found, base64.b64decode(expected)) and stored is not None
