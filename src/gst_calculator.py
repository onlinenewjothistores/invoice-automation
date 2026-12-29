"""Deterministic Decimal arithmetic used to CROSS-CHECK source values.

Nothing here decides tax applicability or overwrites source amounts; results are
only compared against what the Amazon invoice prints.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

TWO = Decimal("0.01")
ZERO = Decimal("0")


def q2(v: Decimal) -> Decimal:
    return v.quantize(TWO, rounding=ROUND_HALF_UP)


def parse_money(text: str | None) -> Decimal | None:
    """'₹2,288.14' / '-₹33.90' / '1,270.34' -> Decimal. None/blank -> None."""
    if text is None:
        return None
    s = str(text).strip().replace("₹", "").replace(",", "").replace("Rs.", "").replace(" ", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation as exc:
        raise ValueError(f"Not a monetary value: {text!r}") from exc


def parse_percent(text: str | None) -> Decimal | None:
    if text is None or not str(text).strip():
        return None
    return Decimal(str(text).strip().rstrip("%").strip())


def fmt_money(v: Decimal | None) -> str:
    """Indian digit grouping: 123456.5 -> 1,23,456.50"""
    if v is None:
        return ""
    v = q2(v)
    neg = v < 0
    whole, frac = f"{abs(v):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{'-' if neg else ''}{whole}.{frac}"


def fmt_qty(v: Decimal | None) -> str:
    if v is None:
        return ""
    return f"{v.normalize():f}" if v == v.to_integral() else str(v)     # "10", never "1E+1"


@dataclass
class Check:
    label: str
    expected: Decimal
    actual: Decimal
    tolerance: Decimal

    @property
    def diff(self) -> Decimal:
        return self.actual - self.expected

    @property
    def ok(self) -> bool:
        return abs(self.diff) <= self.tolerance


def financial_year(d: date) -> str:
    """Indian FY (April–March): 2-Dec-2026 -> '26-27'."""
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start % 100:02d}-{(start + 1) % 100:02d}"


# ---- amount in words (Indian numbering) -----------------------------------
_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
         "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen",
         "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two(n: int) -> str:
    if n < 20:
        return _ONES[n]
    return _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")


def _three(n: int) -> str:
    parts = []
    if n // 100:
        parts.append(f"{_ONES[n // 100]} Hundred")
    if n % 100:
        parts.append(_two(n % 100))
    return " ".join(parts)


def int_to_words(n: int) -> str:
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append(f"{int_to_words(crore)} Crore")
    if lakh:
        parts.append(f"{_two(lakh)} Lakh")
    if thousand:
        parts.append(f"{_two(thousand)} Thousand")
    if n:
        parts.append(_three(n))
    return " ".join(parts)


def amount_in_words(v: Decimal) -> str:
    """Matches the reference style: 'INR Two Hundred Twenty Eight and Sixty Six paise Only'."""
    v = q2(v)
    rupees = int(v)
    paise = int((v - rupees) * 100)
    text = f"INR {int_to_words(rupees)}"
    if paise:
        text += f" and {_two(paise)} paise"
    return text + " Only"


def normalize_words(text: str) -> str:
    t = text.lower().replace("-", " ")
    t = re.sub(r"\b(inr|rupees|only)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def words_match(source_words: str, value: Decimal) -> bool:
    """Compare Amazon's 'Three Thousand Six Hundred Eighty-six only' with a value."""
    ours = normalize_words(amount_in_words(value))
    return normalize_words(source_words) == ours
