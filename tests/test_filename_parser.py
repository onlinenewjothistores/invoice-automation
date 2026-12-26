import pytest

from src.filename_parser import FilenameError, IneligibleInvoiceError, parse_and_check, parse_filename


@pytest.mark.parametrize("name,prefix,seq,ref,status", [
    ("IN-30_27269167926039_SHIPMENT_supplier_copy.pdf", "IN", "30", "27269167926039", "SHIPMENT"),
    ("PGVN-982_129000839270202_SHIPMENT_supplier_copy.pdf", "PGVN", "982", "129000839270202", "SHIPMENT"),
    ("PGVN-994_1292822726535202_CANCEL_supplier_copy.pdf", "PGVN", "994", "1292822726535202", "CANCEL"),
    ("PGVN-990_129256711950202_SHIPMENT_supplier_copy.pdf", "PGVN", "990", "129256711950202", "SHIPMENT"),
])
def test_parse_examples(name, prefix, seq, ref, status):
    info = parse_filename(name)
    assert (info.invoice_prefix, info.invoice_sequence, info.reference_number, info.status) == \
        (prefix, seq, ref, status)
    assert info.invoice_number == f"{prefix}-{seq}"
    assert info.document_type == "supplier_copy"


def test_uppercase_extension_and_path_are_accepted():
    # Amazon's bulk download uses ".PDF"
    info = parse_and_check(r"C:\x\PGVN-990_129256711950202_SHIPMENT_supplier_copy.PDF")
    assert info.invoice_number == "PGVN-990"


def test_shipment_is_eligible():
    assert parse_and_check("PGVN-982_129000839270202_SHIPMENT_supplier_copy.pdf").status == "SHIPMENT"


def test_cancel_is_eligible_like_shipment():
    assert parse_and_check("PGVN-994_1292822726535202_CANCEL_supplier_copy.pdf").status == "CANCEL"


def test_unknown_status_is_rejected():
    with pytest.raises(IneligibleInvoiceError, match="RETURN"):
        parse_and_check("PGVN-994_1292822726535202_RETURN_supplier_copy.pdf")


def test_other_status_rejected():
    with pytest.raises(IneligibleInvoiceError, match="REFUND"):
        parse_and_check("PGVN-1_123_REFUND_supplier_copy.pdf")


def test_non_supplier_copy_rejected():
    with pytest.raises(IneligibleInvoiceError, match="supplier_copy"):
        parse_and_check("PGVN-990_129256711950202_SHIPMENT_customer_copy.pdf")


@pytest.mark.parametrize("name", [
    "Kagzso_Payslip_Nov_2026.pdf", "invoice.pdf", "PGVN990_123_SHIPMENT_supplier_copy.pdf",
    "PGVN-990_ABC_SHIPMENT_supplier_copy.pdf", "PGVN-990_129256711950202_SHIPMENT_supplier_copy.txt", "",
])
def test_unsupported_filenames(name):
    with pytest.raises(FilenameError):
        parse_filename(name)


@pytest.mark.parametrize("name,prefix", [("CJB1-123_129000839270202_SHIPMENT_supplier_copy.pdf", "CJB1"),
                                         ("maa4-7_129000839270202_CANCEL_supplier_copy.PDF", "MAA4"),
                                         ("IN-30_27269167926039_SHIPMENT_supplier_copy.pdf", "IN")])
def test_prefixes_with_digits_are_accepted(name, prefix):
    info = parse_and_check(name)
    assert info.invoice_prefix == prefix and info.invoice_number.startswith(prefix + "-")


@pytest.mark.parametrize("bad", ["1CJB-123_1_SHIPMENT_supplier_copy.pdf", "-123_1_SHIPMENT_supplier_copy.pdf"])
def test_prefix_must_start_with_a_letter(bad):
    with pytest.raises(FilenameError):
        parse_and_check(bad)
