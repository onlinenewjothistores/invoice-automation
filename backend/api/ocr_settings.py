"""Admin switch for the optional OCR fallback (Admin -> Settings -> OCR for scanned PDFs).

* OFF unless an administrator turns it on here, or APP_OCR_ENABLED=1 is set and nobody has saved a choice yet.
* Turning it ON needs the administrator's password and a working Tesseract installation; turning it OFF does not.
* Every change is written to the audit log. Digital (text) PDFs are never affected by this switch.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import config
from backend.api import auth, db, security
from backend.api.auth import current_user, require_admin
from src import ocr_fallback

router = APIRouter(prefix="/api", tags=["ocr"])
_KEY = "ocr_enabled"


def init_schema() -> None:
    with db.conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL,"
                  " updated_at TEXT NOT NULL, updated_by TEXT)")


def _saved():
    init_schema()
    with db.conn() as c:
        return c.execute("SELECT value, updated_at, updated_by FROM app_settings WHERE key=?", (_KEY,)).fetchone()


def apply_saved() -> None:
    """Make the saved admin choice effective (called at start-up and after every change)."""
    row = _saved()
    ocr_fallback.set_enabled(None if row is None else row["value"] == "1")


def view() -> dict:
    row = _saved()
    st = ocr_fallback.status()
    return st | {"source": "admin setting" if row else ("environment (APP_OCR_ENABLED)" if config.OCR_ENABLED else "default (off)"),
                 "updated_at": row["updated_at"] if row else None, "updated_by": row["updated_by"] if row else None}


class OcrSwitch(BaseModel):
    enabled: bool
    password: str = ""


@router.get("/admin/ocr")
def get_ocr(admin=Depends(require_admin)):
    apply_saved()
    return view()


@router.put("/admin/ocr")
def set_ocr(body: OcrSwitch, admin=Depends(require_admin)):
    if body.enabled:
        key = f"ocr-settings:{admin['username'].lower()}"
        if auth._locked(key):
            raise HTTPException(429, "Too many wrong passwords. Try again in a few minutes.")
        if not body.password or not security.verify_password(body.password, admin["password_hash"]):
            auth._record_failure(key)
            db.audit(admin, "ocr_password_failed")
            raise HTTPException(403, "Password is incorrect.")
        st = ocr_fallback.status()
        if not st["available"]:
            raise HTTPException(422, f"OCR cannot be turned on: {st['error'] or 'Tesseract is not available.'}")
    init_schema()
    with db.conn() as c:
        c.execute("INSERT INTO app_settings(key,value,updated_at,updated_by) VALUES(?,?,?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at, "
                  "updated_by=excluded.updated_by", (_KEY, "1" if body.enabled else "0", db.iso(db.now()), admin["username"]))
    apply_saved()
    db.audit(admin, "ocr_enabled" if body.enabled else "ocr_disabled")
    return view()


@router.get("/ocr/status")
def ocr_status(user=Depends(current_user)):
    """For the upload screen: is OCR on and working? (no settings are exposed)"""
    apply_saved()
    st = ocr_fallback.status()
    return {"enabled": st["enabled"], "available": st["available"]}
