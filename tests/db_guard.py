"""Keeps the tests away from the live database.

Runs before any application module is imported:
  * the app is told not to load .env, and APP_DATABASE_URL is blanked for the whole test run;
  * only APP_TEST_DATABASE_URL may be used, and only if it is provably a DIFFERENT database from every
    APP_DATABASE_URL (the environment's and the one in .env). If that cannot be shown, the run is refused.
Messages never contain an address or a password.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class UnsafeTestDatabase(RuntimeError):
    pass


def read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def database_identity(url: str) -> tuple:
    """Which database an address points to. For Supabase this is the project, so the pooler address and the
    direct address of one project are recognised as the same database."""
    try:
        d = conninfo_to_dict(url)
    except Exception:
        raise UnsafeTestDatabase("A database address could not be read.") from None
    host = (d.get("host") or "").lower().rstrip(".")
    user = d.get("user") or ""
    direct = re.fullmatch(r"db\.([a-z0-9]+)\.supabase\.(?:co|com)", host)
    option = re.search(r"reference[=:]([a-z0-9]+)", str(d.get("options") or ""))
    if direct:
        return ("supabase", direct.group(1))
    if host.endswith((".supabase.com", ".supabase.co")):
        ref = user.split(".", 1)[1] if "." in user else (option.group(1) if option else "")
        if not ref:
            raise UnsafeTestDatabase("A Supabase address does not say which project it belongs to.")
        return ("supabase", ref.lower())
    if not host:
        raise UnsafeTestDatabase("A database address has no host name.")
    if host in ("localhost", "::1"):
        host = "127.0.0.1"
    return ("postgres", host, str(d.get("port") or 5432), d.get("dbname") or user)


def safe_test_url(environ: dict, env_file: dict) -> str:
    """The test database address, or "" when none is set. Raises UnsafeTestDatabase if it could be the live one."""
    test = (environ.get("APP_TEST_DATABASE_URL") or env_file.get("APP_TEST_DATABASE_URL") or "").strip()
    if not test:
        return ""
    for live in (environ.get("APP_DATABASE_URL"), env_file.get("APP_DATABASE_URL")):
        if live and live.strip() and database_identity(live.strip()) == database_identity(test):
            raise UnsafeTestDatabase("APP_TEST_DATABASE_URL points to the SAME database as APP_DATABASE_URL. "
                                     "Create a separate Supabase project for testing.")
    return test


def isolate() -> None:
    """Apply the rules to this process. Call before importing anything from backend/."""
    url = safe_test_url(dict(os.environ), read_env_file(ENV_FILE))
    os.environ["APP_LOAD_DOTENV"] = "0"
    os.environ["APP_DATABASE_URL"] = ""
    os.environ["APP_DATABASE_SCHEMA"] = ""
    os.environ["APP_TEST_DATABASE_URL"] = url
