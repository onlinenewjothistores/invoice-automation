"""ORIGINAL Python pipeline for each PDF named on stdin: output rules, validation, document and GST PDF."""
import base64, json, sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src import pdf_generator
from src.field_mapper import build_document
from src.filename_parser import parse_filename
from src.invoice_processor import apply_output_rules
from src.models import OutputMeta, to_plain
from src.pdf_extractor import extract_invoice
from src.validator import validate_all

def plain(v):
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    return str(v) if isinstance(v, Decimal) else v


out = []
for path in json.load(sys.stdin):
    inv = extract_invoice(path)
    apply_output_rules(inv)
    doc = build_document(inv, OutputMeta(invoice_no="AMZ/1500/26-27", invoice_date=date(2026, 12, 29)))
    out.append({"invoice": to_plain(inv), "document": plain(to_plain(doc)),
                "issues": [vars(i) for i in validate_all(inv, parse_filename(path))],
                "pdf": base64.b64encode(pdf_generator.render(doc)).decode()})
json.dump(out, sys.stdout)
