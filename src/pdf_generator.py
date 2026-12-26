"""Phase 7 – NEW JOTHI STORES LLP GST Tax Invoice (ReportLab).

Layout reproduced from the approved reference templates/reference/Sales_AMZ_1333_26-27.pdf:
coordinates, rule positions, column edges, fill colour (#E0DDFF), fonts
(Helvetica 8 / 16 bold) and the three header icons were measured from that file.
All coordinates below are "top" values (points from the top edge), as measured.
"""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from pathlib import Path

from reportlab.lib.colors import Color, black
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

import config
from src.field_mapper import GSTDocument
from src.gst_calculator import fmt_money, fmt_qty

logger = logging.getLogger("invoice_poc.pdf")

PAGE_W, PAGE_H = A4
LAVENDER = Color(0.878, 0.867, 1.0)
X0, X1 = 23, 571
REG, BOLD = "Helvetica", "Helvetica-Bold"
FS = 8
LH = 9.5            # item line height
ITEM_COLS = [23, 40, 259, 286, 341, 385, 412, 439, 505, 571]
TABLE_END = 670     # top of the Total row on the reference (one tax-analysis row)
CONT_END = 800      # table end on non-final pages
ADDRESS_MIN_SCALE = 0.80
SIGN_RIGHT = 560.5     # signature block right edge on the reference
TEXT_SCALE = 0.935     # reference text is drawn ~93.5% width (measured: footer 102pt vs 109pt unscaled)
ADDRESS_W = 298        # reference address line spans x 26–324


class PDFGenerationError(Exception):
    pass


def _rupee_font() -> str | None:
    """'₹' is not in Helvetica; the reference uses a separate glyph font. Use Arial if present."""
    try:
        pdfmetrics.getFont("RupeeFont")
        return "RupeeFont"
    except KeyError:
        pass
    for path in (Path("C:/Windows/Fonts/arialbd.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")):
        if path.exists():
            font = TTFont("RupeeFont", str(path))
            if 0x20B9 in font.face.charToGlyph:
                pdfmetrics.registerFont(font)
                return "RupeeFont"
    return None


class _Pen:
    def __init__(self, c: Canvas):
        self.c = c

    def y(self, top: float, size: float = FS) -> float:
        return PAGE_H - top - size * 0.76          # baseline for a glyph whose top edge is `top`

    def _draw(self, x, top, s, font, size, scale, align):
        width = pdfmetrics.stringWidth(s, font, size) * scale
        if align == "right":
            x -= width
        elif align == "center":
            x -= width / 2
        self.c.saveState()                      # keep Tz from leaking into later text
        t = self.c.beginText(x, self.y(top, size))
        t.setFont(font, size)
        t.setHorizScale(scale * 100)
        t.textOut(s)
        self.c.drawText(t)
        self.c.restoreState()
        return width

    def text(self, x, top, s, font=REG, size=FS, align="left"):
        """All text is drawn at the reference's base horizontal scale (TEXT_SCALE)."""
        return self._draw(x, top, s, font, size, TEXT_SCALE, align)

    def fit(self, x, top, s, max_w, font=REG, size=FS, align="left"):
        """Squeeze further (like the reference) when wider than max_w at the base scale."""
        width = pdfmetrics.stringWidth(s, font, size)
        scale = min(TEXT_SCALE, max_w / width) if width else TEXT_SCALE
        return self._draw(x, top, s, font, size, scale, align)

    def hline(self, top, x0=X0, x1=X1):
        self.c.line(x0, PAGE_H - top, x1, PAGE_H - top)

    def vline(self, x, top0, top1):
        self.c.line(x, PAGE_H - top0, x, PAGE_H - top1)

    def fill(self, x0, top0, x1, top1, color=LAVENDER):
        self.c.setFillColor(color)
        self.c.rect(x0, PAGE_H - top1, x1 - x0, top1 - top0, stroke=0, fill=1)
        self.c.setFillColor(black)

    def icon(self, name, x0, top0, x1, top1):
        p = config.ICON_DIR / f"{name}.png"
        if p.exists():
            self.c.drawImage(str(p), x0, PAGE_H - top1, x1 - x0, top1 - top0)

    def money(self, x_right, top, value, bold=True, rupee=False):
        s = fmt_money(value)
        font = BOLD if bold else REG
        self.text(x_right, top, s, font, align="right")
        if rupee:
            rf = _rupee_font()
            w = pdfmetrics.stringWidth(s, font, FS) * TEXT_SCALE + 2
            if rf:
                self.text(x_right - w, top, "₹", rf, align="right")
            else:
                self.text(x_right - w, top, "Rs.", font, align="right")


# ---------------------------------------------------------------- sections
def _header(p: _Pen, d: GSTDocument) -> float:
    co = d.company
    p.fill(X0, 17, X1, 31)
    p.text(292.4, 20, "Tax Invoice", BOLD, align="center")
    p.fill(X0, 32, X1, 72)
    p.text(290.6, 37.8, co["name"], BOLD, 16, align="center")
    p.text(288.5, 53, co["address"], align="center")
    p.text(293.9, 62, co["address_line2"], align="center")
    p.hline(72)
    p.fill(X0, 72, X1, 101)
    p.icon("gstin", 88, 75, 99, 86)
    p.text(110, 76, "GSTIN/UIN:")
    p.text(159, 76, co["gstin"])
    p.icon("phone", 331, 75, 342, 86)
    p.text(353, 76, "Contact:")
    p.fit(389, 76, co["contact"], 106)
    p.icon("email", 331, 87, 342, 98)
    p.text(353, 88, "E-Mail:")
    p.text(384, 88, co["email"])
    p.hline(101)

    # Buyer (Bill to)
    p.fill(X0, 104, 351, 113)
    p.text(26, 105, "Buyer (Bill to)", BOLD)
    top = 115
    for ln in simpleSplit(d.buyer_title, BOLD, FS, 325):
        p.text(26, top, ln, BOLD)
        top += 9
    # Reference squeezes the address to ~80% width; wrap only beyond that.
    for ln in simpleSplit(d.buyer_address, REG, FS, ADDRESS_W / ADDRESS_MIN_SCALE):
        p.fit(26, top, ln, ADDRESS_W)
        top += 9
    if d.buyer_state_line:
        p.text(26, top, d.buyer_state_line)
        top += 10
    p.text(26, top, "State Name:")
    p.text(77, top, d.state_name)
    p.text(128, top, "Code:")
    p.text(155, top, d.state_code)
    top += 9
    p.text(26, top, "Place of Supply:")
    p.text(90, top, d.place_of_supply)
    top += 11

    p.text(360, 105, "Invoice No.:")
    p.text(408, 105, d.invoice_no, BOLD)
    p.text(360, 115, "Dated:")
    p.text(390, 115, f"{d.invoice_date.day}-{d.invoice_date:%b-%y}", BOLD)
    p.text(360, 124, "Mode/Terms of Payment:")
    if d.mode_of_payment:
        p.text(455, 124, d.mode_of_payment, BOLD)
    return max(163.0, top)          # table top


def _items_frame(p: _Pen, t: float, end: float) -> None:
    """Table header + verticals from t (table top) down to end + 10 (Total row bottom)."""
    p.fill(X0, t, X1, t + 18)
    p.hline(t)
    p.hline(t + 18)
    c = ITEM_COLS
    p.text(26, t + 1, "Sl")
    p.text(26, t + 10, "No.", size=6.5)
    p.text((c[1] + c[2]) / 2, t + 1, "Description of Goods", align="center")
    p.text(264, t + 1, "GST")
    p.text(264, t + 10, "Rate")
    for (a, b), label in zip(((c[3], c[4]), (c[4], c[5]), (c[5], c[6]), (c[7], c[8]), (c[8], c[9])),
                             ("Quantity", "Rate", "per", "Disc Amt", "Amount")):
        p.text((a + b) / 2, t + 1, label, align="center")
    p.text((c[6] + c[7]) / 2, t + 1.5, "Disc. %", size=6.5, align="center")
    for x in c:
        p.vline(x, t, end + 10)
    p.hline(end)
    p.hline(end + 10)


DESC_MIN_SCALE = 0.77   # squeeze onto one line before wrapping (reference squeezes its contact line to ~77%)


def _desc_lines(text: str) -> list[str]:
    if pdfmetrics.stringWidth(text, BOLD, FS) * DESC_MIN_SCALE <= c_w():
        return [text]
    return simpleSplit(text, BOLD, FS, c_w() / DESC_MIN_SCALE) or [""]


def _item_block_height(ln) -> float:
    return max(1, len(_desc_lines(ln.description))) * LH + 1


def c_w() -> float:
    return ITEM_COLS[2] - 43 - 3


def _draw_item(p: _Pen, top: float, ln, default_unit: str) -> float:
    unit = ln.unit or default_unit
    c = ITEM_COLS
    p.text(c[1] - 3, top, str(ln.sl), align="right")
    for i, s in enumerate(_desc_lines(ln.description) or [""]):
        p.fit(43, top + i * LH, s, c_w(), BOLD)
    if ln.gst_rate:
        p.text(265, top, f"{fmt_qty(ln.gst_rate)} %")
    if ln.quantity is not None:
        p.text(c[4] - 2, top, f"{fmt_qty(ln.quantity)} {unit}", BOLD, align="right")
        p.text((c[5] + c[6]) / 2, top, unit, align="center")
    if ln.rate is not None:
        p.text(c[5] - 6, top, fmt_money(ln.rate), align="right")
    if ln.disc_amount:
        p.text(c[8] - 2, top, fmt_money(ln.disc_amount), align="right")
    p.money(c[9] - 3, top, ln.amount)
    return top + _item_block_height(ln)


def _tax_layout(d: GSTDocument):
    if d.tax_mode == "IGST":
        return [23, 330, 396, 439, 505, 571], ["IGST"]
    return [23, 235, 300, 335, 400, 435, 505, 571], ["CGST", "SGST"]


def _bottom(p: _Pen, d: GSTDocument, b: float) -> None:
    """Everything from the Total row (top = b) to the footer."""
    c = ITEM_COLS
    p.text(c[2] - 4, b + 2, "Total", BOLD, align="right")
    p.text(c[4] - 2, b + 2, f"{fmt_qty(d.total_quantity)} {d.unit}".strip(), BOLD, align="right")
    p.money(c[9] - 3, b + 2, d.grand_total, rupee=True)

    p.fill(X0, b + 11, X1, b + 20)
    p.text(26, b + 11, "Amount Chargeable (in words):")
    p.text(144, b + 12, d.amount_words, BOLD)
    p.text(568, b + 11, "E. & O.E", align="right")
    p.vline(X0, b + 10, b + 20)
    p.vline(X1, b + 10, b + 20)
    p.hline(b + 20)

    # ---- Tax Analysis
    xs, kinds = _tax_layout(d)
    t = b + 22
    p.fill(X0, t + 1, X1, t + 10)
    p.hline(t)
    p.hline(t + 10)
    p.text(297, t + 2, "Tax Analysis", BOLD, align="center")
    h = t + 10
    p.text((xs[0] + xs[1]) / 2, h + 1, "HSN/SAC", align="center")
    p.text((xs[1] + xs[2]) / 2, h + 1, "Taxable", align="center")
    p.text((xs[1] + xs[2]) / 2, h + 11, "Value", align="center")
    for k, kind in enumerate(kinds):
        a, m, z = xs[2 + 2 * k], xs[3 + 2 * k], xs[4 + 2 * k]
        p.text((a + z) / 2, h + 1, "SGST/UTGST" if kind == "SGST" else kind, align="center")
        p.hline(h + 9, a, z)
        p.text((a + m) / 2, h + 11, "Rate", align="center")
        p.text((m + z) / 2, h + 11, "Amount", align="center")
    p.text((xs[-2] + xs[-1]) / 2, h + 1, "Total", align="center")
    p.text((xs[-2] + xs[-1]) / 2, h + 11, "Tax Amount", align="center")
    r = h + 19
    p.hline(r)
    for row in d.tax_rows:
        p.text(26, r + 1, row.hsn)
        p.text(xs[2] - 2, r + 1, fmt_money(row.taxable), align="right")
        for k, kind in enumerate(kinds):
            rate, amt = row.components.get(kind, (None, None))
            p.text(xs[3 + 2 * k] - 4, r + 1, f"{fmt_qty(rate)}%" if rate is not None else "", align="right")
            p.text(xs[4 + 2 * k] - 2, r + 1, fmt_money(amt), align="right")
        p.text(xs[-1] - 3, r + 1, fmt_money(row.total_tax), align="right")
        r += 9
    p.hline(r)
    p.text(xs[1] - 2, r + 2, "Total", BOLD, align="right")
    p.text(xs[2] - 2, r + 2, fmt_money(d.taxable_total), BOLD, align="right")
    for k, kind in enumerate(kinds):
        p.text(xs[4 + 2 * k] - 2, r + 2, fmt_money(d.tax_totals[kind]), BOLD, align="right")
    p.text(xs[-1] - 3, r + 2, fmt_money(d.tax_total), BOLD, align="right")
    p.hline(r + 10)
    mids = {xs[3 + 2 * k] for k in range(len(kinds))}       # rate|amount dividers start below group title
    for x in xs[1:-1]:
        p.vline(x, h + 9 if x in mids else h, r + 10)
    w = r + 10
    p.fill(X0, w + 1, 118, w + 10)
    p.text(26, w + 2, "Tax Amount (in words):", BOLD)
    p.text(122, w + 2, d.tax_words, BOLD)
    p.hline(w + 11)
    p.vline(X0, t, w + 11)
    p.vline(X1, t, w + 11)

    # ---- Declaration & signatures
    s = w + 14
    p.text(26, s, "Declaration", BOLD)
    p.fit(26, s + 9, config.DECLARATION_TEXT, 388)
    p.text(SIGN_RIGHT, s + 19, f"for {d.company['name']}", BOLD, align="right")
    p.text(26, s + 53, "Customer\u2019s Seal and Signature", BOLD)
    p.text(SIGN_RIGHT + 1.5, s + 52, "Authorised Signatory", BOLD, align="right")
    p.text(288.8, s + 63, config.FOOTER_TEXT, align="center")


@dataclass
class _PagePlan:
    lines: list
    last: bool


def _plan(d: GSTDocument, table_top: float) -> tuple[list[_PagePlan], float]:
    extra = (max(1, len(d.tax_rows)) - 1) * 9
    last_end = TABLE_END - extra
    body_top = table_top + 19
    tax_rows_h = 10.5 + LH * len(d.tax_totals)
    pages, cur, y = [], [], body_top
    for ln in d.lines:
        h = _item_block_height(ln)
        if y + h > CONT_END - 12 and cur:
            pages.append(_PagePlan(cur, False))
            cur, y = [], body_top
        cur.append(ln)
        y += h
    if y + tax_rows_h > last_end - 2 and cur:
        pages.append(_PagePlan(cur, False))
        cur = []
    pages.append(_PagePlan(cur, True))
    return pages, last_end


def render(d: GSTDocument) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=A4)
    c.setTitle(f"Tax Invoice {d.invoice_no}")
    c.setAuthor(d.company["name"])
    c.setLineWidth(0.5)
    p = _Pen(c)
    probe = _header(_Pen(Canvas(io.BytesIO())), d)          # measure header height only
    pages, last_end = _plan(d, probe)
    if last_end - (probe + 19) < 40:
        raise PDFGenerationError("Buyer block / tax analysis too large for the page layout.")
    for n, page in enumerate(pages, 1):
        c.setLineWidth(0.5)
        t = _header(p, d)
        end = last_end if page.last else CONT_END
        _items_frame(p, t, end)
        y = t + 19
        for ln in page.lines:
            y = _draw_item(p, y, ln, d.unit)
        if page.last:
            y += 10.5
            for kind, amt in d.tax_totals.items():
                label = "SGST/UTGST" if kind == "SGST" and len(d.tax_totals) > 1 else kind
                p.text(ITEM_COLS[2] - 7, y, label, BOLD, align="right")
                p.money(ITEM_COLS[9] - 3, y, amt)
                y += LH
            _bottom(p, d, end)
        else:
            p.text(ITEM_COLS[9] - 3, end + 2, f"continued to page {n + 1}", REG, align="right")
        if len(pages) > 1:
            p.text(568, 8, f"Page {n} of {len(pages)}", size=6.5, align="right")
        c.showPage()
    c.save()
    return buf.getvalue()


def generate_pdf(d: GSTDocument, out_dir: Path | None = None) -> Path:
    from src.field_mapper import safe_invoice_no
    out_dir = out_dir or config.GST_PDF_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        data = render(d)
    except PDFGenerationError:
        raise
    except Exception as exc:
        logger.exception("PDF render failed for %s", d.invoice_no)
        raise PDFGenerationError(f"PDF generation failed: {exc}") from exc
    path = out_dir / config.OUTPUT_PDF_NAME.format(invoice_no_safe=safe_invoice_no(d.invoice_no))
    path.write_bytes(data)
    logger.info("GST PDF written: %s (%d bytes)", path.name, len(data))
    return path
