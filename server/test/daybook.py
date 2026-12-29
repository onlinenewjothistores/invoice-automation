"""argv: <node master> <temp dir>. Builds the same DayBook with the ORIGINAL Python code and dumps both workbooks."""
import json, sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import config
from openpyxl import load_workbook
from src import excel_generator
from src.models import Address, AmazonInvoice, OutputMeta

node_master, tmp = Path(sys.argv[1]), Path(sys.argv[2])
config.MASTER_WORKBOOK_PATH = tmp / "python" / "DayBook.xlsx"
config.EXCEL_BACKUP_DIR = tmp / "python" / "backups"
for e in json.load(sys.stdin):
    inv = AmazonInvoice(invoice_number=e["amazon"], billing=Address(name=e["name"]))
    meta = OutputMeta(invoice_no=e["vch"], invoice_date=date.fromisoformat(e["date"]))
    excel_generator.append_invoice(inv, meta, amount=Decimal(e["amount"]))

def side(s):
    return [s.style, str(s.color.rgb if s.color is not None else None)] if s is not None and s.style else None

def dump(path):
    ws = load_workbook(path)[config.REGISTER_SHEET]
    total = next(r for r in range(9, ws.max_row + 1) if str(ws.cell(r, 1).value or "").startswith("Total"))
    cells = {}
    for row in ws.iter_rows(min_row=1, max_row=total, max_col=6):
        for c in row:
            f, a, b = c.font, c.alignment, c.border
            cells[c.coordinate] = {
                "value": str(c.value), "format": c.number_format,
                "font": [f.name, f.sz, bool(f.b), bool(f.i)],
                "align": [a.horizontal, a.vertical, bool(a.wrap_text), a.indent],
                "border": [side(b.left), side(b.right), side(b.top), side(b.bottom)],
                "fill": c.fill.fill_type,
            }
    return {"total_row": total, "cells": cells, "merged": sorted(str(m) for m in ws.merged_cells.ranges),
            "widths": {k: round(ws.column_dimensions[k].width, 1) for k in "ABCDEF"},
            "heights": [ws.row_dimensions[r].height for r in range(1, total + 1)]}

json.dump({"python": dump(config.MASTER_WORKBOOK_PATH), "node": dump(node_master)}, sys.stdout)
