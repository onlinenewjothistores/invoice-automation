"""PostgreSQL (Supabase) store for users, sessions, invoice ownership, bulk queue, audit trail and settings.

Connection: APP_DATABASE_URL (Supabase -> Project Settings -> Database -> Connection string). Tables are created from
supabase/schema.sql (paste it in the Supabase SQL editor, or run `python -m backend.manage init-db`).
APP_DATABASE_SCHEMA (optional, used by the tests) selects a PostgreSQL schema instead of "public".

The rest of the app was written against a tiny SQL surface (connection.execute(sql, params) with ? placeholders,
rows readable by name or index, cursor.rowcount / lastrowid). This module keeps exactly that surface on top of
psycopg, so every query stays in one dialect-neutral style and nothing else in the app knows which driver runs.
"""
from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.api import settings

SCHEMA_FILE = Path(__file__).resolve().parents[2] / "supabase" / "schema.sql"


class DatabaseNotConfigured(RuntimeError):
    pass


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


# ------------------------------------------------------------------ rows, cursors and the thin connection wrapper
class Row(dict):
    """A result row readable by column name (row["id"]) or position (row[0])."""
    __slots__ = ()

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _row_factory(cursor):
    names = [d.name for d in cursor.description] if cursor.description else []
    return lambda values: Row(zip(names, values))


_SERIAL_PK = {"users": "id", "audit": "id", "bulk_items": "item_id", "retention_runs": "id", "retention_audit": "id"}
_INSERT_RE = re.compile(r"(?is)^\s*INSERT\s+INTO\s+([a-z_]+)")


def translate(sql: str) -> tuple[str, str | None]:
    """App SQL -> PostgreSQL. Returns (sql, key column to read back for lastrowid)."""
    s = sql.strip().rstrip(";")
    if re.fullmatch(r"(?i)BEGIN\s+IMMEDIATE", s):
        return "SELECT pg_advisory_xact_lock(7001)", None        # one writer at a time for checks-then-change steps
    s = s.replace("%", "%%").replace("?", "%s")
    if re.match(r"(?is)^INSERT\s+OR\s+IGNORE\s+INTO\s", s):
        s = "INSERT INTO " + re.sub(r"(?is)^INSERT\s+OR\s+IGNORE\s+INTO\s", "", s) + " ON CONFLICT DO NOTHING"
    m = _INSERT_RE.match(s)
    pk = _SERIAL_PK.get(m.group(1).lower()) if m else None
    if pk and " returning " not in s.lower():
        s += f" RETURNING {pk}"
    else:
        pk = None
    return s, pk


class Cursor:
    def __init__(self, cur, pk: str | None):
        self._cur = cur
        self.lastrowid = None
        if pk:
            row = cur.fetchone()
            self.lastrowid = row[pk] if row else None

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    def fetchone(self):
        return self._cur.fetchone() if self._cur.description else None

    def fetchall(self):
        return self._cur.fetchall() if self._cur.description else []

    def __iter__(self):
        return iter(self.fetchall())


class Connection:
    def __init__(self, raw):
        self._raw = raw

    def execute(self, sql: str, params=()):
        sql2, pk = translate(sql)
        return Cursor(self._raw.execute(sql2, tuple(params)), pk)


# ------------------------------------------------------------------ pools (one per URL + schema)
_pools: dict = {}
_pools_lock = threading.Lock()
_ready: set = set()


def _key() -> tuple[str, str]:
    url = settings.database_url()
    if not url:
        raise DatabaseNotConfigured(
            "No database is configured. Set APP_DATABASE_URL to your Supabase connection string "
            "(see supabase/schema.sql and the deployment notes).")
    return url, settings.database_schema()


def _pool():
    from psycopg_pool import ConnectionPool
    key = _key()
    with _pools_lock:
        pool = _pools.get(key)
        if pool is None:
            url, schema = key

            def configure(conn):
                if schema != "public":
                    conn.execute(f'SET search_path TO "{schema}"')
                conn.commit()

            pool = ConnectionPool(url, min_size=1, max_size=settings.DB_POOL_MAX, configure=configure, open=True,
                                  kwargs={"row_factory": _row_factory, "prepare_threshold": None, "connect_timeout": 15})
            _pools[key] = pool
        return pool


def close_pools() -> None:
    with _pools_lock:
        pools = list(_pools.values())
        _pools.clear()
        _ready.clear()
    for p in pools:
        p.close()


@contextmanager
def conn():
    """One transaction: committed when the block ends normally, rolled back when it raises."""
    with _pool().connection() as raw:
        yield Connection(raw)


# ------------------------------------------------------------------ schema
def split_sql(script: str) -> list[str]:
    """Split a SQL script into statements (keeps $$ ... $$ function bodies whole; drops -- comments)."""
    script = re.sub(r"(?m)--.*$", "", script)
    out, buf, in_dollar = [], [], False
    for part in re.split(r"(\$\$)", script):
        if part == "$$":
            in_dollar = not in_dollar
            buf.append(part)
        elif in_dollar:
            buf.append(part)
        else:
            chunks = part.split(";")
            buf.append(chunks[0])
            for ch in chunks[1:]:
                out.append("".join(buf).strip())
                buf = [ch]
    out.append("".join(buf).strip())
    return [x for x in out if x]


def init() -> None:
    """Create any missing table from supabase/schema.sql (safe to repeat). Production normally has it already."""
    if not SCHEMA_FILE.exists():
        raise FileNotFoundError(f"Schema file not found: {SCHEMA_FILE}")
    statements = split_sql(SCHEMA_FILE.read_text(encoding="utf-8"))
    schema = settings.database_schema()
    with _pool().connection() as raw:
        if schema != "public":
            raw.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            raw.execute(f'SET search_path TO "{schema}"')
        raw.execute("SELECT pg_advisory_xact_lock(7002)")          # two starting processes cannot interleave
        for st in statements:
            raw.execute(st)
    _ready.add(_key())


def ensure_schema() -> None:
    """Cheap, once per process: make sure the tables exist (modules call this instead of creating tables)."""
    if _key() not in _ready:
        init()


def drop_schema(schema: str) -> None:
    """TEST helper: remove a throw-away schema and everything in it."""
    if schema in ("public", "", None):
        raise ValueError("Refusing to drop the public schema.")
    close_pools()
    import psycopg
    with psycopg.connect(settings.database_url(), autocommit=True) as c:
        c.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


# ---- users
def user_by_name(name: str):
    with conn() as c:
        return c.execute("SELECT * FROM users WHERE lower(username)=lower(?)", (name.strip(),)).fetchone()


def user_by_id(uid: int):
    with conn() as c:
        return c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def list_users():
    with conn() as c:
        return c.execute("SELECT id,username,full_name,role,active,created_at,last_login FROM users ORDER BY id").fetchall()


def create_user(username: str, full_name: str, role: str, password_hash: str) -> int:
    with conn() as c:
        cur = c.execute("INSERT INTO users(username,full_name,role,password_hash,created_at) VALUES(?,?,?,?,?)",
                        (username.strip(), full_name.strip(), role, password_hash, iso(now())))
        return int(cur.lastrowid)


def update_user(uid: int, **fields) -> None:
    allowed = {"full_name", "role", "active", "password_hash", "last_login"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    with conn() as c:
        c.execute(f"UPDATE users SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), uid))


def active_admin_count() -> int:
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]


# ---- sessions
def create_session(sid: str, uid: int) -> None:
    t = now()
    with conn() as c:
        c.execute("INSERT INTO sessions VALUES(?,?,?,?,?,0)",
                  (sid, uid, iso(t), iso(t), iso(t + timedelta(hours=settings.SESSION_MAX_HOURS))))


def get_session(sid: str):
    with conn() as c:
        return c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()


def touch_session(sid: str) -> None:
    with conn() as c:
        c.execute("UPDATE sessions SET last_seen=? WHERE id=?", (iso(now()), sid))


def revoke_session(sid: str) -> None:
    with conn() as c:
        c.execute("UPDATE sessions SET revoked=1 WHERE id=?", (sid,))


def revoke_user_sessions(uid: int, except_sid: str | None = None) -> None:
    with conn() as c:
        c.execute("UPDATE sessions SET revoked=1 WHERE user_id=? AND id<>?", (uid, except_sid or ""))


# ---- invoice ownership (a historical invoice with no row here has NO owner and is admin-only)
def owner_of(invoice_no: str) -> int | None:
    with conn() as c:
        r = c.execute("SELECT user_id FROM invoice_owners WHERE amazon_invoice_no=?", (invoice_no,)).fetchone()
        return r["user_id"] if r else None


def claim(invoice_no: str, uid: int) -> int:
    """Atomically take ownership if free; returns the owner's id (existing or new)."""
    with conn() as c:
        c.execute("INSERT OR IGNORE INTO invoice_owners VALUES(?,?,?)", (invoice_no, uid, iso(now())))
        return c.execute("SELECT user_id FROM invoice_owners WHERE amazon_invoice_no=?", (invoice_no,)).fetchone()[0]


def release(invoice_no: str, uid: int) -> None:
    """Give up a claim made by this user (cancelled upload). Never removes someone else's claim."""
    with conn() as c:
        c.execute("DELETE FROM invoice_owners WHERE amazon_invoice_no=? AND user_id=?", (invoice_no, uid))


def owners() -> dict[str, int]:
    with conn() as c:
        return {r["amazon_invoice_no"]: r["user_id"] for r in c.execute("SELECT * FROM invoice_owners")}


# ---- audit
def audit(user, action: str, detail: str = "") -> None:
    with conn() as c:
        c.execute("INSERT INTO audit(at,user_id,username,action,detail) VALUES(?,?,?,?,?)",
                  (iso(now()), user["id"] if user else None, user["username"] if user else None, action, detail))


def recent_audit(limit: int = 200):
    with conn() as c:
        return c.execute("SELECT at,username,action,detail FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


# ---- record documents (invoice history, register, numbering) live in app_documents
class _DocumentStore:
    def available(self) -> bool:
        return bool(settings.database_url())

    def get(self, name: str) -> str | None:
        ensure_schema()
        with conn() as c:
            r = c.execute("SELECT body FROM app_documents WHERE name=?", (name,)).fetchone()
        return r["body"] if r else None

    def put(self, name: str, text: str) -> None:
        ensure_schema()
        with conn() as c:
            c.execute("INSERT INTO app_documents(name, body, updated_at) VALUES(?,?,?) "
                      "ON CONFLICT (name) DO UPDATE SET body=EXCLUDED.body, updated_at=EXCLUDED.updated_at",
                      (name, text, iso(now())))


def _register_document_store() -> None:
    from src import safe_io
    safe_io.set_document_store(_DocumentStore())


_register_document_store()
