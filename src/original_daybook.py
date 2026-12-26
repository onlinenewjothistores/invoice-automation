"""Read-only duplicate lookup in the ORIGINAL accounting DayBook (config.EXCEL_TEMPLATE_PATH,
normally templates/DayBook.xlsx).

The app's own DayBook starts empty (config.MASTER_START_EMPTY), so invoices billed before the app
existed live only in the original workbook. Every invoice is checked against it before generation.

Strictly read-only: the workbook is only opened for reading and is never saved, moved or changed.
If it is missing or unreadable the check FAILS CLOSED (raises), so generation is blocked instead of
silently skipping the duplicate check. Nothing about invoice contents is logged.
"""
from __future__ import annotations

import logging
import threading

import config
from src import excel_generator

logger = logging.getLogger(__name__)


class OriginalDaybookError(Exception):
    """The original DayBook is missing or cannot be read; the duplicate check cannot be done."""


_cache: dict = {"sig": None, "index": {}}
_lock = threading.Lock()


def _index() -> dict[str, str]:
    """Amazon invoice number -> Vch No., re-read only when the file changes (path, size, mtime)."""
    path = config.EXCEL_TEMPLATE_PATH
    try:
        st = path.stat()
    except OSError as exc:
        logger.error("Original DayBook not found: %s", path.name)
        raise OriginalDaybookError(
            f"The original DayBook ({path.name}) was not found, so duplicates cannot be checked. "
            "Generation is blocked. Ask the administrator to restore it.") from exc
    sig = (str(path), st.st_size, st.st_mtime_ns)
    with _lock:
        if _cache["sig"] == sig:
            return _cache["index"]
        try:
            info = excel_generator.read_register(path)          # load_workbook + close; never saved
        except Exception as exc:
            logger.error("Original DayBook could not be read: %s (%s)", path.name, type(exc).__name__)
            raise OriginalDaybookError(
                f"The original DayBook ({path.name}) could not be read, so duplicates cannot be checked. "
                "Generation is blocked. Ask the administrator to check the file.") from exc
        index: dict[str, str] = {}
        for e in info.entries:
            key = excel_generator.invoice_key(e.particulars)
            if key and key not in index:
                index[key] = e.vch_no
        _cache.update(sig=sig, index=index)
        return index


def find_original(amazon_no: str) -> str | None:
    """Vch No. under which this Amazon invoice was billed in the original DayBook, or None.
    Raises OriginalDaybookError if the original DayBook is missing or unreadable."""
    key = (amazon_no or "").strip().upper()
    if not key:
        return None
    return _index().get(key)


def duplicate_message(amazon_no: str, vch_no: str) -> str:
    return (f"Duplicate invoice detected. {amazon_no} was already billed as {vch_no} in the original DayBook. "
            "Generation is blocked.")
