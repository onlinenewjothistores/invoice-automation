"""Extraction checked against values printed on the REAL Amazon supplier copies
(transcribed from the source PDFs). Synthetic structures are used only where no
real sample exists (multi-product, multi-page) and are labelled as such."""
from datetime import date
from decimal import Decimal as D

import pytest

from src.pdf_extractor import ExtractionError, RawPage, RawPdf, extract_invoice, extract_items, parse_item_row
from src.models import AmazonInvoice


# ---------------------------------------------------------------- PGVN-990 (real)
def test_990_header_and_seller(extracted):
    inv = extracted("PGVN-990")
    assert inv.invoice_number == "PGVN-990"
    assert inv.order_number == "402-1805772-0159527"
    assert inv.order_date == date(2026, 12, 15)
    assert inv.invoice_date == date(2026, 12, 15)
    assert inv.invoice_details == "TN-PGVN-438521473-2627"
    assert inv.place_of_supply == "KARNATAKA"
    assert inv.place_of_delivery == "KARNATAKA"
    assert inv.seller.name == "NEW JOTHI STORES LLP"
    assert inv.seller.pan == "AAUFN0883C"
    assert inv.seller.gstin == "33AAUFN0883C1Z7"
    assert inv.page_count == 1


def test_990_billing_and_shipping_kept_separate(extracted):
    inv = extracted("PGVN-990")
    b, s = inv.billing, inv.shipping
    assert b.name == "Prasad S. Shetty / Deeksha P. Shetty"
    assert b.lines == ["508, VRUSHABHADRI TOWERS, NH648", "Koraluru Village, Near Tirumalashetty-Halli Cross"]
    assert (b.city, b.state, b.pincode, b.country, b.state_code) == ("BENGALURU", "KARNATAKA", "560067", "IN", "29")
    assert (s.city, s.pincode) == ("UDUPI", "576104")
    assert "4-178 Shubham,, Dashrath Nagar Main Road, 7th" in s.lines
    assert not set(b.lines) & set(s.lines)


def test_990_items_and_gst(extracted):
    inv = extracted("PGVN-990")
    assert len(inv.items) == 1
    it = inv.items[0]
    assert it.description.startswith("SKYCARRY Black Panther 65cm 80L Medium Size Check-in")
    assert (it.hsn, it.quantity, it.unit_price, it.net_amount) == ("42022290", D("1"), D("3123.73"), D("3123.73"))
    assert it.discount is None                     # this invoice has no Discount column
    assert [(t.tax_type, t.rate, t.amount) for t in it.taxes] == [("IGST", D("18"), D("562.27"))]
    assert it.total_amount == D("3686.00")
    assert (it.asin, it.sku) == ("B0GHFG2W71", "SC-BPANTH-6601-(M24)Skyblue")
    assert inv.source_tax_total == D("562.27")
    assert inv.source_grand_total == D("3686.00")
    assert inv.amount_in_words == "Three Thousand Six Hundred Eighty-six only"


# ---------------------------------------------------------------- PGVN-982 (real)
def test_982_billing(extracted):
    b = extracted("PGVN-982").billing
    assert b.name == "tsering lhamo"
    assert b.lines == ["Phodho complex polo ground,Leh, Leh"]
    assert (b.city, b.state, b.pincode, b.state_code) == ("leh", "LADAKH", "194101", "38")


def test_982_product_plus_zero_shipping_line(extracted):
    inv = extracted("PGVN-982")
    assert [i.kind for i in inv.items] == ["product", "charge"]
    p, ship = inv.items
    assert (p.hsn, p.unit_price, p.discount, p.net_amount, p.total_amount) == \
        ("42022290", D("2288.14"), D("0.00"), D("2288.14"), D("2700.00"))
    assert p.taxes[0].amount == D("411.86")
    assert ship.description == "Shipping Charges"
    assert (ship.unit_price, ship.discount, ship.net_amount, ship.total_amount) == \
        (D("33.90"), D("-33.90"), D("0.00"), D("0.00"))
    assert ship.quantity is None and ship.hsn == ""
    assert (inv.order_number, inv.invoice_date) == ("402-1148345-8525147", date(2026, 12, 12))
    assert (inv.source_tax_total, inv.source_grand_total) == (D("411.86"), D("2700.00"))
    assert inv.amount_in_words == "Two Thousand Seven Hundred only"


# ---------------------------------------------------------------- intra-state (real)
def test_in30_cgst_sgst_split_per_line(extracted):
    inv = extracted("IN-30")
    p, ship = inv.items
    assert [(t.tax_type, t.rate, t.amount) for t in p.taxes] == \
        [("CGST", D("9"), D("152.47")), ("SGST", D("9"), D("152.47"))]
    assert [(t.tax_type, t.amount) for t in ship.taxes] == [("CGST", D("6.10")), ("SGST", D("6.10"))]
    assert (ship.net_amount, ship.total_amount) == (D("67.80"), D("80.00"))
    assert (inv.source_tax_total, inv.source_grand_total) == (D("317.14"), D("2079.00"))
    assert inv.billing.state_code == "33"


def test_1006_discount(extracted):
    it = extracted("PGVN-1006").items[0]
    assert (it.unit_price, it.discount, it.net_amount) == (D("7289.84"), D("-253.40"), D("7036.44"))
    assert [t.amount for t in it.taxes] == [D("633.28"), D("633.28")]


# ---------------------------------------------------------------- structure (synthetic)
HEADER = ["Sl.\nNo", "Description", "Unit\nPrice", "Discount", "Qty", "Net\nAmount",
          "Tax\nRate", "Tax\nType", "Tax\nAmount", "Total\nAmount"]


def _row(sl, desc, price, disc, qty, net, tax, total):
    return [sl, desc, price, disc, qty, net, "18%", "IGST", tax, total]


def test_multiple_products_synthetic():
    """SYNTHETIC – no real multi-product sample exists yet."""
    table = [HEADER,
             _row("1", "DUMMY ITEM A\nHSN:42022290", "₹100.00", "₹0.00", "2", "₹200.00", "₹36.00", "₹236.00"),
             _row("2", "DUMMY ITEM B\nHSN:42021250", "₹50.00", "-₹5.00", "1", "₹45.00", "₹8.10", "₹53.10"),
             ["TOTAL:", None, None, None, None, None, None, None, "₹44.10", "₹289.10"]]
    inv = AmazonInvoice()
    extract_items(RawPdf([RawPage("", [], [], [table])]), inv)
    assert [(i.description, i.hsn, i.quantity) for i in inv.items] == \
        [("DUMMY ITEM A", "42022290", D("2")), ("DUMMY ITEM B", "42021250", D("1"))]
    assert inv.source_grand_total == D("289.10")


def test_multi_page_table_continues_synthetic():
    """SYNTHETIC – item rows continue on page 2 without a repeated header."""
    p1 = [HEADER, _row("1", "DUMMY A\nHSN:42022290", "₹10.00", "₹0.00", "1", "₹10.00", "₹1.80", "₹11.80")]
    p2 = [_row("2", "DUMMY B\nHSN:42022290", "₹20.00", "₹0.00", "1", "₹20.00", "₹3.60", "₹23.60"),
          ["TOTAL:", None, None, None, None, None, None, None, "₹5.40", "₹35.40"]]
    inv = AmazonInvoice()
    extract_items(RawPdf([RawPage("", [], [], [p1]), RawPage("", [], [], [p2])]), inv)
    assert len(inv.items) == 2 and inv.source_grand_total == D("35.40")


def test_misaligned_tax_cells_raise():
    cols = {"description": 1, "net_amount": 5, "tax_rate": 6, "tax_type": 7, "tax_amount": 8, "total_amount": 9}
    bad = _row("1", "X\nHSN:1234", "₹1", "₹0", "1", "₹1.00", "₹0.18\n₹0.10", "₹1.18")
    with pytest.raises(ExtractionError):
        parse_item_row(bad, cols)


def test_non_amazon_pdf_rejected(text_pdf):
    with pytest.raises(ExtractionError, match="Amazon"):
        extract_invoice(text_pdf)
