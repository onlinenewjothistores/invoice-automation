"""Orchestration (UI-independent).

process_upload : filename check -> upload check/store -> extract -> validate
generate_outputs: confirmed invoice + output meta -> GST PDF + Excel (same data)

Optional AI hook: `ExtractionFallback` is the single extension point where a
local model (e.g. Ollama/Qwen) could later fill fields that the deterministic
extractor could not read. It is NOT wired in – no model or API is required.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import config
from src import excel_generator, ocr_fallback, original_daybook, pdf_generator
from src.field_mapper import build_document, goods_description, goods_unit
from src.filename_parser import parse_and_check
from src.invoice_history import InvoiceHistory
from src.invoice_register import InvoiceRegister
from src.gst_calculator import ZERO, q2
from src.models import AmazonInvoice, FilenameInfo, LineItem, OutputMeta
from src.pdf_extractor import ExtractionError, extract_invoice
from src.upload_handler import UploadResult, save_upload
from src.validator import Issue, has_errors, validate_all, validate_output_meta
from src.safe_io import locked

logger = logging.getLogger("invoice_poc.processor")


class ExtractionFallback(Protocol):
    """Future, optional: fill missing fields from raw text with a LOCAL model. Not used today."""
    def fill_missing(self, raw_text: str, invoice: AmazonInvoice, missing: list[str]) -> AmazonInvoice: ...


@dataclass
class ProcessingResult:
    filename: FilenameInfo
    upload: UploadResult
    invoice: AmazonInvoice                 # editable working copy
    original: AmazonInvoice                # baseline shown before user edits (extraction + display rules)
    issues: list[Issue] = field(default_factory=list)
    previous_generation: dict | None = None
    source: AmazonInvoice | None = None    # exactly as extracted from the PDF (before display rules)
    ocr: object | None = None              # src.ocr_fallback.OcrReport when the OCR fallback was used


@dataclass
class OutputResult:
    pdf_path: Path
    excel_path: Path


def _merge_charge(product: LineItem, charge: LineItem) -> bool:
    """Add a non-zero charge (e.g. Shipping Charges) into its product line. Returns False (no merge)
    when the GST structure differs, so the charge stays as its own line and is flagged."""
    p_rates = sorted((t.tax_type, t.rate) for t in product.taxes)
    c_rates = sorted((t.tax_type, t.rate) for t in charge.taxes)
    if p_rates != c_rates or product.quantity in (None, 0):
        return False
    qty = product.quantity
    product.unit_price = q2((product.unit_price or ZERO) + (charge.unit_price or ZERO) / qty)
    if charge.discount:
        product.discount = (product.discount or ZERO) + charge.discount
    product.net_amount = (product.net_amount or ZERO) + (charge.net_amount or ZERO)
    product.total_amount = (product.total_amount or ZERO) + (charge.total_amount or ZERO)
    for t in product.taxes:
        t.amount += next(c.amount for c in charge.taxes if (c.tax_type, c.rate) == (t.tax_type, t.rate))
    return True


def apply_output_rules(invoice: AmazonInvoice) -> None:
    """Approved display rules for the GST invoice. The untouched extraction is kept in
    ProcessingResult.source and shown in the review screen ("Auto formatting").

    * Description of Goods = an exact Tally stock item (PC_STOCK_ITEMS / SOFT_STOCK_ITEMS) chosen from the Amazon title, and the
      quantity unit SET for sets / PCS for single pieces (reference invoice AMZ/1406/26-27).
    * No "Shipping Charges" line on the GST invoice (user decisions 2026-12-23/24):
        - zero-value charges (33.90 - 33.90 = 0.00) are unticked;
        - non-zero charges are added into the preceding product line (rate, taxable value, GST, total),
          so the invoice total still equals the Amazon invoice and the DayBook debit
          (IN-30: 1,999.00 + 80.00 = 2,079.00).
    """
    merged: list[LineItem] = []
    last_product: LineItem | None = None
    for it in invoice.items:
        if it.kind == "product":
            last_product = it
            if config.GOODS_DESCRIPTION:
                g = goods_description(it.description)
                it.unit = goods_unit(g.pieces)                 # "SET" for a 3-piece set, "PCS" for one piece
                if g.text and g.text != it.description:
                    it.source_description = it.description
                    it.description = g.text
            continue
        zero = (it.net_amount or 0) == 0 and (it.total_amount or 0) == 0 and it.tax_total == 0
        if config.HIDE_ZERO_VALUE_CHARGE_LINES and zero:
            it.include = False
        elif config.MERGE_CHARGES_INTO_PRODUCT and not zero and last_product is not None \
                and _merge_charge(last_product, it):
            merged.append(it)
    invoice.items = [it for it in invoice.items if not any(it is m for m in merged)]


def _extract_scanned(data: bytes, scanned_pages: list[int], progress=None):
    """Scanned page(s): optional OCR fallback (src/ocr_fallback.py), then the SAME extractor as digital PDFs.
    Returns (invoice, OcrReport | None). With OCR off, behaves exactly as before (plain extraction)."""
    if not ocr_fallback.enabled():
        try:
            return extract_invoice(data), None
        except ExtractionError as exc:
            raise ExtractionError(f"{exc} This PDF is scanned (no text on page(s) "
                                  f"{', '.join(map(str, scanned_pages))}) and OCR is turned off. Upload the original "
                                  "digital PDF from Amazon, or ask the administrator about OCR.") from exc
    try:
        report = ocr_fallback.make_searchable(data, scanned_pages, progress)
    except ocr_fallback.OcrError as exc:
        raise ExtractionError(f"OCR failed: {exc}") from exc
    try:
        return extract_invoice(report.pdf), report
    except (ExtractionError, ValueError, ArithmeticError) as exc:
        detail = str(exc) if isinstance(exc, ExtractionError) else "a value in the line-item table is unreadable"
        raise ExtractionError(f"OCR could not read this scan reliably ({detail}). Upload a clearer scan "
                              "(300 dpi, straight, black on white) or the original digital PDF.") from exc


def process_upload(name: str, data: bytes, dest_dir: Path | None = None,
                   register: InvoiceRegister | None = None,
                   history: InvoiceHistory | None = None, ocr_progress=None) -> ProcessingResult:
    """Raises FilenameError / IneligibleInvoiceError / UploadError / ExtractionError.
    When `history` is given, successes and failures are recorded there (no duplicates).
    `ocr_progress(done, total)` is called per OCR page when the optional OCR fallback runs."""
    info = None
    ocr_report = None
    try:
        info = parse_and_check(name)              # reject CANCEL/unsupported before storing anything
        upload = save_upload(name, data, dest_dir)   # the original upload is stored unchanged
        if upload.needs_ocr:
            logger.warning("%s has pages without a text layer: %s", info.invoice_number, upload.scanned_pages)
            invoice, ocr_report = _extract_scanned(data, upload.scanned_pages, ocr_progress)
        else:
            invoice = extract_invoice(data)
        source = invoice.clone()
        apply_output_rules(invoice)
    except Exception as exc:
        if history is not None:
            history.record_failure(name, type(exc).__name__, str(exc), info.invoice_number if info else "")
        raise
    issues = validate_all(invoice, info)
    reg = register or InvoiceRegister()
    n_err = sum(i.severity == "error" for i in issues)
    n_warn = len(issues) - n_err
    logger.info("Processed %s: %d error(s), %d warning(s)", info.invoice_number, n_err, n_warn)
    if history is not None:
        history.record_processed(info, invoice, upload.stored_path, n_err, n_warn)
    return ProcessingResult(info, upload, invoice, invoice.clone(), issues,
                            reg.entry_for_amazon(invoice.invoice_number), source, ocr_report)


def _excel_already_done(reg: InvoiceRegister, amazon_no: str) -> bool:
    """This app's own history says the DayBook row was already written (survives restarts)."""
    e = reg.entry_for_amazon(amazon_no)
    return bool(e) and any(str(f).lower().endswith(".xlsx") for f in e.get("files", []))


def _original_daybook_issues(amazon_no: str) -> list[Issue]:
    """Invoices billed before the app existed are only in the ORIGINAL DayBook (read-only).
    Found there -> blocking error with its Vch No. Unreadable/missing -> blocking error too (fail closed)."""
    if not amazon_no:
        return []
    try:
        vch = original_daybook.find_original(amazon_no)
    except original_daybook.OriginalDaybookError as exc:
        return [Issue("business", "error", "meta.invoice_no", str(exc))]
    if vch:
        return [Issue("business", "error", "meta.invoice_no", original_daybook.duplicate_message(amazon_no, vch))]
    return []


def check_ready(invoice: AmazonInvoice, meta: OutputMeta, fn: FilenameInfo | None,
                register: InvoiceRegister | None = None) -> list[Issue]:
    reg = register or InvoiceRegister()
    conflict = reg.conflict(invoice.invoice_number, meta.invoice_no) if meta.invoice_no else None
    if not conflict and invoice.invoice_number:
        try:
            in_master = excel_generator.find_invoice(invoice.invoice_number)
        except Exception:                      # unreadable workbook is reported at save time
            in_master = None
        if in_master is not None and in_master != meta.invoice_no:
            conflict = (f"{excel_generator.DUPLICATE_MESSAGE} ({invoice.invoice_number} is recorded as {in_master} "
                        "in the app DayBook.)")
        elif in_master is None and meta.invoice_no and excel_generator.output_number_used(meta.invoice_no):
            conflict = f"Vch No. {meta.invoice_no} is already used in DayBook by another invoice."
        elif in_master is None and _excel_already_done(reg, invoice.invoice_number):
            conflict = (f"{excel_generator.DUPLICATE_MESSAGE} ({invoice.invoice_number} was saved to the DayBook "
                        "earlier but its row is no longer in the workbook; it will not be re-added automatically.)")
    issues = validate_all(invoice, fn) + validate_output_meta(meta, conflict)
    issues += _original_daybook_issues(invoice.invoice_number)
    if meta.particulars and invoice.invoice_number and \
            excel_generator.invoice_key(meta.particulars) != invoice.invoice_number.upper():
        issues.append(Issue("business", "error", "meta.particulars",
                            f"DayBook Particulars must start with '{invoice.invoice_number}-'."))
    return issues


def next_invoice_serial(register: InvoiceRegister | None = None) -> int | None:
    """Next voucher / GST invoice serial: continues the DayBook register (highest Vch No. + 1),
    never below a number already issued by this app."""
    reg = register or InvoiceRegister()
    cands = [n for n in (excel_generator.next_voucher_serial(), reg.suggest_next_number()) if n]
    return max(cands) if cands else None


def issued_number(invoice_number: str, register: InvoiceRegister | None = None) -> str | None:
    """Number already used for this Amazon invoice (DayBook first, then this app's register)."""
    vch = excel_generator.find_invoice(invoice_number)
    if vch:
        return vch
    prev = (register or InvoiceRegister()).entry_for_amazon(invoice_number)
    return prev["output_invoice_no"] if prev else None


def _ensure_ready(invoice: AmazonInvoice, meta: OutputMeta, fn: FilenameInfo | None,
                  reg: InvoiceRegister) -> None:
    issues = check_ready(invoice, meta, fn, reg)
    if has_errors(issues):
        raise ValueError("Resolve validation errors before generating: " +
                         "; ".join(i.message for i in issues if i.severity == "error"))


@dataclass
class FinalizeResult:
    pdf_path: Path | None = None
    excel: excel_generator.AppendResult | None = None
    pdf_error: str = ""
    excel_error: str = ""

    @property
    def ok(self) -> bool:
        return self.pdf_path is not None and self.excel is not None

    @property
    def partial(self) -> bool:
        return self.pdf_path is not None and self.excel is None


@locked          # duplicate check -> PDF -> DayBook -> register -> history run as ONE step (single + bulk)
def finalize_invoice(invoice: AmazonInvoice, meta: OutputMeta, fn: FilenameInfo | None,
                     register: InvoiceRegister | None = None, history: InvoiceHistory | None = None,
                     pdf_dir: Path | None = None, master_path: Path | None = None,
                     existing_pdf: Path | None = None) -> FinalizeResult:
    """GST PDF + master-workbook append from the same confirmed data.

    Success is reported only when BOTH are saved. If the PDF exists but the Excel step fails,
    the result is partial; calling again with existing_pdf=<path> retries only the Excel step,
    and the duplicate check in the workbook guarantees no duplicate rows."""
    reg = register or InvoiceRegister()
    _ensure_ready(invoice, meta, fn, reg)
    out = FinalizeResult()
    doc = build_document(invoice, meta)
    amount = doc.grand_total                    # confirmed invoice total = DayBook debit amount
    if existing_pdf is not None and Path(existing_pdf).exists():
        out.pdf_path = Path(existing_pdf)
    else:
        try:
            out.pdf_path = pdf_generator.generate_pdf(doc, pdf_dir)
            reg.record(invoice.invoice_number, meta.invoice_no, [out.pdf_path.name])   # reserves the number
        except Exception as exc:
            if not isinstance(exc, pdf_generator.PDFGenerationError):
                logger.exception("PDF generation failed for %s", meta.invoice_no)
            out.pdf_error = str(exc)
            if history is not None:
                history.record_failure(fn.filename if fn else invoice.invoice_number, "PDF generation",
                                       out.pdf_error, invoice.invoice_number)
            return out
    try:
        out.excel = excel_generator.append_invoice(invoice, meta, fn, master_path, amount=amount)
        reg.record(invoice.invoice_number, meta.invoice_no, [out.excel.path.name])
    except excel_generator.ExcelGenerationError as exc:
        out.excel_error = str(exc)
    except Exception as exc:
        logger.exception("Master workbook append failed for %s", meta.invoice_no)
        out.excel_error = f"Unexpected error while saving the master workbook: {exc}"
    if history is not None:
        if out.ok:
            history.record_generated(invoice, meta, pdf=out.pdf_path, excel=out.excel.path, amount=amount)
        else:
            history.record_partial(invoice, meta, out.pdf_path, out.excel_error, amount)
    logger.info("Finalize %s: pdf=%s excel=%s", meta.invoice_no, bool(out.pdf_path),
                out.excel.status if out.excel else "failed")
    return out


def generate_outputs(invoice: AmazonInvoice, meta: OutputMeta, fn: FilenameInfo | None,
                     register: InvoiceRegister | None = None,
                     pdf_dir: Path | None = None, master_path: Path | None = None,
                     history: InvoiceHistory | None = None) -> OutputResult:
    """Both outputs or an exception (used by scripts/tests)."""
    res = finalize_invoice(invoice, meta, fn, register, history, pdf_dir, master_path)
    if not res.ok:
        raise excel_generator.ExcelGenerationError(res.pdf_error or res.excel_error)
    return OutputResult(res.pdf_path, res.excel.path)
