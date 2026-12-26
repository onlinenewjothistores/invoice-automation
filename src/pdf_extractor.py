"""Phase 4 – deterministic extraction from Amazon supplier-copy invoices.

Approach (no AI):
  * pdfplumber words are split into the left column (Sold By / PAN / GSTIN) and
    the right column (Billing / Shipping address, place of supply) by x-position,
    so the two side-by-side blocks never interleave.
  * Labelled header fields (order/invoice numbers and dates) use regexes.
  * Line items come from pdfplumber's table extraction; each table cell can hold
    several stacked sub-values (product + Shipping Charges, CGST + SGST), which
    are split on newlines and re-grouped.

Every function returns what is printed; missing values stay empty/None and are
reported by the validator – nothing is guessed.
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pdfplumber
from dateutil import parser as dateparser

from src.gst_calculator import parse_money, parse_percent
from src.models import Address, AmazonInvoice, LineItem, Seller, TaxComponent

logger = logging.getLogger("invoice_poc.extract")


class ExtractionError(Exception):
    """The PDF is readable but is not a recognisable Amazon invoice."""


# ---------------------------------------------------------------- raw layer
@dataclass
class RawPage:
    text: str
    left_lines: list[str]
    right_lines: list[str]
    tables: list[list[list[str | None]]]


@dataclass
class RawPdf:
    pages: list[RawPage] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.pages)

    @property
    def left_lines(self) -> list[str]:
        return [ln for p in self.pages for ln in p.left_lines]

    @property
    def right_lines(self) -> list[str]:
        return [ln for p in self.pages for ln in p.right_lines]


def _group_lines(words: list[dict], y_tol: float = 3.0) -> list[str]:
    rows: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if rows and abs(rows[-1][0]["top"] - w["top"]) <= y_tol:
            rows[-1].append(w)
        else:
            rows.append([w])
    return [" ".join(x["text"] for x in sorted(r, key=lambda w: w["x0"])) for r in rows]


def read_pdf(source: str | Path | bytes) -> RawPdf:
    stream = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
    raw = RawPdf()
    with pdfplumber.open(stream) as pdf:
        for page in pdf.pages:
            words = page.extract_words()
            split_x = page.width / 2 - 5
            left = [w for w in words if w["x0"] < split_x]
            right = [w for w in words if w["x0"] >= split_x]
            raw.pages.append(RawPage(
                text=page.extract_text() or "",
                left_lines=_group_lines(left),
                right_lines=_group_lines(right),
                tables=page.extract_tables(),
            ))
    return raw


# ---------------------------------------------------------------- helpers
_CITY_LINE = re.compile(r"^(?P<city>.+?),\s*(?P<state>[^,]+?),\s*(?P<pin>\d{6})$")
_STATE_CODE = re.compile(r"State/UT Code\s*:\s*(\d{1,2})")


def _search(pattern: str, text: str, flags: int = 0) -> str:
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else ""


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%d.%m.%Y").date()
    except ValueError:
        try:
            return dateparser.parse(value, dayfirst=True).date()
        except (ValueError, OverflowError):
            return None


def _parse_address_block(lines: list[str]) -> Address:
    """lines = [name, street..., 'CITY, STATE, PIN', 'IN', 'State/UT Code: NN']"""
    addr = Address()
    lines = [ln.strip() for ln in lines if ln.strip()]
    code_idx = next((i for i, ln in enumerate(lines) if _STATE_CODE.search(ln)), None)
    if code_idx is not None:
        addr.state_code = _STATE_CODE.search(lines[code_idx]).group(1).zfill(2)
        lines = lines[:code_idx]
    if not lines:
        return addr
    addr.name = lines[0]
    body = lines[1:]
    # The 'CITY, STATE, PIN' line may wrap: 'TANDA ... DISTRICT, UTTAR' + 'PRADESH, 224190'.
    pin_idx = max((i for i, ln in enumerate(body) if re.search(r"\b\d{6}$", ln)), default=None)
    m, start = None, None
    if pin_idx is not None:
        m, start = _CITY_LINE.match(body[pin_idx]), pin_idx
        if not m and pin_idx > 0:
            m, start = _CITY_LINE.match(f"{body[pin_idx - 1]} {body[pin_idx]}"), pin_idx - 1
    if not m:
        addr.lines = body
        return addr
    city_idx = pin_idx
    addr.city, addr.state, addr.pincode = m["city"].strip(), m["state"].strip(), m["pin"]
    addr.lines = [ln.rstrip(",").strip() for ln in body[:start]]
    rest = body[city_idx + 1:]
    if rest:
        addr.country = rest[0]
    return addr


def _block_between(lines: list[str], start_label: str, stop_patterns: list[str]) -> list[str]:
    """Lines after the one containing start_label, up to (and incl.) the first State/UT Code line."""
    start = next((i for i, ln in enumerate(lines) if start_label in ln), None)
    if start is None:
        return []
    first = lines[start].split(start_label, 1)[1].lstrip(" :").strip()
    out = [first] if first else []
    for ln in lines[start + 1:]:
        if any(re.search(p, ln) for p in stop_patterns):
            break
        out.append(ln)
        if _STATE_CODE.search(ln):
            break
    return out


# ---------------------------------------------------------------- sections
def extract_seller(raw: RawPdf) -> Seller:
    left = raw.left_lines
    s = Seller()
    start = next((i for i, ln in enumerate(left) if ln.startswith("Sold By")), None)
    if start is not None:
        block = []
        for ln in left[start + 1:]:
            if ln.startswith(("PAN No", "GST Registration", "Order Number", "Dynamic QR")):
                break
            block.append(ln.lstrip("*").strip())
        block = [b for b in block if b]
        if block:
            s.name = block[0]
            s.address_lines = block[1:]
    text = raw.text
    s.pan = _search(r"PAN No\s*:\s*([A-Z]{5}\d{4}[A-Z])", text)
    s.gstin = _search(r"GST Registration No\s*:\s*(\d{2}[A-Z0-9]{13})", text)
    return s


def extract_addresses(raw: RawPdf) -> tuple[Address, Address]:
    right = raw.right_lines
    billing = _parse_address_block(
        _block_between(right, "Billing Address", [r"Shipping Address", r"Place of supply"]))
    shipping = _parse_address_block(
        _block_between(right, "Shipping Address", [r"Place of supply", r"Place of delivery"]))
    return billing, shipping


def extract_header_fields(raw: RawPdf, inv: AmazonInvoice) -> None:
    text = raw.text
    right_text = "\n".join(raw.right_lines)
    inv.order_number = _search(r"Order Number\s*:\s*([0-9-]+)", text)
    inv.order_date = _parse_date(_search(r"Order Date\s*:\s*([0-9./-]+)", text))
    inv.invoice_number = _search(r"Invoice Number\s*:\s*(\S+)", text)
    inv.invoice_details = _search(r"Invoice Details\s*:\s*(\S+)", text)
    inv.invoice_date = _parse_date(_search(r"Invoice Date\s*:\s*([0-9./-]+)", text))
    inv.place_of_supply = _search(r"Place of supply\s*:\s*(.+)", right_text)
    inv.place_of_delivery = _search(r"Place of delivery\s*:\s*(.+)", right_text)
    words = re.search(r"Amount in Words\s*:\s*\n?(.+?)(?:\n|$)", text)
    inv.amount_in_words = words.group(1).strip() if words else ""


# ---- line items -----------------------------------------------------------
_HEADER_KEYS = {
    "sl. no": "sl", "sl no": "sl", "description": "description", "unit price": "unit_price",
    "discount": "discount", "qty": "qty", "quantity": "qty", "net amount": "net_amount",
    "tax rate": "tax_rate", "tax type": "tax_type", "tax amount": "tax_amount",
    "total amount": "total_amount",
}
_ASIN_SKU = re.compile(r"\b(?P<asin>B0[A-Z0-9]{8})\b\s*(?:\(\s*(?P<sku>.+?)\s*\))?\s*$")


def _header_map(row: list[str | None]) -> dict[str, int] | None:
    cols = {}
    for i, cell in enumerate(row):
        key = re.sub(r"\s+", " ", (cell or "").replace("\n", " ")).strip().lower()
        if key in _HEADER_KEYS:
            cols[_HEADER_KEYS[key]] = i
    return cols if {"description", "net_amount", "total_amount"} <= cols.keys() else None


def _cell_values(row: list[str | None], cols: dict[str, int], key: str) -> list[str]:
    if key not in cols:
        return []
    cell = row[cols[key]] or ""
    return [v.strip() for v in cell.split("\n") if v.strip()]


def parse_item_row(row: list[str | None], cols: dict[str, int]) -> list[LineItem]:
    """One table row -> product line + any stacked charge lines (e.g. Shipping Charges)."""
    desc_lines = _cell_values(row, cols, "description")
    unit_prices = [parse_money(v) for v in _cell_values(row, cols, "unit_price")]
    discounts = [parse_money(v) for v in _cell_values(row, cols, "discount")]
    qtys = [Decimal(v) for v in _cell_values(row, cols, "qty")]
    nets = [parse_money(v) for v in _cell_values(row, cols, "net_amount")]
    rates = [parse_percent(v) for v in _cell_values(row, cols, "tax_rate")]
    types = [v.upper() for v in _cell_values(row, cols, "tax_type")]
    tax_amts = [parse_money(v) for v in _cell_values(row, cols, "tax_amount")]
    totals = [parse_money(v) for v in _cell_values(row, cols, "total_amount")]

    n = len(nets) or 1
    hsn_idx = next((i for i, ln in enumerate(desc_lines) if ln.upper().startswith("HSN")), None)
    if hsn_idx is not None:
        product_desc = desc_lines[:hsn_idx]
        hsn = desc_lines[hsn_idx].split(":", 1)[-1].strip()
        charge_labels = desc_lines[hsn_idx + 1:]
    else:
        split = len(desc_lines) - (n - 1)
        product_desc, hsn, charge_labels = desc_lines[:split], "", desc_lines[split:]

    if not (len(types) == len(tax_amts) == len(rates)) or (types and len(types) % n):
        raise ExtractionError("Tax columns could not be aligned with line values.")
    per = len(types) // n if types else 0

    items = []
    for i in range(n):
        taxes = [TaxComponent(types[j], rates[j], tax_amts[j]) for j in range(i * per, (i + 1) * per)]
        if i == 0:
            desc = " ".join(product_desc)
            m = _ASIN_SKU.search(desc)
            item = LineItem(
                description=desc, hsn=hsn, kind="product",
                quantity=qtys[0] if qtys else None,
                asin=m["asin"] if m else "", sku=(m["sku"] or "") if m else "",
            )
        else:
            label = charge_labels[i - 1] if i - 1 < len(charge_labels) else ""
            item = LineItem(description=label, kind="charge")
        item.unit_price = unit_prices[i] if i < len(unit_prices) else None
        item.discount = discounts[i] if i < len(discounts) else None
        item.net_amount = nets[i] if i < len(nets) else None
        item.total_amount = totals[i] if i < len(totals) else None
        item.taxes = taxes
        items.append(item)
    return items


def extract_items(raw: RawPdf, inv: AmazonInvoice) -> None:
    cols: dict[str, int] | None = None
    for page in raw.pages:
        for table in page.tables:
            for row in table:
                if not row:
                    continue
                hm = _header_map(row)
                if hm:
                    cols = hm
                    continue
                if cols is None:
                    continue
                first = (row[0] or "").strip()
                if re.fullmatch(r"\d+", first):
                    inv.items.extend(parse_item_row(row, cols))
                elif first.upper().startswith("TOTAL"):
                    inv.source_tax_total = parse_money(row[cols["tax_amount"]]) if "tax_amount" in cols else None
                    inv.source_grand_total = parse_money(row[cols["total_amount"]])
    if cols is None:
        raise ExtractionError("Line-item table (Description / Net Amount / Total Amount) not found.")


# ---------------------------------------------------------------- public API
def extract_invoice(source: str | Path | bytes) -> AmazonInvoice:
    raw = read_pdf(source)
    text = raw.text
    if "Sold By" not in text or "Billing Address" not in text:
        raise ExtractionError("This does not look like an Amazon Tax Invoice (no 'Sold By' / 'Billing Address').")
    inv = AmazonInvoice(page_count=len(raw.pages))
    inv.seller = extract_seller(raw)
    inv.billing, inv.shipping = extract_addresses(raw)
    extract_header_fields(raw, inv)
    extract_items(raw, inv)
    logger.info("Extracted %s: %d page(s), %d line(s)", inv.invoice_number or "?", inv.page_count, len(inv.items))
    return inv
