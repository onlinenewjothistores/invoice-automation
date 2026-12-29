"""Duplicate-invoice protection.

A small JSON register (database document "invoice_register"; output/reports/invoice_register.json without a database) records which Amazon
invoice was issued under which NEW JOTHI invoice number. It stores invoice numbers,
dates and output filenames only – no customer data.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import config
from src.safe_io import locked, read_doc, write_doc


class InvoiceRegister:
    def __init__(self, path: Path | None = None):
        self.path = path or config.INVOICE_REGISTER_PATH
        self._doc = None if path else "invoice_register"        # default = database documents; explicit path = files
        self._num_doc = None if path else "numbering"

    def load(self) -> dict[str, dict]:
        text = read_doc(self._doc, self.path)
        if not text:
            return {}
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {}

    def entry_for_amazon(self, amazon_invoice_no: str) -> dict | None:
        return self.load().get(amazon_invoice_no)

    def conflict(self, amazon_invoice_no: str, output_invoice_no: str) -> str | None:
        """Error text if output_invoice_no is already used for a DIFFERENT Amazon invoice."""
        for amz, e in self.load().items():
            if e.get("output_invoice_no") == output_invoice_no and amz != amazon_invoice_no:
                return f"Invoice number {output_invoice_no} was already issued for {amz}."
        return None

    # ---- running serial number (AMZ/<serial>/<FY>) ----------------------
    @property
    def _settings_path(self) -> Path:
        return self.path.with_name("numbering.json")

    def get_saved_next(self) -> int | None:
        try:
            return int(json.loads(read_doc(self._num_doc, self._settings_path) or "")["next_serial"])
        except (ValueError, KeyError, TypeError):
            return None

    @locked
    def set_next_serial(self, n: int) -> None:
        if n < 1:
            raise ValueError("Serial number must be 1 or more.")
        write_doc(self._num_doc, self._settings_path, json.dumps({"next_serial": int(n)}))

    def next_serial(self) -> int | None:
        """Number to pre-fill for the next upload: the saved 'next' setting, but never
        lower than (highest serial already generated + 1)."""
        cands = [n for n in (self.get_saved_next(), self.suggest_next_number()) if n]
        return max(cands) if cands else None

    def serial_of(self, output_invoice_no: str) -> int | None:
        m = re.fullmatch(rf"{re.escape(config.OUTPUT_INVOICE_PREFIX)}/(\d+)/\d{{2}}-\d{{2}}", output_invoice_no)
        return int(m.group(1)) if m else None

    def suggest_next_number(self) -> int | None:
        nums = []
        for e in self.load().values():
            m = re.fullmatch(rf"{re.escape(config.OUTPUT_INVOICE_PREFIX)}/(\d+)/\d{{2}}-\d{{2}}",
                             e.get("output_invoice_no", ""))
            if m:
                nums.append(int(m.group(1)))
        return max(nums) + 1 if nums else None

    @locked
    def record(self, amazon_invoice_no: str, output_invoice_no: str, files: list[str]) -> None:
        data = self.load()
        prev = data.get(amazon_invoice_no, {})
        keep = prev.get("files", []) if prev.get("output_invoice_no") == output_invoice_no else []
        data[amazon_invoice_no] = {
            "output_invoice_no": output_invoice_no,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "files": sorted(set(keep) | set(files)),
        }
        write_doc(self._doc, self.path, json.dumps(data, indent=2))
        used = self.serial_of(output_invoice_no)
        if used is not None and used + 1 > (self.get_saved_next() or 0):
            self.set_next_serial(used + 1)          # following upload continues the series
