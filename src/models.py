"""Typed data model shared by extraction, validation, review UI and both output generators.

All money values are Decimal. Values are stored exactly as printed on the source
invoice; nothing here recomputes or "fixes" amounts.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any


@dataclass
class Address:
    name: str = ""
    lines: list[str] = field(default_factory=list)  # street lines only (no city/state/pin)
    city: str = ""
    state: str = ""
    pincode: str = ""
    country: str = ""
    state_code: str = ""


@dataclass
class Seller:
    name: str = ""
    address_lines: list[str] = field(default_factory=list)
    pan: str = ""
    gstin: str = ""


@dataclass
class TaxComponent:
    tax_type: str          # IGST / CGST / SGST / UTGST
    rate: Decimal          # percent, e.g. Decimal("18")
    amount: Decimal


@dataclass
class LineItem:
    description: str
    hsn: str = ""
    quantity: Decimal | None = None       # None when the source does not print one (charge lines)
    unit_price: Decimal | None = None
    discount: Decimal | None = None       # signed exactly as printed (Amazon prints discounts as negative)
    net_amount: Decimal | None = None     # taxable value
    taxes: list[TaxComponent] = field(default_factory=list)
    total_amount: Decimal | None = None
    kind: str = "product"                 # "product" or "charge" (e.g. Shipping Charges)
    asin: str = ""
    sku: str = ""
    include: bool = True                  # include in generated outputs (user decision in review)
    source_description: str = ""          # full Amazon title when the printed description was shortened
    unit: str = ""                        # PCS for a single piece, SET for a multi-piece set ("" = default)

    @property
    def tax_total(self) -> Decimal:
        return sum((t.amount for t in self.taxes), Decimal("0"))

    @property
    def gst_rate(self) -> Decimal:
        return sum((t.rate for t in self.taxes), Decimal("0"))


@dataclass
class FilenameInfo:
    filename: str
    invoice_prefix: str
    invoice_sequence: str
    invoice_number: str      # e.g. PGVN-990
    reference_number: str
    status: str              # SHIPMENT / CANCEL / ...
    document_type: str       # supplier_copy


@dataclass
class AmazonInvoice:
    seller: Seller = field(default_factory=Seller)
    billing: Address = field(default_factory=Address)
    shipping: Address = field(default_factory=Address)
    order_number: str = ""
    order_date: date | None = None
    invoice_number: str = ""
    invoice_details: str = ""
    invoice_date: date | None = None
    place_of_supply: str = ""
    place_of_delivery: str = ""
    items: list[LineItem] = field(default_factory=list)
    source_tax_total: Decimal | None = None
    source_grand_total: Decimal | None = None
    amount_in_words: str = ""
    page_count: int = 0

    def clone(self) -> "AmazonInvoice":
        return copy.deepcopy(self)


@dataclass
class OutputMeta:
    """Values for the NEW JOTHI invoice that do not come from the Amazon PDF."""
    invoice_no: str = ""            # e.g. AMZ/1333/26-27 (own series – entered by user)
    invoice_date: date | None = None
    mode_of_payment: str = ""
    particulars: str = ""           # DayBook "Particulars" (default: INVOICE-CUSTOMER NAME)


def to_plain(obj: Any) -> Any:
    """Dataclass -> JSON-friendly structure (Decimal/date as strings)."""
    def conv(v: Any) -> Any:
        if isinstance(v, Decimal):
            return str(v)
        if isinstance(v, date):
            return v.isoformat()
        if isinstance(v, dict):
            return {k: conv(x) for k, x in v.items()}
        if isinstance(v, list):
            return [conv(x) for x in v]
        return v
    return conv(asdict(obj))
