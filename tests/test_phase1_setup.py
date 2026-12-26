import importlib

import config


def test_dependencies_import():
    for mod in ("pdfplumber", "pymupdf", "openpyxl", "reportlab", "dateutil", "fastapi", "uvicorn", "multipart"):
        importlib.import_module(mod)


def test_dirs_and_modules():
    config.ensure_dirs()
    for d in (config.INPUT_DIR, config.TEMPLATE_DIR, config.GST_PDF_DIR,
              config.EXCEL_OUTPUT_DIR, config.REPORTS_DIR, config.LOG_DIR):
        assert d.is_dir()
    for m in ("filename_parser", "pdf_extractor", "invoice_processor", "field_mapper",
              "gst_calculator", "pdf_generator", "excel_generator", "validator"):
        importlib.import_module(f"src.{m}")


def test_company_details_not_invented():
    # Every company value must appear verbatim on the approved reference invoice.
    import pdfplumber
    with pdfplumber.open(config.REFERENCE_INVOICE_PDF) as pdf:
        ref = " ".join((pg.extract_text() or "") for pg in pdf.pages)
    for key, value in config.COMPANY_DETAILS.items():
        assert value and value in ref, f"{key} not found on the reference invoice"
    assert config.DECLARATION_TEXT in ref.replace("\n", " ")
    assert config.FOOTER_TEXT in ref
