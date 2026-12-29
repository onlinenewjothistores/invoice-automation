"""Shared fixtures.

* Synthetic PDFs (dummy text only) – used for upload/format tests, never as evidence
  of real-invoice extraction.
* Real Amazon supplier copies in tests/fixtures/real/ – used for extraction evidence.
"""
from pathlib import Path

import pymupdf
import pytest

from tests import db_guard

try:
    db_guard.isolate()               # before anything imports backend/: .env (live database) is never loaded
except db_guard.UnsafeTestDatabase as exc:
    pytest.exit(f"Tests refused to run: {exc}", returncode=4)

REAL_DIR = Path(__file__).parent / "fixtures" / "real"
REAL = {p.name.split("_")[0]: p for p in REAL_DIR.glob("*.PDF")} if REAL_DIR.exists() else {}


def _make_pdf(pages_text: list[str | None]) -> bytes:
    doc = pymupdf.open()
    for text in pages_text:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
        else:  # image-only page, simulating a scan
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50), False)
            pix.clear_with(200)
            page.insert_image(pymupdf.Rect(72, 72, 200, 200), pixmap=pix)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture
def text_pdf() -> bytes:
    return _make_pdf(["DUMMY TEST DOCUMENT - placeholder text for upload tests only."])


@pytest.fixture
def mixed_pdf() -> bytes:
    return _make_pdf(["DUMMY TEST DOCUMENT - page one placeholder text.", None])


@pytest.fixture
def make_pdf():
    return _make_pdf


def real_pdf(key: str) -> Path:
    if key not in REAL:
        pytest.skip(f"real sample {key} not present in tests/fixtures/real")
    return REAL[key]


@pytest.fixture(scope="session")
def extracted():
    from src.pdf_extractor import extract_invoice
    cache = {}

    def get(key: str):
        if key not in cache:
            cache[key] = extract_invoice(real_pdf(key))
        return cache[key].clone()
    return get


@pytest.fixture(autouse=True)
def isolated_outputs(tmp_path_factory, monkeypatch):
    """No test may touch the real DayBook, history, register, backups or PDFs.
    Each test gets an untouched COPY of the real templates/DayBook.xlsx as its template."""
    import shutil
    import config
    root = tmp_path_factory.mktemp("outputs")
    template = root / "templates" / "DayBook.xlsx"
    template.parent.mkdir(parents=True)
    shutil.copy2(REAL_DAYBOOK, template)
    monkeypatch.setattr(config, "MASTER_START_EMPTY", False)     # legacy tests use the full 79-row copy
    monkeypatch.setattr(config, "EXCEL_TEMPLATE_PATH", template)
    monkeypatch.setattr(config, "MASTER_WORKBOOK_PATH", root / "excel" / "DayBook.xlsx")
    monkeypatch.setattr(config, "EXCEL_BACKUP_DIR", root / "excel" / "backups")
    monkeypatch.setattr(config, "HISTORY_PATH", root / "reports" / "invoice_history.json")
    monkeypatch.setattr(config, "INVOICE_REGISTER_PATH", root / "reports" / "invoice_register.json")
    monkeypatch.setattr(config, "GST_PDF_DIR", root / "gst_pdf")
    monkeypatch.setattr(config, "INPUT_DIR", root / "input")
    return root


@pytest.fixture(autouse=True)
def ocr_switch_reset():
    """The OCR fallback is OFF by default; a test that turns it on never leaks into the next test."""
    from src import ocr_fallback
    ocr_fallback.set_enabled(None)
    yield
    ocr_fallback.set_enabled(None)


REAL_DAYBOOK = Path(__file__).resolve().parents[1] / "templates" / "DayBook.xlsx"


def remove_from_daybook(path, *invoice_nos: str) -> None:
    """TEST-ONLY: delete the rows of the given invoices from a COPY of DayBook, so that the real
    sample PDFs (all already registered) can be used to test appending. Totals are recomputed."""
    from decimal import Decimal
    from openpyxl import load_workbook
    from src.excel_generator import _layout, invoice_key
    wb = load_workbook(path)
    ws = wb["AMAZON SALES Register"]
    _, first, total = _layout(ws)
    rows = [r for r in range(first, total) if invoice_key(ws.cell(r, 2).value) in {i.upper() for i in invoice_nos}]
    merged = [str(m) for m in ws.merged_cells.ranges if m.min_row == total]
    for m in merged:
        ws.unmerge_cells(m)
    for r in sorted(rows, reverse=True):
        ws.delete_rows(r)
    new_total = total - len(rows)
    ws.merge_cells(start_row=new_total, start_column=1, end_row=new_total, end_column=4)
    ws.cell(new_total, 5).value = float(sum(Decimal(str(ws.cell(r, 5).value)) for r in range(first, new_total)))
    wb.save(path)
