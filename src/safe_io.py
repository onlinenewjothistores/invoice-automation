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
