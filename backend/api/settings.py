"""API runtime settings. Secrets and user data live OUTSIDE the source tree contents:
APP_INSTANCE_DIR (default <project>/instance, git-ignored) holds the user database and the signing key;
APP_SECRET_KEY (environment) overrides the key file."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

import config

SESSION_IDLE_MINUTES = int(os.environ.get("APP_SESSION_IDLE_MINUTES", "30"))
SESSION_MAX_HOURS = int(os.environ.get("APP_SESSION_MAX_HOURS", "12"))
COOKIE_NAME = "aia_session"
COOKIE_SECURE = os.environ.get("APP_COOKIE_SECURE", "0") == "1"      # set to 1 behind HTTPS
DEV_ORIGINS = [o for o in os.environ.get("APP_DEV_ORIGINS", "").split(",") if o]   # e.g. http://localhost:5173
MIN_PASSWORD_LEN = 10
MAX_LOGIN_FAILURES = 5
LOCKOUT_MINUTES = 10
DRAFT_TTL_MINUTES = 120


def instance_dir() -> Path:
    d = Path(os.environ.get("APP_INSTANCE_DIR") or (config.BASE_DIR / "instance"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return instance_dir() / "app.db"


def secret_key() -> bytes:
    env = os.environ.get("APP_SECRET_KEY")
    if env:
        return env.encode()
    f = instance_dir() / "auth_secret.key"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(48), encoding="utf-8")
        try:
            f.chmod(0o600)
        except OSError:
            pass
    return f.read_text(encoding="utf-8").strip().encode()
