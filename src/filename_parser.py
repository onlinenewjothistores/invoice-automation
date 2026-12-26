"""Phase 3 – parse Amazon invoice filenames.

Format: <PREFIX>-<NUMBER>_<REFERENCE>_<STATUS>_<DOCTYPE>.pdf
e.g.    PGVN-990_129256711950202_SHIPMENT_supplier_copy.pdf

The filename is only a routing hint: the invoice number parsed here is
cross-checked against the number printed inside the PDF (see validator).
"""
from __future__ import annotations

import re
from pathlib import Path

import config
from src.models import FilenameInfo

_PATTERN = re.compile(
    r"^(?P<prefix>[A-Za-z][A-Za-z0-9]*)-(?P<seq>\d+)"      # PGVN, IN, CJB1, MAA4 ... (letters first, digits allowed)
    r"_(?P<ref>\d+)"
    r"_(?P<status>[A-Za-z]+)"
    r"_(?P<doctype>[A-Za-z]+(?:_[A-Za-z]+)*)"
    r"\.pdf$",
    re.IGNORECASE,
)


class FilenameError(ValueError):
    """Filename does not follow the Amazon invoice naming pattern."""


class IneligibleInvoiceError(ValueError):
    """Filename is valid but the document is out of POC scope (e.g. an unknown status)."""


def parse_filename(filename: str) -> FilenameInfo:
    name = Path(filename.replace("\\", "/")).name
    m = _PATTERN.match(name)
    if not m:
        raise FilenameError(
            f"Unsupported filename '{name}'. Expected e.g. "
            "PGVN-990_129256711950202_SHIPMENT_supplier_copy.pdf"
        )
    prefix = m["prefix"].upper()
    return FilenameInfo(
        filename=name,
        invoice_prefix=prefix,
        invoice_sequence=m["seq"],
        invoice_number=f"{prefix}-{m['seq']}",
        reference_number=m["ref"],
        status=m["status"].upper(),
        document_type=m["doctype"].lower(),
    )


def check_eligibility(info: FilenameInfo) -> None:
    if info.status not in config.ALLOWED_STATUSES:
        raise IneligibleInvoiceError(
            f"{info.invoice_number}: status '{info.status}' is not supported "
            f"(allowed: {', '.join(sorted(config.ALLOWED_STATUSES))})."
        )
    if info.document_type not in config.ALLOWED_DOC_TYPES:
        raise IneligibleInvoiceError(
            f"{info.invoice_number}: document type '{info.document_type}' is not supported "
            f"(only supplier_copy)."
        )


def parse_and_check(filename: str) -> FilenameInfo:
    info = parse_filename(filename)
    check_eligibility(info)
    return info
