"""Master Excel register – DayBook.xlsx, sheet "AMAZON SALES Register".

Layout (from the user-supplied DayBook.xlsx, a Tally export):
  rows 1-6  company heading, address, e-mail, register title, period      (never touched)
  rows 7-8  headers: Date | Particulars | Vch Type | Vch No. | Debit Amount | Credit Amount
  rows 9..  one row per invoice           e.g. 15-Dec-26 | PGVN-990-DEEKSHA SHETTY | AMAZON SALES | AMZ/1382/26-27 | 3686.00
  last row  "Total:" (A:D merged) with the debit total in column E

Append (one confirmed invoice at a time):
  duplicate check on the invoice number in Particulars and on Vch No.  ->  identical re-append is a no-op
  Excel lock check  ->  timestamped backup  ->  new row written where the Total row was, styled like the
  previous entry  ->  Total row moved one row down (styles + A:D merge kept), E = SUM over all entries
  ->  temp file + atomic replace  ->  re-read to verify (backup restored if verification fails).

The original template (config.EXCEL_TEMPLATE_PATH) is only read; the master is config.MASTER_WORKBOOK_PATH.
"""
from __future__ import annotations

import contextlib
import copy
import logging
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

import config
from src.models import AmazonInvoice, FilenameInfo, OutputMeta

logger = logging.getLogger("invoice_poc.excel")

COLS = 6                              # A..F
SERIAL_RE = re.compile(r"/(\d+)/")


class ExcelGenerationError(Exception):
    pass


class WorkbookLockedError(ExcelGenerationError):
    pass


class DuplicateInvoiceError(ExcelGenerationError):
    pass


DUPLICATE_MESSAGE = "This invoice has already been added to the DayBook."


class TemplateMissingError(ExcelGenerationError):
    pass


@dataclass
class Entry:
    row: int
    date: date | None
    particulars: str
    vch_type: str
    vch_no: str
    debit: Decimal | None


@dataclass
class RegisterInfo:
    path: Path
    header_row: int
    first_row: int
    total_row: int
    entries: list[Entry] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return sum((e.debit or Decimal("0") for e in self.entries), Decimal("0"))

    @property
    def last_serial(self) -> int | None:
        nums = [int(m.group(1)) for e in self.entries if (m := SERIAL_RE.search(e.vch_no or ""))]
        return max(nums) if nums else None


@dataclass
class AppendResult:
    path: Path
    status: str                 # "appended" | "already_present"
    rows_added: int
    backup: Path | None = None
    row: int | None = None


# ---------------------------------------------------------------- reading
def master_path() -> Path:
    return config.MASTER_WORKBOOK_PATH


def _sheet(wb):
    if config.REGISTER_SHEET not in wb.sheetnames:
        raise ExcelGenerationError(f"Worksheet '{config.REGISTER_SHEET}' not found in the workbook.")
    return wb[config.REGISTER_SHEET]


def _layout(ws) -> tuple[int, int, int]:
    header = next((r for r in range(1, ws.max_row + 1)
                   if str(ws.cell(r, 2).value or "").strip().lower() == "particulars"), None)
    if header is None:
        raise ExcelGenerationError("Header row ('Particulars') not found in the register.")
    total = next((r for r in range(header + 1, ws.max_row + 1)
                  if str(ws.cell(r, 1).value or "").strip().lower().startswith("total")), None)
    if total is None:
        raise ExcelGenerationError("'Total:' row not found in the register.")
    first = header + 1
    while first < total and str(ws.cell(first, 5).value or "").strip().lower() == "amount":
        first += 1                                     # skip the "Amount" sub-header row
    return header, first, total


def _to_dec(v) -> Decimal | None:
    return None if v in (None, "") else Decimal(str(v))


def read_register(path: Path | None = None) -> RegisterInfo:
    path = path or master_path()
    wb = load_workbook(path)
    try:
        ws = _sheet(wb)
        header, first, total = _layout(ws)
        info = RegisterInfo(path, header, first, total)
        for r in range(first, total):
            p = ws.cell(r, 2).value
            if not p:
                continue
            d = ws.cell(r, 1).value
            info.entries.append(Entry(r, d.date() if isinstance(d, datetime) else d, str(p),
                                      str(ws.cell(r, 3).value or ""), str(ws.cell(r, 4).value or ""),
                                      _to_dec(ws.cell(r, 5).value)))
        return info
    finally:
        wb.close()


def _source_path() -> Path:
    """Read from the master if it exists yet, otherwise from the original template."""
    if master_path().exists():
        return master_path()
    if config.EXCEL_TEMPLATE_PATH.exists():
        return config.EXCEL_TEMPLATE_PATH
    raise TemplateMissingError(f"DayBook template not found: {config.EXCEL_TEMPLATE_PATH}")


def invoice_key(particulars: str) -> str:
    """'PGVN-990-DEEKSHA SHETTY' -> 'PGVN-990'."""
    m = re.match(r"\s*([A-Za-z0-9]+-\d+)", particulars or "")
    return m.group(1).upper() if m else ""


def find_invoice(amazon_no: str, path: Path | None = None) -> str | None:
    """Vch No. already recorded for this Amazon invoice number, if any."""
    try:
        info = read_register(path or _source_path())
    except TemplateMissingError:
        return None
    key = (amazon_no or "").upper()
    return next((e.vch_no for e in info.entries if invoice_key(e.particulars) == key), None)


def output_number_used(vch_no: str, path: Path | None = None) -> bool:
    try:
        info = read_register(path or _source_path())
    except TemplateMissingError:
        return False
    return any(e.vch_no == vch_no for e in info.entries)


def next_voucher_serial(path: Path | None = None) -> int | None:
    try:
        last = read_register(path or _source_path()).last_serial
    except TemplateMissingError:
        return None
    if last is not None:
        return last + 1
    return config.DAYBOOK_START_SERIAL if config.MASTER_START_EMPTY else None


def default_particulars(inv: AmazonInvoice) -> str:
    """Register style: 'PGVN-990-DEEKSHA SHETTY' (no spaces around '-', name in capitals)."""
    return f"{inv.invoice_number}-{(inv.billing.name or '').strip().upper()}"


def entry_values(inv: AmazonInvoice, meta: OutputMeta, amount: Decimal) -> list:
    return [meta.invoice_date, meta.particulars or default_particulars(inv), config.REGISTER_VCH_TYPE,
            meta.invoice_no, amount, None]


# ---------------------------------------------------------------- writing
def is_locked(path: Path) -> bool:
    if (path.parent / f"~${path.name}").exists():
        return True
    if not path.exists():
        return False
    try:
        with open(path, "r+b"):
            return False
    except PermissionError:
        return True


def ensure_master(path: Path | None = None) -> Path:
    path = path or master_path()
    if path.exists():
        return path
    if not config.EXCEL_TEMPLATE_PATH.exists():
        raise TemplateMissingError(f"DayBook template not found: {config.EXCEL_TEMPLATE_PATH}")
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(config.EXCEL_TEMPLATE_PATH, path)          # original template is only read
    if config.MASTER_START_EMPTY:
        _strip_entries(path)
    logger.info("Master register created from template: %s", path.name)
    return path


@contextlib.contextmanager
def _write_lock(path: Path, timeout: float = 30.0, stale: float = 120.0):
    """Cross-process exclusive lock (<name>.lock, created atomically) so that two simultaneous
    saves (double-click, two sessions) can never both pass the duplicate check."""
    lock = path.with_name(path.name + ".lock")
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > stale:      # left behind by a crash
                    lock.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise ExcelGenerationError("Another save to the DayBook is in progress. Please retry in a moment.")
            time.sleep(0.1)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def _strip_entries(path: Path) -> None:
    """Remove all invoice rows but keep one blank, fully formatted row as the style source for the next entry."""
    wb = load_workbook(path)
    try:
        ws = _sheet(wb)
        _, first, total = _layout(ws)
        if total - 1 > first:
            merged = [str(m) for m in ws.merged_cells.ranges if m.min_row == total]
            for m in merged:
                ws.unmerge_cells(m)
            height = ws.row_dimensions[total].height
            ws.delete_rows(first, total - 1 - first)          # keeps the last entry row (cleared below)
            total = first + 1
            for m in merged:
                ws.merge_cells(start_row=total, start_column=1, end_row=total, end_column=4)
            if height:
                ws.row_dimensions[total].height = height
        for col in range(1, COLS + 1):
            ws.cell(first, col).value = None
        ws.cell(total, 5).value = f"=SUM(E{first}:E{first})"
        _atomic_save(wb, path)
    finally:
        wb.close()


def _backup(path: Path) -> Path:
    bdir = config.EXCEL_BACKUP_DIR
    bdir.mkdir(parents=True, exist_ok=True)
    dest = bdir / f"{path.stem}_{datetime.now():%Y%m%d_%H%M%S_%f}{path.suffix}"
    shutil.copy2(path, dest)
    for old in sorted(bdir.glob(f"{path.stem}_*{path.suffix}"))[:-config.BACKUP_KEEP]:
        old.unlink(missing_ok=True)
    return dest


def _atomic_save(wb, path: Path) -> None:
    tmp = path.with_name(f".tmp_{os.getpid()}_{path.name}")
    try:
        wb.save(tmp)
        os.replace(tmp, path)
    except PermissionError as exc:
        raise WorkbookLockedError(f"{path.name} is open in another program (Excel?). Close it and retry.") from exc
    finally:
        tmp.unlink(missing_ok=True)


def _copy_style(src, dst) -> None:
    dst._style = copy.copy(src._style)


def _insert_entry(ws, values: list, first: int, total: int) -> int:
    """Write `values` at the Total row's position and move the Total row one row down."""
    if total - 1 >= first and not ws.cell(total - 1, 2).value:   # blank placeholder row of an empty register
        for col in range(1, COLS + 1):
            v = values[col - 1]
            ws.cell(total - 1, col).value = float(v) if isinstance(v, Decimal) else v
        ws.cell(total, 5).value = f"=SUM(E{first}:E{total - 1})"
        return total - 1
    style_src = total - 1 if total - 1 >= first else total      # previous entry row
    new_total = total + 1
    # 1. move the Total row (values + styles + A:D merge) down by one
    merged = [m for m in list(ws.merged_cells.ranges) if m.min_row == total and m.max_row == total]
    for m in merged:
        ws.unmerge_cells(str(m))
    for col in range(1, COLS + 1):
        src, dst = ws.cell(total, col), ws.cell(new_total, col)
        dst.value = src.value
        _copy_style(src, dst)
    if ws.row_dimensions[total].height:
        ws.row_dimensions[new_total].height = ws.row_dimensions[total].height
    for m in merged:
        ws.merge_cells(start_row=new_total, start_column=m.min_col, end_row=new_total, end_column=m.max_col)
    # 2. new entry row, styled exactly like the previous entry
    for col in range(1, COLS + 1):
        cell = ws.cell(total, col)
        _copy_style(ws.cell(style_src, col), cell)
        v = values[col - 1]
        cell.value = float(v) if isinstance(v, Decimal) else v
    ws.row_dimensions[total].height = ws.row_dimensions[style_src].height
    # 3. Total = sum of all debit entries (credit column not included)
    ws.cell(new_total, 5).value = f"=SUM(E{first}:E{total})"
    return total


def append_invoice(inv: AmazonInvoice, meta: OutputMeta, fn: FilenameInfo | None = None,
                   path: Path | None = None, amount: Decimal | None = None) -> AppendResult:
    if amount is None:
        raise ExcelGenerationError("Invoice total (debit amount) is required.")
    if meta.invoice_date is None or not meta.invoice_no:
        raise ExcelGenerationError("Voucher number and date are required.")
    path = ensure_master(path)
    with _write_lock(path):
        return _append_locked(inv, meta, path, amount)


def _append_locked(inv, meta, path: Path, amount: Decimal) -> AppendResult:
    existing = find_invoice(inv.invoice_number, path)
    if existing is not None:
        if existing == meta.invoice_no:
            logger.info("Register already contains %s – nothing appended", meta.invoice_no)
            return AppendResult(path, "already_present", 0)
        raise DuplicateInvoiceError(f"{DUPLICATE_MESSAGE} ({inv.invoice_number} is recorded as {existing}.)")
    if output_number_used(meta.invoice_no, path):
        raise DuplicateInvoiceError(f"Vch No. {meta.invoice_no} already exists in the register.")
    if is_locked(path):
        raise WorkbookLockedError(f"{path.name} is open in another program (Excel?). Close it and retry.")

    backup = _backup(path)
    try:
        wb = load_workbook(path)
        ws = _sheet(wb)
        _, first, total = _layout(ws)
        row = _insert_entry(ws, entry_values(inv, meta, amount), first, total)
        wb.calculation.fullCalcOnLoad = True          # Excel recalculates the Total on open
        _atomic_save(wb, path)
    except ExcelGenerationError:
        raise
    except Exception as exc:
        logger.exception("Register append failed for %s", meta.invoice_no)
        raise ExcelGenerationError(f"Could not update the register: {exc}") from exc

    if find_invoice(inv.invoice_number, path) != meta.invoice_no:            # verify
        shutil.copy2(backup, path)
        raise ExcelGenerationError("Register verification failed – restored from backup.")
    logger.info("Appended %s to the register (row %d)", meta.invoice_no, row)
    return AppendResult(path, "appended", 1, backup, row)


def master_stats(path: Path | None = None) -> dict:
    path = path or master_path()
    info = {"path": path, "exists": path.exists(), "entries": 0, "next_voucher": None, "total": None,
            "last_backup": None, "error": ""}
    try:
        reg = read_register(path if path.exists() else _source_path())
        info.update(entries=len(reg.entries), total=reg.total,
                    next_voucher=(reg.last_serial + 1) if reg.last_serial is not None else None)
    except ExcelGenerationError as exc:
        info["error"] = str(exc)
    bdir = config.EXCEL_BACKUP_DIR
    backups = sorted(bdir.glob(f"{path.stem}_*{path.suffix}")) if bdir.exists() else []
    info["last_backup"] = backups[-1] if backups else None
    return info
