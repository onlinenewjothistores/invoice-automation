"""Phase 5 – mapping between the extracted invoice, the review UI and both outputs.

* invoice_to_rows / rows_to_items   – flat line-item rows for the editable table
* build_document                    – the single confirmed view model used by the
                                       GST PDF and the Excel export alike
* excel_columns                     – column-wise flat export of all details
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

import config
from src.gst_calculator import ZERO, amount_in_words, financial_year, q2
from src.gst_states import display_state
from src.models import AmazonInvoice, FilenameInfo, LineItem, OutputMeta, TaxComponent

TAX_TYPES = ("IGST", "CGST", "SGST")


# ---------------------------------------------------------------- review table
ROW_COLUMNS = ["include", "kind", "description", "hsn", "quantity", "unit_price", "discount",
               "net_amount", "igst_rate", "igst_amount", "cgst_rate", "cgst_amount",
               "sgst_rate", "sgst_amount", "total_amount", "asin", "sku", "source_description", "unit"]


def invoice_to_rows(inv: AmazonInvoice) -> list[dict]:
    rows = []
    for it in inv.items:
        r = {k: getattr(it, k) for k in ("include", "kind", "description", "hsn", "quantity",
                                          "unit_price", "discount", "net_amount", "total_amount",
                                          "asin", "sku", "source_description", "unit")}
        for t in TAX_TYPES:
            r[f"{t.lower()}_rate"] = r[f"{t.lower()}_amount"] = None
        for tc in it.taxes:
            key = "sgst" if tc.tax_type in ("SGST", "UTGST") else tc.tax_type.lower()
            r[f"{key}_rate"], r[f"{key}_amount"] = tc.rate, tc.amount
        rows.append({k: r[k] for k in ROW_COLUMNS})
    return rows


def _dec(v) -> Decimal | None:
    if v is None or (isinstance(v, float) and v != v) or str(v).strip() in ("", "None", "nan"):
        return None
    try:
        return Decimal(str(v).replace(",", "").strip())
    except InvalidOperation as exc:
        raise ValueError(f"'{v}' is not a number") from exc


def rows_to_items(rows: list[dict]) -> list[LineItem]:
    """Edited table rows -> LineItems. Values are taken exactly as entered."""
    items = []
    for r in rows:
        if not any(str(r.get(k) or "").strip() for k in ("description", "net_amount", "total_amount")):
            continue  # blank row added in the editor
        taxes = []
        for t in TAX_TYPES:
            amt = _dec(r.get(f"{t.lower()}_amount"))
            rate = _dec(r.get(f"{t.lower()}_rate"))
            if amt is not None or rate is not None:
                taxes.append(TaxComponent(t, rate if rate is not None else ZERO, amt if amt is not None else ZERO))
        items.append(LineItem(
            description=str(r.get("description") or "").strip(),
            hsn=str(r.get("hsn") or "").strip(),
            quantity=_dec(r.get("quantity")),
            unit_price=_dec(r.get("unit_price")),
            discount=_dec(r.get("discount")),
            net_amount=_dec(r.get("net_amount")),
            taxes=taxes,
            total_amount=_dec(r.get("total_amount")),
            kind=str(r.get("kind") or "product").strip() or "product",
            asin=str(r.get("asin") or "").strip(),
            sku=str(r.get("sku") or "").strip(),
            source_description=str(r.get("source_description") or "").strip(),
            unit=str(r.get("unit") or "").strip().upper(),
            include=bool(r.get("include", True)) if r.get("include") is not None else True,
        ))
    return items


def diff_invoices(original: AmazonInvoice, edited: AmazonInvoice) -> list[tuple[str, str, str]]:
    """(field, original, edited) for every value the user changed."""
    from src.models import to_plain
    out: list[tuple[str, str, str]] = []

    def walk(a, b, path: str) -> None:
        if isinstance(a, dict) and isinstance(b, dict):
            for k in a.keys() | b.keys():
                walk(a.get(k), b.get(k), f"{path}.{k}" if path else k)
        elif isinstance(a, list) and isinstance(b, list) and not (a and not isinstance(a[0], (dict, list))):
            for i in range(max(len(a), len(b))):
                walk(a[i] if i < len(a) else None, b[i] if i < len(b) else None, f"{path}[{i + 1}]")
        elif a != b:
            out.append((path, "" if a is None else str(a), "" if b is None else str(b)))

    walk(to_plain(original), to_plain(edited), "")
    return sorted(out)


# ---------------------------------------------------------------- output numbering
def suggest_invoice_no(number: str | int | None, inv_date: date | None) -> str:
    if not number or inv_date is None:
        return ""
    return f"{config.OUTPUT_INVOICE_PREFIX}/{int(number)}/{financial_year(inv_date)}"


def safe_invoice_no(invoice_no: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]", "_", invoice_no)


# ---------------------------------------------------------------- document model
@dataclass
class DocLine:
    sl: int
    description: str
    hsn: str
    gst_rate: Decimal
    quantity: Decimal | None
    rate: Decimal | None
    disc_amount: Decimal | None
    amount: Decimal
    kind: str
    unit: str = ""


@dataclass
class TaxRow:
    hsn: str
    taxable: Decimal
    components: dict[str, tuple[Decimal, Decimal]]  # type -> (rate, amount)
    total_tax: Decimal


@dataclass
class GSTDocument:
    company: dict
    invoice_no: str
    invoice_date: date
    mode_of_payment: str
    buyer_title: str
    buyer_address: str
    buyer_state_line: str
    state_name: str
    state_code: str
    place_of_supply: str
    lines: list[DocLine]
    tax_mode: str                                   # "IGST" or "CGST_SGST"
    tax_totals: dict[str, Decimal]                  # IGST -> amt  or CGST/SGST -> amt
    total_quantity: Decimal
    unit: str
    taxable_total: Decimal
    tax_total: Decimal
    grand_total: Decimal
    amount_words: str
    tax_words: str
    tax_rows: list[TaxRow] = field(default_factory=list)
    amazon_invoice_no: str = ""
    amazon_order_no: str = ""


_ASIN_TAIL = re.compile(r"\|?\s*\bB0[A-Z0-9]{8}\b.*$")


# ---- Description of Goods (reference: printed GST invoice AMZ/1406/26-27) ----
#   Hard case (PC): ONLY the owner's Tally PC stock items (PC_STOCK_ITEMS), exact spelling, no material: a single
#   bag by size (20-22 / 23-25 / 26-28 inch -> "PC LUGGAGE 20INCH" / "PC LUGGAGE BAG 24" / "PC LUGGAGE BAG 28 INCH"),
#   sets by count ("PC LUGGAGE 2PCS SET", "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER", "PC LUGGAGE 4 PCS SETS", ...).
#   A title that says "soft case" uses ONLY the owner's Tally SOFT stock items (SOFT_STOCK_ITEMS), exact spelling,
#   no brand added: a single bag by size (Small=20, Medium=24, Large=28 inch -> "SOFT LUGGAGE 24INCH"), a set of 2
#   ("SOFT LUGGAGE 2PCS SETS" / "... 2PCS SET 20 & 24 INCH"), a set of 3 ("SOFT LUGGAGE 3PCS SETS" / NXST15 / NXST80).
# Quantity unit: SET for a multi-piece set ("1 SET", per SET), PCS for a single piece.
# Every part comes from words printed in the Amazon title; a part not found is left out and
# reported for manual review – nothing is invented.
GOODS_MATERIALS = [("POLYPROPYLENE", r"poly\s*propylene"), ("POLYCARBONATE", r"poly\s*carbonate"),
                   ("ABS", r"\babs\b"), ("ALUMINIUM", r"alumin(?:i)?um"), ("NYLON", r"\bnylon\b"),
                   ("POLYESTER", r"\bpolyester\b")]
GOODS_SOFT_WORDS = r"\bsoft[\s\-]*(?:case|cases|sided|side|luggage|bag|bags|shell|body)\b|\bsoftcase\b"
GOODS_HARD_WORDS = r"\bhard[\s\-]*(?:case|cases|sided|side|shell)\b|\bhardcase\b"
# SOFT single bags are named by size in Tally ("SOFT LUGGAGE 24INCH"): Small/Cabin = 20, Medium = 24, Large = 28 inch.
GOODS_SIZE_WORDS = {"small": 20, "medium": 24, "large": 28}


def _bucket_inches(n: int) -> int | None:
    """Owner's soft-case size bands: 20-22 inch = small (20), 23-25 = medium (24), 26-28 = large (28)."""
    return 20 if 20 <= n <= 22 else 24 if 23 <= n <= 25 else 28 if 26 <= n <= 28 else None


def soft_size_inches(title: str) -> tuple[int | None, list[str]]:
    """Size item (20 / 24 / 28) for a single soft-case bag from the Amazon title. Order of trust:
    1. the inch value printed in the title (22 inch -> 20, 24 inch -> 24, 27 inch -> 28; bands above),
    2. the size word ("Small / Medium / Large Size"),
    3. the centimetre length (up to 60 cm = 20, up to 70 cm = 24, longer = 28).
    Sources that disagree are flagged for the person; a size outside the bands is flagged, never guessed."""
    low = (title or "").lower()
    notes: list[str] = []
    found: dict[str, int] = {}
    inch = re.search(r"\b(\d{2})\s*(?:inch(?:es)?|in\b|\")", low)
    if inch:
        band = _bucket_inches(int(inch.group(1)))
        if band:
            found["inch"] = band
        else:
            notes.append(f"{inch.group(1)} inch is outside the soft-case sizes (20-22 small, 23-25 medium, 26-28 large).")
    word = re.search(r"\b(small|medium|large)\s+size\b", low)
    if word:
        found["word"] = GOODS_SIZE_WORDS[word.group(1)]
    cm = re.search(r"\b(\d{2,3})\s*cm\b", low)
    if cm:
        n = int(cm.group(1))
        found["cm"] = 20 if n <= 60 else 24 if n <= 70 else 28
    if len(set(found.values())) > 1:
        notes.append("Size in the title is not consistent (" + ", ".join(f"{k}: {v} inch" for k, v in found.items())
                     + ") – please confirm the size.")
    size = found.get("inch") or found.get("word") or found.get("cm")
    if size is None and not notes:
        notes.append("Size (inch, small / medium / large, or cm) not found in the title.")
    return size, notes


# The owner's Tally stock items for SOFT cases – used STRICTLY (exact spelling, no brand added).
SOFT_STOCK_ITEMS = ["SOFT LUGGAGE 20INCH", "SOFT LUGGAGE 24INCH", "SOFT LUGGAGE 28INCH", "SOFT LUGGAGE 2PCS",
                    "SOFT LUGGAGE 2PCS SET 20 & 24 INCH", "SOFT LUGGAGE 2PCS SETS",
                    "SOFT LUGGAGE-3001", "SOFT LUGGAGE-3005", "SOFT LUGGAGE-3008",
                    "SOFT LUGGAGE 3PCS SET NXST15 STANDARD", "SOFT LUGGAGE 3PCS SET NXST80 STANDARD", "SOFT LUGGAGE 3PCS SETS"]


def _cm_sizes(title: str) -> list[int]:
    return [20 if n <= 60 else 24 if n <= 70 else 28 for n in (int(x) for x in re.findall(r"\b(\d{2,3})\s*cm\b", title.lower()))]


def soft_stock_item(g: "GoodsDescription", title: str) -> str:
    """Pick the Tally stock item for a soft-case title. Anything that is not an exact item of SOFT_STOCK_ITEMS is flagged."""
    if g.pieces == 1:                                        # a single soft bag is named by its size
        g.size_inches, notes = soft_size_inches(title)
        g.review += notes
        text = f"SOFT LUGGAGE {g.size_inches}INCH" if g.size_inches else "SOFT LUGGAGE"
    elif g.pieces == 2:
        text = "SOFT LUGGAGE 2PCS SET 20 & 24 INCH" if sorted(set(_cm_sizes(title))) == [20, 24] else "SOFT LUGGAGE 2PCS SETS"
    elif g.pieces == 3:
        model = re.search(r"\bNXST(15|80)\b", title.upper())
        text = f"SOFT LUGGAGE 3PCS SET NXST{model.group(1)} STANDARD" if model else "SOFT LUGGAGE 3PCS SETS"
    elif g.pieces:
        text = f"SOFT LUGGAGE {g.pieces}PCS SETS"
    else:
        text = "SOFT LUGGAGE"
    if text not in SOFT_STOCK_ITEMS:
        g.review.append(f"'{text}' is not one of the Tally soft-case stock items – please choose the right item.")
    return text


# The owner's Tally stock items for hard-case (PC) luggage – used STRICTLY. Polycarbonate, polypropylene and ABS all
# go under "PC" (the material is never printed).
PC_STOCK_ITEMS = ["PC LUGGAGE 12INCH", "PC Luggage 14inch", "PC LUGGAGE 20INCH", "PC LUGGAGE 2PCS SET", "PC LUGGAGE 2PCS SET(22/26)",
                  "PC LUGGAGE 2PCS SET STANDARD", "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER", "PC LUGGAGE 4 PCS SETS",
                  "PC LUGGAGE BAG 20 INCH", "PC LUGGAGE BAG 24", "PC LUGGAGE BAG 28 INCH", "PC LUGGAGE BAG 28 INCH ECONOMY",
                  "PC LUGGAGE BAG 2PCS (20/24)", "PC LUGGAGE BAG 2 PCS SET (21/25)", "PC LUGGAGE BAG 3PCS SET",
                  "PC LUGGAGE BAG 5PCS SET", "PC LUGGAGE BAGS 3PCS SET (19/23/27)", "PC LUGGAGE BAGS 3PCS SET(20/24/28)"]
_PC_SINGLE = {20: "PC LUGGAGE 20INCH", 24: "PC LUGGAGE BAG 24", 28: "PC LUGGAGE BAG 28 INCH"}
_PC_SET = {2: "PC LUGGAGE 2PCS SET", 4: "PC LUGGAGE 4 PCS SETS", 5: "PC LUGGAGE BAG 5PCS SET"}


def pc_stock_item(g: "GoodsDescription", title: str) -> str:
    """Tally stock item for a hard-case title: a single bag by size (same bands as soft case), a set by piece count.
    Anything that is not an exact item of PC_STOCK_ITEMS is flagged for the person, never silently accepted."""
    if g.pieces == 1:
        g.size_inches, notes = soft_size_inches(title)
        g.review += notes
        text = _PC_SINGLE.get(g.size_inches or 0, "PC LUGGAGE")
    elif g.pieces == 3:
        text = "PC LUGGAGE 3PCS SETS" + (f" {g.brand}" if g.brand else "")
    else:
        text = _PC_SET.get(g.pieces or 0, f"PC LUGGAGE {g.pieces}PCS SETS")
    if text not in PC_STOCK_ITEMS:
        g.review.append(f"'{text}' is not one of the Tally PC stock items – please choose the right item.")
    return text


GOODS_TYPE_WORDS = r"\b(luggage|trolley\s*bags?|suitcases?)\b"
GOODS_BRANDS = ["AMERICAN TRAVELLER", "SKYCARRY"]          # brands seen in the supplier's Amazon titles
GOODS_DEFAULT_BRAND = "AMERICAN TRAVELLER"
_NUM_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


@dataclass
class GoodsDescription:
    text: str
    material: str = ""
    product_type: str = ""
    pieces: int | None = None
    brand: str = ""
    size_inches: int | None = None                        # only for a single SOFT bag (20 / 24 / 28)
    case_kind: str = "PC"                                 # "PC" (hard case, default) or "SOFT" (title says soft case)
    review: list[str] = field(default_factory=list)      # reasons the user should check the text


def goods_description(title: str) -> GoodsDescription:
    """Amazon product title -> reference-style Description of Goods."""
    t = _ASIN_TAIL.sub("", title or "")
    low = t.lower()
    g = GoodsDescription(text="")

    g.material = next((name for name, pat in GOODS_MATERIALS if re.search(pat, low)), "")   # info only

    if re.search(GOODS_SOFT_WORDS, low):
        g.case_kind = "SOFT"
        if re.search(GOODS_HARD_WORDS, low):
            g.case_kind = "PC"
            g.review.append("Title mentions both hard and soft case – please confirm PC / SOFT.")

    if re.search(GOODS_TYPE_WORDS, low):
        g.product_type = "LUGGAGE"
    else:
        g.review.append("Product type (luggage / trolley bag / suitcase) not found in the title.")

    m = (re.search(r"\bset\s+of\s+(\d+|two|three|four|five|six)\b", low)
         or re.search(r"\b(\d+)\s*(?:pcs|pieces|piece|pc)\s*(?:luggage\s*)?set\b", low)
         or re.search(r"\b(\d+)\s*-?\s*(?:pcs|pieces)\b", low))
    if m:
        n = m.group(1)
        g.pieces = int(n) if n.isdigit() else _NUM_WORDS[n]
    elif g.product_type and re.search(r"\b(trolley\s*bag|suitcase|luggage)\b", low) and "set" not in low.split():
        g.pieces = 1                                         # a single trolley bag / suitcase
    else:
        g.review.append("Number of pieces not found in the title.")

    upper = re.sub(r"\s+", " ", t.upper())
    g.brand = next((b for b in GOODS_BRANDS if b in upper), "")
    if not g.brand:
        g.review.append("Brand not found in the title.")
    elif g.brand != GOODS_DEFAULT_BRAND:
        g.review.append(f"Brand is {g.brand}, not {GOODS_DEFAULT_BRAND} – please confirm.")

    if g.case_kind == "SOFT":
        g.text = soft_stock_item(g, t)
        return g
    if g.pieces is not None and g.product_type:
        g.text = pc_stock_item(g, t)
        return g
    g.text = " ".join(p for p in (g.case_kind, g.product_type, g.brand) if p)       # parts missing: flagged, nothing invented
    return g


def goods_unit(pieces: int | None) -> str:
    """Quantity unit printed on the invoice: 'SET' for a multi-piece set, 'PCS' otherwise."""
    return "SET" if pieces and pieces > 1 else config.UNIT_OF_MEASURE


def build_buyer_lines(inv: AmazonInvoice) -> tuple[str, str, str]:
    b = inv.billing
    title = f"{inv.invoice_number}{config.BUYER_TITLE_SEPARATOR}{b.name}"
    sep = config.BUYER_ADDRESS_SEPARATOR
    parts = [ln for ln in b.lines if ln.strip()] + [p for p in (b.city, b.state, b.pincode) if p]
    joined = sep.join(p.strip().strip(",") for p in parts)
    address = re.sub(r"\s*,[\s,]*", sep, joined) + (f" {b.country}" if b.country else "")
    state_line = f"{display_state(b.state)} - {b.pincode}, India" if b.state else ""
    return title, address, state_line


def build_document(inv: AmazonInvoice, meta: OutputMeta) -> GSTDocument:
    if meta.invoice_date is None:
        raise ValueError("Output invoice date is required.")
    included = [it for it in inv.items if it.include]
    if not included:
        raise ValueError("No line items selected for output.")
    types = {t.tax_type for it in included for t in it.taxes}
    if "IGST" in types and types & {"CGST", "SGST", "UTGST"}:
        raise ValueError("Invoice mixes IGST and CGST/SGST – cannot render a single tax layout.")
    tax_mode = "IGST" if "IGST" in types or not types else "CGST_SGST"

    lines = [DocLine(
        sl=n, description=it.description, hsn=it.hsn, gst_rate=it.gst_rate,
        quantity=it.quantity, rate=it.unit_price,
        disc_amount=abs(it.discount) if it.discount else None,
        amount=it.net_amount or ZERO, kind=it.kind,
        unit=(it.unit or config.UNIT_OF_MEASURE) if it.kind == "product" else "",
    ) for n, it in enumerate(included, 1)]
    product_units = {ln.unit for ln in lines if ln.kind == "product"}

    keys = ["IGST"] if tax_mode == "IGST" else ["CGST", "SGST"]
    tax_totals = {k: ZERO for k in keys}
    rows: dict[tuple[str, Decimal], TaxRow] = {}
    for it in included:
        key = (it.hsn, it.gst_rate)
        row = rows.setdefault(key, TaxRow(it.hsn, ZERO, {k: (ZERO, ZERO) for k in keys}, ZERO))
        row.taxable += it.net_amount or ZERO
        for t in it.taxes:
            k = "SGST" if t.tax_type in ("SGST", "UTGST") else t.tax_type
            tax_totals[k] += t.amount
            row.components[k] = (t.rate, row.components[k][1] + t.amount)
            row.total_tax += t.amount

    taxable = sum((it.net_amount or ZERO for it in included), ZERO)
    tax = sum((it.tax_total for it in included), ZERO)
    grand = sum((it.total_amount or ZERO for it in included), ZERO)
    title, address, state_line = build_buyer_lines(inv)
    return GSTDocument(
        company=dict(config.COMPANY_DETAILS),
        invoice_no=meta.invoice_no, invoice_date=meta.invoice_date,
        mode_of_payment=meta.mode_of_payment,
        buyer_title=title, buyer_address=address, buyer_state_line=state_line,
        state_name=display_state(inv.billing.state) if inv.billing.state else "",
        state_code=inv.billing.state_code,
        place_of_supply=display_state(inv.place_of_supply) if inv.place_of_supply else "",
        lines=lines, tax_mode=tax_mode, tax_totals=tax_totals,
        total_quantity=sum((ln.quantity or ZERO for ln in lines if ln.kind == "product"), ZERO),
        unit=product_units.pop() if len(product_units) == 1 else "",      # mixed units: number only
        taxable_total=q2(taxable), tax_total=q2(tax), grand_total=q2(grand),
        amount_words=amount_in_words(grand), tax_words=amount_in_words(tax),
        tax_rows=list(rows.values()),
        amazon_invoice_no=inv.invoice_number, amazon_order_no=inv.order_number,
    )


# ---------------------------------------------------------------- column-wise export
def excel_columns(inv: AmazonInvoice, meta: OutputMeta, fn: FilenameInfo | None) -> tuple[list[str], list[list]]:
    """Every extracted + confirmed detail as columns; one row per line item."""
    b, s = inv.billing, inv.shipping
    head = {
        "Output Invoice No": meta.invoice_no,
        "Output Invoice Date": meta.invoice_date,
        "Amazon Invoice No": inv.invoice_number,
        "Amazon Invoice Date": inv.invoice_date,
        "Invoice Details": inv.invoice_details,
        "Order No": inv.order_number,
        "Order Date": inv.order_date,
        "File Reference No": fn.reference_number if fn else "",
        "File Status": fn.status if fn else "",
        "Seller Name": inv.seller.name,
        "Seller GSTIN": inv.seller.gstin,
        "Seller PAN": inv.seller.pan,
        "Buyer (Bill To)": build_buyer_lines(inv)[0],
        "Billing Name": b.name,
        "Billing Address": ", ".join(b.lines),
        "Billing City": b.city,
        "Billing State": b.state,
        "Billing PIN": b.pincode,
        "Billing Country": b.country,
        "Billing State Code": b.state_code,
        "Shipping Name": s.name,
        "Shipping Address": ", ".join(s.lines),
        "Shipping City": s.city,
        "Shipping State": s.state,
        "Shipping PIN": s.pincode,
        "Shipping Country": s.country,
        "Shipping State Code": s.state_code,
        "Place of Supply": inv.place_of_supply,
        "Place of Delivery": inv.place_of_delivery,
    }
    line_cols = ["Line No", "Line Type", "Included In Output", "Description", "ASIN", "SKU", "HSN",
                 "Qty", "Unit Price", "Discount", "Taxable Value", "GST Rate %", "IGST Rate %",
                 "IGST Amount", "CGST Rate %", "CGST Amount", "SGST Rate %", "SGST Amount",
                 "Line Total"]
    tail = {
        "Invoice Taxable Total": sum((it.net_amount or ZERO for it in inv.items), ZERO),
        "Invoice Tax Total": inv.source_tax_total,
        "Invoice Grand Total": inv.source_grand_total,
        "Amount in Words (Amazon)": inv.amount_in_words,
    }
    extra_line = ["Amazon Description"]                      # appended last: older workbooks stay compatible
    rows = []
    for n, (it, r) in enumerate(zip(inv.items, invoice_to_rows(inv)), 1):
        line = [n, it.kind, "Yes" if it.include else "No", it.description, it.asin, it.sku, it.hsn,
                it.quantity, it.unit_price, it.discount, it.net_amount, it.gst_rate,
                r["igst_rate"], r["igst_amount"], r["cgst_rate"], r["cgst_amount"],
                r["sgst_rate"], r["sgst_amount"], it.total_amount]
        rows.append(list(head.values()) + line + list(tail.values()) + [it.source_description or it.description])
    return list(head) + line_cols + list(tail) + extra_line, rows
