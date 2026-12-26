"""Central configuration. No business data is hardcoded here beyond paths and switches.

Company details (address, GSTIN, bank, etc.) MUST come from the approved
NEW JOTHI STORES LLP reference sample. They stay None until supplied, and the
PDF generator refuses to run while any required value is missing.
"""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

INPUT_DIR = BASE_DIR / "input" / "invoices"
TEMPLATE_DIR = BASE_DIR / "templates"
# Original DayBook register (Tally export, user-supplied 2026-12-23). Only ever READ – never written.
EXCEL_TEMPLATE_PATH = TEMPLATE_DIR / "DayBook.xlsx"

OUTPUT_DIR = BASE_DIR / "output"
GST_PDF_DIR = OUTPUT_DIR / "gst_pdf"
EXCEL_OUTPUT_DIR = OUTPUT_DIR / "excel"
REPORTS_DIR = OUTPUT_DIR / "reports"
LOG_DIR = BASE_DIR / "logs"

# POC scope: only these statuses / document types are processed.
ALLOWED_STATUSES = {"SHIPMENT", "CANCEL"}        # CANCEL files are processed exactly like SHIPMENT files (owner decision)
ALLOWED_DOC_TYPES = {"supplier_copy"}

# Tolerance for financial cross-checks (rounding differences), in rupees.
AMOUNT_TOLERANCE = "0.01"

REFERENCE_DIR = TEMPLATE_DIR / "reference"
REFERENCE_INVOICE_PDF = REFERENCE_DIR / "Sales_AMZ_1333_26-27.pdf"
ICON_DIR = REFERENCE_DIR / "icons"

# Copied verbatim from the approved reference invoice (Sales_AMZ_1333_26-27.pdf).
# tests/test_phase1_setup.py verifies every value still appears in that PDF.
# PAN and bank details are NOT printed on the reference, so they are not used.
COMPANY_DETAILS: dict[str, str | None] = {
    "name": "NEW JOTHI STORES LLP",
    "address": "NO:25 MALAYAPERUMAL STREET, PARRYS ,CHENNAI -600001",
    "address_line2": "Tamil Nadu - 600001, India",
    "gstin": "33AAUFN0883C1Z7",
    "state_name": "Tamil Nadu",
    "state_code": "33",
    "contact": "044-42323508,9840123400,9840786400",
    "email": "newjothi68@gmail.com",
}
DECLARATION_TEXT = (
    "We declare that this invoice shows the actual price of the goods described "
    "and that all particulars are true and correct."
)
FOOTER_TEXT = "This is a Computer Generated Invoice"
UNIT_OF_MEASURE = "PCS"                 # as printed on the reference ("1 PCS", per "PCS")

# ---- Output invoice numbering (reference: AMZ/1333/26-27) ----
OUTPUT_INVOICE_PREFIX = "AMZ"
OUTPUT_PDF_NAME = "Sales_{invoice_no_safe}.pdf"   # reference file: Sales_AMZ_1333_26-27.pdf

# Buyer block follows the reference spacing (user decision 2026-12-23), original letter case kept:
#   "PGVN-990-Prasad S. Shetty / ..."  and address parts joined with "," (no spaces).
BUYER_TITLE_SEPARATOR = "-"
BUYER_ADDRESS_SEPARATOR = ","

# ---- Excel ----
INVOICE_REGISTER_PATH = OUTPUT_DIR / "reports" / "invoice_register.json"

LOG_LEVEL = logging.INFO


def setup_logging() -> logging.Logger:
    """Configure app-wide logging once. Logs never contain customer PII by design;
    modules log invoice numbers and statuses, not names or addresses."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("invoice_poc")
    if logger.handlers:
        return logger
    logger.setLevel(LOG_LEVEL)
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    fh = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


def ensure_dirs() -> None:
    for d in (INPUT_DIR, TEMPLATE_DIR, GST_PDF_DIR, EXCEL_OUTPUT_DIR, REPORTS_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)


# ---- Phase 2: upload limits ----
MAX_UPLOAD_MB = 20
MAX_PDF_PAGES = 20            # a single Amazon invoice is typically 1–3 pages
MIN_TEXT_CHARS_PER_PAGE = 20  # below this a page is treated as scanned (needs OCR)


# ---- UI ----
APP_NAME = "Amazon Invoice Automation"
APP_VERSION = "0.6.0 (POC)"
HISTORY_PATH = OUTPUT_DIR / "reports" / "invoice_history.json"

# ---- Master register: ONE DayBook workbook, one row appended per confirmed invoice ----
MASTER_WORKBOOK_PATH = EXCEL_OUTPUT_DIR / "DayBook.xlsx"
REGISTER_SHEET = "AMAZON SALES Register"
# The master DayBook holds ONLY invoices confirmed in this app (user decision 2026-12-23): it is created from
# the original template with all earlier records removed. Numbering continues from the original DayBook's
# last voucher (AMZ/1406 -> first new one is 1407). The original template file itself is never modified.
MASTER_START_EMPTY = True
DAYBOOK_START_SERIAL = 1407
REGISTER_VCH_TYPE = "AMAZON SALES"
EXCEL_BACKUP_DIR = EXCEL_OUTPUT_DIR / "backups"
BACKUP_KEEP = 30

# ---- GST invoice display rules ----
# Zero-value charge lines (Shipping Charges fully discounted to 0.00) are not printed (user decision 2026-12-23).
HIDE_ZERO_VALUE_CHARGE_LINES = True
# Non-zero charges (Shipping Charges 67.80 + GST) are added into the product line instead of a separate row,
# keeping the invoice total equal to Amazon / DayBook (user decision 2026-12-24).
MERGE_CHARGES_INTO_PRODUCT = True
# Description of Goods = "PC + PRODUCT TYPE + PIECES + BRAND", no material, e.g.
# "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER" with Quantity "1 SET" (printed invoice AMZ/1406/26-27, 2026-12-24).
GOODS_DESCRIPTION = True


# ---- Optional OCR fallback for scanned PDFs (src/ocr_fallback.py) ----
# OFF by default. It runs only when an uploaded PDF has pages without a text layer AND APP_OCR_ENABLED=1.
# OCR results are never accepted automatically: every OCR invoice must be checked against the original PDF.
OCR_ENABLED = os.environ.get("APP_OCR_ENABLED", "0") == "1"
TESSERACT_CMD = os.environ.get("APP_TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
OCR_LANGUAGE = "eng"
OCR_DPI = 300                    # page image resolution used for OCR
OCR_MIN_CONFIDENCE = 80          # words below this Tesseract confidence (0-100) are flagged for review
OCR_PAGE_TIMEOUT_SECONDS = 60
OCR_MAX_PARALLEL_JOBS = 1        # protects the CPU when several users upload scans at once
