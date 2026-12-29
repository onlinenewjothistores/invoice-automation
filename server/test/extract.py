"""Runs the ORIGINAL Python extractor on every PDF named on stdin."""
import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.models import to_plain
from src.pdf_extractor import extract_invoice

out = []
for path in json.load(sys.stdin):
    try:
        out.append(to_plain(extract_invoice(path)))
    except Exception as e:
        out.append({"error": str(e)})
json.dump(out, sys.stdout)
