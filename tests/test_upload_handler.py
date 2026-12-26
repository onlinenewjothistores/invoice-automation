import pymupdf
import pytest

import config
from src.upload_handler import UploadError, sanitize_filename, save_upload, validate_and_inspect

NAME = "TEST-001_000000000000000_SHIPMENT_supplier_copy.pdf"


def test_valid_text_pdf(text_pdf):
    r = validate_and_inspect(NAME, text_pdf)
    assert r.page_count == 1
    assert r.has_text_layer and not r.needs_ocr
    assert r.warnings == []


def test_scanned_page_flagged(mixed_pdf):
    r = validate_and_inspect(NAME, mixed_pdf)
    assert r.page_count == 2
    assert r.scanned_pages == [2]
    assert r.needs_ocr and r.warnings


@pytest.mark.parametrize("name,data,msg", [
    ("invoice.txt", b"%PDF-1.7", "Only .pdf"),
    (NAME, b"", "empty"),
    (NAME, b"PK\x03\x04 not a pdf", "%PDF header"),
    (NAME, b"%PDF-1.7\n garbage", "could not be opened"),
])
def test_rejects_bad_files(name, data, msg):
    with pytest.raises(UploadError, match=msg):
        validate_and_inspect(name, data)


def test_rejects_oversize(monkeypatch, text_pdf):
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 0.0001)
    with pytest.raises(UploadError, match="limit"):
        validate_and_inspect(NAME, text_pdf)


def test_rejects_too_many_pages(monkeypatch, make_pdf):
    monkeypatch.setattr(config, "MAX_PDF_PAGES", 2)
    with pytest.raises(UploadError, match="pages"):
        validate_and_inspect(NAME, make_pdf(["DUMMY page text here"] * 3))


def test_rejects_encrypted(text_pdf):
    doc = pymupdf.open(stream=text_pdf, filetype="pdf")
    enc = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    with pytest.raises(UploadError, match="password"):
        validate_and_inspect(NAME, enc)


def test_sanitize_keeps_invoice_name_and_strips_paths():
    assert sanitize_filename(NAME) == NAME
    assert sanitize_filename(r"..\..\evil\x y.pdf") == "x_y.pdf"
    with pytest.raises(UploadError):
        sanitize_filename("../")


def test_save_upload_stores_file(tmp_path, text_pdf):
    r = save_upload(NAME, text_pdf, dest_dir=tmp_path)
    assert r.stored_path == tmp_path / NAME
    assert r.stored_path.read_bytes() == text_pdf
    # re-upload of same name replaces, does not duplicate
    save_upload(NAME, text_pdf, dest_dir=tmp_path)
    assert len(list(tmp_path.iterdir())) == 1
