"""Admin -> Settings -> Data Management. Every route is administrator-only.

All GET routes are read-only (opening the page never deletes anything). There is deliberately NO endpoint
that runs a deletion: only the backend scheduler does, at the configured time, after both confirmations.

Extra protection for changes that can lead to deletion (enable, confirm first deletion, change schedule):
* the Admin must re-enter their own password (5 wrong attempts -> locked for a few minutes);
* optional owner lock: APP_DATA_OWNER=<username> (server environment, not changeable from the browser)
  allows ONLY that Admin to change Data Management. Unset = any Admin.
Disabling never needs the password: it only protects data."""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.api import auth, data_retention as dr
from backend.api import db, security
from backend.api.auth import require_admin

router = APIRouter(prefix="/api/admin/data-management", tags=["data-management"], dependencies=[Depends(require_admin)])


class Schedule(BaseModel):
    retention_days: int
    run_time: str
    password: str = ""


class EnableIn(Schedule):
    acknowledged: bool = False
    confirm_text: str = ""


class ConfirmIn(BaseModel):
    acknowledged: bool = False
    confirm_text: str = ""
    password: str = ""


def owner() -> str | None:
    return (os.environ.get("APP_DATA_OWNER") or "").strip() or None


def _may_change(admin) -> bool:
    o = owner()
    return o is None or admin["username"].lower() == o.lower()


def _require_owner(admin) -> None:
    if not _may_change(admin):
        db.audit(admin, "data_retention_denied", "not the data owner")
        dr.audit(admin["username"], "change_denied", reason="not the data owner")
        raise HTTPException(403, "Only the data owner can change Data Management.")


def _require_password(admin, password: str) -> None:
    key = f"data-management:{admin['username'].lower()}"
    if auth._locked(key):
        raise HTTPException(429, "Too many wrong passwords. Try again in a few minutes.")
    if not password or not security.verify_password(password, admin["password_hash"]):
        auth._record_failure(key)
        db.audit(admin, "data_retention_password_failed")
        dr.audit(admin["username"], "password_failed")
        raise HTTPException(403, "Password is incorrect.")


def _guard(fn):
    try:
        return fn()
    except dr.RetentionError as exc:
        raise HTTPException(422, str(exc)) from exc


def _overview(admin) -> dict:
    return dr.overview() | {"access": {"owner": owner(), "can_change": _may_change(admin), "password_required": True}}


@router.get("")
def overview(admin=Depends(require_admin)):
    return _overview(admin)


@router.get("/preview")
def preview(retention_days: int):
    return _guard(lambda: dr.preview(retention_days))


@router.post("/enable")
def enable(body: EnableIn, admin=Depends(require_admin)):
    _require_owner(admin)
    _require_password(admin, body.password)
    _guard(lambda: dr.enable(admin["username"], body.retention_days, body.run_time,
                             acknowledged=body.acknowledged, confirm_text=body.confirm_text))
    db.audit(admin, "data_retention_enabled", f"{body.retention_days} day(s) at {body.run_time}")
    return _overview(admin)


@router.post("/confirm")
def confirm(body: ConfirmIn, admin=Depends(require_admin)):
    _require_owner(admin)
    _require_password(admin, body.password)
    _guard(lambda: dr.confirm_first_run(admin["username"], acknowledged=body.acknowledged, confirm_text=body.confirm_text))
    db.audit(admin, "data_retention_confirmed")
    return _overview(admin)


@router.post("/disable")
def disable(admin=Depends(require_admin)):
    """Any Admin, no password: switching deletion OFF only protects data."""
    dr.disable(admin["username"])
    db.audit(admin, "data_retention_disabled")
    return _overview(admin)


@router.put("/schedule")
def schedule(body: Schedule, admin=Depends(require_admin)):
    _require_owner(admin)
    _require_password(admin, body.password)
    _guard(lambda: dr.update_schedule(admin["username"], body.retention_days, body.run_time))
    db.audit(admin, "data_retention_schedule", f"{body.retention_days} day(s) at {body.run_time}")
    return _overview(admin)


@router.get("/audit")
def audit(limit: int = 100):
    return {"items": dr.audit_events(max(1, min(limit, 500))), "intact": dr.verify_audit_chain()}
