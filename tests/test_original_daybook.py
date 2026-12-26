"""Duplicate check against the ORIGINAL accounting DayBook (read-only).
Every test runs on isolated COPIES (tests/conftest.py isolated_outputs); the real templates/DayBook.xlsx is
only hashed, never opened for writing."""
import hashlib

import pytest

import config
from src import original_daybook
from src.excel_generator import ensure_master, read_register
from src.invoice_processor import check_ready, finalize_invoice
from src.invoice_register import InvoiceRegister
from src.models import OutputMeta
from tests.conftest import REAL_DAYBOOK, remove_from_daybook

MSG_1006 = ("Duplicate invoice detected. PGVN-1006 was already billed as AMZ/1398/26-27 in the original DayBook. "
            "Generation is blocked.")


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def app_mode(monkeypatch):
    """Production layout: the app DayBook starts EMPTY; the original DayBook is a separate read-only copy."""
    monkeypatch.setattr(config, "MASTER_START_EMPTY", True)
    ensure_master()
    assert read_register().entries == []                    # app DayBook holds nothing yet


def _meta(serial: int, inv) -> OutputMeta:
    return OutputMeta(invoice_no=f"AMZ/{serial}/26-27", invoice_date=inv.invoice_date,
                      particulars=f"{inv.invoice_number}-{inv.billing.name.upper()}")


def _messages(issues):
    return [i.message for i in issues if i.severity == "error"]


def test_pgvn_1006_already_in_original_daybook_is_blocked(app_mode, extracted):
    inv = extracted("PGVN-1006")
    orig_before, real_before = _sha(config.EXCEL_TEMPLATE_PATH), _sha(REAL_DAYBOOK)
    assert original_daybook.find_original("PGVN-1006") == "AMZ/1398/26-27"
    assert original_daybook.find_original("pgvn-1006") == "AMZ/1398/26-27"         # case-insensitive
    issues = check_ready(inv, _meta(1407, inv), None)
    assert MSG_1006 in _messages(issues)
    with pytest.raises(ValueError, match="already billed as AMZ/1398/26-27 in the original DayBook"):
        finalize_invoice(inv, _meta(1407, inv), None, InvoiceRegister())
    assert read_register().entries == []                                           # app DayBook untouched
    assert not list(config.GST_PDF_DIR.glob("*.pdf")) if config.GST_PDF_DIR.exists() else True   # no PDF made
    assert InvoiceRegister().entry_for_amazon("PGVN-1006") is None                 # no number reserved
    assert _sha(config.EXCEL_TEMPLATE_PATH) == orig_before                         # original copy read-only
    assert _sha(REAL_DAYBOOK) == real_before                                       # real file untouched


def test_blocked_whatever_number_is_entered(app_mode, extracted):
    inv = extracted("PGVN-1006")
    for serial in (1398, 1407, 1500):                       # even re-using its old number does not get through
        assert MSG_1006 in _messages(check_ready(inv, _meta(serial, inv), None))


def test_genuinely_new_invoice_still_generates(app_mode, extracted):
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-1006")   # on the isolated copy: now a NEW invoice
    inv = extracted("PGVN-1006")
    assert original_daybook.find_original("PGVN-1006") is None
    meta = _meta(1407, inv)
    assert not _messages(check_ready(inv, meta, None))
    res = finalize_invoice(inv, meta, None, InvoiceRegister())
    assert res.ok and res.excel.status == "appended"
    assert [e.vch_no for e in read_register().entries] == ["AMZ/1407/26-27"]


def test_missing_original_daybook_blocks_generation(app_mode, extracted, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "EXCEL_TEMPLATE_PATH", tmp_path / "missing" / "DayBook.xlsx")
    inv = extracted("PGVN-990")
    msgs = _messages(check_ready(inv, _meta(1407, inv), None))
    assert any("original DayBook (DayBook.xlsx) was not found" in m and "Generation is blocked" in m for m in msgs)
    with pytest.raises(ValueError, match="was not found"):
        finalize_invoice(inv, _meta(1407, inv), None, InvoiceRegister())
    assert read_register().entries == []


def test_unreadable_original_daybook_blocks_generation(app_mode, extracted, monkeypatch, tmp_path):
    bad = tmp_path / "DayBook.xlsx"
    bad.write_bytes(b"this is not an Excel file")
    monkeypatch.setattr(config, "EXCEL_TEMPLATE_PATH", bad)
    inv = extracted("PGVN-990")
    msgs = _messages(check_ready(inv, _meta(1407, inv), None))
    assert any("could not be read" in m and "Generation is blocked" in m for m in msgs)
    with pytest.raises(ValueError, match="could not be read"):
        finalize_invoice(inv, _meta(1407, inv), None, InvoiceRegister())
    assert bad.read_bytes() == b"this is not an Excel file"                        # never "repaired"


def test_change_to_original_daybook_is_picked_up(app_mode, extracted):
    assert original_daybook.find_original("PGVN-982") == "AMZ/1373/26-27"
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-982")                    # file changes -> re-read
    assert original_daybook.find_original("PGVN-982") is None


def test_app_daybook_duplicate_names_the_app_daybook(app_mode, extracted):
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-990")
    inv = extracted("PGVN-990")
    assert finalize_invoice(inv, _meta(1407, inv), None, InvoiceRegister()).ok
    msgs = _messages(check_ready(inv, _meta(1408, inv), None))                     # second number for same invoice
    assert any("PGVN-990 is recorded as AMZ/1407/26-27 in the app DayBook" in m for m in msgs)
