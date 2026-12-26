"""Authentication, session handling and role dependencies (enforced on the server for every endpoint)."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from backend.api import db, security, settings

router = APIRouter(prefix="/api/auth", tags=["auth"])
_fail: dict[str, list[float]] = {}
_fail_lock = threading.Lock()


def public_user(u) -> dict:
    return {"id": u["id"], "username": u["username"], "full_name": u["full_name"], "role": u["role"],
            "active": bool(u["active"])}


def _locked(key: str) -> bool:
    cutoff = time.time() - settings.LOCKOUT_MINUTES * 60
    with _fail_lock:
        hits = [t for t in _fail.get(key, []) if t > cutoff]
        _fail[key] = hits
        return len(hits) >= settings.MAX_LOGIN_FAILURES


def _record_failure(key: str) -> None:
    with _fail_lock:
        _fail.setdefault(key, []).append(time.time())


def reset_lockouts() -> None:
    with _fail_lock:
        _fail.clear()


def _origin_ok(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin:
        return False
    if origin in settings.DEV_ORIGINS:
        return True
    return urlparse(origin).netloc == request.headers.get("host", "")


def _token_from(request: Request) -> tuple[str | None, bool]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip(), False
    return request.cookies.get(settings.COOKIE_NAME), True


def current_user(request: Request):
    token, from_cookie = _token_from(request)
    if not token:
        raise HTTPException(401, "Not signed in.")
    if from_cookie and request.method not in ("GET", "HEAD", "OPTIONS") and not _origin_ok(request):
        raise HTTPException(403, "Cross-site request blocked.")
    sid = security.token_id(token)
    s = db.get_session(sid)
    if not s or s["revoked"]:
        raise HTTPException(401, "Session is not valid. Please sign in again.")
    t = db.now()
    if t > datetime.fromisoformat(s["expires_at"]) or \
            t - datetime.fromisoformat(s["last_seen"]) > timedelta(minutes=settings.SESSION_IDLE_MINUTES):
        db.revoke_session(sid)
        raise HTTPException(401, "Session expired. Please sign in again.")
    u = db.user_by_id(s["user_id"])
    if not u or not u["active"]:
        db.revoke_session(sid)
        raise HTTPException(401, "This account is deactivated.")
    db.touch_session(sid)
    request.state.sid = sid
    return u


def require_admin(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Administrator access required.")
    return user


class LoginIn(BaseModel):
    username: str
    password: str


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    key = body.username.strip().lower()
    if _locked(key):
        raise HTTPException(429, "Too many failed attempts. Try again in a few minutes.")
    u = db.user_by_name(body.username)
    # always run a hash verification so timing does not reveal whether the user exists
    ok = security.verify_password(body.password, u["password_hash"] if u else _DUMMY)
    if not u or not ok or not u["active"]:
        _record_failure(key)
        db.audit(None, "login_failed", key)
        raise HTTPException(401, "Invalid username or password.")
    token = security.new_token()
    db.create_session(security.token_id(token), u["id"])
    db.update_user(u["id"], last_login=db.iso(db.now()))
    db.audit(u, "login")
    response.set_cookie(settings.COOKIE_NAME, token, httponly=True, samesite="strict",
                        secure=settings.COOKIE_SECURE, max_age=settings.SESSION_MAX_HOURS * 3600, path="/")
    return {"user": public_user(u), "token": token}


@router.post("/logout")
def logout(request: Request, response: Response, user=Depends(current_user)):
    db.revoke_session(request.state.sid)                 # only THIS tab's session
    db.audit(user, "logout")
    cookie = request.cookies.get(settings.COOKIE_NAME)
    if not cookie or security.token_id(cookie) == request.state.sid:
        response.delete_cookie(settings.COOKIE_NAME, path="/")   # keep the cookie if it belongs to another tab's sign-in
    return {"ok": True}


@router.post("/tab-session")
def tab_session(user=Depends(current_user)):
    """Each browser tab works with its OWN session, so the admin and a user can be signed in at the same time
    in two tabs of one browser. A new tab borrows the browser's last sign-in (cookie, same-origin only) once,
    to get its own session for that account; after that, sign-ins in other tabs do not change it."""
    token = security.new_token()
    db.create_session(security.token_id(token), user["id"])
    return {"user": public_user(user), "token": token}


@router.get("/me")
def me(user=Depends(current_user)):
    return {"user": public_user(user)}


@router.post("/change-password")
def change_password(body: PasswordIn, request: Request, user=Depends(current_user)):
    if not security.verify_password(body.current_password, user["password_hash"]):
        raise HTTPException(400, "Current password is incorrect.")
    problem = security.check_password_policy(body.new_password)
    if problem:
        raise HTTPException(400, problem)
    db.update_user(user["id"], password_hash=security.hash_password(body.new_password))
    db.revoke_user_sessions(user["id"], except_sid=request.state.sid)
    db.audit(user, "password_changed")
    return {"ok": True}


_DUMMY = security.hash_password("dummy-password-for-timing")
