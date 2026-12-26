from datetime import date
from decimal import Decimal as D

import pytest

from src.gst_calculator import amount_in_words, financial_year, fmt_money, parse_money, q2, words_match
from src.models import OutputMeta
from src.validator import (BUSINESS, ERROR, EXTRACTION, FINANCIAL, validate_all, validate_extraction,
                           validate_financial, validate_output_meta)
from src.filename_parser import parse_filename

REAL = ["PGVN-982", "PGVN-990", "IN-30", "PGVN-1006"]


# ---------------------------------------------------------------- Decimal helpers
def test_parse_money():
    assert parse_money("₹2,288.14") == D("2288.14")
    assert parse_money("-₹33.90") == D("-33.90")
    assert parse_money("") is None
    with pytest.raises(ValueError):
        parse_money("abc")


def test_rounding_half_up():
    assert q2(D("411.865")) == D("411.87")
    assert q2(D("0.005")) == D("0.01")


def test_indian_grouping():
    assert fmt_money(D("1499")) == "1,499.00"
    assert fmt_money(D("12345678.5")) == "1,23,45,678.50"


def test_amount_in_words_matches_reference_style():
    assert amount_in_words(D("1499.00")) == "INR One Thousand Four Hundred Ninety Nine Only"
    assert amount_in_words(D("228.66")) == "INR Two Hundred Twenty Eight and Sixty Six paise Only"
    assert amount_in_words(D("1250000")) == "INR Twelve Lakh Fifty Thousand Only"


def test_words_match_amazon_format():
    assert words_match("Three Thousand Six Hundred Eighty-six only", D("3686.00"))
    assert not words_match("Three Thousand Six Hundred Eighty-five only", D("3686.00"))


def test_financial_year():
    assert financial_year(date(2026, 12, 2)) == "26-27"
    assert financial_year(date(2027, 3, 31)) == "26-27"
    assert financial_year(date(2027, 4, 1)) == "27-28"


# ---------------------------------------------------------------- real invoices reconcile
@pytest.mark.parametrize("key", REAL)
def test_real_invoices_reconcile(extracted, key):
    inv = extracted(key)
    assert validate_extraction(inv) == [] or all(i.severity != ERROR for i in validate_extraction(inv))
    assert [i for i in validate_financial(inv)] == []


# ---------------------------------------------------------------- tampered values are flagged
def test_wrong_tax_amount_flagged(extracted):
    inv = extracted("PGVN-990")
    inv.items[0].taxes[0].amount += D("1.00")
    msgs = [i for i in validate_financial(inv) if i.category == FINANCIAL]
    assert any("IGST 18% of net amount" in i.message for i in msgs)
    assert any("tax total" in i.message for i in msgs)
    # validation never alters the value
    assert inv.items[0].taxes[0].amount == D("563.27")


def test_grand_total_mismatch_is_error(extracted):
    inv = extracted("PGVN-990")
    inv.source_grand_total = D("3690.00")
    errs = [i for i in validate_financial(inv) if i.severity == ERROR]
    assert any("grand total" in i.message for i in errs)


def test_cgst_sgst_mismatch_flagged(extracted):
    inv = extracted("IN-30")
    inv.items[0].taxes[1].amount = D("150.00")
    assert any("CGST and SGST differ" in i.message for i in validate_financial(inv))


@pytest.mark.parametrize("mutate,expected", [
    (lambda i: setattr(i, "invoice_number", ""), "Amazon invoice number"),
    (lambda i: setattr(i.billing, "name", ""), "customer (billing) name"),
    (lambda i: setattr(i.billing, "lines", []), "billing address"),
    (lambda i: setattr(i.items[0], "hsn", ""), "HSN"),
    (lambda i: setattr(i.items[0], "quantity", D("0")), "invalid quantity"),
    (lambda i: setattr(i.items[0], "quantity", D("1.5")), "invalid quantity"),
    (lambda i: setattr(i.items[0], "net_amount", D("-1")), "negative taxable"),
    (lambda i: setattr(i.items[0], "net_amount", None), "taxable (net) amount"),
    (lambda i: setattr(i.billing, "pincode", "5600"), "PIN"),
])
def test_missing_information_is_extraction_error(extracted, mutate, expected):
    inv = extracted("PGVN-990")
    mutate(inv)
    errs = [i for i in validate_extraction(inv) if i.category == EXTRACTION and i.severity == ERROR]
    assert any(expected in i.message for i in errs), [i.message for i in errs]


def test_filename_vs_pdf_invoice_number(extracted):
    inv = extracted("PGVN-990")
    fn = parse_filename("PGVN-991_129256711950202_SHIPMENT_supplier_copy.pdf")
    assert any(i.category == BUSINESS and i.severity == ERROR and "Filename says" in i.message
               for i in validate_all(inv, fn))


def test_tax_type_inconsistency_is_flagged_not_changed(extracted):
    inv = extracted("PGVN-990")           # Karnataka, IGST – consistent
    inv.place_of_supply = "TAMIL NADU"
    issues = validate_all(inv)
    assert any("charges IGST" in i.message for i in issues)
    assert inv.items[0].taxes[0].tax_type == "IGST"


def test_output_meta_validation():
    assert validate_output_meta(OutputMeta("AMZ/1333/26-27", date(2026, 12, 2))) == []
    assert validate_output_meta(OutputMeta("", date(2026, 12, 2)))[0].severity == ERROR
    assert "look like" in validate_output_meta(OutputMeta("1333", date(2026, 12, 2)))[0].message
    assert validate_output_meta(OutputMeta("AMZ/1/26-27", None))[0].field == "meta.invoice_date"
