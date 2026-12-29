"""Bulk upload = a persistent QUEUE in front of the ONE existing invoice engine.

A batch holds up to BULK_MAX_FILES PDFs in a user-chosen order. Files are added one per request, checked
with the SAME rules as the single upload (filename format, cancelled invoices, real PDF, size, empty/corrupt),
and stored in their own folder.

Stage 3 adds the confidence score, the per-invoice "checked" step (the normal review + Confirm, stored in the
database) and ONE "Send all checked to DayBook" action that runs the existing Generate step per invoice in queue order.

Processing (stage 2) is sequential: ONE app-wide worker takes the lowest waiting position and hands each PDF to
`invoices.process_for_review` – the very function the single upload uses (extract -> map -> GST -> validate ->
keep original -> 'Pending review' history record -> ownership claim). This module contains NO extraction, GST,
PDF, voucher-numbering or DayBook logic. Every processed invoice is then reviewed, confirmed and generated
one by one through the normal review screen (Continue / resume); bulk never generates and never numbers.

Storage   <instance>/bulk/<batch_id>/<random>_<sanitized original name>   (never inside input/invoices/)
          new files only (exclusive create) – nothing is ever overwritten; files of removed items are kept.
Database  bulk_batches + bulk_items in Supabase (PostgreSQL), structure in supabase/schema.sql.
Statuses  batch_status: draft (no files) -> ready (>=1 file) -> queued (order locked)
          run_state:    idle -> running <-> paused -> done          (restart: running -> paused)
          item_status:  uploaded | removed
          process_status (uploaded items): waiting -> processing -> review | failed | skipped
Access    owner only for changes; admins may view every batch; others get 404 (same as a missing batch).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any
import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from decimal import Decimal

from pydantic import BaseModel

import config
from backend.api import db, drafts, settings
from backend.api.drafts import EditsIn
from backend.api.auth import current_user
from src import original_daybook
from src.filename_parser import FilenameError, IneligibleInvoiceError, parse_and_check
from src.field_mapper import suggest_invoice_no
from src.invoice_history import GENERATED, PARTIAL, InvoiceHistory
from src.validator import line_checks
from src.safe_io import RECORDS_LOCK, write_new_file
from src.upload_handler import UploadError, sanitize_filename, validate_and_inspect

logger = logging.getLogger("invoice_poc.bulk")
router = APIRouter(prefix="/api/bulk", tags=["bulk"])

BULK_MAX_FILES = 50
EDITABLE = ("draft", "ready")
_CHUNK = 1024 * 1024


# ------------------------------------------------------------------ schema / storage
def init_schema() -> None:
    """The tables come from supabase/schema.sql; this only makes sure they exist (once per process)."""
    db.ensure_schema()


def bulk_root() -> Path:
    return settings.instance_dir() / "bulk"


def _batch_dir(batch_id: str) -> Path:
    root = bulk_root().resolve()
    d = (root / batch_id).resolve()
    if d.parent != root:                                   # batch ids are server-made hex; never a path
        raise HTTPException(404, "Batch not found.")
    d.mkdir(parents=True, exist_ok=True)
    return d


# ------------------------------------------------------------------ helpers
def _tx(c: Any) -> None:
    """Start a write transaction now, so checks and changes happen as one step (count limit, positions)."""
    c.execute("BEGIN IMMEDIATE")


def _get_batch(c, batch_id: str, user, *, write: bool) -> dict:
    row = c.execute("SELECT * FROM bulk_batches WHERE batch_id=?", (batch_id,)).fetchone()
    if row is None or (row["owner_user_id"] != user["id"] and (write or user["role"] != "admin")):
        raise HTTPException(404, "Batch not found.")       # same answer for "missing" and "not yours"
    return row


def _require_editable(batch) -> None:
    if batch["batch_status"] not in EDITABLE:
        raise HTTPException(409, {"kind": "Batch locked",
                                  "message": "This batch is queued; its files and order can no longer be changed."})


def _items(c, batch_id: str, status: str = "uploaded") -> list[dict]:
    order = "queue_position" if status == "uploaded" else "updated_at, item_id"
    return c.execute(f"SELECT * FROM bulk_items WHERE batch_id=? AND item_status=? ORDER BY {order}",
                     (batch_id, status)).fetchall()


def _touch(c, batch_id: str) -> None:
    n = c.execute("SELECT COUNT(*) FROM bulk_items WHERE batch_id=? AND item_status='uploaded'", (batch_id,)).fetchone()[0]
    c.execute("UPDATE bulk_batches SET total_files=?, updated_at=?, "
              "batch_status=CASE WHEN batch_status='queued' THEN 'queued' WHEN ?>0 THEN 'ready' ELSE 'draft' END "
              "WHERE batch_id=?", (n, db.iso(db.now()), n, batch_id))


def _renumber(c, batch_id: str, item_ids: list[int]) -> None:
    """Give the listed (uploaded) items positions 1..n in this order. Two steps keep the unique index valid."""
    c.execute("UPDATE bulk_items SET queue_position = -queue_position WHERE batch_id=? AND item_status='uploaded'",
              (batch_id,))
    t = db.iso(db.now())
    for pos, iid in enumerate(item_ids, 1):
        c.execute("UPDATE bulk_items SET queue_position=?, updated_at=? WHERE item_id=? AND batch_id=?",
                  (pos, t, iid, batch_id))


def _item_view(r) -> dict:
    return {"item_id": r["item_id"], "position": r["queue_position"], "filename": r["original_filename"],
            "invoice_number": r["invoice_number"], "size": r["file_size"], "sha256": r["file_hash"],
            "status": r["item_status"], "error": r["error_message"],
            "process_status": r["process_status"], "message": r["process_message"],
            "invoice_key": r["invoice_key"], "processed_at": r["processed_at"],
            "confidence": r["confidence"], "confidence_level": r["confidence_level"],
            "checked": bool(r["check_payload"]), "send_status": r["send_status"],
            "send_message": r["send_message"], "output_no": r["output_no"],
            "created_at": r["created_at"], "updated_at": r["updated_at"]}


def _progress(c, batch_id: str) -> dict:
    counts = {"waiting": 0, "processing": 0, "review": 0, "failed": 0, "skipped": 0}
    for r in c.execute("SELECT process_status s, COUNT(*) n FROM bulk_items WHERE batch_id=? AND item_status='uploaded' "
                       "GROUP BY process_status", (batch_id,)):
        counts[r["s"]] = r["n"]
    cur = c.execute("SELECT original_filename, queue_position FROM bulk_items WHERE batch_id=? AND item_status='uploaded' "
                    "AND process_status='processing'", (batch_id,)).fetchone()
    total = sum(counts.values())
    return {**counts, "total": total, "finished": total - counts["waiting"] - counts["processing"],
            "current": ({"position": cur["queue_position"], "filename": cur["original_filename"]} if cur else None)}


def _summary(c, batch_id: str, b) -> dict:
    """What is left to do in a batch. A batch is COMPLETED when something was added and nothing is left to read,
    check, send or retry (skipped files do not count: they can never be posted)."""
    r = c.execute(
        "SELECT COUNT(*) FILTER (WHERE send_status='added') added,"
        " COUNT(*) FILTER (WHERE process_status='review' AND check_payload='' AND send_status<>'added') to_check,"
        " COUNT(*) FILTER (WHERE process_status='review' AND check_payload<>'' AND send_status<>'added') checked,"
        " COUNT(*) FILTER (WHERE send_status='failed') send_failed,"
        " COUNT(*) FILTER (WHERE process_status='skipped') skipped,"
        " COUNT(*) FILTER (WHERE process_status='failed') failed,"
        " COUNT(*) FILTER (WHERE process_status IN ('waiting','processing')) unread "
        "FROM bulk_items WHERE batch_id=? AND item_status='uploaded'", (batch_id,)).fetchone()
    s = {k: int(r[k] or 0) for k in ("added", "to_check", "checked", "send_failed", "skipped", "failed", "unread")}
    s["completed"] = (s["added"] > 0 and not (s["to_check"] or s["checked"] or s["failed"] or s["unread"])
                      and b["send_state"] != "running")
    return s


def _batch_view(c, b, *, detail: bool, names: dict | None = None) -> dict:
    out = {k: b[k] for k in ("batch_id", "batch_status", "total_files", "created_at", "updated_at",
                             "started_at", "completed_at")}
    out["owner_user_id"] = b["owner_user_id"]
    if names is not None:
        out["owner"] = names.get(b["owner_user_id"])
    out["max_files"] = BULK_MAX_FILES
    out["editable"] = b["batch_status"] in EDITABLE
    out["run_state"] = b["run_state"]
    out["send_state"] = b["send_state"]
    out["progress"] = _progress(c, b["batch_id"])
    out["summary"] = _summary(c, b["batch_id"], b)
    out["completed"] = out["summary"]["completed"]
    if detail:
        out["items"] = [_item_view(r) for r in _items(c, b["batch_id"])]
        out["removed_items"] = [_item_view(r) for r in _items(c, b["batch_id"], "removed")]
    return out


async def _read_limited(file: UploadFile) -> bytes:
    """Read the upload, refusing more than MAX_UPLOAD_MB without buffering an unlimited body."""
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    buf = bytearray()
    while chunk := await file.read(_CHUNK):
        buf += chunk
        if len(buf) > limit:
            raise HTTPException(413, {"kind": "File too large", "message": f"File is larger than {config.MAX_UPLOAD_MB} MB."})
    return bytes(buf)


# ------------------------------------------------------------------ endpoints
@router.post("/batches", status_code=201)
def create_batch(user=Depends(current_user)):
    init_schema()
    bid, t = uuid.uuid4().hex, db.iso(db.now())
    with db.conn() as c:
        c.execute("INSERT INTO bulk_batches(batch_id, owner_user_id, created_at, updated_at) VALUES(?,?,?,?)",
                  (bid, user["id"], t, t))
        b = _get_batch(c, bid, user, write=True)
        view = _batch_view(c, b, detail=True)
    db.audit(user, "bulk_create", bid)
    return view


@router.get("/batches")
def list_batches(all: bool = False, user=Depends(current_user)):
    """Your batches, newest first. Admins may pass ?all=true to see every user's batches."""
    init_schema()
    everyone = all and user["role"] == "admin"
    with db.conn() as c:
        rows = c.execute("SELECT * FROM bulk_batches" + ("" if everyone else " WHERE owner_user_id=?") +
                         " ORDER BY created_at DESC, batch_id", () if everyone else (user["id"],)).fetchall()
        names = {u["id"]: u["username"] for u in db.list_users()} if user["role"] == "admin" else None
        items = [_batch_view(c, b, detail=False, names=names) for b in rows]
    return {"items": items, "count": len(items)}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str, user=Depends(current_user)):
    init_schema()
    with db.conn() as c:
        b = _get_batch(c, batch_id, user, write=False)
        names = {u["id"]: u["username"] for u in db.list_users()} if user["role"] == "admin" else None
        return _batch_view(c, b, detail=True, names=names)


@router.post("/batches/{batch_id}/items", status_code=201)
async def add_item(batch_id: str, file: UploadFile = File(...), user=Depends(current_user)):
    """Add ONE PDF to the end of the queue. Invalid files are refused with the exact reason (nothing stored)."""
    init_schema()
    with db.conn() as c:                                   # cheap checks first: ownership, lock, room left
        b = _get_batch(c, batch_id, user, write=True)
        _require_editable(b)
        if b["total_files"] >= BULK_MAX_FILES:
            raise HTTPException(409, {"kind": "Batch full", "message": f"A batch can hold at most {BULK_MAX_FILES} PDFs."})
    data = await _read_limited(file)
    raw_name = file.filename or ""
    try:
        safe = sanitize_filename(raw_name)                 # strips any path, unsafe characters
        fn = parse_and_check(safe)                         # Amazon filename format + cancelled/unsupported
        validate_and_inspect(safe, data)                   # .pdf, empty, size, real/unencrypted PDF, pages
    except (FilenameError, IneligibleInvoiceError, UploadError) as exc:
        kind = ("Invalid filename" if isinstance(exc, FilenameError) else
                "Unsupported invoice" if isinstance(exc, IneligibleInvoiceError) else "Invalid PDF")
        raise HTTPException(422, {"kind": kind, "message": str(exc), "filename": Path(raw_name).name}) from exc
    digest = hashlib.sha256(data).hexdigest()

    with RECORDS_LOCK:                                     # Stage 0 lock: one file write at a time
        path = _batch_dir(batch_id) / f"{uuid.uuid4().hex[:12]}_{safe}"
        write_new_file(path, data)                         # exclusive create: never overwrites anything
    try:
        with db.conn() as c:
            _tx(c)
            b = _get_batch(c, batch_id, user, write=True)  # re-check inside the transaction
            _require_editable(b)
            live = _items(c, batch_id)
            if len(live) >= BULK_MAX_FILES:
                raise HTTPException(409, {"kind": "Batch full", "message": f"A batch can hold at most {BULK_MAX_FILES} PDFs."})
            dup = next((r for r in live if r["file_hash"] == digest), None)
            if dup is not None:
                raise HTTPException(409, {"kind": "Duplicate file",
                                          "message": f"This exact file is already in the batch at position "
                                                     f"{dup['queue_position']} ({dup['original_filename']}).",
                                          "duplicate_of": dup["item_id"]})
            t = db.iso(db.now())
            cur = c.execute(
                "INSERT INTO bulk_items(batch_id, original_filename, stored_file_path, file_size, file_hash,"
                " invoice_number, queue_position, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (batch_id, safe, str(path), len(data), digest, fn.invoice_number, len(live) + 1, t, t))
            _touch(c, batch_id)
            row = c.execute("SELECT * FROM bulk_items WHERE item_id=?", (cur.lastrowid,)).fetchone()
            view = _item_view(row)
    except BaseException:
        path.unlink(missing_ok=True)                       # the DB change rolled back: remove OUR new file too
        raise
    db.audit(user, "bulk_add", f"{batch_id}: {safe}")
    logger.info("Bulk add: batch %s position %s (%d bytes)", batch_id[:8], view["position"], len(data))
    return view


@router.delete("/batches/{batch_id}/items/{item_id}")
def remove_item(batch_id: str, item_id: int, user=Depends(current_user)):
    """Take a file out of the queue before processing. The row is kept as 'removed' and the stored file is
    kept on disk (nothing is deleted); the remaining files close the gap (1..n)."""
    init_schema()
    with db.conn() as c:
        _tx(c)
        b = _get_batch(c, batch_id, user, write=True)
        _require_editable(b)
        it = c.execute("SELECT * FROM bulk_items WHERE item_id=? AND batch_id=? AND item_status='uploaded'",
                       (item_id, batch_id)).fetchone()
        if it is None:
            raise HTTPException(404, "File not found in this batch.")
        rest = [r["item_id"] for r in _items(c, batch_id) if r["item_id"] != item_id]
        c.execute("UPDATE bulk_items SET item_status='removed', queue_position=NULL, updated_at=? WHERE item_id=?",
                  (db.iso(db.now()), item_id))
        _renumber(c, batch_id, rest)
        _touch(c, batch_id)
        view = _batch_view(c, c.execute("SELECT * FROM bulk_batches WHERE batch_id=?", (batch_id,)).fetchone(), detail=True)
    db.audit(user, "bulk_remove", f"{batch_id}: {it['original_filename']}")
    return view


class OrderIn(BaseModel):
    item_ids: list[int]


@router.put("/batches/{batch_id}/order")
def reorder(batch_id: str, body: OrderIn, user=Depends(current_user)):
    """Save a new order. item_ids must list every file in the queue exactly once (first = position 1)."""
    init_schema()
    with db.conn() as c:
        _tx(c)
        b = _get_batch(c, batch_id, user, write=True)
        _require_editable(b)
        current = [r["item_id"] for r in _items(c, batch_id)]
        if len(body.item_ids) != len(set(body.item_ids)) or sorted(body.item_ids) != sorted(current):
            raise HTTPException(422, {"kind": "Invalid order",
                                      "message": "The new order must list every file in this batch exactly once."})
        _renumber(c, batch_id, body.item_ids)
        _touch(c, batch_id)
        view = _batch_view(c, c.execute("SELECT * FROM bulk_batches WHERE batch_id=?", (batch_id,)).fetchone(), detail=True)
    db.audit(user, "bulk_reorder", batch_id)
    return view


@router.post("/batches/{batch_id}/queue")
def queue_batch(batch_id: str, user=Depends(current_user)):
    """Lock the batch: files and order are frozen. Nothing is read until the batch is started."""
    init_schema()
    with db.conn() as c:
        _tx(c)
        b = _get_batch(c, batch_id, user, write=True)
        _require_editable(b)
        if not _items(c, batch_id):
            raise HTTPException(409, {"kind": "Empty batch", "message": "Add at least one PDF before queuing."})
        c.execute("UPDATE bulk_batches SET batch_status='queued', updated_at=? WHERE batch_id=?",
                  (db.iso(db.now()), batch_id))
        view = _batch_view(c, c.execute("SELECT * FROM bulk_batches WHERE batch_id=?", (batch_id,)).fetchone(), detail=True)
    db.audit(user, "bulk_queue", batch_id)
    return view


@router.delete("/batches/{batch_id}")
def delete_batch(batch_id: str, user=Depends(current_user)):
    """Delete an unstarted batch that has no files left in its queue. Stored files (of removed items) stay on disk."""
    init_schema()
    with db.conn() as c:
        _tx(c)
        b = _get_batch(c, batch_id, user, write=True)
        _require_editable(b)
        if _items(c, batch_id):
            raise HTTPException(409, {"kind": "Batch not empty",
                                      "message": "Remove the files from the batch first; only an empty batch can be deleted."})
        c.execute("DELETE FROM bulk_batches WHERE batch_id=?", (batch_id,))   # removed-item rows cascade
    db.audit(user, "bulk_delete", batch_id)
    return {"ok": True}


# ------------------------------------------------------------------ processing control (start / pause / resume)
def _set_run_state(batch_id: str, user, allowed_from: tuple[str, ...], to: str, action: str, hint: str) -> dict:
    init_schema()
    with db.conn() as c:
        _tx(c)
        b = _get_batch(c, batch_id, user, write=True)
        if b["batch_status"] != "queued":
            raise HTTPException(409, {"kind": "Not queued", "message": "Lock the queue first (Start does this for you)."})
        if b["run_state"] not in allowed_from:
            raise HTTPException(409, {"kind": "Wrong state", "message": f"This batch is {b['run_state']}; {hint}"})
        t = db.iso(db.now())
        c.execute("UPDATE bulk_batches SET run_state=?, updated_at=?, started_at=COALESCE(started_at, ?) WHERE batch_id=?",
                  (to, t, t, batch_id))
        view = _batch_view(c, c.execute("SELECT * FROM bulk_batches WHERE batch_id=?", (batch_id,)).fetchone(), detail=True)
    db.audit(user, action, batch_id)
    if to == "running":
        ensure_worker()
        _wake.set()
    return view


@router.post("/batches/{batch_id}/start")
def start_batch(batch_id: str, user=Depends(current_user)):
    """Begin reading the queued PDFs one at a time, in queue order (also locks the queue if it is not locked yet)."""
    init_schema()
    with db.conn() as c:
        _tx(c)
        b = _get_batch(c, batch_id, user, write=True)
        if b["batch_status"] in EDITABLE:
            if not _items(c, batch_id):
                raise HTTPException(409, {"kind": "Empty batch", "message": "Add at least one PDF before starting."})
            c.execute("UPDATE bulk_batches SET batch_status='queued', updated_at=? WHERE batch_id=?",
                      (db.iso(db.now()), batch_id))
    return _set_run_state(batch_id, user, ("idle",), "running", "bulk_start",
                          "use Resume for a paused batch.")


@router.post("/batches/{batch_id}/pause")
def pause_batch(batch_id: str, user=Depends(current_user)):
    """Stop taking new files. The file being read right now is finished first."""
    return _set_run_state(batch_id, user, ("running",), "paused", "bulk_pause", "only a running batch can be paused.")


@router.post("/batches/{batch_id}/resume")
def resume_batch(batch_id: str, user=Depends(current_user)):
    return _set_run_state(batch_id, user, ("paused",), "running", "bulk_resume", "only a paused batch can be resumed.")


@router.post("/batches/{batch_id}/retry-failed")
def retry_failed(batch_id: str, user=Depends(current_user)):
    """Put the failed files back in the queue (same order) and run them again. Skipped files stay skipped."""
    init_schema()
    with db.conn() as c:
        _tx(c)
        b = _get_batch(c, batch_id, user, write=True)
        if b["batch_status"] != "queued" or b["run_state"] not in ("paused", "done"):
            raise HTTPException(409, {"kind": "Wrong state", "message": "Failed files can be retried once the batch is paused or finished."})
        n = c.execute("UPDATE bulk_items SET process_status='waiting', process_message='', processed_at=NULL, updated_at=? "
                      "WHERE batch_id=? AND item_status='uploaded' AND process_status='failed'",
                      (db.iso(db.now()), batch_id)).rowcount
        if n == 0:
            raise HTTPException(409, {"kind": "Nothing to retry", "message": "No file in this batch has failed."})
        c.execute("UPDATE bulk_batches SET run_state='paused', completed_at=NULL, updated_at=? WHERE batch_id=?",
                  (db.iso(db.now()), batch_id))
    db.audit(user, "bulk_retry", f"{batch_id}: {n} file(s)")
    return _set_run_state(batch_id, user, ("paused",), "running", "bulk_resume", "")


# ------------------------------------------------------------------ the worker (one file at a time, app-wide)
_wake = threading.Event()
_process_lock = threading.Lock()          # never two PDFs at once, whoever asks (worker thread or a test calling drain())
_worker: threading.Thread | None = None
_worker_guard = threading.Lock()
IDLE_POLL_SECONDS = 2.0


def recover_after_restart() -> None:
    """A restart interrupts whatever was being read: that file goes back to 'waiting' (re-reading is safe: one
    history record per invoice number, no GST number involved) and running batches become 'paused' for the user
    to resume. Finished files are kept exactly as they were."""
    init_schema()
    with db.conn() as c:
        t = db.iso(db.now())
        c.execute("UPDATE bulk_items SET process_status='waiting', updated_at=? WHERE process_status='processing'", (t,))
        c.execute("UPDATE bulk_batches SET run_state='paused', updated_at=? WHERE run_state='running'", (t,))


def ensure_worker() -> None:
    """Start the single background worker (idempotent). APP_BULK_WORKER=0 disables the thread (tests call drain())."""
    global _worker
    if os.environ.get("APP_BULK_WORKER", "1") == "0":
        return
    with _worker_guard:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_loop, name="bulk-worker", daemon=True)
            _worker.start()


def _loop() -> None:
    while True:
        try:
            worked = os.environ.get("APP_BULK_WORKER", "1") != "0" and process_next()
        except Exception:                                   # the worker must never die
            logger.exception("Bulk worker error")
            worked = False
        if not worked:
            _wake.wait(IDLE_POLL_SECONDS)
            _wake.clear()


def drain(limit: int = 1000) -> int:
    """Process waiting files synchronously until nothing is left (used by tests and maintenance)."""
    n = 0
    while n < limit and process_next():
        n += 1
    return n


def _claim_next(c: Any) -> dict | None:
    _tx(c)
    row = c.execute(
        "SELECT i.*, b.owner_user_id FROM bulk_items i JOIN bulk_batches b ON b.batch_id = i.batch_id "
        "WHERE b.run_state='running' AND i.item_status='uploaded' AND i.process_status='waiting' "
        "ORDER BY b.started_at, b.batch_id, i.queue_position LIMIT 1").fetchone()
    if row:
        c.execute("UPDATE bulk_items SET process_status='processing', process_message='', updated_at=? WHERE item_id=?",
                  (db.iso(db.now()), row["item_id"]))
    return row


def confidence_score(res) -> tuple[int, str, str]:
    """0-100 score from the checks the engine already ran (validation issues, per-line reconciliation, OCR).
    It is a guide for where to look first; every invoice is still checked and confirmed by a person."""
    issues = res.issues
    errors = sum(i.severity == "error" for i in issues)
    warns = len(issues) - errors
    bad_lines = sum(not c.ok for _, c in line_checks(res.invoice))
    score = 100 - 30 * errors - 5 * warns - 15 * bad_lines
    notes = [f"{n} {what}" for n, what in ((errors, "error(s)"), (warns, "warning(s)"), (bad_lines, "line check(s) failed")) if n]
    if res.ocr is not None:
        score = min(score, 60)
        notes.append("read by OCR")
    score = max(0, min(100, score))
    return score, ("high" if score >= 90 else "medium" if score >= 70 else "low"), ", ".join(notes) or "all checks passed"


def _finish(item_id: int, status: str, message: str, invoice_key: str = "", conf: tuple | None = None) -> None:
    with db.conn() as c:
        _tx(c)
        t = db.iso(db.now())
        c.execute("UPDATE bulk_items SET process_status=?, process_message=?, invoice_key=?, processed_at=?, updated_at=?, "
                  "confidence=?, confidence_level=? WHERE item_id=?",
                  (status, message[:500], invoice_key, t, t, conf[0] if conf else None, conf[1] if conf else "", item_id))
        bid = c.execute("SELECT batch_id FROM bulk_items WHERE item_id=?", (item_id,)).fetchone()["batch_id"]
        left = c.execute("SELECT COUNT(*) FROM bulk_items WHERE batch_id=? AND item_status='uploaded' "
                         "AND process_status IN ('waiting','processing')", (bid,)).fetchone()[0]
        if left == 0:                                       # a paused batch stays paused; only a running one completes
            c.execute("UPDATE bulk_batches SET run_state='done', completed_at=?, updated_at=? "
                      "WHERE batch_id=? AND run_state='running'", (t, t, bid))


def process_next() -> bool:
    """Read ONE waiting file (lowest queue position of the oldest running batch). Returns False when nothing waits."""
    init_schema()
    with _process_lock:
        with db.conn() as c:
            item = _claim_next(c)
        if item is None:
            return False
        status, message, key, conf = "failed", "Unexpected error.", "", None
        try:
            status, message, key, conf = _read_item(item)
        except Exception:
            logger.exception("Bulk item crashed (batch %s, item %s)", item["batch_id"][:8], item["item_id"])
        _finish(item["item_id"], status, message, key, conf)
        return True


def _read_item(item: dict) -> tuple[str, str, str, tuple | None]:
    """Returns (process_status, message, invoice_key, confidence). All reading is delegated to the single-upload engine."""
    from backend.api import invoices                       # late import: invoices never imports bulk
    owner = db.user_by_id(item["owner_user_id"])
    if owner is None or not owner["active"]:
        return "failed", "The batch owner's account is not active.", "", None
    number = item["invoice_number"]
    with db.conn() as c:
        earlier = c.execute("SELECT queue_position FROM bulk_items WHERE batch_id=? AND item_status='uploaded' "
                            "AND invoice_number=? AND queue_position<? AND process_status='review' "
                            "ORDER BY queue_position LIMIT 1", (item["batch_id"], number, item["queue_position"])).fetchone()
    if earlier:
        return "skipped", f"Duplicate in this batch (same invoice as position {earlier['queue_position']}).", "", None
    rec = InvoiceHistory().get(number)
    if rec and rec.get("status") == GENERATED:
        return "skipped", f"Already generated as {rec.get('output_invoice_no') or 'a GST invoice'}.", "", None
    if rec and rec.get("status") == PARTIAL:
        return "skipped", "Already generated but the DayBook row is missing – finish it from the invoice list.", "", None
    path = Path(item["stored_file_path"])
    try:
        data = path.read_bytes()
    except OSError:
        return "failed", "The stored file could not be read.", "", None
    if hashlib.sha256(data).hexdigest() != item["file_hash"]:
        return "failed", "The stored file changed after it was added.", "", None
    try:
        prep = invoices.process_for_review(owner, item["original_filename"], data)
    except HTTPException as exc:
        d = exc.detail
        msg = d.get("message") if isinstance(d, dict) else str(d)
        return "failed", msg or "Could not read this invoice.", "", None
    inv_no = prep.res.invoice.invoice_number
    if prep.blocked:
        try:
            vch = original_daybook.find_original(inv_no)
            msg = original_daybook.duplicate_message(inv_no, vch) if vch else "Already billed in the original DayBook."
        except Exception:
            msg = "Already billed in the original DayBook."
        return "skipped", msg, "", None
    conf = confidence_score(prep.res)
    note = f"Confidence {conf[0]}% – {conf[2]}."
    db.audit(owner, "bulk_read", f"{item['batch_id'][:8]}: {inv_no}")
    return "review", note, inv_no, conf


# ------------------------------------------------------------------ check one by one, then send all to the DayBook
class CheckedIn(BaseModel):
    draft_id: str


@router.post("/batches/{batch_id}/items/{item_id}/checked")
def mark_checked(batch_id: str, item_id: int, body: CheckedIn, user=Depends(current_user)):
    """Called after the person reviewed the invoice in the normal review screen and pressed Confirm. The confirmed
    values are kept in the database (a restart or the 2-hour draft expiry cannot lose them). Nothing is generated."""
    init_schema()
    d = drafts.get(body.draft_id, user["id"])
    with db.conn() as c:
        _tx(c)
        _get_batch(c, batch_id, user, write=True)
        it = c.execute("SELECT * FROM bulk_items WHERE item_id=? AND batch_id=? AND item_status='uploaded'", (item_id, batch_id)).fetchone()
        if it is None:
            raise HTTPException(404, "File not found in this batch.")
        if it["process_status"] != "review" or it["send_status"] == "added":
            raise HTTPException(409, "This file is not waiting for review.")
        if d.confirmed_invoice is None or not d.confirmed_payload:
            raise HTTPException(409, "Confirm the invoice first.")
        if d.result.invoice.invoice_number != it["invoice_key"]:
            raise HTTPException(409, "This review belongs to a different invoice.")
        if d.result.ocr is not None:
            raise HTTPException(422, {"kind": "Scanned PDF", "message": "Scanned (OCR) invoices cannot be sent in bulk. Use a text PDF."})
        t = db.iso(db.now())
        c.execute("UPDATE bulk_items SET check_payload=?, checked_at=?, send_status='', send_message='', updated_at=? WHERE item_id=?",
                  (json.dumps(d.confirmed_payload), t, t, item_id))
        view = _batch_view(c, c.execute("SELECT * FROM bulk_batches WHERE batch_id=?", (batch_id,)).fetchone(), detail=True)
    db.audit(user, "bulk_checked", f"{batch_id[:8]}: {it['invoice_key']}")
    return view


def _sendable(c, batch_id: str) -> list[dict]:
    return c.execute("SELECT * FROM bulk_items WHERE batch_id=? AND item_status='uploaded' AND process_status='review' "
                     "AND check_payload<>'' AND send_status IN ('','failed') ORDER BY queue_position", (batch_id,)).fetchall()


@router.get("/batches/{batch_id}/items/{item_id}/preview")
def preview_invoice(batch_id: str, item_id: int, user=Depends(current_user)):
    """The tax invoice (GST PDF) exactly as it would be generated, shown BEFORE sending. Read-only: the PDF is built in
    memory from the stored original + the person's checked values (or the extracted values if not checked yet).
    Nothing is saved, no voucher number is reserved, no history/register/DayBook row is written."""
    from types import SimpleNamespace
    from fastapi.responses import Response
    from src import pdf_generator
    from src.excel_generator import default_particulars
    from src.field_mapper import build_document
    from src.invoice_processor import apply_output_rules, issued_number, next_invoice_serial
    from src.models import OutputMeta
    from src.pdf_extractor import extract_invoice
    init_schema()
    with db.conn() as c:
        b = _get_batch(c, batch_id, user, write=False)
        item = c.execute("SELECT * FROM bulk_items WHERE item_id=? AND batch_id=? AND item_status='uploaded'", (item_id, batch_id)).fetchone()
    if item is None:
        raise HTTPException(404, "Item not found.")
    if item["process_status"] not in ("review", "skipped"):
        raise HTTPException(409, "Only invoices that were read successfully (or skipped as already billed) can be previewed.")
    try:
        data = Path(item["stored_file_path"]).read_bytes()
    except OSError:
        raise HTTPException(409, "The stored file could not be read.")
    try:
        inv = extract_invoice(data)
        apply_output_rules(inv)
        if item["check_payload"]:
            inv, meta = drafts.apply_edits(SimpleNamespace(result=SimpleNamespace(original=inv)), EditsIn(**json.loads(item["check_payload"])))
        else:
            meta = OutputMeta("", inv.invoice_date, "", default_particulars(inv))
        issued = issued_number(inv.invoice_number)
        if not issued and item["process_status"] == "skipped":          # already billed before: show the number it was billed under
            try:
                issued = original_daybook.find_original(inv.invoice_number) or None
            except Exception:
                issued = None
        meta.invoice_no = issued or suggest_invoice_no(next_invoice_serial(), meta.invoice_date or inv.invoice_date)
        pdf = pdf_generator.render(build_document(inv, meta))
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("preview failed for %s: %s", item["original_filename"], exc)
        raise HTTPException(422, {"kind": "Preview not available", "message": f"The invoice could not be previewed: {exc}"}) from exc
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="Preview_{Path(item["original_filename"]).stem}.pdf"',
        "Cache-Control": "no-store"})


@router.get("/batches/{batch_id}/send-preview")
def send_preview(batch_id: str, user=Depends(current_user)):
    """What 'Send all' would add: checked invoices in queue order with the voucher numbers they would get."""
    from src.invoice_processor import issued_number, next_invoice_serial
    init_schema()
    with db.conn() as c:
        _get_batch(c, batch_id, user, write=True)
        rows = _sendable(c, batch_id)
        waiting = c.execute("SELECT COUNT(*) FROM bulk_items WHERE batch_id=? AND item_status='uploaded' AND process_status='review' "
                            "AND check_payload='' ", (batch_id,)).fetchone()[0]
    serial, total, out = next_invoice_serial() or 0, Decimal("0"), []
    hist = InvoiceHistory()
    for r in rows:
        issued = issued_number(r["invoice_key"])
        if issued:
            no = issued
        else:
            no, serial = f"{config.OUTPUT_INVOICE_PREFIX}/{serial}", serial + 1
        rec = hist.get(r["invoice_key"]) or {}
        try:
            total += Decimal(rec.get("amount") or "0")
        except Exception:
            pass
        out.append({"item_id": r["item_id"], "position": r["queue_position"], "invoice_key": r["invoice_key"], "voucher": no,
                    "amount": rec.get("amount", ""),
                    "customer": rec.get("customer", "")})
    return {"count": len(out), "total": f"{total:,.2f}", "items": out, "not_checked": waiting}


@router.get("/batches/{batch_id}/daybook-export")
def export_added(batch_id: str, user=Depends(current_user)):
    """Download a COPY of the DayBook that holds ONLY the rows this batch added (same layout, total recomputed).
    The real DayBook is only read, never changed."""
    import io
    from openpyxl import load_workbook
    from fastapi.responses import Response
    from src import excel_generator as xg
    init_schema()
    with db.conn() as c:
        _get_batch(c, batch_id, user, write=False)
        added = c.execute("SELECT invoice_key, output_no FROM bulk_items WHERE batch_id=? AND item_status='uploaded' "
                          "AND send_status='added'", (batch_id,)).fetchall()
    if not added:
        raise HTTPException(409, {"kind": "Nothing added", "message": "No invoice from this batch has been added to the DayBook yet."})
    vouchers = {r["output_no"] for r in added if r["output_no"]}
    with RECORDS_LOCK:                                      # a stable read: no generate runs while we copy
        wb = load_workbook(xg.ensure_master())
    ws = wb[config.REGISTER_SHEET]
    _, first, total = xg._layout(ws)
    drop = [r for r in range(first, total) if ws.cell(r, 2).value and str(ws.cell(r, 4).value or "") not in vouchers]
    for m in [str(m) for m in ws.merged_cells.ranges if m.min_row == total]:
        ws.unmerge_cells(m)
    for r in sorted(drop, reverse=True):
        ws.delete_rows(r)
    new_total = total - len(drop)
    ws.merge_cells(start_row=new_total, start_column=1, end_row=new_total, end_column=4)
    ws.cell(new_total, 5).value = float(sum((Decimal(str(ws.cell(r, 5).value or 0)) for r in range(first, new_total)), Decimal("0")))
    buf = io.BytesIO()
    wb.save(buf)
    db.audit(user, "bulk_export", f"{batch_id[:8]}: {len(added)} invoice(s)")
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="Batch_DayBook_{batch_id[:16]}.xlsx"'})


_send_guard = threading.Lock()


@router.post("/batches/{batch_id}/send-all", status_code=202)
def send_all(batch_id: str, user=Depends(current_user)):
    """Send every CHECKED invoice to the DayBook. Runs in the background, one invoice at a time in queue order, each
    through the existing Generate step. A failure never stops the others; failed ones can be sent again."""
    init_schema()
    with db.conn() as c:
        _tx(c)
        b = _get_batch(c, batch_id, user, write=True)
        if b["send_state"] == "running":
            raise HTTPException(409, {"kind": "Already sending", "message": "This batch is already being sent to the DayBook."})
        if not _sendable(c, batch_id):
            raise HTTPException(409, {"kind": "Nothing to send", "message": "Check and confirm at least one invoice first."})
        c.execute("UPDATE bulk_batches SET send_state='running', updated_at=? WHERE batch_id=?", (db.iso(db.now()), batch_id))
    db.audit(user, "bulk_send_all", batch_id)
    if os.environ.get("APP_BULK_WORKER", "1") == "0":
        run_send(batch_id)                                   # tests: synchronous
    else:
        threading.Thread(target=run_send, args=(batch_id,), name="bulk-send", daemon=True).start()
    with db.conn() as c:
        return _batch_view(c, c.execute("SELECT * FROM bulk_batches WHERE batch_id=?", (batch_id,)).fetchone(), detail=True)


def run_send(batch_id: str) -> None:
    with _send_guard:                                        # one send at a time, app-wide
        try:
            with db.conn() as c:
                b = c.execute("SELECT owner_user_id FROM bulk_batches WHERE batch_id=?", (batch_id,)).fetchone()
                rows = _sendable(c, batch_id)
            owner = db.user_by_id(b["owner_user_id"]) if b else None
            for r in rows:
                status, msg, no = "failed", "Unexpected error.", ""
                try:
                    status, msg, no = _send_item(owner, r)
                except Exception:
                    logger.exception("Bulk send crashed (item %s)", r["item_id"])
                with db.conn() as c:
                    c.execute("UPDATE bulk_items SET send_status=?, send_message=?, output_no=?, updated_at=? WHERE item_id=?",
                              (status, msg[:500], no, db.iso(db.now()), r["item_id"]))
        finally:
            with db.conn() as c:
                c.execute("UPDATE bulk_batches SET send_state='done', updated_at=? WHERE batch_id=?", (db.iso(db.now()), batch_id))


def _send_item(owner, r: dict) -> tuple[str, str, str]:
    """Rebuild the confirmed invoice from the stored original PDF + the person's confirmed values, give it the next
    voucher number, re-run the normal readiness checks, then call the single-invoice Generate step."""
    from backend.api import invoices
    from src.invoice_processor import check_ready, issued_number, next_invoice_serial
    from src.invoice_register import InvoiceRegister
    if owner is None or not owner["active"]:
        return "failed", "The batch owner's account is not active.", ""
    try:
        data = Path(r["stored_file_path"]).read_bytes()
    except OSError:
        return "failed", "The stored file could not be read.", ""
    try:
        prep = invoices.process_for_review(owner, r["original_filename"], data)
        if prep.blocked:
            return "failed", "Already billed in the original DayBook.", ""
        if prep.res.ocr is not None:
            return "failed", "Scanned PDFs cannot be sent in bulk.", ""
        d = drafts.create(owner["id"], r["original_filename"], data, prep.res)
        try:
            inv, meta = drafts.apply_edits(d, EditsIn(**json.loads(r["check_payload"])))
            issued = issued_number(inv.invoice_number)
            meta.invoice_no = issued or suggest_invoice_no(next_invoice_serial(), meta.invoice_date or inv.invoice_date)
            errors = [i for i in check_ready(inv, meta, d.result.filename, InvoiceRegister()) if i.severity == "error"]
            if errors:
                return "failed", errors[0].message, ""
            d.confirmed_sig, d.confirmed_invoice, d.confirmed_meta = drafts.signature(inv, meta), inv.clone(), meta
            res = invoices.finalize_draft(owner, d)
            if res["status"] == "completed":
                return "added", f"Added to the DayBook as {res['invoice_no']}.", res["invoice_no"]
            return "failed", res.get("error") or res.get("message") or "Not saved.", res.get("invoice_no") or ""
        finally:
            drafts._drafts.pop(d.id, None)
    except HTTPException as exc:
        det = exc.detail
        return "failed", (det.get("message") if isinstance(det, dict) else str(det)) or "Could not add this invoice.", ""
