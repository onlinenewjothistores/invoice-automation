"""Processed-invoice history (JSON document: database table app_documents in production, output/reports/invoice_history.json otherwise).

One record per Amazon invoice number (re-uploading updates the same record – no
duplicates). Failed uploads that never yielded an invoice number are keyed by filename.
The file holds customer names for the History page; it stays local and is git-ignored.
Nothing here is written to the application log.
"""
from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import config
from src.safe_io import locked, read_doc, write_doc
from src.models import AmazonInvoice, FilenameInfo, OutputMeta

PENDING, GENERATED, PARTIAL, FAILED = "Pending review", "Generated", "Partially completed", "Failed"
STATUSES = (PENDING, GENERATED, PARTIAL, FAILED)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class InvoiceHistory:
    def __init__(self, path: Path | None = None):
        self.path = path or config.HISTORY_PATH
        self._doc = None if path else "invoice_history"          # default = the database document; explicit path = that file

    # ---- storage
    def load(self) -> dict[str, dict]:
        text = read_doc(self._doc, self.path)
        if not text:
            return {}
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {}

    def _save(self, data: dict) -> None:
        write_doc(self._doc, self.path, json.dumps(data, indent=2))

    # ---- writes
    @locked
    def discard_pending(self, key: str) -> bool:
        """Remove a record that is still 'Pending review' (cancelled / blocked upload). Generated, partially
        completed and failed records are never touched. Returns True if a record was removed."""
        data = self.load()
        rec = data.get(key)
        if rec and rec.get("status") == PENDING:
            del data[key]
            self._save(data)
            return True
        return False

    @locked                                    # load -> change -> save as one step
    def record_processed(self, fn: FilenameInfo, inv: AmazonInvoice, source_path: Path | None,
                         error_count: int, warning_count: int) -> dict:
        data = self.load()
        data.pop(f"file:{fn.filename}", None)            # an earlier failure of the same file is superseded
        key = inv.invoice_number or fn.invoice_number
        rec = data.get(key, {"created_at": _now(), "status": PENDING})
        rec.update({
            "amazon_invoice_no": key,
            "reference_no": fn.reference_number,
            "filename": fn.filename,
            "customer": inv.billing.name,
            "invoice_date": inv.invoice_date.isoformat() if inv.invoice_date else "",
            "order_no": inv.order_number,
            "amount": str(inv.source_grand_total) if inv.source_grand_total is not None else "",
            "source_pdf": str(source_path) if source_path else rec.get("source_pdf", ""),
            "errors": error_count, "warnings": warning_count,
            "last_uploaded_at": _now(), "updated_at": _now(),
        })
        if rec.get("status") != GENERATED:
            rec["status"] = PENDING
        data[key] = rec
        self._save(data)
        return rec

    @locked                                    # load -> change -> save as one step
    def record_generated(self, inv: AmazonInvoice, meta: OutputMeta, *, pdf: Path | None = None,
                         excel: Path | None = None, amount: Decimal | None = None) -> dict:
        data = self.load()
        key = inv.invoice_number
        rec = data.get(key, {"created_at": _now(), "amazon_invoice_no": key})
        rec.update({
            "status": GENERATED, "output_invoice_no": meta.invoice_no, "failure": "", "failure_stage": "",
            "output_date": meta.invoice_date.isoformat() if meta.invoice_date else "",
            "customer": inv.billing.name,
            "invoice_date": inv.invoice_date.isoformat() if inv.invoice_date else "",
            "updated_at": _now(), "generated_at": _now(),
        })
        if amount is not None:
            rec["amount"] = str(amount)
        if pdf:
            rec["pdf_path"] = str(pdf)
        if excel:
            rec["excel_path"] = str(excel)
        data[key] = rec
        self._save(data)
        return rec

    @locked                                    # load -> change -> save as one step
    def record_partial(self, inv: AmazonInvoice, meta: OutputMeta, pdf: Path | None, message: str,
                       amount: Decimal | None = None) -> dict:
        """PDF saved but the master workbook was not updated – needs a retry."""
        rec = self.record_generated(inv, meta, pdf=pdf, amount=amount)
        data = self.load()
        rec = data[inv.invoice_number]
        rec.update({"status": PARTIAL, "failure_stage": "Master Excel", "failure": message, "updated_at": _now()})
        rec.pop("generated_at", None)
        self._save(data)
        return rec

    @locked                                    # load -> change -> save as one step
    def record_failure(self, filename: str, stage: str, message: str, invoice_no: str = "") -> dict:
        data = self.load()
        key = invoice_no if invoice_no and invoice_no in data else f"file:{filename}"
        rec = data.get(key, {"created_at": _now(), "amazon_invoice_no": invoice_no, "filename": filename})
        if rec.get("status") == GENERATED:                # never downgrade a generated invoice
            return rec
        rec.update({"status": FAILED, "failure_stage": stage, "failure": message, "updated_at": _now()})
        data[key] = rec
        self._save(data)
        return rec

    # ---- reads
    def records(self) -> list[dict]:
        recs = [{"key": k, **v} for k, v in self.load().items()]
        return sorted(recs, key=lambda r: r.get("updated_at", ""), reverse=True)

    def get(self, key: str) -> dict | None:
        rec = self.load().get(key)
        return {"key": key, **rec} if rec else None

    def stats(self) -> dict[str, int]:
        recs = self.records()
        return {"total": len(recs), **{s: sum(r.get("status") == s for r in recs) for s in STATUSES}}
