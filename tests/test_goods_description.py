"""Description of Goods: 'PC + PRODUCT TYPE + PIECES + BRAND' (no material), unit SET for sets.
Reference: printed invoice AMZ/1406/26-27 – "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER", Quantity "1 SET".

Titles are copied verbatim from the real Amazon supplier invoices (invoice no. in the comment).
Cases with a missing part are real titles with that part removed – marked DERIVED."""
import pytest

from src.field_mapper import PC_STOCK_ITEMS, goods_description

REAL = {
    # PGVN-1000 – polypropylene, single
    "pp_single": ("AMERICAN TRAVELLER Fly 55cm 48L Small Size Cabin Luggage Trolley Bag for Travel | Hard Shell "
                  "Polypropylene Suitcase | 8 Wheels 360° Spinner | TSA-Type Lock | Dual disc | 5-Year Warranty "
                  "(Rgold) | B0GLPXY9NP ( AT-S20-8022-TFLY-RGold )",
                  "PC LUGGAGE 20INCH"),
    # PGVN-982 – polycarbonate, single
    "pc_single": ("AMERICAN TRAVELLER Marble2.0 55cm 40L Small Size Cabin Luggage Trolley Bag for Travel | Hard Shell "
                  "Polycarbonate Suitcase | 8 Wheels 360° Spinner | TSA-Type Lock | Dual disc | 5-Year Warranty "
                  "(Beige) | B0G1H4GL4L ( Marble-8400-Beige-20(S) )",
                  "PC LUGGAGE 20INCH"),
    # PGVN-1004 – ABS, single
    "abs_single": ("AMERICAN TRAVELLER Spider 2.0 56cm 30L Small Size Cabin Luggage Trolley Bag for Travel | Hard Shell "
                   "ABS Suitcase | 8 Wheels 360° Spinner | TSA-Type Lock | Telescopic Handle | 5-Year Warranty "
                   "(Skyblue) | B0GN9P2WRD ( 8807-20S-AT-SPIDER2-SKYBLUE )",
                   "PC LUGGAGE 20INCH"),
    # PGVN-1003 – polypropylene, set of 3
    "pp_set3": ("AMERICAN TRAVELLER Pro 2.0 Set of 3 Trolley Bags for Travel (Cabin+Medium+Large) 55cm+65cm+75cm | "
                "Hard Shell Polypropylene Suitcase | 8 Wheels 360° Spinner | TSA-Type Lock | 5-Year Warranty (Mgreen) "
                "| B0F6KJVBKM ( TPro2-MGreen-3 )",
                "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER"),
    # PGVN-1006 – ABS, set of 3 ("Hard Case ABS Luggage Suitcase")
    "abs_set3": ("AMERICAN TRAVELLER Rockstar Set of 3 Trolley Bags for Travel (Cabin+Medium+Large) 54cm+65cm+74cm | "
                 "Hard Case ABS Luggage Suitcase | 8 Wheels 360° Spinner | TSA-Type Lock | 5-Year Warranty (Grey) | "
                 "B0GJ625PV3 ( AT-RockStar-9008-3Black Grey )",
                 "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER"),
    # PGVN-1008 – polycarbonate, set of 3
    "pc_set3": ("AMERICAN TRAVELLER Rainbow Paint Set of 3 Trolley Bags for Travel (Cabin+Medium+Large) "
                "56cm+66cm+76cm | Hard Case Polycarbonate Luggage Suitcase | 8 Wheels 360° Spinner | 5-Year Warranty "
                "(Darkgrey) | B0HDZF7FP5 ( 6008-3-AT-RAINBOW-DARKGBREY )",
                "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER"),
    # PGVN-991 – material without the word "Suitcase"
    "pp_no_suitcase_word": ("AMERICAN TRAVELLER Explore 64cm 55L Medium Size Check-in Luggage Trolley Bag for Travel | "
                            "Hard Shell Polypropylene | 8 Wheels 360° Spinner |TSA-Type Lock|Telescopic Handle|5-Year "
                            "Warranty (Sand Beige) | B0GWVS3JBN ( AT-TExpo-8023-M24Sand Beige )",
                            "PC LUGGAGE BAG 24"),
}


@pytest.mark.parametrize("case", list(REAL))
def test_real_titles(case):
    title, expected = REAL[case]
    g = goods_description(title)
    assert g.text == expected and g.review == []
    assert g.text.startswith("PC ") and g.text in PC_STOCK_ITEMS
    for material in ("POLYPROPYLENE", "POLYCARBONATE", "ABS"):
        assert material not in g.text


def test_set_count_is_pieces_not_invoice_quantity():
    g = goods_description(REAL["pp_set3"][0])
    assert g.pieces == 3 and "3PCS SETS" in g.text and "1PC" not in g.text


def test_other_brand_is_not_replaced_and_is_flagged():
    # PGVN-990 – SKYCARRY brand
    g = goods_description("SKYCARRY Black Panther 65cm 80L Medium Size Check-in Luggage Trolley Bag for Travel | "
                          "Hard Shell ABS Suitcase |8 Wheels 360° Spinner|TSA-Type Lock|Dual disc|Telescopic Handle|"
                          "3-Year Warranty (Skyblue) | B0GHFG2W71 ( SC-BPANTH-6601-(M24)Skyblue )")
    assert g.text == "PC LUGGAGE BAG 24"
    assert any("SKYCARRY" in r for r in g.review)


def test_title_without_material():
    # DERIVED from PGVN-1000 with the material removed
    g = goods_description("AMERICAN TRAVELLER Fly 55cm 48L Small Size Cabin Luggage Trolley Bag for Travel | "
                          "Hard Shell Suitcase | 8 Wheels 360° Spinner")
    assert g.text == "PC LUGGAGE 20INCH" and g.review == []     # material is not printed


def test_missing_piece_count_and_type_are_not_invented():
    # DERIVED from PGVN-1003 with product words and piece count removed
    g = goods_description("AMERICAN TRAVELLER Pro 2.0 Cabin+Medium+Large 55cm+65cm+75cm | Hard Shell Polypropylene")
    assert g.text == "PC AMERICAN TRAVELLER" and g.pieces is None
    assert any("pieces" in r for r in g.review) and any("Product type" in r for r in g.review)


def test_example_format_when_material_absent_in_set():
    # DERIVED from PGVN-1003 with the material removed -> matches the reference example exactly
    g = goods_description("AMERICAN TRAVELLER Pro 2.0 Set of 3 Trolley Bags for Travel (Cabin+Medium+Large) | "
                          "Hard Shell Suitcase")
    assert g.text == "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER"


def test_review_warning_until_user_edits(extracted):
    """Validator flags the automatic SKYCARRY text; once the user edits the description it is accepted."""
    from src.invoice_processor import apply_output_rules
    from src.validator import validate_business
    inv = extracted("PGVN-990")
    apply_output_rules(inv)
    assert inv.items[0].description == "PC LUGGAGE BAG 24"
    assert any("Brand is SKYCARRY" in i.message for i in validate_business(inv))
    inv.items[0].description = "PC LUGGAGE BAG 24 SKYCARRY"                  # user's manual edit
    assert not any("Brand is SKYCARRY" in i.message for i in validate_business(inv))


def test_reference_invoice_1406_format(extracted):
    """Printed invoice AMZ/1406/26-27: PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER, Quantity 1 SET, per SET.
    Checked on the real PGVN-1006 set invoice (Set of 3) rendered through the GST PDF generator."""
    import io
    from datetime import date
    import pdfplumber
    from src.field_mapper import build_document
    from src.invoice_processor import apply_output_rules
    from src.models import OutputMeta
    from src.pdf_generator import render
    inv = extracted("PGVN-1006")
    apply_output_rules(inv)
    it = inv.items[0]
    assert (it.description, it.unit, it.quantity) == ("PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER", "SET", 1)
    doc = build_document(inv, OutputMeta("AMZ/1407/26-27", date(2026, 12, 19)))
    assert doc.lines[0].unit == "SET" and doc.unit == "SET"
    with pdfplumber.open(io.BytesIO(render(doc))) as pdf:
        text = pdf.pages[0].extract_text()
    row = next(l for l in text.splitlines() if l.startswith("1 PC LUGGAGE"))
    assert "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER" in row and "1 SET" in row and row.count("SET") >= 3
    assert "Total 1 SET" in text


def test_single_piece_keeps_pcs(extracted):
    from src.invoice_processor import apply_output_rules
    inv = extracted("PGVN-982")
    apply_output_rules(inv)
    assert (inv.items[0].description, inv.items[0].unit) == ("PC LUGGAGE 20INCH", "PCS")


def test_charge_with_different_gst_rate_is_not_merged(extracted):
    """DERIVED from IN-30: if the shipping GST rate differed from the product, it must not be merged."""
    from decimal import Decimal
    from src.invoice_processor import apply_output_rules
    inv = extracted("IN-30")
    for t in inv.items[1].taxes:
        t.rate = Decimal("6")
    apply_output_rules(inv)
    assert len(inv.items) == 2 and inv.items[1].description == "Shipping Charges" and inv.items[1].include


SOFT_SET = ("AMERICAN TRAVELLER Pioneer Set of 3 Soft Case Trolley Bags for Travel (Cabin+Medium+Large) 55cm+65cm+75cm | "
            "Soft Case Polyester Luggage | 4 Wheels | 3-Year Warranty (Blue) | B0GTEST123 ( AT-SOFT-3 )")           # DERIVED


def test_soft_names_are_exact_tally_items_without_brand():
    from src.field_mapper import SOFT_STOCK_ITEMS
    g = goods_description(SOFT_SET)
    assert g.text == "SOFT LUGGAGE 3PCS SETS" and g.case_kind == "SOFT" and g.review == [] and g.text in SOFT_STOCK_ITEMS
    assert "AMERICAN" not in g.text


@pytest.mark.parametrize("title,expected", [
    ("AMERICAN TRAVELLER Pioneer 55cm 40L Small Size Cabin Soft Case Luggage Trolley Bag", "SOFT LUGGAGE 20INCH"),
    ("AMERICAN TRAVELLER Pioneer 65cm 70L Medium Size Check-in Soft Case Luggage Trolley Bag", "SOFT LUGGAGE 24INCH"),
    ("AMERICAN TRAVELLER Pioneer 75cm 90L Large Size Check-in Soft Case Luggage Trolley Bag", "SOFT LUGGAGE 28INCH"),
    ("AMERICAN TRAVELLER Pioneer 56cm Soft-Case Trolley Bag", "SOFT LUGGAGE 20INCH"),               # cm only
    ("AMERICAN TRAVELLER Pioneer 66cm Softcase Luggage Trolley Bag", "SOFT LUGGAGE 24INCH"),
    ("AMERICAN TRAVELLER Pioneer 76cm Soft Sided Luggage Trolley Bag", "SOFT LUGGAGE 28INCH"),
    ("AMERICAN TRAVELLER Pioneer Set of 2 Soft Case Luggage Trolley Bags 55cm+65cm", "SOFT LUGGAGE 2PCS SET 20 & 24 INCH"),
    ("AMERICAN TRAVELLER Pioneer Set of 2 Soft Case Luggage Trolley Bags 65cm+75cm", "SOFT LUGGAGE 2PCS SETS"),
    ("AMERICAN TRAVELLER NXST Set of 3 Soft Case Luggage Trolley Bags NXST15", "SOFT LUGGAGE 3PCS SET NXST15 STANDARD"),
    ("AMERICAN TRAVELLER NXST Set of 3 Soft Case Luggage Trolley Bags NXST80", "SOFT LUGGAGE 3PCS SET NXST80 STANDARD"),
])
def test_soft_case_picks_the_exact_tally_stock_item(title, expected):
    from src.field_mapper import SOFT_STOCK_ITEMS
    g = goods_description(title)
    assert g.text == expected and expected in SOFT_STOCK_ITEMS and g.review == []


def test_soft_size_missing_or_conflicting_is_flagged_never_guessed():
    g = goods_description("AMERICAN TRAVELLER Pioneer Soft Case Luggage Trolley Bag")
    assert g.text == "SOFT LUGGAGE" and any("Size" in r for r in g.review) and any("not one of the Tally" in r for r in g.review)
    g = goods_description("AMERICAN TRAVELLER Pioneer 65cm Small Size Cabin Soft Case Luggage Trolley Bag")
    assert g.text == "SOFT LUGGAGE 20INCH" and any("please confirm the size" in r for r in g.review)


def test_soft_set_of_four_is_not_in_the_list_so_it_is_flagged():
    g = goods_description("AMERICAN TRAVELLER Pioneer Set of 4 Soft Case Luggage Trolley Bags")
    assert g.text == "SOFT LUGGAGE 4PCS SETS" and any("not one of the Tally" in r for r in g.review)


def test_hard_case_unchanged_and_unrelated_soft_words_stay_PC():
    assert goods_description(REAL["pp_single"][0]).text == "PC LUGGAGE 20INCH"
    g = goods_description("AMERICAN TRAVELLER Fly 55cm Cabin Luggage Trolley Bag | Hard Shell Suitcase | Soft Touch Handle")
    assert g.text == "PC LUGGAGE 20INCH" and g.review == []       # "soft touch" is not a soft case


def test_title_with_both_hard_and_soft_case_is_flagged_and_stays_PC():
    g = goods_description("AMERICAN TRAVELLER Duo 55cm Luggage Trolley Bag | Hard Case shell with Soft Case front pocket")
    assert g.text.startswith("PC LUGGAGE") and any("both hard and soft" in r for r in g.review)


@pytest.mark.parametrize("inch,item", [(20, 20), (21, 20), (22, 20), (23, 24), (24, 24), (25, 24), (26, 28), (27, 28), (28, 28)])
def test_soft_inch_bands_small_20_22_medium_23_25_large_26_28(inch, item):
    g = goods_description(f"AMERICAN TRAVELLER Pioneer {inch} Inch Soft Case Luggage Trolley Bag")
    assert g.text == f"SOFT LUGGAGE {item}INCH" and g.review == []


@pytest.mark.parametrize("inch", [14, 19, 29, 32])
def test_soft_inch_outside_the_bands_is_flagged_not_guessed(inch):
    g = goods_description(f"AMERICAN TRAVELLER Pioneer {inch}\" Soft Case Luggage Trolley Bag")
    assert g.text == "SOFT LUGGAGE" and any("outside the soft-case sizes" in r for r in g.review)


def test_soft_inch_beats_word_and_cm_and_a_clash_is_flagged():
    g = goods_description("AMERICAN TRAVELLER Pioneer 24 inch 65cm Medium Size Soft Case Luggage Trolley Bag")
    assert g.text == "SOFT LUGGAGE 24INCH" and g.review == []
    g = goods_description("AMERICAN TRAVELLER Pioneer 22 inch Medium Size Soft Case Luggage Trolley Bag")
    assert g.text == "SOFT LUGGAGE 20INCH" and any("not consistent" in r for r in g.review)


@pytest.mark.parametrize("title,expected", [
    ("AMERICAN TRAVELLER Fly 55cm Small Size Cabin Luggage Trolley Bag | Hard Shell Polycarbonate Suitcase", "PC LUGGAGE 20INCH"),
    ("AMERICAN TRAVELLER Fly 65cm Medium Size Check-in Luggage Trolley Bag | Hard Shell Polypropylene Suitcase", "PC LUGGAGE BAG 24"),
    ("AMERICAN TRAVELLER Fly 75cm Large Size Check-in Luggage Trolley Bag | Hard Shell ABS Suitcase", "PC LUGGAGE BAG 28 INCH"),
    ("AMERICAN TRAVELLER Fly 24 Inch Luggage Trolley Bag | Hard Shell Suitcase", "PC LUGGAGE BAG 24"),
    ("AMERICAN TRAVELLER Duo Set of 2 Trolley Bags | Hard Shell Polycarbonate Suitcase", "PC LUGGAGE 2PCS SET"),
    ("AMERICAN TRAVELLER Pro Set of 3 Trolley Bags | Hard Shell Suitcase", "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER"),
    ("AMERICAN TRAVELLER Pro Set of 4 Trolley Bags | Hard Shell Suitcase", "PC LUGGAGE 4 PCS SETS"),
    ("AMERICAN TRAVELLER Pro Set of 5 Trolley Bags | Hard Shell Suitcase", "PC LUGGAGE BAG 5PCS SET"),
])
def test_hard_case_picks_the_exact_tally_pc_item_whatever_the_material(title, expected):
    g = goods_description(title)
    assert g.text == expected and expected in PC_STOCK_ITEMS and g.review == []


def test_pc_single_without_size_or_unlisted_count_is_flagged():
    g = goods_description("AMERICAN TRAVELLER Fly Luggage Trolley Bag | Hard Shell Suitcase")
    assert g.text == "PC LUGGAGE" and any("not one of the Tally PC" in r for r in g.review)
    g = goods_description("AMERICAN TRAVELLER Pro Set of 6 Trolley Bags | Hard Shell Suitcase")
    assert g.text == "PC LUGGAGE 6PCS SETS" and any("not one of the Tally PC" in r for r in g.review)
