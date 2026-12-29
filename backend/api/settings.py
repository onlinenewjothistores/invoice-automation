"""API runtime settings. Secrets live OUTSIDE the source tree contents:
APP_DATABASE_URL        Supabase (PostgreSQL) connection string – required; put it in the server environment or in a
                        git-ignored .env file in the project folder (never in code, never in chat).
APP_DATABASE_SCHEMA     optional PostgreSQL schema (default "public"; the tests use a throw-away schema).
APP_INSTANCE_DIR        (default <project>/instance, git-ignored) holds the signing key and the staged bulk PDFs;
APP_SECRET_KEY          (environment) overrides the key file."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

import config


def _load_dotenv() -> None:
    """Read KEY=VALUE lines from <project>/.env (git-ignored) without overriding real environment variables."""
    f = config.BASE_DIR / ".env"
    if not f.is_file():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip('"').strip("'")
        if v:                                              # a blank line never overrides a default
            os.environ.setdefault(k.strip(), v)


if os.environ.get("APP_LOAD_DOTENV", "1") != "0":      # tests switch this off: .env holds the live database
    _load_dotenv()
SESSION_IDLE_MINUTES = int(os.environ.get("APP_SESSION_IDLE_MINUTES", "30"))
SESSION_MAX_HOURS = int(os.environ.get("APP_SESSION_MAX_HOURS", "12"))
COOKIE_NAME = "aia_session"
COOKIE_SECURE = os.environ.get("APP_COOKIE_SECURE", "0") == "1"      # set to 1 behind HTTPS
DEV_ORIGINS = [o for o in os.environ.get("APP_DEV_ORIGINS", "").split(",") if o]   # e.g. http://localhost:5173
MIN_PASSWORD_LEN = 10
MAX_LOGIN_FAILURES = 5
LOCKOUT_MINUTES = 10
DRAFT_TTL_MINUTES = 120
DB_POOL_MAX = int(os.environ.get("APP_DB_POOL_MAX", "10"))


def database_url() -> str:
    return os.environ.get("APP_DATABASE_URL", "").strip()


def database_schema() -> str:
    return os.environ.get("APP_DATABASE_SCHEMA", "").strip() or "public"


def instance_dir() -> Path:
    d = Path(os.environ.get("APP_INSTANCE_DIR") or (config.BASE_DIR / "instance"))
    d.mkdir(parents=True, exist_ok=True)
    return d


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
