"""SQLite store for users, sessions, invoice ownership and the audit trail."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from backend.api import settings


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


@contextmanager
def conn():
    c = sqlite3.connect(settings.db_path(), timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init() -> None:
    with conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL COLLATE NOCASE,
            full_name TEXT NOT NULL DEFAULT '', role TEXT NOT NULL CHECK(role IN ('admin','user')),
            password_hash TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, last_login TEXT);
        CREATE TABLE IF NOT EXISTS sessions(
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
            created_at TEXT NOT NULL, last_seen TEXT NOT NULL, expires_at TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS invoice_owners(
            amazon_invoice_no TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS audit(
            id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, user_id INTEGER, username TEXT,
            action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
        """)


# ---- users
def user_by_name(name: str):
    with conn() as c:
        return c.execute("SELECT * FROM users WHERE username=?", (name.strip(),)).fetchone()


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
