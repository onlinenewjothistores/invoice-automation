"""Administrator-only endpoints (every route depends on require_admin)."""
from __future__ import annotations

import re
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from collections import deque
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel

import config
from backend.api import db, security
from backend.api.auth import public_user, require_admin
from src import excel_generator
from src.gst_calculator import fmt_money
from src.invoice_history import InvoiceHistory
from src.safe_io import RECORDS_LOCK

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])

_PII_FREE = re.compile(r"[^\x09\x20-\x7E]")


class NewUser(BaseModel):
    username: str
    full_name: str = ""
    role: str = "user"
    password: str


class UserPatch(BaseModel):
    full_name: str | None = None
    role: str | None = None
    active: bool | None = None
    password: str | None = None


def _validate_username(name: str) -> str:
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,40}", name):
        raise HTTPException(422, "Username: 3-40 characters (letters, digits, . _ -).")
    return name


@router.get("/users")
def users():
    return {"items": [dict(r) | {"active": bool(r["active"])} for r in db.list_users()]}


@router.post("/users", status_code=201)
def add_user(body: NewUser, admin=Depends(require_admin)):
    if body.role not in ("admin", "user"):
        raise HTTPException(422, "Role must be 'admin' or 'user'.")
    name = _validate_username(body.username)
    problem = security.check_password_policy(body.password)
    if problem:
        raise HTTPException(422, problem)
    if db.user_by_name(name):
        raise HTTPException(409, "That username already exists.")
    uid = db.create_user(name, body.full_name, body.role, security.hash_password(body.password))
    db.audit(admin, "user_created", f"{name} ({body.role})")
    return public_user(db.user_by_id(uid))


@router.patch("/users/{uid}")
def edit_user(uid: int, body: UserPatch, admin=Depends(require_admin)):
    u = db.user_by_id(uid)
    if not u:
        raise HTTPException(404, "User not found.")
    fields: dict = {}
    if body.role is not None:
        if body.role not in ("admin", "user"):
            raise HTTPException(422, "Role must be 'admin' or 'user'.")
        fields["role"] = body.role
    if body.active is not None:
        fields["active"] = int(body.active)
    if body.full_name is not None:
        fields["full_name"] = body.full_name.strip()
    if body.password is not None:
        problem = security.check_password_policy(body.password)
        if problem:
            raise HTTPException(422, problem)
        fields["password_hash"] = security.hash_password(body.password)
    losing_admin = u["role"] == "admin" and u["active"] and (fields.get("role") == "user" or fields.get("active") == 0)
    if losing_admin and db.active_admin_count() <= 1:
        raise HTTPException(409, "There must be at least one active administrator.")
    if uid == admin["id"] and fields.get("active") == 0:
        raise HTTPException(409, "You cannot deactivate your own account.")
    db.update_user(uid, **fields)
    if fields.get("active") == 0 or "password_hash" in fields or "role" in fields:
        db.revoke_user_sessions(uid)                  # takes effect immediately
    db.audit(admin, "user_updated", f"{u['username']}: {', '.join(k for k in fields if k != 'password_hash') or ''}"
             + (" password reset" if "password_hash" in fields else ""))
    return public_user(db.user_by_id(uid))


@router.get("/stats")
def stats():
    recs = InvoiceHistory().records()
    by = {}
    for s in ("Pending review", "Generated", "Partially completed", "Failed"):
        by[s] = sum(r.get("status") == s for r in recs)
    total = sum((Decimal(r["amount"]) for r in recs if r.get("status") == "Generated" and r.get("amount")), Decimal("0"))
    owners = db.owners()
    return {"invoices": len(recs), "by_status": by, "generated_amount": fmt_money(total),
            "unassigned_historical": sum(1 for r in recs if (r.get("amazon_invoice_no") or "") not in owners),
            "users": {"total": len(db.list_users()), "active": sum(1 for u in db.list_users() if u["active"])},
            "daybook": _daybook_summary()}


def _daybook_summary() -> dict:
    ms = excel_generator.master_stats()
    return {"exists": ms["exists"], "entries": ms["entries"], "total": fmt_money(ms["total"]) if ms["total"] is not None else None,
            "next_voucher": f"{config.OUTPUT_INVOICE_PREFIX}/{ms['next_voucher']}" if ms["next_voucher"] else None,
            "last_backup": ms["last_backup"].name if ms["last_backup"] else None, "error": ms["error"]}


@router.get("/daybook")
def daybook():
    info = excel_generator.read_register(excel_generator.ensure_master())
    entries = [{"row": e.row, "date": e.date.isoformat() if e.date else None, "particulars": e.particulars,
                "vch_type": e.vch_type, "vch_no": e.vch_no, "debit": fmt_money(e.debit) if e.debit is not None else ""}
               for e in info.entries]
    return {"summary": _daybook_summary(), "entries": entries}


@router.get("/daybook/download")
def daybook_download():
    p = excel_generator.ensure_master()
    return FileResponse(p, filename="DayBook.xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.get("/settings")
def app_settings():
    """Read-only view of the company / GST configuration (kept in config.py, which is protected)."""
    return {"app": {"name": config.APP_NAME, "version": config.APP_VERSION},
            "company": dict(config.COMPANY_DETAILS),
            "gst": {"invoice_prefix": config.OUTPUT_INVOICE_PREFIX, "amount_tolerance": config.AMOUNT_TOLERANCE,
                    "hide_zero_value_charges": config.HIDE_ZERO_VALUE_CHARGE_LINES,
                    "merge_charges_into_product": config.MERGE_CHARGES_INTO_PRODUCT,
                    "goods_description_rule": config.GOODS_DESCRIPTION},
            "limits": {"max_upload_mb": config.MAX_UPLOAD_MB, "max_pdf_pages": config.MAX_PDF_PAGES},
            "daybook": _daybook_summary()}


@router.get("/logs")
def logs(lines: int = 200):
    lines = max(1, min(lines, 1000))
    f = config.LOG_DIR / "app.log"
    if not f.exists():
        return {"lines": []}
    with open(f, encoding="utf-8", errors="replace") as fh:
        tail = deque(fh, maxlen=lines)
    return {"lines": [_PII_FREE.sub("?", ln.rstrip("\n")) for ln in tail]}


@router.get("/errors")
def errors():
    recs = [r for r in InvoiceHistory().records() if r.get("status") in ("Failed", "Partially completed")]
    return {"items": [{k: r.get(k, "") for k in ("key", "amazon_invoice_no", "filename", "status", "failure_stage",
                                                 "failure", "updated_at")} for r in recs]}


@router.get("/audit")
def audit_log(limit: int = 200):
    return {"items": [dict(r) for r in db.recent_audit(max(1, min(limit, 1000)))]}


def _tempfile(suffix: str) -> Path:
    import os
    fd, name = tempfile.mkstemp(suffix=suffix)
    os.close(fd)                                          # Windows cannot reuse a file that is still open
    return Path(name)


_EXPORT_TABLES = ("users", "invoice_owners", "bulk_batches", "bulk_items", "app_settings", "app_documents",
                  "retention_settings", "retention_runs", "retention_audit", "audit")
_NEVER_EXPORT = {"password_hash"}


def _export_tables() -> dict[str, str]:
    """Every data table as JSON text. Secrets (password hashes) are removed; sessions are not exported at all."""
    import json
    out: dict[str, str] = {}
    with db.conn() as c:
        for t in _EXPORT_TABLES:
            rows = [{k: v for k, v in dict(r).items() if k not in _NEVER_EXPORT} for r in c.execute(f"SELECT * FROM {t}").fetchall()]
            out[t] = json.dumps(rows, indent=1, ensure_ascii=False, default=str)
    return out


@router.get("/backup/download")
def backup_download(user=Depends(require_admin)):
    """Admin-only, read-only: a dated zip of the sign-in key, DayBook, PDFs, reports, uploads and a JSON export of the
    Supabase tables (database/<table>.json; password hashes and login sessions are left out on purpose).
    Nothing is changed or deleted; the zip is built in a temp file that is removed after the download."""
    from backend.api import settings
    inst = settings.instance_dir()
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    tmp = _tempfile(".zip")
    tables = _export_tables()                             # read before the lock: a slow database must not block invoicing
    with RECORDS_LOCK:                                    # no invoice is written while we copy
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name, text in tables.items():
                z.writestr(f"database/{name}.json", text)
            key = inst / "auth_secret.key"
            if key.exists():
                z.write(key, "instance/auth_secret.key")
            for root, arc in ((config.OUTPUT_DIR, "output"), (config.INPUT_DIR.parent, "input"), (inst / "bulk", "instance/bulk")):
                if Path(root).exists():
                    for f in Path(root).rglob("*"):
                        if f.is_file() and f.suffix.lower() != ".tmp":
                            z.write(f, f"{arc}/{f.relative_to(root).as_posix()}")
    try:
        db.audit(user, "backup_download", stamp)
    except Exception:
        pass
    return FileResponse(tmp, media_type="application/zip", filename=f"Invoice_Backup_{stamp}.zip",
                        background=BackgroundTask(lambda: tmp.unlink(missing_ok=True)))
