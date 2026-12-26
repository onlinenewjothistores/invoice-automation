from datetime import date
from decimal import Decimal as D

from src.field_mapper import (build_buyer_lines, build_document, diff_invoices, excel_columns, invoice_to_rows,
                              rows_to_items, suggest_invoice_no)
from src.models import OutputMeta
from src.validator import validate_financial

META = OutputMeta("AMZ/1333/26-27", date(2026, 12, 15))


def test_buyer_block_uses_billing_not_shipping(extracted):
    inv = extracted("PGVN-990")
    title, address, state_line = build_buyer_lines(inv)
    # reference spacing ("PGVN-950-MAHESH KUMAR", "501,TPWER-2,...,400064 IN"), Amazon letter case kept
    assert title == "PGVN-990-Prasad S. Shetty / Deeksha P. Shetty"
    assert address == ("508,VRUSHABHADRI TOWERS,NH648,Koraluru Village,Near Tirumalashetty-Halli Cross,"
                       "BENGALURU,KARNATAKA,560067 IN")
    assert state_line == "Karnataka - 560067, India"
    assert "UDUPI" not in address and "Shubham" not in address


def test_document_igst(extracted):
    doc = build_document(extracted("PGVN-990"), META)
    assert doc.tax_mode == "IGST"
    assert (doc.state_name, doc.state_code, doc.place_of_supply) == ("Karnataka", "29", "Karnataka")
    assert (doc.taxable_total, doc.tax_total, doc.grand_total) == (D("3123.73"), D("562.27"), D("3686.00"))
    assert doc.amount_words == "INR Three Thousand Six Hundred Eighty Six Only"
    assert doc.tax_rows[0].hsn == "42022290" and doc.tax_rows[0].components["IGST"] == (D("18"), D("562.27"))


def test_document_cgst_sgst(extracted):
    doc = build_document(extracted("IN-30"), META)
    assert doc.tax_mode == "CGST_SGST"
    assert doc.tax_totals == {"CGST": D("158.57"), "SGST": D("158.57")}
    assert doc.grand_total == D("2079.00")
    assert doc.total_quantity == D("1")          # shipping charge line has no quantity


def test_discount_shown_as_positive_disc_amount(extracted):
    doc = build_document(extracted("PGVN-1006"), META)
    assert doc.lines[0].disc_amount == D("253.40") and doc.lines[0].amount == D("7036.44")


def test_excluding_zero_line_keeps_totals(extracted):
    inv = extracted("PGVN-982")
    inv.items[1].include = False
    doc = build_document(inv, META)
    assert len(doc.lines) == 1 and doc.grand_total == D("2700.00")
    assert validate_financial(inv) == []          # zero-value line: no warning


def test_rows_round_trip(extracted):
    inv = extracted("IN-30")
    rows = [{k: (str(v) if isinstance(v, D) else v) for k, v in r.items()} for r in invoice_to_rows(inv)]
    items = rows_to_items(rows)
    assert [(i.net_amount, i.total_amount, [(t.tax_type, t.amount) for t in i.taxes]) for i in items] == \
        [(i.net_amount, i.total_amount, [(t.tax_type, t.amount) for t in i.taxes]) for i in inv.items]


def test_manual_correction_is_applied_and_tracked(extracted):
    orig = extracted("PGVN-990")
    rows = invoice_to_rows(orig)
    rows[0]["description"] = "SKYCARRY LUGGAGE 65CM"
    rows[0]["hsn"] = "42021250"
    rows.append({"description": "", "net_amount": None, "total_amount": None})   # blank editor row ignored
    edited = orig.clone()
    edited.items = rows_to_items(rows)
    edited.billing.city = "BANGALORE"
    assert len(edited.items) == 1
    doc = build_document(edited, META)
    assert doc.lines[0].description == "SKYCARRY LUGGAGE 65CM"
    changed = {f for f, _, _ in diff_invoices(orig, edited)}
    assert {"billing.city", "items[1].description", "items[1].hsn"} <= changed
    assert orig.items[0].hsn == "42022290"          # original kept for comparison


def test_invoice_number_suggestion():
    assert suggest_invoice_no("1333", date(2026, 12, 2)) == "AMZ/1333/26-27"
    assert suggest_invoice_no("", date(2026, 12, 2)) == ""


def test_excel_columns_have_all_details(extracted):
    inv = extracted("PGVN-982")
    headers, rows = excel_columns(inv, META, None)
    assert len(rows) == 2 and all(len(r) == len(headers) for r in rows)
    row = dict(zip(headers, rows[0]))
    assert row["Billing Name"] == "tsering lhamo" and row["Billing PIN"] == "194101"
    assert row["Shipping City"] == "leh" and row["HSN"] == "42022290"
    assert row["IGST Amount"] == D("411.86") and row["Invoice Grand Total"] == D("2700.00")
    assert row["Output Invoice No"] == "AMZ/1333/26-27"


def test_goods_description_applied_and_title_kept(tmp_path):
    from src.invoice_processor import process_upload
    from src.invoice_register import InvoiceRegister
    from tests.conftest import real_pdf
    src = real_pdf("PGVN-982")
    res = process_upload(src.name, src.read_bytes(), dest_dir=tmp_path, register=InvoiceRegister(tmp_path / "r.json"))
    it = res.invoice.items[0]
    assert it.description == "PC LUGGAGE 20INCH"
    assert it.source_description.startswith("AMERICAN TRAVELLER Marble2.0") and "B0G1H4GL4L" in it.source_description
    assert res.source.items[0].description == it.source_description          # untouched extraction kept
    assert (it.quantity, it.hsn, it.net_amount) == (D("1"), "42022290", D("2288.14"))   # financials unchanged
    headers, rows = excel_columns(res.invoice, META, None)
    row = dict(zip(headers, rows[0]))
    assert row["Description"] == it.description and row["Amazon Description"] == it.source_description
