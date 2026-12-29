"""Automatic application-data deletion (Admin -> Settings -> Data Management).

Independent of invoice processing: this module never calculates, extracts or generates anything. It only
removes stored data that is older than the retention period, and only inside approved data directories.

Safety model
* Disabled by default. Enabling needs an explicit confirmation; the FIRST deletion needs a second one.
* Opening a page never deletes anything: every GET is read-only; only the scheduler deletes.
* Every target is re-checked just before deletion: it must be a regular file (no symlink / junction) inside an
  approved directory, with an approved file type, and outside every protected path (source code, virtualenv,
  templates, configuration, the instance folder holding users and this module's own audit log).
* One job at a time: a slot claim (once per day) plus a lease in the database, safe across processes and restarts.
* Rewrites (DayBook, JSON registers, active log) are atomic (temp file + os.replace); a crash leaves either the
  old or the new file, never a half-written one. A run left "running" by a crash is marked "interrupted".
* Every event goes to an append-only, hash-chained audit table (UPDATE / DELETE are blocked by triggers).
* GST invoice numbers are never reused: the invoice-register entry holding the highest issued number is kept.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import socket
import stat
import sys
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable

import config
from src.safe_io import locked
from backend.api import db, settings

logger = logging.getLogger("invoice_poc.retention")

RETENTION_CHOICES = (1, 7, 30)
ENABLE_PHRASE = "DELETE DATA"
CONFIRM_PHRASE = "DELETE ALL DATA"
LEASE_MINUTES = 30
POLL_SECONDS = 60

CATEGORIES: list[tuple[str, str, str]] = [
    ("uploads", "Uploaded Amazon supplier invoice PDFs", "input/invoices"),
    ("gst_pdfs", "Generated GST invoice PDFs", "output/gst_pdf"),
    ("daybook", "DayBook records, DayBook backups and other generated Excel files", "output/excel"),
    ("history", "Invoice history, invoice register and database records", "output/reports + app database"),
    ("drafts", "Review drafts and temporary files", "in-memory drafts + *.tmp / stale lock files"),
    ("logs", "Processing logs and cache", "logs"),
]
PRESERVED = [
    "Application source code (src, backend, source, web, tests) and installed dependencies (.venv, node_modules)",
    "Configuration: config.py, requirements, the original DayBook template and the reference invoice",
    "User accounts, sign-in key and these Data Management settings (instance folder)",
    "The protected deletion audit log",
    "GST invoice numbering: the numbering record and the register entry holding the last issued number, "
    "so a number is never issued twice",
    "Folder structure (.gitkeep files and the empty DayBook layout)",
]
_STATE_LABELS = {"disabled": "Disabled", "awaiting_confirmation": "Waiting for final confirmation", "active": "Active"}
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_LOG_TS = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
_LOG_NAME = re.compile(r"^[\w.-]+\.log(\.\d+)?$")
_KEEP_NAMES = {".gitkeep", "numbering.json"}


class RetentionError(Exception):
    pass


class SafetyError(RetentionError):
    """A target or directory failed the approved-directory checks. Nothing is deleted."""


def _now() -> datetime:
    return datetime.now().astimezone()


# ---------------------------------------------------------------- storage (Supabase; structure in supabase/schema.sql)
def init_schema() -> None:
    db.ensure_schema()


def get_settings() -> dict:
    init_schema()
    with db.conn() as c:
        r = dict(c.execute("SELECT * FROM retention_settings WHERE id=1").fetchone())
    r["enabled"], r["first_run_confirmed"] = bool(r["enabled"]), bool(r["first_run_confirmed"])
    return r


def _set(c, **fields) -> None:
    fields["updated_at"] = _now().isoformat(timespec="seconds")
    c.execute(f"UPDATE retention_settings SET {', '.join(k + '=?' for k in fields)} WHERE id=1", tuple(fields.values()))


def state(s: dict) -> str:
    if not s["enabled"]:
        return "disabled"
    return "active" if s["first_run_confirmed"] else "awaiting_confirmation"


# ---------------------------------------------------------------- protected audit log
def _hash(prev: str, at: str, actor: str, event: str, detail: str) -> str:
    return hashlib.sha256("|".join((prev, at, actor, event, detail)).encode()).hexdigest()


def audit(actor: str, event: str, **detail) -> None:
    init_schema()
    at, d = _now().isoformat(timespec="seconds"), json.dumps(detail, sort_keys=True, default=str)
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        last = c.execute("SELECT hash FROM retention_audit ORDER BY id DESC LIMIT 1").fetchone()
        prev = last["hash"] if last else "0" * 64
        c.execute("INSERT INTO retention_audit(at,actor,event,detail,prev_hash,hash) VALUES(?,?,?,?,?,?)",
                  (at, actor, event, d, prev, _hash(prev, at, actor, event, d)))
    logger.info("Data retention: %s by %s", event, actor)


def audit_events(limit: int = 100) -> list[dict]:
    init_schema()
    with db.conn() as c:
        rows = c.execute("SELECT id,at,actor,event,detail FROM retention_audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) | {"detail": json.loads(r["detail"])} for r in rows]


def verify_audit_chain() -> bool:
    init_schema()
    prev = "0" * 64
    with db.conn() as c:
        for r in c.execute("SELECT * FROM retention_audit ORDER BY id"):
            if r["prev_hash"] != prev or r["hash"] != _hash(prev, r["at"], r["actor"], r["event"], r["detail"]):
                return False
            prev = r["hash"]
    return True


# ---------------------------------------------------------------- settings changes (admin actions)
def _validate(retention_days: int, run_time: str) -> None:
    if retention_days not in RETENTION_CHOICES:
        raise RetentionError(f"Retention period must be one of {', '.join(map(str, RETENTION_CHOICES))} days.")
    if not _TIME_RE.match(run_time or ""):
        raise RetentionError("Daily deletion time must be HH:MM (24-hour).")


def _slot(day: date, run_time: str, tz) -> datetime:
    h, m = map(int, run_time.split(":"))
    return datetime.combine(day, time(h, m), tzinfo=tz)


def _first_slot_marker(run_time: str, now: datetime) -> str | None:
    """When today's time has already passed, mark today as done so the first run is the NEXT future slot
    (confirming at 15:00 for a 02:00 schedule must not delete immediately)."""
    return now.date().isoformat() if now >= _slot(now.date(), run_time, now.tzinfo) else None


def enable(actor: str, retention_days: int, run_time: str, *, acknowledged: bool, confirm_text: str,
           now: datetime | None = None) -> dict:
    _validate(retention_days, run_time)
    if not acknowledged or (confirm_text or "").strip() != ENABLE_PHRASE:
        raise RetentionError(f'Tick the acknowledgement and type "{ENABLE_PHRASE}" to enable automatic deletion.')
    now = now or _now()
    init_schema()
    with db.conn() as c:
        _set(c, enabled=1, retention_days=retention_days, run_time=run_time, enabled_at=now.isoformat(timespec="seconds"),
             enabled_by=actor, first_run_confirmed=0, confirmed_at=None, confirmed_by=None)
    audit(actor, "enabled", retention_days=retention_days, run_time=run_time)
    return get_settings()


def confirm_first_run(actor: str, *, acknowledged: bool, confirm_text: str, now: datetime | None = None) -> dict:
    s = get_settings()
    if not s["enabled"]:
        raise RetentionError("Automatic deletion is disabled.")
    if s["first_run_confirmed"]:
        return s
    if not acknowledged or (confirm_text or "").strip() != CONFIRM_PHRASE:
        raise RetentionError(f'Tick the acknowledgement and type "{CONFIRM_PHRASE}" to confirm the first deletion.')
    now = now or _now()
    with db.conn() as c:
        _set(c, first_run_confirmed=1, confirmed_at=now.isoformat(timespec="seconds"), confirmed_by=actor,
             last_slot=_first_slot_marker(s["run_time"], now))
    audit(actor, "first_deletion_confirmed", retention_days=s["retention_days"], run_time=s["run_time"])
    return get_settings()


def disable(actor: str) -> dict:
    """Stops all scheduled deletion immediately (a running job stops before its next category).
    Data already deleted is not restored. Re-enabling needs both confirmations again."""
    init_schema()
    with db.conn() as c:
        _set(c, enabled=0, first_run_confirmed=0, confirmed_at=None, confirmed_by=None)
    audit(actor, "disabled")
    return get_settings()


def update_schedule(actor: str, retention_days: int, run_time: str, now: datetime | None = None) -> dict:
    """Change the retention period / time. Shortening the period while enabled deletes MORE data,
    so it sends the feature back to 'waiting for final confirmation'."""
    _validate(retention_days, run_time)
    s, now = get_settings(), now or _now()
    fields: dict = {"retention_days": retention_days, "run_time": run_time}
    reconfirm = s["enabled"] and s["first_run_confirmed"] and retention_days < s["retention_days"]
    if reconfirm:
        fields.update(first_run_confirmed=0, confirmed_at=None, confirmed_by=None)
    elif s["enabled"] and s["first_run_confirmed"] and run_time != s["run_time"]:
        fields["last_slot"] = _first_slot_marker(run_time, now) or s["last_slot"]
    with db.conn() as c:
        _set(c, **fields)
    audit(actor, "schedule_changed", retention_days=retention_days, run_time=run_time,
          reconfirmation_required=bool(reconfirm))
    return get_settings()


def next_run(s: dict, now: datetime | None = None) -> datetime | None:
    if state(s) != "active":
        return None
    now = now or _now()
    today = _slot(now.date(), s["run_time"], now.tzinfo)
    if s["last_slot"] == now.date().isoformat():
        return _slot(now.date() + timedelta(days=1), s["run_time"], now.tzinfo)
    return today                       # a past slot not yet run today (e.g. after a restart) runs at the next check


def is_due(s: dict, now: datetime) -> bool:
    return (state(s) == "active" and s["last_slot"] != now.date().isoformat()
            and now >= _slot(now.date(), s["run_time"], now.tzinfo))


# ---------------------------------------------------------------- approved-directory checks
def protected_paths() -> list[Path]:
    b = config.BASE_DIR
    paths = [b / n for n in ("src", "backend", "frontend", "source", "web", "deploy", "ui", "tests", "templates", ".venv", ".streamlit", ".git",
                             "config.py", "app.py", "requirements.txt", "pytest.ini", "README.md")]
    paths += [config.TEMPLATE_DIR, config.EXCEL_TEMPLATE_PATH, config.REFERENCE_DIR, settings.instance_dir(),
              config.BASE_DIR / ".env", Path(sys.prefix), Path(sys.executable).parent, Path(__file__).parent]
    return [p.resolve() for p in paths]


def check_root(root: Path) -> Path:
    """An approved data directory must not be a drive root, the home folder or the project folder, and must
    neither contain nor sit inside any protected path."""
    r = Path(root).resolve()
    if r == Path(r.anchor) or r == Path.home().resolve() or r == config.BASE_DIR.resolve():
        raise SafetyError(f"Refusing to clean '{root}': not a dedicated data folder.")
    for p in protected_paths():
        if r == p or r in p.parents or p in r.parents:
            raise SafetyError(f"Refusing to clean '{root}': it overlaps a protected application path.")
    return r


def _is_link(p: Path) -> bool:
    try:
        st = os.lstat(p)
    except OSError:
        return True
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)   # 0x400 = reparse point


def check_target(path: Path, root: Path, allowed: Callable[[Path], bool]) -> Path:
    """Re-validated immediately before every deletion or rewrite."""
    r = check_root(root)
    if _is_link(path) or not Path(path).is_file():
        raise SafetyError(f"Refusing '{Path(path).name}': not a regular file.")
    rp = Path(path).resolve()
    if r not in rp.parents:
        raise SafetyError(f"Refusing '{rp.name}': outside the approved folder.")
    if rp.name in _KEEP_NAMES or not allowed(rp):
        raise SafetyError(f"Refusing '{rp.name}': file type not approved for deletion.")
    for p in protected_paths():
        if rp == p or p in rp.parents:
            raise SafetyError(f"Refusing '{rp.name}': protected application file.")
    return rp


def _walk(root: Path, recursive: bool = True):
    if not Path(root).is_dir() or _is_link(root):
        return
    with os.scandir(root) as it:
        for e in it:
            p = Path(e.path)
            if _is_link(p):
                continue                                   # never follow links / junctions
            if e.is_dir(follow_symlinks=False):
                if recursive:
                    yield from _walk(p, True)
            elif e.is_file(follow_symlinks=False):
                yield p


def _pdf(p: Path) -> bool:
    return p.suffix.lower() == ".pdf"


def _xlsx(p: Path) -> bool:
    return p.suffix.lower() == ".xlsx" and not p.name.startswith("~$")


def _json(p: Path) -> bool:
    return p.suffix.lower() == ".json"


def _temp(p: Path) -> bool:
    return p.suffix.lower() == ".tmp" or p.name.startswith(".tmp_") or p.suffix.lower() == ".lock"


def _rotated_log(p: Path) -> bool:
    return bool(_LOG_NAME.match(p.name)) and p.name != "app.log"


# ---------------------------------------------------------------- planning (read-only) and execution
@dataclass
class Action:
    kind: str                        # file | json_records | daybook_rows | db_rows | log_trim | drafts
    category: str
    root: Path | None = None
    path: Path | None = None
    allowed: Callable[[Path], bool] | None = None
    keys: list = field(default_factory=list)
    size: int = 0
    records: int = 0
    table: str = ""
    where: str = ""
    params: tuple = ()


@dataclass
class Category:
    key: str
    label: str
    location: str
    actions: list[Action] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def files(self) -> int:
        return sum(a.kind == "file" for a in self.actions)

    @property
    def records(self) -> int:
        return sum(a.records for a in self.actions if a.kind != "file")

    @property
    def bytes(self) -> int:
        return sum(a.size for a in self.actions if a.kind == "file")


def _old_files(cat: str, root: Path, allowed, cutoff: datetime, recursive=True, skip: set[Path] = frozenset()) -> list[Action]:
    check_root(root)
    out, ts = [], cutoff.timestamp()
    for p in _walk(root, recursive):
        if p.name in _KEEP_NAMES or not allowed(p) or p.resolve() in skip:
            continue
        st = os.lstat(p)
        if st.st_mtime < ts:
            out.append(Action("file", cat, root=root, path=p, allowed=allowed, size=st.st_size))
    return out


def _parse_ts(v) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return d if d.tzinfo else d.astimezone()        # app timestamps are naive local time


def _load_json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _doc_name(p: Path) -> str | None:
    """History and register are database documents (app_documents) in production; None = a plain file."""
    from src import safe_io
    if not safe_io.store_active():
        return None
    return {Path(config.HISTORY_PATH).resolve(): "invoice_history",
            Path(config.INVOICE_REGISTER_PATH).resolve(): "invoice_register"}.get(Path(p).resolve())


def _load_records(p: Path) -> dict:
    from src import safe_io
    name = _doc_name(p)
    if name is None:
        return _load_json(p)
    try:
        d = json.loads(safe_io.read_doc(name, p) or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _history_age(rec: dict) -> datetime | None:
    return _parse_ts(rec.get("updated_at") or rec.get("generated_at") or rec.get("created_at"))


def _serial(no: str) -> int | None:
    m = re.fullmatch(rf"{re.escape(config.OUTPUT_INVOICE_PREFIX)}/(\d+)/\d{{2}}-\d{{2}}", no or "")
    return int(m.group(1)) if m else None


def _numbering_anchor(reg: dict) -> str | None:
    best = max(((s, k) for k, v in reg.items() if (s := _serial(v.get("output_invoice_no", ""))) is not None), default=None)
    return best[1] if best else None


def _require_inside(path: Path, root: Path) -> None:
    if check_root(root) not in Path(path).resolve().parents:
        raise SafetyError(f"Refusing '{Path(path).name}': outside the approved folder.")


def _daybook_ages(history: dict, register: dict) -> dict[str, datetime]:
    ages = {}
    for k, rec in register.items():
        if t := _parse_ts(rec.get("generated_at")):
            ages[k.upper()] = t
    for k, rec in history.items():
        if t := _history_age(rec):
            ages[k.upper()] = max(t, ages.get(k.upper(), t))
    return ages


def plan(cutoff: datetime) -> list[Category]:
    """Read-only: what a run with this cutoff WOULD delete. Used by the preview and by the run itself."""
    from src import excel_generator
    cats = {k: Category(k, label, loc) for k, label, loc in CATEGORIES}
    history, register = _load_records(config.HISTORY_PATH), _load_records(config.INVOICE_REGISTER_PATH)

    def guard(key, fn):
        try:
            cats[key].actions += fn()
        except SafetyError as exc:
            cats[key].errors.append(str(exc))
        except Exception as exc:                         # planning must never crash the page
            cats[key].errors.append(f"{type(exc).__name__}: {exc}")

    guard("uploads", lambda: _old_files("uploads", config.INPUT_DIR, _pdf, cutoff))
    guard("gst_pdfs", lambda: _old_files("gst_pdfs", config.GST_PDF_DIR, _pdf, cutoff))

    def daybook():
        acts, master = [], Path(config.MASTER_WORKBOOK_PATH)
        if master.exists():
            _require_inside(master, config.EXCEL_OUTPUT_DIR)
            ages = _daybook_ages(history, register)
            info = excel_generator.read_register(master)
            old = []
            for e in info.entries:
                key = excel_generator.invoice_key(e.particulars)
                t = ages.get(key.upper()) or (datetime.combine(e.date, time.max).astimezone() if e.date else None)
                if t is not None and t < cutoff:
                    old.append(key)
            if old:
                acts.append(Action("daybook_rows", "daybook", root=config.EXCEL_OUTPUT_DIR, path=master, keys=old, records=len(old)))
        acts += _old_files("daybook", config.EXCEL_BACKUP_DIR, _xlsx, cutoff)
        acts += _old_files("daybook", config.EXCEL_OUTPUT_DIR, _xlsx, cutoff, recursive=False, skip={master.resolve()})
        return acts
    guard("daybook", daybook)

    def records():
        acts, old_history = [], set()
        for path, data, age, keep in ((config.HISTORY_PATH, history, _history_age, None),
                                      (config.INVOICE_REGISTER_PATH, register, lambda r: _parse_ts(r.get("generated_at")),
                                       _numbering_anchor(register))):
            if _doc_name(path) is None and not Path(path).exists():
                continue
            _require_inside(path, config.REPORTS_DIR)
            old = [k for k, r in data.items() if k != keep and (t := age(r)) is not None and t < cutoff]
            if old:
                acts.append(Action("json_records", "history", root=config.REPORTS_DIR, path=Path(path), keys=old, records=len(old)))
            if data is history:
                old_history = set(old)
        kept_history = sorted(set(history) - old_history)     # an invoice still in history keeps its owner
        skip ={Path(config.HISTORY_PATH).resolve(), Path(config.INVOICE_REGISTER_PATH).resolve()}
        acts += _old_files("history", config.REPORTS_DIR, _json, cutoff, skip=skip)
        utc = cutoff.astimezone(timezone.utc).isoformat(timespec="seconds")
        owners_where = "created_at < ?" + (f" AND amazon_invoice_no NOT IN ({','.join('?' * len(kept_history))})"
                                           if kept_history else "")
        old_batch = ("batch_id IN (SELECT batch_id FROM bulk_batches WHERE created_at < ? "
                     "AND COALESCE(run_state,'') != 'running' AND COALESCE(send_state,'') != 'running')")
        with db.conn() as c:
            have = {r[0] for r in c.execute("SELECT table_name FROM information_schema.tables "
                                            "WHERE table_schema = current_schema()")}
            for table, where, params in (("invoice_owners", owners_where, (utc, *kept_history)),
                                         ("bulk_items", old_batch, (utc,)),      # items before their batch
                                         ("bulk_batches", "created_at < ? AND COALESCE(run_state,'') != 'running' "
                                          "AND COALESCE(send_state,'') != 'running'", (utc,)),
                                         ("audit", "at < ?", (utc,)), ("sessions", "expires_at < ?", (utc,))):
                if table not in have:
                    continue
                n = c.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", params).fetchone()[0]
                if n:
                    acts.append(Action("db_rows", "history", table=table, where=where, params=params, records=n))
        return acts
    guard("history", records)

    def drafts():
        from backend.api import drafts as d
        naive = cutoff.astimezone().replace(tzinfo=None)
        ids = [k for k, v in list(d._drafts.items()) if v.created < naive]
        acts = [Action("drafts", "drafts", keys=ids, records=len(ids))] if ids else []
        for root in _data_roots():
            acts += _old_files("drafts", root, _temp, cutoff)
        return acts
    guard("drafts", drafts)

    def logs():
        acts = _old_files("logs", config.LOG_DIR, _rotated_log, cutoff, recursive=False)
        active = Path(config.LOG_DIR) / "app.log"
        if active.exists():
            n = _count_old_log_lines(active, cutoff)
            if n:
                acts.append(Action("log_trim", "logs", root=config.LOG_DIR, path=active, records=n))
        return acts
    guard("logs", logs)
    return list(cats.values())


def _data_roots() -> list[Path]:
    roots = []
    for r in (config.INPUT_DIR, config.GST_PDF_DIR, config.EXCEL_OUTPUT_DIR, config.REPORTS_DIR, config.LOG_DIR):
        r = Path(r)
        if r.is_dir() and not any(r.resolve() == x.resolve() or x.resolve() in r.resolve().parents for x in roots):
            roots.append(r)
    return roots


def _split_log(lines: list[str], cutoff: datetime) -> int:
    """Number of leading lines older than the cutoff (continuation lines follow their entry)."""
    naive, drop = cutoff.astimezone().replace(tzinfo=None), 0
    for i, ln in enumerate(lines):
        m = _LOG_TS.match(ln)
        if m:
            if datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") >= naive:
                return i
        drop = i + 1
    return drop


def _count_old_log_lines(p: Path, cutoff: datetime) -> int:
    with open(p, encoding="utf-8", errors="replace") as fh:
        return _split_log(fh.readlines(), cutoff)


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(f".tmp_retention_{os.getpid()}_{path.name}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@locked     # shares the record lock with uploads/finalization (re-read + write cannot interleave)
def _apply(a: Action, cutoff: datetime) -> tuple[int, int, int]:
    """-> (files, records, bytes). Raises on failure; the caller records it and continues."""
    if a.kind == "file":
        p = check_target(a.path, a.root, a.allowed)
        size = p.stat().st_size
        p.unlink()
        return 1, 0, size
    if a.kind == "json_records" and _doc_name(a.path):
        from src import safe_io
        name, rp = _doc_name(a.path), Path(a.path).resolve()
        text = safe_io.read_doc(name, a.path) or "{}"             # re-read just before writing
        data = json.loads(text)
        age = _history_age if rp == Path(config.HISTORY_PATH).resolve() else (lambda r: _parse_ts(r.get("generated_at")))
        keep = _numbering_anchor(data) if rp == Path(config.INVOICE_REGISTER_PATH).resolve() else None
        gone = [k for k in a.keys if k in data and k != keep and (t := age(data[k])) is not None and t < cutoff]
        for k in gone:
            del data[k]
        new = json.dumps(data, indent=2)
        if gone:
            safe_io.write_doc(name, a.path, new)
        return 0, len(gone), max(0, len(text) - len(new))
    if a.kind == "json_records":
        p = check_target(a.path, a.root, _json)
        before = p.stat().st_size
        data = _load_json(p)                                   # re-read just before writing
        age = _history_age if p == Path(config.HISTORY_PATH).resolve() else (lambda r: _parse_ts(r.get("generated_at")))
        keep = _numbering_anchor(data) if p == Path(config.INVOICE_REGISTER_PATH).resolve() else None
        gone = [k for k in a.keys if k in data and k != keep and (t := age(data[k])) is not None and t < cutoff]
        for k in gone:
            del data[k]
        if gone:
            _atomic_write_text(p, json.dumps(data, indent=2))
        return 0, len(gone), max(0, before - p.stat().st_size)
    if a.kind == "daybook_rows":
        return 0, *_delete_daybook_rows(a)
    if a.kind == "db_rows":
        with db.conn() as c:
            n = c.execute(f"DELETE FROM {a.table} WHERE {a.where}", a.params).rowcount
        return 0, n, 0
    if a.kind == "drafts":
        from backend.api import drafts as d
        n = 0
        with d._lock:
            for k in a.keys:
                n += d._drafts.pop(k, None) is not None
        return 0, n, 0
    if a.kind == "log_trim":
        p = check_target(a.path, a.root, lambda x: x.name == "app.log")
        before = p.stat().st_size
        with open(p, "r+", encoding="utf-8", errors="replace", newline="") as fh:   # handler keeps the file open
            lines = fh.readlines()
            drop = _split_log(lines, cutoff)
            fh.seek(0)
            fh.writelines(lines[drop:])
            fh.truncate()
        return 0, drop, max(0, before - p.stat().st_size)
    raise RetentionError(f"Unknown action {a.kind}")


def _delete_daybook_rows(a: Action) -> tuple[int, int]:
    from openpyxl import load_workbook
    from src import excel_generator as xg
    p = check_target(a.path, a.root, _xlsx)
    with xg._write_lock(p):                                  # never races an invoice being appended
        if xg.is_locked(p):
            raise xg.WorkbookLockedError(f"{p.name} is open in another program (Excel?). Close it; the next run retries.")
        before = p.stat().st_size
        wb = load_workbook(p)
        try:
            ws = xg._sheet(wb)
            _, first, total = xg._layout(ws)
            keys = {k.upper() for k in a.keys}
            entry_rows = [r for r in range(first, total) if str(ws.cell(r, 2).value or "").strip()]
            rows = [r for r in entry_rows if xg.invoice_key(ws.cell(r, 2).value).upper() in keys]
            if not rows:
                return 0, 0
            if len(rows) == len(entry_rows):
                wb.close()
                xg._strip_entries(p)                         # empty register, layout and style row kept
                return len(rows), max(0, before - p.stat().st_size)
            merged = [str(m) for m in ws.merged_cells.ranges if m.min_row == total]
            for m in merged:
                ws.unmerge_cells(m)
            height = ws.row_dimensions[total].height
            for r in sorted(rows, reverse=True):
                ws.delete_rows(r)
            total -= len(rows)
            for _ in merged:
                ws.merge_cells(start_row=total, start_column=1, end_row=total, end_column=4)
            if height:
                ws.row_dimensions[total].height = height
            ws.cell(total, 5).value = f"=SUM(E{first}:E{total - 1})"
            wb.calculation.fullCalcOnLoad = True
            xg._atomic_save(wb, p)
        finally:
            wb.close()
        return len(rows), max(0, before - p.stat().st_size)


def preview(retention_days: int, now: datetime | None = None) -> dict:
    if retention_days not in RETENTION_CHOICES:
        raise RetentionError("Unsupported retention period.")
    now = now or _now()
    cutoff = now - timedelta(days=retention_days)
    cats = plan(cutoff)
    return {"retention_days": retention_days, "cutoff": cutoff.isoformat(timespec="seconds"),
            "categories": [{"key": c.key, "label": c.label, "location": c.location, "files": c.files,
                            "records": c.records, "bytes": c.bytes, "errors": c.errors} for c in cats],
            "totals": {"files": sum(c.files for c in cats), "records": sum(c.records for c in cats),
                       "bytes": sum(c.bytes for c in cats)},
            "preserved": PRESERVED}


# ---------------------------------------------------------------- one job at a time
_OWNER = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
_local = threading.Lock()


def _acquire_lease(now: datetime) -> bool:
    with db.conn() as c:
        cur = c.execute("UPDATE retention_settings SET lock_owner=?, lock_until=? WHERE id=1 AND "
                        "(lock_until IS NULL OR lock_until < ?)",
                        (_OWNER, (now + timedelta(minutes=LEASE_MINUTES)).isoformat(timespec="seconds"),
                         now.isoformat(timespec="seconds")))
        return cur.rowcount == 1


def _renew_lease() -> None:
    with db.conn() as c:
        c.execute("UPDATE retention_settings SET lock_until=? WHERE id=1 AND lock_owner=?",
                  ((_now() + timedelta(minutes=LEASE_MINUTES)).isoformat(timespec="seconds"), _OWNER))


def _release_lease() -> None:
    with db.conn() as c:
        c.execute("UPDATE retention_settings SET lock_owner=NULL, lock_until=NULL WHERE id=1 AND lock_owner=?", (_OWNER,))


@contextmanager
def _job(now: datetime):
    if not _local.acquire(blocking=False):
        raise RetentionError("A cleanup job is already running.")
    try:
        if not _acquire_lease(now):
            raise RetentionError("A cleanup job is already running.")
        try:
            yield
        finally:
            _release_lease()
    finally:
        _local.release()


def run_cleanup(trigger: str = "schedule", actor: str = "scheduler", now: datetime | None = None) -> dict:
    """Execute a deletion run. Only the scheduler calls this; there is no API endpoint for it."""
    init_schema()
    now = now or _now()
    s = get_settings()
    if state(s) != "active":
        raise RetentionError("Automatic deletion is not enabled and confirmed.")
    cutoff = now - timedelta(days=s["retention_days"])
    with _job(now):
        with db.conn() as c:
            run_id = c.execute("INSERT INTO retention_runs(started_at,status,trigger,retention_days,cutoff) VALUES(?,?,?,?,?)",
                               (now.isoformat(timespec="seconds"), "running", trigger, s["retention_days"],
                                cutoff.isoformat(timespec="seconds"))).lastrowid
        audit(actor, "run_started", run_id=run_id, retention_days=s["retention_days"], cutoff=cutoff.isoformat(timespec="seconds"))
        files = records = size = 0
        details: dict = {}
        status, failures = "success", 0
        try:
            for cat in plan(cutoff):
                if not get_settings()["enabled"]:
                    status = "aborted"
                    details["_aborted"] = "Disabled by an administrator during the run."
                    break
                d = {"label": cat.label, "files": 0, "records": 0, "bytes": 0, "errors": list(cat.errors)}
                for a in cat.actions:
                    try:
                        f, r, b = _apply(a, cutoff)
                        d["files"] += f
                        d["records"] += r
                        d["bytes"] += b
                    except Exception as exc:                # report, never stop the whole run
                        name = a.path.name if a.path else a.table or a.kind
                        d["errors"].append(f"{name}: {exc}")
                failures += len(d["errors"])
                files, records, size = files + d["files"], records + d["records"], size + d["bytes"]
                details[cat.key] = d
                _renew_lease()
        except Exception as exc:
            status = "failed"
            details["_error"] = f"{type(exc).__name__}: {exc}"
            logger.exception("Data retention run failed")
        if status == "success" and failures:
            status = "partial"
        with db.conn() as c:
            c.execute("UPDATE retention_runs SET finished_at=?, status=?, files_deleted=?, records_deleted=?, "
                      "bytes_recovered=?, details=? WHERE id=?",
                      (_now().isoformat(timespec="seconds"), status, files, records, size, json.dumps(details), run_id))
        audit(actor, "run_finished", run_id=run_id, status=status, files=files, records=records, bytes=size,
              failures=failures)
    return get_run(run_id)


def _run_dict(r) -> dict:
    return dict(r) | {"details": json.loads(r["details"] or "{}")}


def get_run(run_id: int) -> dict:
    with db.conn() as c:
        return _run_dict(c.execute("SELECT * FROM retention_runs WHERE id=?", (run_id,)).fetchone())


def runs(limit: int = 20) -> list[dict]:
    init_schema()
    with db.conn() as c:
        return [_run_dict(r) for r in c.execute("SELECT * FROM retention_runs ORDER BY id DESC LIMIT ?", (limit,))]


def totals() -> dict:
    init_schema()
    with db.conn() as c:
        r = c.execute("SELECT COUNT(*) n, COALESCE(SUM(files_deleted),0) f, COALESCE(SUM(records_deleted),0) rec, "
                      "COALESCE(SUM(bytes_recovered),0) b FROM retention_runs WHERE status<>'running'").fetchone()
    return {"runs": r["n"], "files": r["f"], "records": r["rec"], "bytes": r["b"]}


def recover(now: datetime | None = None) -> int:
    """At start-up: a run still marked 'running' whose lease has expired (or whose process is gone) was
    interrupted. Mark it so the Admin sees it; deletion is idempotent, so the next run finishes the job."""
    init_schema()
    now = now or _now()
    s = get_settings()
    lease_live = s["lock_until"] and s["lock_until"] >= now.isoformat(timespec="seconds") and s["lock_owner"] != _OWNER
    if lease_live:
        return 0                                       # another live process is running it
    with db.conn() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM retention_runs WHERE status='running'")]
        for i in ids:
            c.execute("UPDATE retention_runs SET status='interrupted', finished_at=? WHERE id=?",
                      (now.isoformat(timespec="seconds"), i))
        c.execute("UPDATE retention_settings SET lock_owner=NULL, lock_until=NULL WHERE id=1")
    for i in ids:
        audit("system", "run_interrupted", run_id=i)
    return len(ids)


# ---------------------------------------------------------------- scheduler (backend thread, browser-independent)
def tick(now: datetime | None = None) -> dict | None:
    """One scheduler check. Claims today's slot atomically (exactly one process wins), then runs."""
    now = now or _now()
    s = get_settings()
    if not is_due(s, now):
        return None
    today = now.date().isoformat()
    with db.conn() as c:
        claimed = c.execute("UPDATE retention_settings SET last_slot=? WHERE id=1 AND enabled=1 AND first_run_confirmed=1 "
                            "AND (last_slot IS NULL OR last_slot<>?)", (today, today)).rowcount == 1
    if not claimed:
        return None
    try:
        return run_cleanup("schedule", "scheduler", now)
    except RetentionError as exc:
        logger.warning("Scheduled data retention skipped: %s", exc)
        return None


class Scheduler:
    def __init__(self, poll_seconds: int = POLL_SECONDS):
        self.poll = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        recover()
        self._thread = threading.Thread(target=self._loop, name="data-retention", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(self.poll):
            try:
                tick()
            except Exception:
                logger.exception("Data retention scheduler check failed")

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)


def overview(now: datetime | None = None) -> dict:
    now = now or _now()
    s = get_settings()
    nr = next_run(s, now)
    rs = runs(10)
    last = next((r for r in rs if r["status"] != "running"), None)
    return {"settings": {"enabled": s["enabled"], "retention_days": s["retention_days"], "run_time": s["run_time"],
                         "enabled_at": s["enabled_at"], "enabled_by": s["enabled_by"],
                         "first_run_confirmed": s["first_run_confirmed"], "confirmed_at": s["confirmed_at"],
                         "confirmed_by": s["confirmed_by"]},
            "state": state(s), "state_label": _STATE_LABELS[state(s)],
            "next_run": nr.isoformat(timespec="minutes") if nr else None,
            "running": any(r["status"] == "running" for r in rs),
            "last_run": last, "runs": rs, "totals": totals(), "audit_intact": verify_audit_chain(),
            "choices": list(RETENTION_CHOICES), "enable_phrase": ENABLE_PHRASE, "confirm_phrase": CONFIRM_PHRASE,
            "categories": [{"key": k, "label": label, "location": loc} for k, label, loc in CATEGORIES],
            "preserved": PRESERVED, "timezone": now.tzname()}
