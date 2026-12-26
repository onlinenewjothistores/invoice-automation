"""In-memory review drafts (one per upload) and the translation between the API payload and the
existing domain objects. No business rule lives here: everything is delegated to src/."""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel

from backend.api import settings
from src.excel_generator import default_particulars
from src.field_mapper import suggest_invoice_no
from src.gst_calculator import parse_money
from src.field_mapper import rows_to_items
from src.models import Address, AmazonInvoice, OutputMeta, to_plain


class AddressIn(BaseModel):
    name: str = ""
    lines: list[str] = []
    city: str = ""
    state: str = ""
    pincode: str = ""
    country: str = ""
    state_code: str = ""


class SellerIn(BaseModel):
    name: str = ""
    address_lines: list[str] = []
    pan: str = ""
    gstin: str = ""


class MetaIn(BaseModel):
    serial: str = ""                 # digits -> AMZ/<serial>/<FY>; a full number is accepted as typed
    invoice_date: date | None = None
    mode_of_payment: str = ""
    particulars: str = ""


class EditsIn(BaseModel):
    seller: SellerIn | None = None
    billing: AddressIn | None = None
    place_of_supply: str | None = None
    place_of_delivery: str | None = None
    order_number: str | None = None
    invoice_number: str | None = None
    invoice_details: str | None = None
    order_date: date | None = None
    invoice_date: date | None = None
    source_tax_total: str | None = None
    source_grand_total: str | None = None
    amount_in_words: str | None = None
    items: list[dict] | None = None
    meta: MetaIn = MetaIn()


@dataclass
class Draft:
    id: str
    user_id: int
    file_name: str
    file_bytes: bytes
    result: object                        # src.invoice_processor.ProcessingResult
    created: datetime = field(default_factory=datetime.now)
    confirmed_sig: str | None = None
    confirmed_invoice: AmazonInvoice | None = None
    confirmed_meta: OutputMeta | None = None
    pdf_path: Path | None = None
    excel_status: str | None = None
    excel_row: int | None = None
    finalize_error: str = ""
    ocr_view: dict | None = None               # OCR review data (scanned PDFs only)
    confirmed_payload: dict | None = None      # the confirmed form values (bulk 'checked' keeps them in the database)
    ocr_verified_sig: str | None = None        # confirmed data the user checked against the original PDF
    # history records THIS upload created (did not exist before it). Cancel may only remove these –
    # a record that already existed (earlier upload, Continue) is never deleted.
    created_keys: set = field(default_factory=set)
    lock: threading.Lock = field(default_factory=threading.Lock)


_drafts: dict[str, Draft] = {}
_lock = threading.Lock()


def create(user_id: int, name: str, data: bytes, result) -> Draft:
    d = Draft(secrets.token_urlsafe(16), user_id, name, data, result)
    with _lock:
        cutoff = datetime.now() - timedelta(minutes=settings.DRAFT_TTL_MINUTES)
        for k in [k for k, v in _drafts.items() if v.created < cutoff]:
            del _drafts[k]
        _drafts[d.id] = d
    return d


def get(draft_id: str, user_id: int) -> Draft:
    d = _drafts.get(draft_id)
    if not d or d.user_id != user_id:           # another user's draft is indistinguishable from a missing one
        raise HTTPException(404, "Draft not found or expired. Upload the invoice again.")
    return d


def discard(draft_id: str, user_id: int) -> None:
    get(draft_id, user_id)
    _drafts.pop(draft_id, None)


def apply_edits(d: Draft, e: EditsIn) -> tuple[AmazonInvoice, OutputMeta]:
    """Edited values over the extracted baseline -> (invoice, output meta). Raises HTTP 422 for unreadable input."""
    inv = d.result.original.clone()
    try:
        if e.seller is not None:
            inv.seller.name, inv.seller.pan, inv.seller.gstin = e.seller.name.strip(), e.seller.pan.strip(), e.seller.gstin.strip()
            inv.seller.address_lines = [x.strip() for x in e.seller.address_lines if x.strip()]
        if e.billing is not None:
            b = e.billing
            inv.billing = Address(b.name.strip(), [x.strip() for x in b.lines if x.strip()], b.city.strip(),
                                  b.state.strip(), b.pincode.strip(), b.country.strip(), b.state_code.strip())
        for attr in ("place_of_supply", "place_of_delivery", "order_number", "invoice_number", "invoice_details",
                     "amount_in_words"):
            v = getattr(e, attr)
            if v is not None:
                setattr(inv, attr, v.strip())
        if e.order_date is not None:
            inv.order_date = e.order_date
        if e.invoice_date is not None:
            inv.invoice_date = e.invoice_date
        if e.source_tax_total is not None:
            inv.source_tax_total = parse_money(e.source_tax_total)
        if e.source_grand_total is not None:
            inv.source_grand_total = parse_money(e.source_grand_total)
        if e.items is not None:
            inv.items = rows_to_items(e.items)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    m = e.meta
    out_date = m.invoice_date or inv.invoice_date
    serial = m.serial.strip()
    out_no = suggest_invoice_no(serial, out_date) if serial.isdigit() else serial
    meta = OutputMeta(out_no, out_date, m.mode_of_payment.strip(), m.particulars.strip() or default_particulars(inv))
    return inv, meta


def signature(inv: AmazonInvoice, meta: OutputMeta) -> str:
    return hashlib.sha256(json.dumps({"inv": to_plain(inv), "meta": to_plain(meta)}, sort_keys=True).encode()).hexdigest()
