"""Shared write protection for the app's record files (Stage 0 safety).

RECORDS_LOCK – ONE process-wide re-entrant lock taken by every write to:
  * invoice history (output/reports/invoice_history.json)
  * invoice register + numbering (invoice_register.json, numbering.json)
  * stored original PDFs (input/invoices/)
  * finalization (check -> PDF -> DayBook -> register -> history), so it is one atomic step
The single-invoice workflow, Data Management and any future bulk worker all go through the same
functions, so they share this lock automatically. Slow read-only work (PDF text extraction, OCR)
is NOT done under the lock. The DayBook workbook additionally keeps its own cross-process file lock.

atomic_write_text – write to a unique temporary file in the same folder, then replace the target in
one step: a crash or power cut leaves either the old or the new file, never a half-written one.
"""
from __future__ import annotations

import functools
import os
import tempfile
import threading
import time
from pathlib import Path

RECORDS_LOCK = threading.RLock()


# ---- record documents (invoice history, register, numbering)
# In production these three JSON documents live in the database (table app_documents) so numbering and history survive a
# server move or a bad disk. The app registers a store at start-up (backend/api/db.py). Without a store, or when a caller
# passes an explicit file path (scripts, unit tests), the same JSON is kept in a file exactly as before.
_store = None


def set_document_store(store) -> None:
    """store needs: available() -> bool, get(name) -> str | None, put(name, text)."""
    global _store
    _store = store


def store_active() -> bool:
    return _store is not None and bool(_store.available())


def read_doc(name: str | None, path: Path) -> str | None:
    """JSON text of a record document, or None when it does not exist yet. name=None means 'this file only'."""
    if name and store_active():
        return _store.get(name)
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return None


def write_doc(name: str | None, path: Path, text: str) -> None:
    if name and store_active():
        _store.put(name, text)
    else:
        atomic_write_text(path, text)


def locked(fn):
    """Run the decorated function while holding RECORDS_LOCK."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with RECORDS_LOCK:
            return fn(*args, **kwargs)
    return wrapper


def write_new_file(path: Path, data: bytes) -> Path:
    """Create a NEW file with the given bytes. Raises FileExistsError instead of overwriting anything.
    The data is flushed to disk; a half-written file of our own is removed on failure."""
    path = Path(path)
    fh = open(path, "xb")
    try:
        with fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        path.unlink(missing_ok=True)              # only reached for the file this call created
        raise
    return path


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8", retries: int = 10) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(retries):               # Windows: a reader/antivirus may hold the file briefly
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == retries - 1:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
