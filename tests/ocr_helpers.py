"""TEST-ONLY helpers for the OCR fallback: a simulated scanner (image-only PDFs made from the real sample
invoices, optionally tilted / noisy / JPEG-compressed) and the comparison with the digital extraction."""
from __future__ import annotations

import pytest

from src import ocr_fallback

OCR_READY = ocr_fallback.status()["available"]
needs_tesseract = pytest.mark.skipif(not OCR_READY, reason="Tesseract OCR is not installed on this machine")


def scan(data: bytes, dpi: int = 300, angle: float = 0.0, noise: float = 0.0, jpeg: int | None = None,
         extra_text_page: str | None = None, extra_scanned_page: bool = False) -> bytes:
    """Image-only copy of a digital PDF, as a scanner would produce it."""
    import cv2
    import numpy as np
    import pymupdf
    src = pymupdf.open(stream=data, filetype="pdf")
    out = pymupdf.open()
    pages = list(src)
    if extra_scanned_page:
        blank = pymupdf.open()
        bp = blank.new_page(width=src[0].rect.width, height=src[0].rect.height)
        bp.insert_text((72, 100), "TERMS AND CONDITIONS - TEST PAGE TWO", fontsize=14)
        pages.append(bp)
    for p in pages:
        pix = p.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()
        if angle:
            m = cv2.getRotationMatrix2D((img.shape[1] / 2, img.shape[0] / 2), angle, 1)
            img = cv2.warpAffine(img, m, img.shape[::-1], borderValue=255)
        if noise:
            img = np.clip(img.astype(int) + np.random.default_rng(1).normal(0, noise, img.shape), 0, 255).astype(np.uint8)
        ok, enc = cv2.imencode(".jpg" if jpeg else ".png", img, [cv2.IMWRITE_JPEG_QUALITY, jpeg] if jpeg else [])
        pg = out.new_page(width=p.rect.width, height=p.rect.height)
        pg.insert_image(pg.rect, stream=enc.tobytes())
    if extra_text_page:
        tp = out.new_page(width=src[0].rect.width, height=src[0].rect.height)
        tp.insert_text((72, 100), extra_text_page, fontsize=12)
    return out.tobytes()


def financial(inv) -> dict:
    return {"grand": inv.source_grand_total, "tax": inv.source_tax_total, "count": len(inv.items),
            "lines": [(i.unit_price, i.quantity, i.discount, i.net_amount, i.total_amount,
                       [(t.tax_type, t.rate, t.amount) for t in i.taxes]) for i in inv.items]}
