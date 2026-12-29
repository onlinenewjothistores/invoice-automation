"""Runs the ORIGINAL Python functions on the cases sent by parity.test.js and returns their results."""
import json, sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src import filename_parser as fp, gst_calculator as gc, gst_states as gs

def filename(name):
    try:
        i = fp.parse_and_check(name)
    except ValueError as e:
        return {"error": str(e)}
    keys = ("filename", "invoice_prefix", "invoice_sequence", "invoice_number", "reference_number", "status", "document_type")
    return {k: getattr(i, k) for k in keys}

FUNCS = {
    "fmtMoney": lambda v: gc.fmt_money(Decimal(v)),
    "amountInWords": lambda v: gc.amount_in_words(Decimal(v)),
    "parseMoney": lambda v: None if gc.parse_money(v) is None else float(gc.parse_money(v)),
    "financialYear": lambda v: gc.financial_year(date.fromisoformat(v)),
    "displayState": gs.display_state,
    "stateNameForCode": gs.state_name_for_code,
    "filename": filename,
}
cases = json.load(sys.stdin)
json.dump({k: [FUNCS[k](v) for v in values] for k, values in cases.items()}, sys.stdout)
