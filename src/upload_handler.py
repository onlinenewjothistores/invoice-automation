"""Phase 2 – single PDF upload: validation, inspection and storage.

UI-independent: takes a filename + bytes, returns an UploadResult.
No invoice fields are extracted here (that is Phase 3/4); this module only
answers "is this a readable, single PDF we can work with?".
"""
from __future__ import annotations

import glob
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pymupdf

import config
from src.safe_io import RECORDS_LOCK

logger = logging.getLogger("invoice_poc.upload")

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]")


class UploadError(Exception):
    """The uploaded file cannot be used at all."""


@dataclass
class UploadResult:
    original_name: str
    stored_path: Path | None
    size_bytes: int
    page_count: int
    text_pages: int
    scanned_pages: list[int] = field(default_factory=list)  # 1-based page numbers
    warnings: list[str] = field(default_factory=list)

    @property
    def has_text_layer(self) -> bool:
        return self.text_pages == self.page_count

    @property
    def needs_ocr(self) -> bool:
        return bool(self.scanned_pages)


def sanitize_filename(name: str) -> str:
    """Strip any path component and unsafe characters, keep the original stem
    intact otherwise (it carries invoice no / reference no for Phase 3)."""
    base = Path(name.replace("\\", "/")).name.strip()
    safe = _SAFE_NAME.sub("_", base)
    if not safe or safe in {".", ".."}:
        raise UploadError("Filename is empty or invalid.")
    return safe


def validate_and_inspect(name: str, data: bytes) -> UploadResult:
    """Check the bytes are a readable, unencrypted PDF within limits."""
    if not name.lower().endswith(".pdf"):
        raise UploadError("Only .pdf files are accepted.")
    size = len(data)
    if size == 0:
        raise UploadError("The uploaded file is empty.")
    if size > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise UploadError(f"File exceeds the {config.MAX_UPLOAD_MB} MB limit.")
    if not data[:1024].lstrip().startswith(b"%PDF-"):
        raise UploadError("File does not look like a PDF (missing %PDF header).")

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # corrupt / truncated
        raise UploadError(f"PDF could not be opened: {exc.__class__.__name__}") from exc

    with doc:
        if doc.needs_pass:
            raise UploadError("PDF is password-protected. Please upload an unlocked copy.")
        pages = doc.page_count
        if pages == 0:
            raise UploadError("PDF has no pages.")
        if pages > config.MAX_PDF_PAGES:
            raise UploadError(
                f"PDF has {pages} pages; the POC accepts one invoice (max {config.MAX_PDF_PAGES} pages)."
            )
        scanned = [
            i + 1
            for i, page in enumerate(doc)
            if len(page.get_text("text").strip()) < config.MIN_TEXT_CHARS_PER_PAGE
        ]

    warnings: list[str] = []
    if scanned:
        warnings.append(
            f"Page(s) {', '.join(map(str, scanned))} have no readable text layer; OCR will be needed."
        )
    return UploadResult(
        original_name=name,
        stored_path=None,
        size_bytes=size,
        page_count=pages,
        text_pages=pages - len(scanned),
        scanned_pages=scanned,
        warnings=warnings,
    )


def _same_bytes(p: Path, data: bytes) -> bool:
    try:
        return p.stat().st_size == len(data) and p.read_bytes() == data
    except OSError:
        return False


def _store_original(dest_dir: Path, safe: str, data: bytes) -> Path:
    """Store an uploaded original WITHOUT ever overwriting an existing file.
    * Name free                         -> stored under its original (sanitized) name.
    * Same name, identical bytes exists -> that stored copy is reused (nothing is written).
    * Same name, different bytes        -> stored as '<stem>__<timestamp><ext>' next to it.
    Caller holds RECORDS_LOCK, so two uploads cannot pick the same new name."""
    first = dest_dir / safe
    stem, ext = first.stem, first.suffix
    for p in [first, *sorted(dest_dir.glob(f"{glob.escape(stem)}__*{glob.escape(ext)}"))]:
        if _same_bytes(p, data):
            return p
    path = first
    while path.exists():
        path = dest_dir / f"{stem}__{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}{ext}"
    fh = open(path, "xb")                                 # "x": raises instead of overwriting anything
    try:
        with fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        path.unlink(missing_ok=True)                        # only reached for the file WE just created
        raise
    return path


def save_upload(name: str, data: bytes, dest_dir: Path | None = None) -> UploadResult:
    """Validate, then store the PDF under input/invoices/. An existing original is NEVER overwritten:
    a different file with the same name is stored under a unique name (see _store_original)."""
    result = validate_and_inspect(name, data)
    dest_dir = dest_dir or config.INPUT_DIR
    dest_dir.mkdir(parents=True, exist_ok=True)
    with RECORDS_LOCK:
        path = _store_original(dest_dir, sanitize_filename(name), data)
    result.stored_path = path
    # Filename carries invoice/reference numbers only (no customer PII).
    logger.info("Upload stored: %s | %d bytes | %d page(s) | scanned=%s",
                path.name, result.size_bytes, result.page_count, result.scanned_pages or "none")
    return result
