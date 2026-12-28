# Amazon Invoice Automation

Converts ONE Amazon supplier-copy invoice PDF at a time into a NEW JOTHI STORES LLP GST Tax Invoice PDF and
exactly one entry in the master `DayBook.xlsx`. Extraction is deterministic (pdfplumber + regex); no AI or external
API is used. The web application has an **Admin** and a **User** experience (React + FastAPI).

## Run (Windows, Python 3.11+, Node 20+)

One-time setup:
```powershell
cd C:\projects\amazon_invoice_poc
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
npm --prefix source ci
npm --prefix source run build          # builds web/
python -m backend.manage create-admin admin   # asks for the password (hidden); never stored in code
```

Production – ONE command, one process (API + built React app) at http://127.0.0.1:8000:
```powershell
python -m backend
```
Optional environment variables: `APP_HOST`, `APP_PORT`, `APP_SECRET_KEY` (otherwise a key file is generated in
`instance/`), `APP_COOKIE_SECURE=1` (behind HTTPS), `APP_SESSION_IDLE_MINUTES` (30), `APP_SESSION_MAX_HOURS` (12),
`APP_INSTANCE_DIR`.

Development (separate processes):
```powershell
python -m backend --dev                  # API with auto-reload on :8000
npm --prefix source run dev            # Vite on http://localhost:5173, proxies /api to :8000
```
Tests: `pytest` (backend + business logic) and `npm --prefix source test` (frontend).

## Roles
| | Admin | User |
|---|---|---|
| Upload, review, confirm, generate an invoice | yes | yes |
| Download a GST invoice PDF | any invoice | own invoices |
| Invoice history | all invoices, owner shown | own invoices only |
| DayBook management and `DayBook.xlsx` download | yes | no |
| Users, settings (read-only company/GST), logs, errors, audit trail | yes | no |

Roles are enforced by the server on every endpoint (the UI only hides what would fail). Ownership is recorded when a
user uploads; historical invoices have no reliable owner, so only admins see them ("unassigned").

## Security
Passwords: scrypt with a per-user salt. Sessions: opaque random token in an HttpOnly, SameSite=Strict cookie, stored
server-side as an HMAC (30 min idle / 12 h absolute, revoked on logout, password change or deactivation). Lockout after
5 failed sign-ins. The signing key and user database live in `instance/` (git-ignored) or `APP_SECRET_KEY`.

## Architecture
`source/` (React (screen source; built into `web/`), TypeScript, Vite, Tailwind, shadcn-style components) talks to `backend/api/` (thin FastAPI layer).
The API only calls the existing modules below; no business rule or calculation is duplicated in the API or in React.

## Modules (`src/`)
| Module | Responsibility |
|---|---|
| `upload_handler.py` | PDF sanity checks, safe storage |
| `filename_parser.py` | `PGVN-990_<ref>_SHIPMENT_supplier_copy.pdf` → parts + eligibility |
| `pdf_extractor.py` | Column-split text + table parsing → `AmazonInvoice` |
| `models.py` | Dataclasses (Decimal money) |
| `gst_calculator.py` | Decimal helpers, Indian number format, amount in words, FY |
| `gst_states.py` | GST state-code table (cross-check/display only) |
| `validator.py` | Extraction / financial / business checks (never modifies data) |
| `field_mapper.py` | Review-table mapping, buyer block, `GSTDocument`, Excel columns |
| `pdf_generator.py` | GST invoice renderer (reference layout, multi-page) |
| `excel_generator.py` | DayBook register: read, next Vch No., append before Total, duplicates, backup, locks |
| `invoice_register.py` | Duplicate protection (`output/reports/invoice_register.json`) |
| `invoice_processor.py` | Orchestration (extract, separate PDF / Excel generation); optional local-AI hook (not wired) |
| `invoice_history.py` | Processed-invoice history for Dashboard / History (one record per Amazon invoice) |

## Description of Goods
`PC + PRODUCT TYPE + PIECES + BRAND` (no material), e.g. `PC LUGGAGE 1PC AMERICAN TRAVELLER` (Qty `1 PCS`),
`PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER` (Qty `1 SET`, per `SET`) – built from words in the Amazon title (`field_mapper.goods_description`).
Missing parts are left out and flagged in Step 4; another brand (e.g. SKYCARRY) is kept and flagged.
Editable in the review table; the full Amazon title stays in the `Amazon Description` field.

## Data sources
- Company header, GSTIN, contact, e-mail, declaration, footer: copied verbatim from the reference invoice
  (`config.py`); a test fails if any of them stops matching the reference PDF.
- Everything else comes from the uploaded Amazon invoice or from user input on the review screen.

## Master register – DayBook.xlsx
One register for all invoices, in the user's Tally DayBook format (sheet `AMAZON SALES Register`):

| Date | Particulars | Vch Type | Vch No. | Debit Amount | Credit Amount |
|---|---|---|---|---|---|
| GST invoice date | `PGVN-990-CUSTOMER NAME` (editable) | AMAZON SALES | `AMZ/<n>/<FY>` | confirmed invoice total | blank |

- `templates/DayBook.xlsx` – original (79 December entries, AMZ/1328–AMZ/1406); only ever read.
- `output/excel/DayBook.xlsx` – master, created from the original at start-up with the old records removed (it holds only
  invoices confirmed in this application; numbering continues from AMZ/1407); one row appended per confirmed invoice.
- Vch No. = GST invoice number; it continues automatically from the highest Vch No. in DayBook (+1).
- The new row is inserted where the Total row was, styled like the previous entry; the Total row moves down
  (A:D merge and borders kept) and becomes `=SUM(E<first>:E<last>)` (Excel recalculates on open).
- Duplicates: an Amazon invoice number already in Particulars (or a Vch No. already used) is refused; an
  identical re-save is a no-op. Invoices already in DayBook re-use their Vch No. for the PDF.
- Backup before every change (`output/excel/backups/`, last 30), temp file + atomic replace, verification.
- DayBook open in Excel → "Partially completed" (PDF kept, register untouched) → close Excel → Retry.
- "Download DayBook.xlsx" is available to admins (Dashboard and DayBook pages).

## Tests
`tests/fixtures/real/` holds four real Amazon supplier copies (PGVN-982, PGVN-990, IN-30, PGVN-1006) used as
extraction evidence; they contain customer data and are git-ignored. Tests marked SYNTHETIC (multi-product,
multi-page) use dummy values only because no real sample of that shape exists yet.

## Logging
`logs/app.log` – invoice numbers, page/line counts, issue counts, output filenames. No names, addresses or GSTINs.

## Scanned PDFs (optional OCR) – OFF by default
Digital Amazon PDFs are read directly (pdfplumber). A **scanned** PDF (pages without text) is refused with a clear
message unless OCR is turned on in **Admin → Settings → Scanned PDFs (OCR)** (password required, audited) or with
`APP_OCR_ENABLED=1` (used only while no admin choice is saved).

* Engine: Tesseract OCR 5.x (`C:\Program Files\Tesseract-OCR\tesseract.exe`, or set `APP_TESSERACT_CMD`) with the
  `eng` language, plus `pytesseract` and `opencv-python-headless` (see requirements.txt). No external service.
* `src/ocr_fallback.py` OCRs only the scanned pages and builds an in-memory PDF that the **unchanged** extractor reads;
  the uploaded file is stored unchanged. Extraction, GST, validation, PDF and DayBook code are not modified.
* Nothing is calculated or guessed. The only text changes are removing a currency mark in front of a complete amount
  (the rupee sign is recognised by its measured shape – Amazon prints old-style figures) and stray punctuation after
  it; every change is reported. An unreadable amount is left blank for the reviewer.
* Every OCR amount is highlighted; every financial or uncertain value must be ticked in the OCR check list and the
  user must confirm "I compared all amounts with the original PDF". The server refuses confirm/generate otherwise.
* Speed: about 8–10 s per scanned page. Good results need straight, 300 dpi, black-on-white scans; poorer scans
  usually stop with a clear "OCR could not read this scan reliably" message.
