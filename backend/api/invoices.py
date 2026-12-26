"""Invoice workflow endpoints: upload -> review -> confirm -> generate, plus per-user history and downloads.
Thin layer over src/: process_upload, check_ready, build_document, finalize_invoice, InvoiceHistory."""
from __future__ import annotations

import logging
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response

import config
from backend.api import db, drafts, ocr_settings
from backend.api.auth import current_user
from backend.api.drafts import EditsIn
from src import original_daybook
from src.excel_generator import entry_values, find_invoice
from src.field_mapper import build_document, diff_invoices, invoice_to_rows
from src.filename_parser import FilenameError, IneligibleInvoiceError, parse_and_check
from src.gst_calculator import fmt_money
from src.invoice_history import InvoiceHistory
from src.invoice_processor import (check_ready, finalize_invoice, issued_number, next_invoice_serial,
                                   process_upload)
from src.invoice_register import InvoiceRegister
from src.models import to_plain
from src.pdf_extractor import ExtractionError
from src.upload_handler import UploadError, validate_and_inspect
from src import ocr_fallback
from src.validator import ERROR, line_checks

logger = logging.getLogger("invoice_poc.api")
router = APIRouter(prefix="/api", tags=["invoices"])
_finalize_lock = threading.Lock()

ERROR_KIND = ((FilenameError, "Invalid filename"), (IneligibleInvoiceError, "Unsupported invoice"),
              (UploadError, "Invalid PDF"), (ExtractionError, "Extraction failed"))


# ------------------------------------------------------------------ helpers
def _issues(issues) -> list[dict]:
    return [{"category": i.category, "severity": i.severity, "field": i.field, "message": i.message} for i in issues]


def _rows(inv) -> list[dict]:
    return [{k: (str(v) if isinstance(v, Decimal) else ("" if v is None else v)) for k, v in r.items()}
            for r in invoice_to_rows(inv)]


def _totals(inv, meta) -> dict | None:
    try:
        doc = build_document(inv, meta)
    except ValueError:
        return None
    return {"taxable": fmt_money(doc.taxable_total), "tax": fmt_money(doc.tax_total), "grand": fmt_money(doc.grand_total),
            "tax_by_type": {k: fmt_money(v) for k, v in doc.tax_totals.items()}, "tax_mode": doc.tax_mode,
            "amount_words": doc.amount_words}


def _daybook_preview(inv, meta) -> dict | None:
    try:
        v = entry_values(inv, meta, build_document(inv, meta).grand_total)
    except Exception:
        return None
    return {"date": v[0].strftime("%d-%b-%y") if v[0] else "", "particulars": v[1], "vch_type": v[2], "vch_no": v[3],
            "debit": fmt_money(v[4]), "credit": "", "already_in_daybook": find_invoice(inv.invoice_number) == meta.invoice_no}


def _check_owner(user, invoice_no: str) -> None:
    """A normal user may only work on invoices they own or that nobody has claimed yet."""
    owner = db.owner_of(invoice_no) if invoice_no else None
    if owner is not None and owner != user["id"] and user["role"] != "admin":
        raise HTTPException(409, "This invoice number is already registered by another user. Contact the administrator.")


def _claim(user, invoice_no: str) -> None:
    if invoice_no:
        owner = db.claim(invoice_no, user["id"])
        if owner != user["id"] and user["role"] != "admin":
            raise HTTPException(409, "This invoice number is already registered by another user. Contact the administrator.")


def _is_blocked_duplicate(amazon_no: str) -> bool:
    try:
        return original_daybook.find_original(amazon_no) is not None
    except original_daybook.OriginalDaybookError:
        return False


def _validation_view(d, inv, meta) -> dict:
    res = d.result
    issues = check_ready(inv, meta, res.filename, InvoiceRegister())
    return {
        "issues": _issues(issues),
        "errors": sum(i.severity == ERROR for i in issues),
        "warnings": sum(i.severity != ERROR for i in issues),
        "totals": _totals(inv, meta),
        "line_checks": [{"line": n, "check": c.label, "expected": fmt_money(c.expected), "printed": fmt_money(c.actual),
                         "difference": str(c.diff), "ok": c.ok} for n, c in line_checks(inv)],
        "changes": [{"field": a, "extracted": b, "edited": c} for a, b, c in diff_invoices(res.original, inv)],
        "invoice_no": meta.invoice_no,
        "daybook_entry": _daybook_preview(inv, meta),
        "previously_issued": (InvoiceRegister().entry_for_amazon(inv.invoice_number) or {}).get("output_invoice_no"),
        "ocr": _ocr_view(d),
    }


# ------------------------------------------------------------------ OCR (optional fallback for scanned PDFs)
def _ocr_view(d) -> dict | None:
    rep = getattr(d.result, "ocr", None)
    if rep is None:
        return None
    if d.ocr_view is None:                  # computed once, from the values exactly as read from the scan
        d.ocr_view = ocr_fallback.report_view(rep, d.result.source or d.result.original)
    return d.ocr_view


def _ocr_must_check(d) -> list[str]:
    """Every OCR financial field and every uncertain field must be ticked as compared with the original PDF."""
    v = _ocr_view(d)
    return [f["field"] for f in v["fields"] if f["financial"] or f["uncertain"]] if v else []


def _ocr_verify(d, verified: bool, checked: list[str]) -> None:
    if _ocr_view(d) is None:
        return
    missing = [f for f in _ocr_must_check(d) if f not in set(checked)]
    if not verified or missing:
        raise HTTPException(422, {"kind": "OCR not verified",
                                  "message": "This invoice was read by OCR from a scan. Compare every highlighted value "
                                             "with the original PDF and tick it"
                                             + (f" ({len(missing)} not ticked yet)." if missing else ".")
                                             + " Then tick 'I compared all amounts with the original PDF'.",
                                  "missing": missing})


def _history_view(rec: dict, owners: dict, users: dict, admin: bool) -> dict:
    key = rec["key"]
    uid = owners.get(rec.get("amazon_invoice_no") or key)
    out = {k: rec.get(k, "") for k in ("key", "amazon_invoice_no", "status", "customer", "invoice_date", "order_no",
                                       "amount", "output_invoice_no", "output_date", "created_at", "updated_at",
                                       "generated_at", "failure", "failure_stage", "filename")}
    out["has_pdf"] = bool(rec.get("pdf_path"))
    out["excel_saved"] = bool(rec.get("excel_path"))
    # "Continue": a pending invoice whose original PDF was kept and that has no GST invoice yet
    out["can_resume"] = rec.get("status") == "Pending review" and bool(rec.get("source_pdf")) and not rec.get("pdf_path")
    if admin:
        out["owner"] = users.get(uid) if uid else None          # None = historical, no reliable ownership
    return out


def _visible_records(user) -> list[dict]:
    owners = db.owners()
    recs = InvoiceHistory().records()
    if user["role"] == "admin":
        return recs
    # users see only records whose invoice number they own; filename-keyed failures and historical records never match
    return [r for r in recs if owners.get(r.get("amazon_invoice_no") or "") == user["id"]]


def _safe_file(path_str: str, root: Path) -> Path:
    p = Path(path_str).resolve()
    if not p.is_file() or root.resolve() not in p.parents:
        raise HTTPException(404, "File not found.")
    return p


# ------------------------------------------------------------------ workflow
@router.post("/invoices/precheck")
async def precheck(file: UploadFile = File(...), user=Depends(current_user)):
    """Cheap checks before extraction (nothing is stored): file type, filename format/eligibility, readable PDF."""
    data = await file.read()
    name = file.filename or ""
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, {"kind": "File too large", "message": f"File is larger than {config.MAX_UPLOAD_MB} MB."})
    try:
        fn = parse_and_check(name)
        _check_owner(user, fn.invoice_number)
        info = validate_and_inspect(name, data)
    except HTTPException:
        raise
    except (FilenameError, IneligibleInvoiceError, UploadError) as exc:
        kind = next(k for c, k in ERROR_KIND if isinstance(exc, c))
        raise HTTPException(422, {"kind": kind, "message": str(exc)}) from exc
    ocr_settings.apply_saved()
    ocr = None
    if info.needs_ocr:
        st = ocr_fallback.status()
        ocr = {"needed": True, "pages": info.scanned_pages, "enabled": st["enabled"], "available": st["available"],
               "estimated_seconds": 10 * len(info.scanned_pages)}
    return {"name": name, "size": len(data), "pages": info.page_count, "has_text_layer": info.has_text_layer,
            "warnings": info.warnings, "ocr": ocr,
            "filename_info": {"invoice_number": fn.invoice_number, "reference": fn.reference_number,
                              "status": fn.status, "document_type": fn.document_type}}


_upload_jobs: dict[str, dict] = {}
_upload_jobs_lock = threading.Lock()
JOB_TTL_SECONDS = 3600


@dataclass
class Prepared:
    """Outcome of the shared 'read one PDF' step (used by single upload AND the bulk worker)."""
    fn: object                 # FilenameInfo
    precheck: object           # UploadInspection
    res: object                # ProcessingResult
    created: set               # history keys this call created (a cancel may remove only these)
    blocked: bool              # already billed in the ORIGINAL DayBook: generation is blocked, nothing left pending


def process_for_review(user, name: str, data: bytes, progress=None) -> Prepared:
    """THE one invoice-reading engine: filename/ownership/PDF checks -> process_upload (extract, map, GST, validate,
    keep original, record 'Pending review') -> duplicate-in-original-DayBook rule -> ownership claim.
    Single upload wraps it with a review draft; bulk upload calls it once per queued PDF."""
    history = InvoiceHistory()
    try:
        fn = parse_and_check(name)
        _check_owner(user, fn.invoice_number)
        precheck = validate_and_inspect(name, data)
        existing_keys = set(history.load())             # records that exist BEFORE this upload are never removed
        res = process_upload(name, data, register=InvoiceRegister(), history=history, ocr_progress=progress)
    except HTTPException:
        raise
    except Exception as exc:
        for cls, kind in ERROR_KIND:
            if isinstance(exc, cls):
                raise HTTPException(422, {"kind": kind, "message": str(exc)}) from exc
        logger.exception("Upload processing crashed")
        raise HTTPException(500, {"kind": "Unexpected error", "message": "Something went wrong. See the server log."}) from exc
    _check_owner(user, res.invoice.invoice_number)
    created = {res.invoice.invoice_number} - existing_keys if res.invoice.invoice_number else set()
    blocked = _is_blocked_duplicate(res.invoice.invoice_number)
    if blocked:
        # Already billed in the original DayBook: generation is blocked, so do not leave a NEW "Pending review"
        # record or an ownership claim behind. A record that already existed (e.g. Continue) is kept as it is.
        if created:
            history.discard_pending(res.invoice.invoice_number)
            created = set()
    else:
        _claim(user, res.invoice.invoice_number)
    return Prepared(fn, precheck, res, created, blocked)


def _run_upload(user, name: str, data: bytes, progress=None) -> dict:
    prep = process_for_review(user, name, data, progress)
    fn, precheck, res, created = prep.fn, prep.precheck, prep.res, prep.created
    d = drafts.create(user["id"], name, data, res)
    d.created_keys = created
    db.audit(user, "upload", res.invoice.invoice_number + (" (OCR)" if res.ocr is not None else ""))
    inv = res.original
    issued = issued_number(inv.invoice_number)
    serial = InvoiceRegister().serial_of(issued) if issued else None
    nxt = serial or next_invoice_serial()
    from src.excel_generator import default_particulars
    return {
        "draft_id": d.id,
        "file": {"name": name, "size": len(data), "pages": precheck.page_count, "has_text_layer": precheck.has_text_layer,
                 "warnings": precheck.warnings},
        "filename_info": {"invoice_number": fn.invoice_number, "reference": fn.reference_number, "status": fn.status},
        "invoice": to_plain(inv),
        "items": _rows(inv),
        "auto_formatting": [{"field": a, "amazon": b, "invoice": c} for a, b, c in
                            (diff_invoices(res.source, res.original) if res.source else [])],
        "issues": _issues(res.issues),
        "previous_generation": res.previous_generation,
        "meta_defaults": {"serial": str(nxt) if nxt else "", "serial_already_issued": bool(serial), "issued_number": issued,
                          "invoice_date": inv.invoice_date.isoformat() if inv.invoice_date else None,
                          "particulars": default_particulars(inv)},
        "ocr": _ocr_view(d),
    }


def _start_ocr_job(user, name: str, data: bytes, pages: list[int]) -> dict:
    job = {"id": secrets.token_urlsafe(16), "user_id": user["id"], "state": "queued", "done": 0, "total": len(pages),
           "pages": pages, "created": time.time(), "result": None, "error": None, "status": None}
    with _upload_jobs_lock:
        for k in [k for k, j in _upload_jobs.items() if time.time() - j["created"] > JOB_TTL_SECONDS]:
            del _upload_jobs[k]
        _upload_jobs[job["id"]] = job

    def progress(done: int, total: int) -> None:
        job.update(state="running", done=done, total=total)

    def work() -> None:
        try:
            job["result"] = _run_upload(user, name, data, progress)
            job["state"] = "done"
        except HTTPException as exc:
            job.update(state="failed", status=exc.status_code,
                       error=exc.detail if isinstance(exc.detail, dict) else {"kind": "Error", "message": str(exc.detail)})
        except Exception:                                       # never leaves a job hanging
            logger.exception("OCR upload job crashed")
            job.update(state="failed", status=500, error={"kind": "Unexpected error", "message": "Something went wrong."})

    threading.Thread(target=work, name="ocr-upload", daemon=True).start()
    return job


def _job_view(job: dict) -> dict:
    return {"job_id": job["id"], "state": job["state"], "done": job["done"], "total": job["total"], "pages": job["pages"],
            "elapsed_seconds": round(time.time() - job["created"], 1), "result": job["result"], "error": job["error"]}


@router.post("/invoices/upload")
async def upload(file: UploadFile = File(...), user=Depends(current_user)):
    data = await file.read()
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"File is larger than {config.MAX_UPLOAD_MB} MB.")
    return _upload_or_job(user, file.filename or "", data)


def _upload_or_job(user, name: str, data: bytes):
    ocr_settings.apply_saved()
    if ocr_fallback.enabled():
        # scanned PDF + OCR on: read it in the background and report progress (digital PDFs never come here)
        try:
            fn = parse_and_check(name)
            _check_owner(user, fn.invoice_number)
            info = validate_and_inspect(name, data)
        except HTTPException:
            raise
        except (FilenameError, IneligibleInvoiceError, UploadError) as exc:
            kind = next(k for c, k in ERROR_KIND if isinstance(exc, c))
            raise HTTPException(422, {"kind": kind, "message": str(exc)}) from exc
        if info.needs_ocr:
            return JSONResponse(_job_view(_start_ocr_job(user, name, data, info.scanned_pages)), status_code=202)
    return _run_upload(user, name, data)


@router.get("/invoices/upload-jobs/{job_id}")
def upload_job(job_id: str, user=Depends(current_user)):
    job = _upload_jobs.get(job_id)
    if not job or job["user_id"] != user["id"]:          # another user's job looks the same as a missing one
        raise HTTPException(404, "Upload job not found or expired. Upload the invoice again.")
    return _job_view(job)


@router.post("/drafts/{draft_id}/validate")
def validate(draft_id: str, edits: EditsIn, user=Depends(current_user)):
    d = drafts.get(draft_id, user["id"])
    inv, meta = drafts.apply_edits(d, edits)
    return _validation_view(d, inv, meta)


class ConfirmIn(EditsIn):
    reviewed: bool = False
    accept_warnings: bool = False
    regenerate: bool = False
    ocr_verified: bool = False                 # OCR invoices only: "I compared all amounts with the original PDF"
    ocr_checked_fields: list[str] = []         # OCR invoices only: every highlighted field ticked as checked


@router.post("/drafts/{draft_id}/confirm")
def confirm(draft_id: str, body: ConfirmIn, user=Depends(current_user)):
    d = drafts.get(draft_id, user["id"])
    inv, meta = drafts.apply_edits(d, body)
    view = _validation_view(d, inv, meta)
    if view["errors"]:
        raise HTTPException(422, {"kind": "Validation errors", "message": f"Fix {view['errors']} error(s) to confirm.",
                                  "issues": view["issues"]})
    if not body.reviewed:
        raise HTTPException(422, {"kind": "Not confirmed", "message": "Tick the review confirmation first."})
    if view["warnings"] and not body.accept_warnings:
        raise HTTPException(422, {"kind": "Warnings not accepted", "message": "Accept the warnings to continue."})
    if view["previously_issued"] and view["previously_issued"] != meta.invoice_no and not body.regenerate:
        raise HTTPException(422, {"kind": "Already issued",
                                  "message": f"{inv.invoice_number} was already issued as {view['previously_issued']}. "
                                             "Confirm that you want to generate it again."})
    _ocr_verify(d, body.ocr_verified, body.ocr_checked_fields)     # never accept OCR values without a manual check
    _check_owner(user, inv.invoice_number)
    _claim(user, inv.invoice_number)
    sig = drafts.signature(inv, meta)
    if d.confirmed_sig != sig:
        d.pdf_path, d.excel_status, d.excel_row, d.finalize_error = None, None, None, ""
    d.confirmed_sig, d.confirmed_invoice, d.confirmed_meta = sig, inv.clone(), meta
    d.confirmed_payload = body.model_dump(mode="json")
    d.ocr_verified_sig = sig if _ocr_view(d) is not None else None
    db.audit(user, "confirm", f"{inv.invoice_number} -> {meta.invoice_no}" + (" (OCR values checked)" if d.ocr_verified_sig else ""))
    return {"confirmed": True, "confirmed_at": datetime.now().strftime("%H:%M:%S"), "invoice_no": meta.invoice_no,
            "daybook_entry": view["daybook_entry"]}


@router.post("/drafts/{draft_id}/finalize")
def finalize(draft_id: str, user=Depends(current_user)):
    return finalize_draft(user, drafts.get(draft_id, user["id"]))


def finalize_draft(user, d) -> dict:
    """THE Generate step (voucher check -> GST PDF -> DayBook row -> register -> history) for one confirmed draft.
    Used by the Generate button AND by bulk 'Send all to DayBook' – one implementation."""
    if d.confirmed_invoice is None:
        raise HTTPException(409, "Confirm the invoice data first.")
    if _ocr_view(d) is not None and d.ocr_verified_sig != d.confirmed_sig:   # never generate from unverified OCR
        raise HTTPException(409, "This OCR invoice has not been verified against the original PDF. Confirm it again.")
    inv, meta = d.confirmed_invoice, d.confirmed_meta
    with _finalize_lock, d.lock:                # one save at a time; a double-click cannot run twice in parallel
        try:
            res = finalize_invoice(inv, meta, d.result.filename, InvoiceRegister(), InvoiceHistory(),
                                   existing_pdf=d.pdf_path)
        except ValueError as exc:
            d.finalize_error = str(exc)
            raise HTTPException(422, {"kind": "Validation failed", "message": str(exc)}) from exc
        if res.pdf_path:
            d.pdf_path = res.pdf_path
        if res.excel:
            d.excel_status, d.excel_row = res.excel.status, res.excel.row
        d.finalize_error = "" if res.ok else (res.pdf_error or res.excel_error)
    status = "completed" if res.ok else ("partial" if res.partial else "failed")
    db.audit(user, f"finalize_{status}", f"{inv.invoice_number} -> {meta.invoice_no}")
    return {"status": status, "invoice_no": meta.invoice_no, "amazon_invoice_no": inv.invoice_number,
            "pdf_ready": bool(res.pdf_path), "pdf_name": res.pdf_path.name if res.pdf_path else None,
            "excel_status": res.excel.status if res.excel else None, "excel_row": res.excel.row if res.excel else None,
            "error": d.finalize_error,
            "message": ("Invoice processed successfully." if res.ok else
                        "PDF saved but the DayBook was not updated. Fix the problem and retry; no duplicate can be created."
                        if res.partial else "Nothing was saved.")}


@router.get("/drafts/{draft_id}/source-pdf")
def draft_source(draft_id: str, user=Depends(current_user)):
    d = drafts.get(draft_id, user["id"])
    return Response(d.file_bytes, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{Path(d.file_name).name}"'})


@router.delete("/drafts/{draft_id}")
def discard(draft_id: str, user=Depends(current_user)):
    """Cancel an invoice. Only a 'Pending review' record that THIS upload created is removed (and the user's
    claim on it released). Records that existed before the upload (earlier uploads, Continue) and generated,
    partially completed or failed records are never touched."""
    d = drafts.get(draft_id, user["id"])
    keys = {d.result.invoice.invoice_number, d.result.filename.invoice_number}
    if d.confirmed_invoice is not None:
        keys.add(d.confirmed_invoice.invoice_number)
    drafts.discard(draft_id, user["id"])
    history = InvoiceHistory()
    for k in filter(None, keys & d.created_keys):
        if history.discard_pending(k) and db.owner_of(k) == user["id"]:
            db.release(k, user["id"])
    db.audit(user, "cancel", ", ".join(sorted(filter(None, keys))))
    return {"ok": True}


# ------------------------------------------------------------------ history & downloads
@router.get("/invoices")
def list_invoices(q: str = "", status: str = "", user=Depends(current_user)):
    admin = user["role"] == "admin"
    owners = db.owners()
    names = {u["id"]: u["username"] for u in db.list_users()}
    out = [_history_view(r, owners, names, admin) for r in _visible_records(user)]
    if q:
        ql = q.lower()
        out = [r for r in out if ql in " ".join(str(v) for v in r.values()).lower()]
    if status:
        out = [r for r in out if r["status"] == status]
    return {"items": out, "count": len(out)}


def _record_for(user, key: str) -> dict:
    rec = next((r for r in _visible_records(user) if r["key"] == key), None)
    if rec is None:                                   # same answer for "missing" and "not yours"
        raise HTTPException(404, "Invoice not found.")
    return rec


@router.get("/invoices/{key}")
def invoice_detail(key: str, user=Depends(current_user)):
    rec = _record_for(user, key)
    return _history_view(rec, db.owners(), {u["id"]: u["username"] for u in db.list_users()}, user["role"] == "admin")


@router.post("/invoices/{key}/resume")
def resume(key: str, user=Depends(current_user)):
    """Continue a 'Pending review' invoice from its saved original PDF. Works exactly like a fresh upload:
    nothing is written to the DayBook and no GST number is used until the user confirms and generates."""
    rec = _record_for(user, key)
    if rec.get("status") != "Pending review" or rec.get("pdf_path"):
        raise HTTPException(409, "Only invoices in 'Pending review' can be continued.")
    src = _safe_file(rec.get("source_pdf", ""), config.INPUT_DIR)
    db.audit(user, "resume", rec.get("amazon_invoice_no") or key)
    # the ORIGINAL Amazon filename (a stored copy may carry a '__<timestamp>' suffix from unique storage)
    return _upload_or_job(user, rec.get("filename") or src.name, src.read_bytes())


@router.get("/invoices/{key}/pdf")
def invoice_pdf(key: str, inline: bool = False, user=Depends(current_user)):
    """inline=1 -> shown in the browser's PDF viewer (View PDF); default -> downloaded (Download PDF)."""
    rec = _record_for(user, key)
    p = _safe_file(rec.get("pdf_path", ""), config.GST_PDF_DIR)
    return FileResponse(p, media_type="application/pdf", filename=p.name,
                        content_disposition_type="inline" if inline else "attachment")


@router.get("/invoices/{key}/source-pdf")
def invoice_source(key: str, user=Depends(current_user)):
    rec = _record_for(user, key)
    p = _safe_file(rec.get("source_pdf", ""), config.INPUT_DIR)
    return FileResponse(p, media_type="application/pdf", filename=p.name)


@router.get("/dashboard")
def dashboard(user=Depends(current_user)):
    recs = _visible_records(user)
    stats = {"total": len(recs)}
    for s in ("Pending review", "Generated", "Partially completed", "Failed"):
        stats[s] = sum(r.get("status") == s for r in recs)
    amount = sum((Decimal(r["amount"]) for r in recs if r.get("status") == "Generated" and r.get("amount")), Decimal("0"))
    stats["generated_amount"] = fmt_money(amount)
    return {"stats": stats, "recent": [_history_view(r, {}, {}, False) for r in recs[:8]]}
