"""Password hashing (scrypt, per-user salt) and opaque session tokens."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from backend.api import settings

_N, _R, _P = 2 ** 15, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=128 * 1024 * 1024, dklen=32)
    return "scrypt${}${}${}${}${}".format(_N, _R, _P, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, dk = stored.split("$")
        calc = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                              maxmem=128 * 1024 * 1024, dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


def check_password_policy(password: str) -> str | None:
    if len(password) < settings.MIN_PASSWORD_LEN:
        return f"Password must be at least {settings.MIN_PASSWORD_LEN} characters."
    if password.lower() == password or password.upper() == password or not any(c.isdigit() for c in password):
        return "Password needs upper-case and lower-case letters and a digit."
    return None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_id(token: str) -> str:
    """What the database stores: HMAC of the token with the server secret (a DB copy cannot be used to log in)."""
    return hmac.new(settings.secret_key(), token.encode(), hashlib.sha256).hexdigest()
