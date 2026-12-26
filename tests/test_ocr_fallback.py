"""OCR fallback for scanned PDFs (src/ocr_fallback.py) – optional, OFF by default.

The central safety property: an OCR'd invoice may fail, or may be flagged, but it must never pass the
existing validation with a financial value that differs from the true (digital) invoice."""
import os

import pymupdf
import pytest

import config
from src import ocr_fallback as ocr
from src.invoice_processor import _extract_scanned, process_upload
from src.pdf_extractor import ExtractionError, extract_invoice
from src.validator import validate_all
from tests.conftest import real_pdf
from tests.ocr_helpers import financial, needs_tesseract, scan


@pytest.fixture
def ocr_on():
    ocr.set_enabled(True)
    yield
    ocr.set_enabled(None)


# ---------------------------------------------------------------- off by default
def test_ocr_is_off_by_default():
    if os.environ.get("APP_OCR_ENABLED"):
        pytest.skip("APP_OCR_ENABLED is set in this environment")
    assert config.OCR_ENABLED is False and ocr.enabled() is False


def test_make_searchable_refuses_when_off():
    with pytest.raises(ocr.OcrUnavailable):
        ocr.make_searchable(b"%PDF-1.4", [1])


def test_scanned_pdf_with_ocr_off_gives_a_clear_message_and_keeps_the_original(tmp_path):
    data = scan(real_pdf("PGVN-990").read_bytes())
    with pytest.raises(ExtractionError, match="OCR is turned off"):
        process_upload("PGVN-990_129256711950202_SHIPMENT_supplier_copy.pdf", data, dest_dir=tmp_path)
    assert (tmp_path / "PGVN-990_129256711950202_SHIPMENT_supplier_copy.pdf").read_bytes() == data   # stored unchanged


def test_digital_pdf_never_runs_ocr(ocr_on, monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "make_searchable", lambda *a, **k: pytest.fail("OCR must not run for a digital PDF"))
    p = real_pdf("PGVN-990")
    res = process_upload(p.name, p.read_bytes(), dest_dir=tmp_path)
    assert res.ocr is None and res.invoice.invoice_number == "PGVN-990"


# ---------------------------------------------------------------- the only text rules (no digit is ever changed)
@pytest.mark.parametrize("raw, expected, changed", [
    ("%317.14", "317.14", True),            # rupee sign misread as % (non-digit) -> removed, reported
    ("-%33.90", "-33.90", True),
    ("₹2,288.14", "2,288.14", True),
    ("3,123.73.", "3,123.73", True),        # stray punctuation after a complete amount
    ("2317.14", "2317.14", False),          # a digit is NEVER removed by text rules
    ("Z317.14", "Z317.14", False),          # letter: could be a digit, so left as read
    ("9%", "9%", False), ("18%", "18%", False), ("IGST", "IGST", False),
])
def test_text_rules_never_change_digits(raw, expected, changed):
    assert ocr.normalize_token(raw) == (expected, changed)


def _box(ch, left, top, right, bottom):
    return (ch, left, top, right, bottom)


def test_rupee_sign_is_recognised_only_by_its_shape():
    # "₹2,079.00" read as "22,079.00": the first glyph is full height on the baseline (rupee sign);
    # an old-style "2" is x-height only. Baseline y=100, x-height 22, full height 30.
    rest = [_box("2", 20, 78, 36, 100), _box(",", 38, 95, 42, 104), _box("0", 44, 78, 60, 100), _box("7", 62, 78, 78, 106),
            _box("9", 80, 78, 96, 106), _box(".", 98, 96, 102, 100), _box("0", 104, 78, 120, 100), _box("0", 122, 78, 138, 100)]
    rupee = [_box("2", 0, 70, 17, 100)] + rest
    real_two = [_box("2", 0, 78, 16, 100)] + rest                 # x-height digit: a real "2"
    descending_four = [_box("4", 0, 76, 18, 106)] + rest          # old-style 4 drops below the baseline
    six = [_box("6", 0, 70, 17, 100)] + rest                      # 6 rises like the rupee sign: never removed
    assert ocr.rupee_by_shape(rupee) is True
    assert ocr.rupee_by_shape(real_two) is False
    assert ocr.rupee_by_shape(descending_four) is False
    assert ocr.rupee_by_shape(six) is False


@pytest.mark.parametrize("token, bad", [("-2%253.40", True), ("07.030.44", True), ("3,123.73", False),
                                        ("2.5kg", False), ("562.27", False), ("18%", False)])
def test_unreadable_amounts_are_never_written(token, bad):
    assert ocr.unreadable_amount(token) is bad


def test_review_flags_low_confidence_and_financial_fields(extracted):
    inv = extracted("PGVN-990")
    rep = ocr.OcrReport(b"", 1, [1], words=[ocr.OcrWord("3,686.00", 40.0, 1), ocr.OcrWord("PGVN-990", 96.0, 1)],
                        min_confidence=80)
    fields = {f["field"]: f for f in ocr.review_fields(inv, rep)}
    assert fields["source_grand_total"]["uncertain"] and "low OCR confidence (40%)" in fields["source_grand_total"]["reasons"]
    assert fields["items[1].net_amount"]["financial"] and not fields["invoice_number"]["uncertain"]


# ---------------------------------------------------------------- real OCR on simulated scans (Tesseract needed)
def _true_and_ocr(key, **scan_args):
    data = real_pdf(key).read_bytes()
    truth = extract_invoice(data)
    try:
        inv, rep = _extract_scanned(scan(data, **scan_args), [1])
    except ExtractionError as exc:
        return truth, None, None, exc
    return truth, inv, rep, None


@needs_tesseract
def test_clean_scan_reads_every_amount_exactly(ocr_on):
    truth, inv, rep, err = _true_and_ocr("PGVN-990", dpi=300)
    assert err is None, err
    assert financial(inv) == financial(truth)
    assert inv.invoice_number == truth.invoice_number and inv.invoice_date == truth.invoice_date
    assert rep.ocr_pages == [1] and rep.mean_confidence > 80
    assert sum(i.severity == "error" for i in validate_all(inv)) == 0


@needs_tesseract
@pytest.mark.parametrize("key, scan_args", [
    ("PGVN-990", {"dpi": 300}), ("PGVN-982", {"dpi": 300}), ("IN-30", {"dpi": 300}), ("PGVN-1006", {"dpi": 300}),
    ("PGVN-990", {"dpi": 200, "noise": 12, "jpeg": 60}), ("IN-30", {"dpi": 200}),
    ("PGVN-982", {"dpi": 300, "angle": 1.5}), ("PGVN-1006", {"dpi": 200, "angle": 1.5}),
])
def test_ocr_never_passes_a_wrong_amount_silently(ocr_on, key, scan_args):
    """Either a clear failure, or exact amounts, or the existing validation reports an error."""
    truth, inv, rep, err = _true_and_ocr(key, **scan_args)
    if err is not None:
        assert "OCR" in str(err)                                  # clear, OCR-specific message
        return
    if financial(inv) != financial(truth):
        errors = [i for i in validate_all(inv) if i.severity == "error"]
        assert errors, f"{key} {scan_args}: wrong amount passed validation silently"


@needs_tesseract
def test_only_scanned_pages_are_ocrd_and_digital_pages_are_copied_unchanged(ocr_on):
    data = scan(real_pdf("PGVN-990").read_bytes(), extra_text_page="DIGITAL TERMS PAGE - TEST ONLY")
    rep = ocr.make_searchable(data, [1])
    assert rep.ocr_pages == [1] and [p.page for p in rep.pages] == [1]
    out = pymupdf.open(stream=rep.pdf, filetype="pdf")
    assert out.page_count == 2 and "DIGITAL TERMS PAGE - TEST ONLY" in out[1].get_text()


@needs_tesseract
def test_multi_page_scan_reports_progress_per_page(ocr_on):
    data = scan(real_pdf("PGVN-990").read_bytes(), extra_scanned_page=True)
    seen = []
    rep = ocr.make_searchable(data, [1, 2], progress=lambda done, total: seen.append((done, total)))
    assert [p.page for p in rep.pages] == [1, 2] and seen[0] == (0, 2) and seen[-1] == (2, 2)
    inv = extract_invoice(rep.pdf)
    assert inv.invoice_number == "PGVN-990" and inv.page_count == 2
