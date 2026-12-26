"""Optional OCR fallback for scanned Amazon PDFs (OFF unless config.OCR_ENABLED is True).

Independent of the protected business logic. It turns the scanned pages of an uploaded PDF into an
in-memory PDF that the EXISTING extractor (src/pdf_extractor.py, pdfplumber) reads exactly like a
digital Amazon invoice:

  page image (config.OCR_DPI) -> straighten -> find the table's ruling lines -> clean image
  -> Tesseract words + positions + confidence
  -> new page: invisible text at the same positions + the ruling lines redrawn as vector lines

Safety rules:
  * Only scanned pages are OCR'd; pages that already have text are copied unchanged.
  * The uploaded file is never modified (the OCR copy lives in memory only).
  * Nothing is calculated, guessed or corrected. The ONLY change to OCR text is removing a
    non-digit currency mark directly in front of a well-formed amount ("₹317.14" or a misread
    "%317.14" -> "317.14"; the existing parser drops "₹" anyway). Digits are never changed,
    and every such removal is reported.
  * Every word keeps its confidence; low-confidence words are reported so the review screen can
    flag the fields that contain them and the API can block confirmation until they are checked.
  * No customer text is ever logged (only counts, timings and confidence).
"""
from __future__ import annotations

import io
import logging
import re
import shutil
import statistics
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import config

logger = logging.getLogger("invoice_poc.ocr")



class OcrError(Exception):
    """OCR ran but could not produce a usable result."""


class OcrUnavailable(OcrError):
    """OCR is turned off, or Tesseract / the Python packages are not installed."""


@dataclass
class OcrWord:
    text: str                 # as written into the text layer
    confidence: float         # Tesseract 0-100
    page: int                 # 1-based
    original: str = ""        # set when a currency mark was removed (original OCR text)


@dataclass
class OcrPage:
    page: int
    seconds: float
    words: int
    mean_confidence: float
    low_confidence_words: int
    skew_degrees: float
    table_lines: int


@dataclass
class OcrReport:
    pdf: bytes                                 # in-memory PDF for the existing extractor
    total_pages: int
    ocr_pages: list[int]                       # 1-based pages that were OCR'd
    pages: list[OcrPage] = field(default_factory=list)
    words: list[OcrWord] = field(default_factory=list)
    seconds: float = 0.0
    min_confidence: float = 0.0

    @property
    def mean_confidence(self) -> float:
        return round(statistics.fmean(w.confidence for w in self.words), 1) if self.words else 0.0

    @property
    def low_confidence(self) -> list[OcrWord]:
        return [w for w in self.words if w.confidence < self.min_confidence]

    @property
    def normalized(self) -> list[OcrWord]:
        return [w for w in self.words if w.original]


# ---------------------------------------------------------------- availability
_version_cache: dict[str, str] = {}
_jobs = threading.BoundedSemaphore(max(1, int(getattr(config, "OCR_MAX_PARALLEL_JOBS", 1))))


_override: bool | None = None          # the administrator's saved choice (backend/api/ocr_settings.py)


def set_enabled(value: bool | None) -> None:
    """None = no saved choice: config.OCR_ENABLED (APP_OCR_ENABLED, default off) decides."""
    global _override
    _override = value


def enabled() -> bool:
    if _override is not None:
        return _override
    return bool(getattr(config, "OCR_ENABLED", False))


def tesseract_path() -> str | None:
    p = getattr(config, "TESSERACT_CMD", "") or ""
    if p and Path(p).is_file():
        return p
    return shutil.which("tesseract")


def _modules():
    try:
        import cv2
        import numpy as np
        import pymupdf
        import pytesseract
    except ImportError as exc:                     # optional dependencies
        raise OcrUnavailable(f"OCR packages are not installed ({exc.name}). See requirements.txt.") from exc
    cmd = tesseract_path()
    if not cmd:
        raise OcrUnavailable("Tesseract OCR is not installed (set APP_TESSERACT_CMD to tesseract.exe).")
    pytesseract.pytesseract.tesseract_cmd = cmd
    return cv2, np, pymupdf, pytesseract


def status() -> dict:
    """For the admin Settings page and the upload screen. Never raises."""
    info = {"enabled": enabled(), "available": False, "version": None, "language": config.OCR_LANGUAGE,
            "dpi": config.OCR_DPI, "min_confidence": config.OCR_MIN_CONFIDENCE, "error": ""}
    try:
        _, _, _, pytesseract = _modules()
        cmd = pytesseract.pytesseract.tesseract_cmd
        if cmd not in _version_cache:
            _version_cache[cmd] = str(pytesseract.get_tesseract_version()).splitlines()[0]
            langs = pytesseract.get_languages(config="")
            if config.OCR_LANGUAGE not in langs:
                _version_cache.pop(cmd)
                raise OcrUnavailable(f"Tesseract language '{config.OCR_LANGUAGE}' is not installed.")
        info.update(available=True, version=_version_cache[cmd])
    except OcrUnavailable as exc:
        info["error"] = str(exc)
    except Exception as exc:                       # broken install
        info["error"] = f"Tesseract could not be started ({type(exc).__name__})."
    return info


# ---------------------------------------------------------------- image steps
def _render(pymupdf, np, page, dpi: int):
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()


def _deskew(cv2, np, gray):
    """Straighten a slightly rotated scan using its long horizontal lines (table borders). Max 5 degrees."""
    edges = cv2.Canny(gray, 50, 150)
    segs = cv2.HoughLinesP(edges, 1, np.pi / 1800, threshold=200, minLineLength=gray.shape[1] // 4, maxLineGap=10)
    if segs is None:
        return gray, 0.0
    angles = [np.degrees(np.arctan2(y2 - y1, x2 - x1)) for x1, y1, x2, y2 in segs[:, 0]]
    angles = [a for a in angles if abs(a) <= 5]
    if not angles:
        return gray, 0.0
    angle = float(np.median(angles))
    if abs(angle) < 0.15:
        return gray, 0.0
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=255), round(angle, 2)


def _ruling_lines(cv2, gray) -> list[tuple[float, float, float, float]]:
    bw = cv2.adaptiveThreshold(255 - gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -2)
    out = []
    for kern, horizontal in (((max(40, gray.shape[1] // 40), 1), True), ((1, max(40, gray.shape[0] // 60)), False)):
        mask = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, kern))
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        for x, y, w, h, _area in stats[1:]:
            out.append((x, y + h / 2, x + w, y + h / 2) if horizontal else (x + w / 2, y, x + w / 2, y + h))
    return out


def _clean(cv2, np, gray, lines):
    """Black text on white: shaded table headers become white, ruling lines are erased (they confuse OCR)."""
    otsu, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    t = min(max(otsu, 110), 160)
    clean = np.where(gray < t, 0, 255).astype(np.uint8)
    for x0, y0, x1, y1 in lines:
        cv2.line(clean, (int(x0), int(y0)), (int(x1), int(y1)), 255, 5)
    return clean


def _tsv_words(tsv: str) -> list[dict]:
    rows = [r.split("\t") for r in tsv.strip().splitlines()]
    if not rows:
        return []
    head = rows[0]
    out = []
    for r in rows[1:]:
        if len(r) != len(head):
            continue
        d = dict(zip(head, r))
        text = (d.get("text") or "").strip()
        conf = float(d.get("conf") or -1)
        if not text or conf < 0:
            continue
        out.append({"text": text, "conf": conf, "x": int(d["left"]), "y": int(d["top"]), "w": int(d["width"]),
                    "h": int(d["height"]), "line": (int(d["block_num"]), int(d["par_num"]), int(d["line_num"]))})
    return out


def _ocr_page_words(pytesseract, img, timeout: int) -> list[dict]:
    try:
        tsv = pytesseract.image_to_data(img, lang=config.OCR_LANGUAGE, config="--psm 4", timeout=timeout)
    except RuntimeError as exc:                     # pytesseract raises RuntimeError on timeout
        raise OcrError(f"OCR took longer than {timeout} s for one page.") from exc
    words = _tsv_words(tsv)
    for w in words:
        w["line"] = ("page",) + w["line"]
        _apply_text_rules(w, None)
        if unreadable_amount(w["text"]):          # never written: the field stays empty and is flagged
            w.update(orig=w["text"], why="amount could not be read: left out", blank=True, text="")
    return words


# ---- the line-item table is read cell by cell (much more accurate than reading the whole page at once)
def _table_cells(pymupdf, gray, lines) -> list[tuple[int, int, tuple[float, float, float, float]]]:
    """(row, column, cell box in image pixels) for every table with at least 5 columns, found from the
    ruling lines exactly as the existing extractor finds them (pdfplumber)."""
    import pdfplumber
    doc = pymupdf.open()
    pg = doc.new_page(width=gray.shape[1], height=gray.shape[0])
    sh = pg.new_shape()
    for x0, y0, x1, y1 in lines:
        sh.draw_line((x0, y0), (x1, y1))
    sh.finish(width=1)
    sh.commit()
    cells = []
    with pdfplumber.open(io.BytesIO(doc.tobytes())) as pdf:
        for t_i, t in enumerate(pdf.pages[0].find_tables()):
            if not t.rows or max(len(r.cells) for r in t.rows) < 5:
                continue
            for r_i, row in enumerate(t.rows):
                for c_i, c in enumerate(row.cells):
                    if c:
                        cells.append((t_i * 1000 + r_i, c_i, c))
    return cells


def _box_chars(box: str, height: int) -> list[tuple[str, int, int, int, int]]:
    """Tesseract .box lines -> (char, left, top, right, bottom) in top-left image coordinates."""
    out = []
    for ln in box.splitlines():
        parts = ln.split(" ")
        if len(parts) < 5:
            continue
        ch, l, b, r, t = parts[0], *map(int, parts[1:5])
        out.append((ch, l, height - t, r, height - b))
    return out


def _tesseract_box_tsv(cmd: str, img, timeout: int) -> tuple[str, str]:
    """One Tesseract run giving words + confidence (tsv) AND character boxes (box) for the same reading.
    The temporary image is deleted immediately (it is never kept)."""
    import subprocess
    import tempfile
    import cv2
    with tempfile.TemporaryDirectory(prefix="aia_ocr_") as d:
        src, out = Path(d) / "cell.png", Path(d) / "out"
        cv2.imwrite(str(src), img)
        try:
            subprocess.run([cmd, str(src), str(out), "-l", config.OCR_LANGUAGE, "--psm", "6", "makebox", "tsv"],
                           capture_output=True, timeout=timeout, check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise OcrError(f"OCR took longer than {timeout} s for one table cell.") from exc
        except subprocess.CalledProcessError as exc:
            raise OcrError("Tesseract failed while reading the line-item table.") from exc
        read = lambda ext: (out.with_suffix(ext).read_text(encoding="utf-8") if out.with_suffix(ext).exists() else "")
        return read(".box"), read(".tsv")


def _ocr_cell(pytesseract, clean, rect, key, timeout: int) -> list[dict]:
    x0, y0, x1, y1 = (int(v) for v in rect)
    pad, inset = 20, 3
    crop = clean[y0 + inset:y1 - inset, x0 + inset:x1 - inset]
    if crop.size == 0 or crop.min() == 255:          # empty cell
        return []
    import cv2
    crop = cv2.copyMakeBorder(crop, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255)
    f = CELL_UPSCALE                                  # small table text is read better when enlarged
    big = cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    big = cv2.threshold(big, 128, 255, cv2.THRESH_BINARY)[1]
    box, tsv = _tesseract_box_tsv(pytesseract.pytesseract.tesseract_cmd, big, timeout)
    words = _tsv_words(tsv)
    chars = _box_chars(box, big.shape[0])
    for w in words:                                   # back to page-image pixels
        w["x"], w["y"], w["w"], w["h"] = (round(w[k] / f) for k in ("x", "y", "w", "h"))
    ci = 0
    for w in words:                                   # attach each word's character boxes (same OCR pass)
        n = len(w["text"])
        seg = chars[ci:ci + n]
        w["chars"] = seg if "".join(c[0] for c in seg) == w["text"] else None
        ci += n if w["chars"] is not None else 0
        w["x"] += x0 + inset - pad
        w["y"] += y0 + inset - pad
        w["line"] = ("cell", key) + w["line"]
        _apply_text_rules(w, w["chars"])
    bad = [w for w in words if unreadable_amount(w["text"])]
    if bad:
        # Never guess and never shift stacked values: the whole cell is left blank for the reviewer to type in.
        return [{"text": "", "conf": 0.0, "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "line": ("cell", key),
                 "orig": " ".join(w["text"] for w in words), "why": "amount could not be read: cell left blank",
                 "blank": True}]
    return words


# ---- the ONLY text changes ever made (both are reported and make the field "uncertain")
_AMOUNT = re.compile(r"^-?(\d{1,3}(?:,\d{2,3})*\.\d{2}|\d+\.\d{2})$")
_RUPEE_MISREADS = set("247%zZ?&")
CELL_UPSCALE = 1.0     # tested 1.5: no better on the sample scans


def rupee_by_shape(chars, k: int = 1) -> bool:
    """True when the first `k` glyph(s) Tesseract reported for an amount are really the rupee sign,
    recognised from the measured shape.

    Amazon prints amounts with old-style figures: 0, 1 and 2 are x-height only, 3 4 5 7 9 drop below the
    baseline and 6 8 rise above it. The rupee sign is a full-height glyph standing ON the baseline, a shape
    that no old-style 2, 4 or 7 has, but Tesseract (which has no rupee sign) reports it as one of those,
    or as two characters such as "2%". Anything that does not clearly fit this shape returns False and the
    text is left exactly as read (the reconciliation checks and the manual review then catch it)."""
    if not chars or len(chars) < k + 3:
        return False
    prefix, rest = chars[:k], chars[k:]
    if k == 1 and prefix[0][0] not in _RUPEE_MISREADS:
        return False
    if k == 2 and (not all(c[0] in _RUPEE_MISREADS or c[0].isdigit() for c in prefix)
                   or all(c[0].isdigit() for c in prefix)):
        return False
    dots = [c for c in rest if c[0] == "."]
    small = [c for c in rest if c[0] in "012"]        # x-height digits, standing on the baseline
    if not small:
        return False
    xh = statistics.median(c[4] - c[2] for c in small)
    baseline = statistics.median(c[4] for c in (dots or small))
    top, bottom = min(c[2] for c in prefix), max(c[4] for c in prefix)
    return xh > 0 and bottom - top >= 1.2 * xh and abs(bottom - baseline) <= 0.15 * xh


def _apply_text_rules(w: dict, chars) -> None:
    text, original, why = w["text"], "", ""
    sign = "-" if text.startswith("-") and len(text) > 1 else ""
    body, bchars = text[len(sign):], (chars[len(sign):] if chars and sign else chars)
    tidy = lambda t: t.rstrip(".,;:'\"")
    m = re.match(r"^[₹%¥€£$&#*?](.+)$", body)
    if m and _AMOUNT.match(tidy(m.group(1))):
        original, why, text = text, "currency mark removed", sign + m.group(1)
    else:
        for k in (1, 2):
            if bchars and _AMOUNT.match(tidy(body[k:])) and rupee_by_shape(bchars, k):
                original, why, text = text, "rupee sign recognised by its shape and removed", sign + body[k:]
                break
    if tidy(text) != text and _AMOUNT.match(tidy(text)):
        original, why = original or text, why or "stray punctuation after the amount removed"
        text = tidy(text)
    w["text"], w["orig"], w["why"] = text, original, why


_LOOKS_LIKE_AMOUNT = re.compile(r"\d\.\d{2}[.,;:'\"]*$")


def unreadable_amount(text: str) -> bool:
    """An amount-like token that is still not a clean amount (e.g. '-2%253.40'): it is never written."""
    return bool(_LOOKS_LIKE_AMOUNT.search(text)) and not _AMOUNT.match(text)


def normalize_token(text: str) -> tuple[str, bool]:
    """Text-only rules (no glyph shapes): used for page text outside the line-item table."""
    w = {"text": text}
    _apply_text_rules(w, None)
    return w["text"], bool(w["orig"])


# ---------------------------------------------------------------- page builder
def _write_page(pymupdf, out_page, words: list[dict], lines, scale: float, page_no: int,
                report_words: list[OcrWord]) -> None:
    """Invisible text at the OCR positions (one font size and baseline per OCR line, so the extractor
    groups the words of a line together) + the table lines as vector lines (the extractor finds the
    line-item table from them, exactly as in a digital PDF)."""
    shape = out_page.new_shape()
    for x0, y0, x1, y1 in lines:
        shape.draw_line((x0 * scale, y0 * scale), (x1 * scale, y1 * scale))
    shape.finish(width=0.5, color=(0, 0, 0))
    shape.commit()

    by_line: dict[tuple, list[dict]] = {}
    for w in words:
        by_line.setdefault(w["line"], []).append(w)
    for ws in by_line.values():
        fs = max(3.0, statistics.median(w["h"] for w in ws) * scale / 0.72)
        baseline = statistics.median(w["y"] + w["h"] for w in ws) * scale
        for w in ws:
            report_words.append(OcrWord(w["text"], w["conf"], page_no, w.get("orig", "")))
            if w.get("blank"):
                continue
            plain = w["text"].encode("latin-1", "replace").decode("latin-1")     # base-14 font: Latin-1 only
            length = pymupdf.get_text_length(plain, fontname="helv", fontsize=fs)
            if length <= 0:
                continue
            point = pymupdf.Point(w["x"] * scale, baseline)
            sx = max(0.2, min(5.0, w["w"] * scale / length))                    # fit the word into its box
            out_page.insert_text(point, plain, fontsize=fs, fontname="helv", render_mode=3,
                                 morph=(point, pymupdf.Matrix(sx, 1)))


def make_searchable(data: bytes, scanned_pages: list[int],
                    progress: Callable[[int, int], None] | None = None) -> OcrReport:
    """OCR the given 1-based pages of `data` and return a new in-memory PDF (+ confidence report).
    Raises OcrUnavailable when OCR is off / not installed, OcrError when a page cannot be read."""
    if not enabled():
        raise OcrUnavailable("OCR is turned off.")
    cv2, np, pymupdf, pytesseract = _modules()
    if not _jobs.acquire(timeout=config.OCR_PAGE_TIMEOUT_SECONDS * 5):
        raise OcrError("The OCR service is busy. Please try again in a minute.")
    t_all = time.monotonic()
    try:
        src = pymupdf.open(stream=data, filetype="pdf")
        out = pymupdf.open()
        report = OcrReport(b"", src.page_count, sorted(set(scanned_pages)), min_confidence=config.OCR_MIN_CONFIDENCE)
        todo = set(report.ocr_pages)
        done = 0
        for idx, page in enumerate(src):
            n = idx + 1
            if n not in todo:
                out.insert_pdf(src, from_page=idx, to_page=idx)          # digital page: unchanged
                continue
            if progress:
                progress(done, len(todo))
            t0 = time.monotonic()
            gray = _render(pymupdf, np, page, config.OCR_DPI)
            gray, skew = _deskew(cv2, np, gray)
            lines = _ruling_lines(cv2, gray)
            clean = _clean(cv2, np, gray, lines)
            cells = _table_cells(pymupdf, gray, lines)
            words = []
            for r, c, rect in cells:
                words += _ocr_cell(pytesseract, clean, rect, (r, c), config.OCR_PAGE_TIMEOUT_SECONDS)
            inside = lambda w: any(rc[0] <= w["x"] + w["w"] / 2 <= rc[2] and rc[1] <= w["y"] + w["h"] / 2 <= rc[3]
                                   for _, _, rc in cells)
            words += [w for w in _ocr_page_words(pytesseract, clean, config.OCR_PAGE_TIMEOUT_SECONDS) if not inside(w)]
            new = out.new_page(width=page.rect.width, height=page.rect.height)
            first = len(report.words)
            _write_page(pymupdf, new, words, lines, page.rect.width / gray.shape[1], n, report.words)
            pw = report.words[first:]
            report.pages.append(OcrPage(
                n, round(time.monotonic() - t0, 2), len(pw),
                round(statistics.fmean(w.confidence for w in pw), 1) if pw else 0.0,
                sum(w.confidence < report.min_confidence for w in pw), skew, len(lines)))
            done += 1
            if progress:
                progress(done, len(todo))
        buf = io.BytesIO()
        out.save(buf)
        report.pdf = buf.getvalue()
        report.seconds = round(time.monotonic() - t_all, 2)
    finally:
        _jobs.release()
    if not report.words:
        raise OcrError("No readable text was found on the scanned page(s). Upload a clearer scan (300 dpi).")
    logger.info("OCR: %d page(s) in %.1f s, %d words, mean confidence %.1f, %d low-confidence, %d currency mark(s) removed",
                len(report.pages), report.seconds, len(report.words), report.mean_confidence,
                len(report.low_confidence), len(report.normalized))
    return report


# ---------------------------------------------------------------- review support
# Financial fields always highlighted for OCR invoices (they are never accepted without a manual check).
FINANCIAL_ITEM_FIELDS = ("unit_price", "discount", "quantity", "net_amount", "tax_rate", "tax_amount", "total_amount")
FINANCIAL_INVOICE_FIELDS = ("source_tax_total", "source_grand_total", "amount_in_words")
REQUIRED_FIELDS = ("invoice_number", "invoice_date", "order_number", "billing.name", "billing.lines", "billing.city",
                   "billing.state", "billing.pincode", "billing.state_code", "place_of_supply", "seller.gstin")


def _plain(v) -> str:
    return "" if v is None else str(v)


def _field_values(inv) -> list[tuple[str, str, str, bool]]:
    """(key, label, printed value, is_financial) for every reviewable field of an extracted invoice."""
    out = [("invoice_number", "Amazon invoice number", inv.invoice_number, False),
           ("invoice_date", "Invoice date", _plain(inv.invoice_date), False),
           ("order_number", "Order number", inv.order_number, False),
           ("seller.gstin", "Seller GSTIN", inv.seller.gstin, False),
           ("billing.name", "Customer name", inv.billing.name, False),
           ("billing.lines", "Billing address", " ".join(inv.billing.lines), False),
           ("billing.city", "Billing city", inv.billing.city, False),
           ("billing.state", "Billing state", inv.billing.state, False),
           ("billing.pincode", "PIN code", inv.billing.pincode, False),
           ("billing.state_code", "State code", inv.billing.state_code, False),
           ("place_of_supply", "Place of supply", inv.place_of_supply, False),
           ("source_tax_total", "Invoice tax total", _plain(inv.source_tax_total), True),
           ("source_grand_total", "Invoice grand total", _plain(inv.source_grand_total), True),
           ("amount_in_words", "Amount in words", inv.amount_in_words, True)]
    for n, it in enumerate(inv.items, 1):
        out += [(f"items[{n}].description", f"Line {n} description", it.source_description or it.description, False),
                (f"items[{n}].hsn", f"Line {n} HSN", it.hsn, False),
                (f"items[{n}].quantity", f"Line {n} quantity", _plain(it.quantity), True),
                (f"items[{n}].unit_price", f"Line {n} unit price", _plain(it.unit_price), True),
                (f"items[{n}].discount", f"Line {n} discount", _plain(it.discount), True),
                (f"items[{n}].net_amount", f"Line {n} net amount", _plain(it.net_amount), True),
                (f"items[{n}].tax_rate", f"Line {n} tax rate", " ".join(_plain(t.rate) for t in it.taxes), True),
                (f"items[{n}].tax_amount", f"Line {n} tax amount", " ".join(_plain(t.amount) for t in it.taxes), True),
                (f"items[{n}].total_amount", f"Line {n} total", _plain(it.total_amount), True)]
    return out


def _digits(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", s).upper()


def review_fields(inv, report: OcrReport) -> list[dict]:
    """Fields to show highlighted on the review screen.
    uncertain=True when the field is required/financial and empty, or contains a low-confidence word,
    or its amount had a currency mark removed. Uncertain fields must be ticked as checked before confirm."""
    low = [(_digits(w.text), w.confidence) for w in report.low_confidence if len(_digits(w.text)) >= 2]
    marks = {_digits(w.text) for w in report.normalized}
    out = []
    for key, label, value, financial in _field_values(inv):
        value = value or ""
        if not value and not financial and key not in REQUIRED_FIELDS:
            continue
        comp = _digits(value)
        hits = [c for tok, c in low if tok and comp and (tok in comp or comp in tok)]
        reasons = []
        if not value and (financial and key.endswith(("net_amount", "total_amount", "grand_total", "quantity"))
                          or key in REQUIRED_FIELDS):
            reasons.append("not read")
        if hits:
            reasons.append(f"low OCR confidence ({min(hits):.0f}%)")
        if comp and any(m and m in comp for m in marks):
            reasons.append("currency mark removed before the amount")
        if not value and not reasons:
            continue
        out.append({"field": key, "label": label, "value": value, "financial": financial,
                    "uncertain": bool(reasons), "reasons": reasons,
                    "confidence": round(min(hits), 1) if hits else None})
    return out


def report_view(report: OcrReport, inv=None) -> dict:
    """JSON-safe summary for the API (no image data)."""
    return {"used": True, "pages": report.ocr_pages, "total_pages": report.total_pages,
            "seconds": report.seconds, "mean_confidence": report.mean_confidence,
            "min_confidence": report.min_confidence, "words": len(report.words),
            "low_confidence_words": len(report.low_confidence), "currency_marks_removed": len(report.normalized),
            "per_page": [{"page": p.page, "seconds": p.seconds, "words": p.words, "mean_confidence": p.mean_confidence,
                          "low_confidence_words": p.low_confidence_words, "skew_degrees": p.skew_degrees}
                         for p in report.pages],
            "fields": review_fields(inv, report) if inv is not None else []}
