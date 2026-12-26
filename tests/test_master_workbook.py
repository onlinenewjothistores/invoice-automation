"""DayBook.xlsx master register – tested on copies of the REAL user-supplied DayBook.xlsx.

All real sample PDFs are already registered in DayBook, so append tests first remove the
sample's row from the test copy (remove_from_daybook); duplicate tests use the untouched copy."""
import hashlib
from datetime import date, datetime
from decimal import Decimal

import pytest
from openpyxl import load_workbook

import config
from src.excel_generator import (DuplicateInvoiceError, WorkbookLockedError, append_invoice, find_invoice,
                                 master_stats, next_voucher_serial, read_register)
from src.invoice_processor import check_ready, finalize_invoice, next_invoice_serial
from src.invoice_register import InvoiceRegister
from src.models import OutputMeta
from tests.conftest import REAL_DAYBOOK, remove_from_daybook

M990 = OutputMeta("AMZ/1407/26-27", date(2026, 12, 15))
M982 = OutputMeta("AMZ/1408/26-27", date(2026, 12, 12))
SHEET = "AMAZON SALES Register"


def sha(p):
    return hashlib.sha1(p.read_bytes()).hexdigest()


def _style(c):
    return (c.font.name, c.font.sz, c.font.b, c.number_format, c.alignment.horizontal,
            c.border.top.style if c.border.top else None, c.border.bottom.style if c.border.bottom else None)


# ---------------------------------------------------------------- reading the real register
def test_real_register_is_read_correctly():
    reg = read_register(config.EXCEL_TEMPLATE_PATH)
    assert len(reg.entries) == 79 and reg.first_row == 9 and reg.total_row == 88
    assert reg.entries[0].vch_no == "AMZ/1328/26-27" and reg.entries[-1].vch_no == "AMZ/1406/26-27"
    assert reg.entries[0].particulars == "PGVN-940-Om Traders" and reg.entries[0].debit == Decimal("3610")
    assert reg.total == Decimal("359349.68")
    assert next_voucher_serial() == 1407 and next_invoice_serial(InvoiceRegister()) == 1407


def test_samples_already_in_register_are_duplicates(extracted):
    assert find_invoice("PGVN-990") == "AMZ/1382/26-27"
    assert find_invoice("PGVN-982") == "AMZ/1373/26-27"
    assert find_invoice("PGVN-99") is None                       # no prefix false-positive
    with pytest.raises(DuplicateInvoiceError, match="This invoice has already been added to the DayBook.*AMZ/1382/26-27"):
        append_invoice(extracted("PGVN-990"), M990, amount=Decimal("3686.00"))
    # re-saving with its own existing number is a no-op – nothing written
    r = append_invoice(extracted("PGVN-990"), OutputMeta("AMZ/1382/26-27", date(2026, 12, 15)),
                       amount=Decimal("3686.00"))
    assert r.status == "already_present" and sha(config.MASTER_WORKBOOK_PATH) == sha(REAL_DAYBOOK)
    issues = check_ready(extracted("PGVN-990"), M990, None, InvoiceRegister())
    assert any("This invoice has already been added to the DayBook." in i.message for i in issues)


def test_vch_no_of_another_invoice_is_refused(extracted):
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-990")
    taken = OutputMeta("AMZ/1333/26-27", date(2026, 12, 15))           # belongs to PGVN-950
    assert any("already used in DayBook" in i.message
               for i in check_ready(extracted("PGVN-990"), taken, None, InvoiceRegister()))
    with pytest.raises(DuplicateInvoiceError, match="Vch No."):
        append_invoice(extracted("PGVN-990"), taken, amount=Decimal("3686.00"))


# ---------------------------------------------------------------- appending
def test_sequential_appends_keep_everything_and_update_total(extracted):
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-990", "PGVN-982")
    template_hash = sha(config.EXCEL_TEMPLATE_PATH)
    before = load_workbook(config.EXCEL_TEMPLATE_PATH)[SHEET]
    n0 = read_register(config.EXCEL_TEMPLATE_PATH)
    assert len(n0.entries) == 77 and n0.total_row == 86

    r1 = append_invoice(extracted("PGVN-990"), M990, amount=Decimal("3686.00"))
    r2 = append_invoice(extracted("PGVN-982"), M982, amount=Decimal("2700.00"))
    assert (r1.status, r1.row, r2.row) == ("appended", 86, 87)
    assert sha(config.EXCEL_TEMPLATE_PATH) == template_hash               # original never written

    wb = load_workbook(config.MASTER_WORKBOOK_PATH)
    ws = wb[SHEET]
    # existing rows 1..85: identical values and styles
    for r in range(1, 86):
        for c in range(1, 7):
            assert ws.cell(r, c).value == before.cell(r, c).value, (r, c)
            assert _style(ws.cell(r, c)) == _style(before.cell(r, c)), (r, c)
    # new rows
    assert [ws.cell(86, c).value for c in range(1, 7)] == \
        [datetime(2026, 12, 15), "PGVN-990-PRASAD S. SHETTY / DEEKSHA P. SHETTY", "AMAZON SALES",
         "AMZ/1407/26-27", 3686.0, None]
    assert [ws.cell(87, c).value for c in range(2, 6)] == \
        ["PGVN-982-TSERING LHAMO", "AMAZON SALES", "AMZ/1408/26-27", 2700.0]
    for c in range(1, 7):                                                 # styled like previous entries
        assert _style(ws.cell(86, c)) == _style(before.cell(85, c))
        assert _style(ws.cell(87, c)) == _style(before.cell(85, c))
    # Total row moved to the bottom with its formatting, merge and a SUM formula
    assert ws["A88"].value == "Total:" and ws["E88"].value == "=SUM(E9:E87)"
    assert _style(ws["A88"]) == _style(before["A86"]) and _style(ws["E88"]) == _style(before["E86"])
    assert "A88:D88" in [str(m) for m in ws.merged_cells.ranges]
    assert not any(m.min_row == 86 for m in ws.merged_cells.ranges)
    for hdr in ("A1:C1", "A2:C2", "A3:C3", "A4:C4", "A5:C5", "A6:C6"):
        assert hdr in [str(m) for m in ws.merged_cells.ranges]
    assert {k: v.width for k, v in ws.column_dimensions.items()} == \
        {k: v.width for k, v in before.column_dimensions.items()}
    assert wb.calculation.fullCalcOnLoad
    # total equals the sum of all debit entries (credit not included)
    reg = read_register()
    assert len(reg.entries) == 79 and reg.total == n0.total + Decimal("6386.00")
    assert next_voucher_serial() == 1409
    assert master_stats()["entries"] == 79


def test_duplicate_after_append_and_idempotent_retry(extracted):
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-990")
    inv = extracted("PGVN-990")
    append_invoice(inv, M990, amount=Decimal("3686.00"))
    h = sha(config.MASTER_WORKBOOK_PATH)
    assert append_invoice(inv, M990, amount=Decimal("3686.00")).status == "already_present"
    assert sha(config.MASTER_WORKBOOK_PATH) == h
    with pytest.raises(DuplicateInvoiceError):
        append_invoice(inv, OutputMeta("AMZ/1500/26-27", date(2026, 12, 15)), amount=Decimal("3686.00"))


def test_backup_before_change_and_locked_workbook(extracted):
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-990", "PGVN-982")
    r = append_invoice(extracted("PGVN-990"), M990, amount=Decimal("3686.00"))
    assert r.backup.exists() and read_register(r.backup).entries[-1].vch_no == "AMZ/1406/26-27"
    p = config.MASTER_WORKBOOK_PATH
    before = p.read_bytes()
    lock = p.parent / f"~${p.name}"
    lock.write_text("x")
    with pytest.raises(WorkbookLockedError, match="Close it and retry"):
        append_invoice(extracted("PGVN-982"), M982, amount=Decimal("2700.00"))
    assert p.read_bytes() == before


def test_finalize_partial_then_retry_no_duplicates(extracted):
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-982")
    reg = InvoiceRegister()
    inv = extracted("PGVN-982")
    inv.items[1].include = False                       # zero-value shipping not printed (approved rule)
    config.MASTER_WORKBOOK_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock = config.MASTER_WORKBOOK_PATH.parent / "~$DayBook.xlsx"
    lock.write_text("x")
    r = finalize_invoice(inv, M982, None, reg)
    assert r.partial and "Close it" in r.excel_error and r.pdf_path.exists()
    lock.unlink()
    r2 = finalize_invoice(inv, M982, None, reg, existing_pdf=r.pdf_path)
    assert r2.ok and r2.excel.status == "appended"
    assert finalize_invoice(inv, M982, None, reg, existing_pdf=r.pdf_path).excel.status == "already_present"
    entries = read_register().entries
    assert [e.vch_no for e in entries].count("AMZ/1408/26-27") == 1
    assert entries[-1].debit == Decimal("2700.00")


def test_custom_particulars_validated(extracted):
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-990")
    ok = OutputMeta("AMZ/1407/26-27", date(2026, 12, 15), particulars="PGVN-990-DEEKSHA SHETTY")
    bad = OutputMeta("AMZ/1407/26-27", date(2026, 12, 15), particulars="DEEKSHA SHETTY")
    assert not [i for i in check_ready(extracted("PGVN-990"), ok, None, InvoiceRegister()) if i.severity == "error"]
    assert any("must start with 'PGVN-990-'" in i.message
               for i in check_ready(extracted("PGVN-990"), bad, None, InvoiceRegister()))
    append_invoice(extracted("PGVN-990"), ok, amount=Decimal("3686.00"))
    assert read_register().entries[-1].particulars == "PGVN-990-DEEKSHA SHETTY"


def test_simultaneous_confirms_add_exactly_one_row(extracted):
    """Double-click / two sessions saving the same invoice at once -> one row only."""
    import threading
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-990")
    inv = extracted("PGVN-990")
    out, errs = [], []

    def go():
        try:
            out.append(append_invoice(inv.clone(), M990, amount=Decimal("3686.00")).status)
        except Exception as exc:             # noqa: BLE001
            errs.append(exc)

    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and sorted(out) == ["already_present"] * 3 + ["appended"]
    reg = read_register()
    assert [e.vch_no for e in reg.entries].count("AMZ/1407/26-27") == 1 and len(reg.entries) == 79
    assert not (config.MASTER_WORKBOOK_PATH.parent / "DayBook.xlsx.lock").exists()


def test_duplicate_blocked_after_restart_and_row_deleted_from_workbook(extracted):
    """The app's own register remembers the Excel save, so a row removed by hand is not silently re-added."""
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-990")
    reg = InvoiceRegister()
    inv = extracted("PGVN-990")
    assert finalize_invoice(inv, M990, None, reg).ok
    reg2 = InvoiceRegister()                                    # fresh object = "restart"
    assert finalize_invoice(inv, M990, None, reg2).excel.status == "already_present"
    n = len(read_register().entries)
    remove_from_daybook(config.MASTER_WORKBOOK_PATH, "PGVN-990")
    issues = check_ready(inv, M990, None, reg2)
    assert any("This invoice has already been added to the DayBook." in i.message for i in issues)
    assert len(read_register().entries) == n - 1


# ---------------------------------------------------------------- app-only master (empty start)
def test_empty_master_holds_only_app_invoices(extracted, monkeypatch):
    from src.excel_generator import ensure_master
    monkeypatch.setattr(config, "MASTER_START_EMPTY", True)
    ensure_master()
    ws0 = load_workbook(config.MASTER_WORKBOOK_PATH)[SHEET]
    assert ws0["A1"].value == load_workbook(REAL_DAYBOOK)[SHEET]["A1"].value          # heading kept
    reg = read_register()
    assert reg.entries == [] and next_voucher_serial() == 1407 and next_invoice_serial(InvoiceRegister()) == 1407
    assert sha(config.EXCEL_TEMPLATE_PATH) == sha(REAL_DAYBOOK)                         # original untouched

    r1 = append_invoice(extracted("PGVN-990"), M990, amount=Decimal("3686.00"))
    r2 = append_invoice(extracted("PGVN-982"), M982, amount=Decimal("2700.00"))
    assert (r1.status, r1.row, r2.row) == ("appended", 9, 10)
    ws = load_workbook(config.MASTER_WORKBOOK_PATH)[SHEET]
    assert [ws.cell(9, c).value for c in (2, 4, 5)] == ["PGVN-990-PRASAD S. SHETTY / DEEKSHA P. SHETTY",
                                                          "AMZ/1407/26-27", 3686.0]
    assert ws["A11"].value == "Total:" and ws["E11"].value == "=SUM(E9:E10)" and "A11:D11" in [str(m) for m in ws.merged_cells.ranges]
    assert ws["A9"].number_format == ws["A10"].number_format and _style(ws["E9"]) == _style(ws["E10"])
    reg = read_register()
    assert len(reg.entries) == 2 and reg.total == Decimal("6386.00") and next_voucher_serial() == 1409
    assert append_invoice(extracted("PGVN-990"), M990, amount=Decimal("3686.00")).status == "already_present"
    assert len(read_register().entries) == 2
