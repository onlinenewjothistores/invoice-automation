"""GST state / UT codes (first two digits of a GSTIN), as published by the GST portal.

Used only to display canonical state names and to cross-check the state code
printed by Amazon – never to decide tax treatment.
"""
from __future__ import annotations

import re

GST_STATE_CODES: dict[str, str] = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
    "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}
_ALIASES = {"orissa": "odisha", "pondicherry": "puducherry", "nctofdelhi": "delhi",
            "jammukashmir": "jammuandkashmir", "andamanandnicobar": "andamanandnicobarislands"}


def _norm(name: str) -> str:
    n = re.sub(r"[^a-z]", "", name.lower().replace("&", "and"))
    return _ALIASES.get(n, n)


def state_name_for_code(code: str) -> str | None:
    return GST_STATE_CODES.get(str(code).strip().zfill(2))


def states_equal(a: str, b: str) -> bool:
    return bool(a and b) and _norm(a) == _norm(b)


def display_state(name: str) -> str:
    """'MAHARASHTRA' -> 'Maharashtra' (canonical spelling when known, else title case)."""
    for official in GST_STATE_CODES.values():
        if states_equal(official, name):
            return official
    return name.strip().title()
