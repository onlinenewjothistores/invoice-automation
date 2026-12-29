import io
from datetime import date
from decimal import Decimal as D

import pdfplumber
import pytest

import config
from src.field_mapper import build_document
from src.invoice_processor import generate_outputs, process_upload
from src.invoice_register import InvoiceRegister
from src.models import OutputMeta
from src.pdf_generator import render
from src.filename_parser import IneligibleInvoiceError, FilenameError
from src.upload_handler import UploadError
from tests.conftest import real_pdf
from tests.reference_doc import reference_document

META = OutputMeta("AMZ/1333/26-27", date(2026, 12, 15))


def _words(pdf_bytes: bytes):
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        return [(w["text"], w["x0"], w["top"]) for w in pdf.pages[0].extract_words()]


def test_layout_matches_reference():
    """Render the reference invoice's own values and compare word positions with the approved PDF."""
    ours = _words(render(reference_document()))
    with pdfplumber.open(config.REFERENCE_INVOICE_PDF) as pdf:
        ref = [(w["text"], w["x0"], w["top"]) for w in pdf.pages[0].extract_words()]
    used, close, total = set(), 0, 0
    for t, x, y in ref:
        cands = [(max(abs(x - ox), abs(y - oy)), i) for i, (ot, ox, oy) in enumerate(ours)
                 if ot == t and i not in used]
        total += 1
        if cands:
            d, i = min(cands)
            used.add(i)
            close += d <= 3
    assert close / total >= 0.85, f"only {close}/{total} words within 3pt of the reference"
    # vertical structure must match exactly for the key section labels
    for label in ("Buyer", "Description", "Total", "Analysis", "Declaration", "Authorised", "Computer"):
        ry = next(y for t, x, y in ref if t == label)
        oy = next(y for t, x, y in ours if t == label)
        assert abs(ry - oy) <= 2.5, label


def test_pdf_contains_confirmed_values(extracted):
    pdf = render(build_document(extracted("PGVN-990"), META))
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        text = doc.pages[0].extract_text()
    for s in ("NEW JOTHI STORES LLP", "33AAUFN0883C1Z7", "AMZ/1333/26-27", "15-Dec-26",
              "PGVN-990-Prasad S. Shetty / Deeksha P. Shetty", "BENGALURU,KARNATAKA,560067 IN",
              "Karnataka - 560067, India", "42022290", "3,123.73", "562.27", "3,686.00",
              "INR Three Thousand Six Hundred Eighty Six Only",
              "INR Five Hundred Sixty Two and Twenty Seven paise Only", "Authorised Signatory"):
        assert s in text, s
    assert "UDUPI" not in text            # shipping address never printed


def test_pdf_cgst_sgst_layout(extracted):
    pdf = render(build_document(extracted("IN-30"), META))
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        text = doc.pages[0].extract_text()
    assert "CGST" in text and "SGST/UTGST" in text and "317.14" in text and "2,079.00" in text


def test_pdf_paginates_many_lines(extracted):
    inv = extracted("PGVN-990")
    inv.items = [inv.items[0].__class__(**{**inv.items[0].__dict__}) for _ in range(12)]   # SYNTHETIC repeat
    pdf = render(build_document(inv, META))
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        assert len(doc.pages) >= 2
        assert "continued to page 2" in doc.pages[0].extract_text()
        assert "Tax Analysis" in doc.pages[-1].extract_text()


def test_end_to_end_and_duplicate_protection(tmp_path):
    import config
    from tests.conftest import remove_from_daybook
    from src.excel_generator import read_register
    remove_from_daybook(config.EXCEL_TEMPLATE_PATH, "PGVN-990", "PGVN-982")
    meta = OutputMeta("AMZ/1407/26-27", date(2026, 12, 15))
    reg = InvoiceRegister(tmp_path / "reg.json")
    src = real_pdf("PGVN-990")
    res = process_upload(src.name, src.read_bytes(), dest_dir=tmp_path / "in", register=reg)
    out = generate_outputs(res.invoice, meta, res.filename, reg, tmp_path / "pdf")
    assert out.pdf_path.name == "Sales_AMZ_1407_26-27.pdf" and out.excel_path == config.MASTER_WORKBOOK_PATH
    assert read_register().entries[-1].vch_no == "AMZ/1407/26-27"
    assert reg.entry_for_amazon("PGVN-990")["output_invoice_no"] == "AMZ/1407/26-27"

    # same output number for a different Amazon invoice is refused
    other = real_pdf("PGVN-982")
    res2 = process_upload(other.name, other.read_bytes(), dest_dir=tmp_path / "in", register=reg)
    with pytest.raises(ValueError, match="already"):
        generate_outputs(res2.invoice, meta, res2.filename, reg, tmp_path / "pdf")
    # re-processing the same Amazon invoice reports the earlier generation
    again = process_upload(src.name, src.read_bytes(), dest_dir=tmp_path / "in", register=reg)
    assert again.previous_generation["output_invoice_no"] == "AMZ/1407/26-27"


def test_generation_blocked_on_errors(extracted, tmp_path):
    inv = extracted("PGVN-990")
    inv.items[0].hsn = ""
    with pytest.raises(ValueError, match="HSN"):
        generate_outputs(inv, META, None, InvoiceRegister(tmp_path / "r.json"), tmp_path)


def test_cancel_and_unsupported_rejected_before_storing(tmp_path, text_pdf):
    with pytest.raises(IneligibleInvoiceError):
        process_upload("PGVN-994_1292822726535202_RETURN_supplier_copy.pdf", text_pdf, dest_dir=tmp_path)
    with pytest.raises(FilenameError):
        process_upload("Payslip_Nov_2026.pdf", text_pdf, dest_dir=tmp_path)
    assert not any(tmp_path.iterdir())


def test_invalid_pdf_with_valid_name(tmp_path):
    with pytest.raises(UploadError):
        process_upload("PGVN-990_129256711950202_SHIPMENT_supplier_copy.pdf", b"%PDF-1.7 broken", dest_dir=tmp_path)


def test_serial_number_setting_and_continuation(tmp_path):
    reg = InvoiceRegister(tmp_path / "reg.json")
    assert reg.next_serial() is None
    reg.set_next_serial(1333)                        # user sets the number once
    assert reg.next_serial() == 1333
    reg.record("PGVN-990", "AMZ/1333/26-27", [])
    assert reg.next_serial() == 1334                 # continues after generation
    reg.record("PGVN-982", "AMZ/1334/26-27", [])
    assert reg.next_serial() == 1335
    reg.set_next_serial(1500)                        # user can jump ahead
    assert reg.next_serial() == 1500
    reg.set_next_serial(1200)                        # but never behind numbers already used
    assert reg.next_serial() == 1335
    with pytest.raises(ValueError):
        reg.set_next_serial(0)


def test_zero_value_shipping_line_not_printed(tmp_path):
    """PGVN-982: Shipping Charges 33.90 - 33.90 = 0.00 is left off the GST invoice; totals unchanged."""
    src = real_pdf("PGVN-982")
    res = process_upload(src.name, src.read_bytes(), dest_dir=tmp_path, register=InvoiceRegister(tmp_path / "r.json"))
    ship = res.invoice.items[1]
    assert ship.description == "Shipping Charges" and ship.include is False
    assert ship.unit_price == D("33.90") and ship.net_amount == D("0.00")          # source values untouched
    doc = build_document(res.invoice, META)
    assert [ln.description for ln in doc.lines] == ["PC LUGGAGE 20INCH"]
    assert doc.grand_total == D("2700.00") and doc.tax_total == D("411.86")
    with pdfplumber.open(io.BytesIO(render(doc))) as pdf:
        text = pdf.pages[0].extract_text()
    assert "Shipping Charges" not in text and "2,700.00" in text


def test_non_zero_shipping_added_into_product_line(tmp_path):
    """IN-30: Shipping Charges 67.80 + GST 12.20 is not printed as its own row; it is added into the
    product line so the invoice total stays 2,079.00 (= Amazon invoice = DayBook row 84)."""
    from src.validator import validate_all
    src = real_pdf("IN-30")
    res = process_upload(src.name, src.read_bytes(), dest_dir=tmp_path, register=InvoiceRegister(tmp_path / "r.json"))
    assert len(res.invoice.items) == 1
    it = res.invoice.items[0]
    assert (it.unit_price, it.net_amount, it.total_amount) == (D("1761.86"), D("1761.86"), D("2079.00"))
    assert [(t.tax_type, t.amount) for t in it.taxes] == [("CGST", D("158.57")), ("SGST", D("158.57"))]
    assert len(res.source.items) == 2 and res.source.items[1].net_amount == D("67.80")   # source kept
    assert validate_all(res.invoice, res.filename) == []
    doc = build_document(res.invoice, META)
    assert len(doc.lines) == 1 and doc.grand_total == D("2079.00") and doc.tax_total == D("317.14")
    with pdfplumber.open(io.BytesIO(render(doc))) as pdf:
        text = pdf.pages[0].extract_text()
    assert "Shipping" not in text and "2,079.00" in text and "1,761.86" in text and "317.14" in text


def test_whole_quantities_and_rates_print_as_plain_numbers():
    from decimal import Decimal
    from src.gst_calculator import fmt_qty
    assert [fmt_qty(Decimal(v)) for v in ("1", "2.0", "10", "100", "1.5")] == ["1", "2", "10", "100", "1.5"]
