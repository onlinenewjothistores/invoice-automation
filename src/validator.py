"""Phase 6 – validation.

Three categories, reported separately:
  extraction – a required value is missing / unreadable          (blocks generation)
  financial  – printed amounts do not reconcile (Decimal checks)  (needs acknowledgement)
  business   – cross-checks against approved rules / reference    (needs acknowledgement)

Validation never modifies the invoice.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

import config
from src.gst_calculator import ZERO, Check, q2, words_match
from src.gst_states import state_name_for_code, states_equal
from src.models import AmazonInvoice, FilenameInfo, OutputMeta

ERROR, WARNING = "error", "warning"
EXTRACTION, FINANCIAL, BUSINESS = "extraction", "financial", "business"


@dataclass
class Issue:
    category: str
    severity: str
    field: str
    message: str


def _tol() -> Decimal:
    return Decimal(config.AMOUNT_TOLERANCE)


def validate_extraction(inv: AmazonInvoice) -> list[Issue]:
    out: list[Issue] = []

    def need(value, field: str, label: str) -> None:
        if value in (None, "", []):
            out.append(Issue(EXTRACTION, ERROR, field, f"Missing {label}."))

    need(inv.invoice_number, "invoice_number", "Amazon invoice number")
    need(inv.invoice_date, "invoice_date", "invoice date")
    need(inv.order_number, "order_number", "order number")
    need(inv.billing.name, "billing.name", "customer (billing) name")
    need(inv.billing.lines, "billing.lines", "billing address")
    need(inv.billing.city, "billing.city", "billing city")
    need(inv.billing.state, "billing.state", "billing state")
    need(inv.billing.pincode, "billing.pincode", "billing PIN code")
    need(inv.billing.state_code, "billing.state_code", "billing state code")
    need(inv.place_of_supply, "place_of_supply", "place of supply")
    need(inv.source_grand_total, "source_grand_total", "grand total")
    if inv.billing.pincode and not re.fullmatch(r"\d{6}", inv.billing.pincode):
        out.append(Issue(EXTRACTION, ERROR, "billing.pincode", "PIN code must be 6 digits."))

    if not inv.items:
        out.append(Issue(EXTRACTION, ERROR, "items", "No line items found."))
    for n, it in enumerate(inv.items, 1):
        f = f"items[{n}]"
        if it.kind == "product":
            if not it.description.strip():
                out.append(Issue(EXTRACTION, ERROR, f, f"Line {n}: missing product description."))
            if not it.hsn:
                out.append(Issue(EXTRACTION, ERROR, f, f"Line {n}: missing HSN code."))
            elif not re.fullmatch(r"\d{4,8}", it.hsn):
                out.append(Issue(EXTRACTION, ERROR, f, f"Line {n}: HSN '{it.hsn}' is not 4–8 digits."))
            if it.quantity is None or it.quantity <= 0 or it.quantity != it.quantity.to_integral():
                out.append(Issue(EXTRACTION, ERROR, f, f"Line {n}: invalid quantity '{it.quantity}'."))
        if it.net_amount is None:
            out.append(Issue(EXTRACTION, ERROR, f, f"Line {n}: missing taxable (net) amount."))
        elif it.net_amount < 0:
            out.append(Issue(EXTRACTION, ERROR, f, f"Line {n}: negative taxable value."))
        elif it.kind == "product" and it.net_amount == 0:
            out.append(Issue(EXTRACTION, ERROR, f, f"Line {n}: product taxable value is zero."))
        if it.total_amount is None:
            out.append(Issue(EXTRACTION, ERROR, f, f"Line {n}: missing line total."))
        if not it.taxes:
            out.append(Issue(EXTRACTION, ERROR, f, f"Line {n}: no tax details found."))
        if it.include and it.kind == "charge" and not it.hsn and (it.net_amount or ZERO) != 0:
            out.append(Issue(BUSINESS, WARNING, f,
                             f"Line {n} ('{it.description}') is a non-zero charge without HSN/SAC; "
                             "the Tax Analysis will show it without a code."))
    return out


def line_checks(inv: AmazonInvoice) -> list[tuple[int, Check]]:
    """All Decimal reconciliation checks, per line, for display and validation."""
    tol = _tol()
    res: list[tuple[int, Check]] = []
    for n, it in enumerate(inv.items, 1):
        if it.unit_price is not None and it.net_amount is not None:
            qty = it.quantity if it.quantity is not None else Decimal("1")
            expected = q2(it.unit_price * qty + (it.discount or ZERO))
            res.append((n, Check("Unit price × qty + discount = net amount", expected, it.net_amount, tol)))
        for t in it.taxes:
            if it.net_amount is not None:
                res.append((n, Check(f"{t.tax_type} {t.rate}% of net amount",
                                     q2(it.net_amount * t.rate / 100), t.amount, tol)))
        if it.net_amount is not None and it.total_amount is not None:
            res.append((n, Check("Net amount + tax = line total",
                                 q2(it.net_amount + it.tax_total), it.total_amount, tol)))
    return res


def validate_financial(inv: AmazonInvoice) -> list[Issue]:
    out: list[Issue] = []
    for n, chk in line_checks(inv):
        if not chk.ok:
            out.append(Issue(FINANCIAL, WARNING, f"items[{n}]",
                             f"Line {n}: {chk.label} – expected {chk.expected}, invoice shows "
                             f"{chk.actual} (diff {chk.diff})."))
    for n, it in enumerate(inv.items, 1):
        types = {t.tax_type for t in it.taxes}
        if "IGST" in types and types & {"CGST", "SGST", "UTGST"}:
            out.append(Issue(FINANCIAL, ERROR, f"items[{n}]", f"Line {n}: mixes IGST with CGST/SGST."))
        cg = [t for t in it.taxes if t.tax_type == "CGST"]
        sg = [t for t in it.taxes if t.tax_type in ("SGST", "UTGST")]
        if bool(cg) != bool(sg):
            out.append(Issue(FINANCIAL, ERROR, f"items[{n}]", f"Line {n}: CGST without SGST/UTGST (or vice versa)."))
        elif cg and (cg[0].rate != sg[0].rate or cg[0].amount != sg[0].amount):
            out.append(Issue(FINANCIAL, WARNING, f"items[{n}]", f"Line {n}: CGST and SGST differ."))

    tol = _tol()
    if inv.items and inv.source_grand_total is not None:
        total = sum((it.total_amount or ZERO for it in inv.items), ZERO)
        if abs(total - inv.source_grand_total) > tol:
            out.append(Issue(FINANCIAL, ERROR, "source_grand_total",
                             f"Sum of line totals {total} ≠ invoice grand total {inv.source_grand_total}."))
        taxable = sum((it.net_amount or ZERO for it in inv.items), ZERO)
        tax = sum((it.tax_total for it in inv.items), ZERO)
        if abs(taxable + tax - inv.source_grand_total) > tol:
            out.append(Issue(FINANCIAL, ERROR, "source_grand_total",
                             f"Taxable {taxable} + tax {tax} ≠ grand total {inv.source_grand_total}."))
    if inv.items and inv.source_tax_total is not None:
        tax = sum((it.tax_total for it in inv.items), ZERO)
        if abs(tax - inv.source_tax_total) > tol:
            out.append(Issue(FINANCIAL, ERROR, "source_tax_total",
                             f"Sum of line taxes {tax} ≠ invoice tax total {inv.source_tax_total}."))
    if inv.amount_in_words and inv.source_grand_total is not None:
        if not words_match(inv.amount_in_words, inv.source_grand_total):
            out.append(Issue(FINANCIAL, WARNING, "amount_in_words",
                             f"Amount in words ('{inv.amount_in_words}') does not match {inv.source_grand_total}."))
    excluded = [n for n, it in enumerate(inv.items, 1) if not it.include and (it.total_amount or ZERO) != 0]
    if excluded:
        out.append(Issue(FINANCIAL, WARNING, "items",
                         f"Excluded line(s) {excluded} carry non-zero amounts; output totals will differ "
                         "from the Amazon invoice."))
    return out


def validate_business(inv: AmazonInvoice, fn: FilenameInfo | None = None) -> list[Issue]:
    """Cross-checks only – tax type is read from the source and never decided here."""
    out: list[Issue] = []
    company = config.COMPANY_DETAILS
    if fn and inv.invoice_number and fn.invoice_number.upper() != inv.invoice_number.upper():
        out.append(Issue(BUSINESS, ERROR, "invoice_number",
                         f"Filename says {fn.invoice_number} but the PDF says {inv.invoice_number}."))
    if inv.seller.gstin and company["gstin"] and inv.seller.gstin != company["gstin"]:
        out.append(Issue(BUSINESS, ERROR, "seller.gstin",
                         "Seller GSTIN on the Amazon invoice does not match NEW JOTHI STORES LLP."))
    if inv.billing.state_code:
        official = state_name_for_code(inv.billing.state_code)
        if official is None:
            out.append(Issue(BUSINESS, WARNING, "billing.state_code",
                             f"Unknown GST state code {inv.billing.state_code}."))
        elif inv.billing.state and not states_equal(official, inv.billing.state):
            out.append(Issue(BUSINESS, WARNING, "billing.state_code",
                             f"State code {inv.billing.state_code} is {official}, but billing state is "
                             f"{inv.billing.state}."))
    if inv.place_of_supply and inv.billing.state and not states_equal(inv.place_of_supply, inv.billing.state):
        out.append(Issue(BUSINESS, WARNING, "place_of_supply",
                         "Place of supply differs from billing state – buyer block prints place of supply as extracted."))
    # Description of Goods generated from the Amazon title: parts that could not be read need a human check.
    from src.field_mapper import goods_description
    for n, it in enumerate(inv.items, 1):
        if it.kind == "product" and it.include and it.source_description:
            g = goods_description(it.source_description)
            if it.description == g.text and g.review:            # still the automatic text, not yet edited
                out.append(Issue(BUSINESS, WARNING, f"items[{n}]",
                                 f"Line {n} description '{g.text}': " + " ".join(g.review)))
    # Consistency of the tax type printed by Amazon with the states involved (flag only).
    types = {t.tax_type for it in inv.items for t in it.taxes}
    if inv.place_of_supply and company["state_name"] and types:
        intra = states_equal(inv.place_of_supply, company["state_name"])
        if intra and "IGST" in types:
            out.append(Issue(BUSINESS, WARNING, "taxes",
                             "Place of supply is the company's own state but the invoice charges IGST."))
        if not intra and types & {"CGST", "SGST"}:
            out.append(Issue(BUSINESS, WARNING, "taxes",
                             "Place of supply is another state but the invoice charges CGST/SGST."))
    return out


def validate_output_meta(meta: OutputMeta, register_conflict: str | None = None) -> list[Issue]:
    out: list[Issue] = []
    pat = rf"{re.escape(config.OUTPUT_INVOICE_PREFIX)}/\d+/\d{{2}}-\d{{2}}"
    if not meta.invoice_no:
        out.append(Issue(BUSINESS, ERROR, "meta.invoice_no", "Enter the NEW JOTHI invoice number."))
    elif not re.fullmatch(pat, meta.invoice_no):
        out.append(Issue(BUSINESS, ERROR, "meta.invoice_no",
                         f"Invoice number must look like {config.OUTPUT_INVOICE_PREFIX}/1333/26-27."))
    if meta.invoice_date is None:
        out.append(Issue(BUSINESS, ERROR, "meta.invoice_date", "Enter the invoice date."))
    if register_conflict:
        out.append(Issue(BUSINESS, ERROR, "meta.invoice_no", register_conflict))
    return out


def validate_all(inv: AmazonInvoice, fn: FilenameInfo | None = None) -> list[Issue]:
    return validate_extraction(inv) + validate_financial(inv) + validate_business(inv, fn)


def has_errors(issues: list[Issue]) -> bool:
    return any(i.severity == ERROR for i in issues)
