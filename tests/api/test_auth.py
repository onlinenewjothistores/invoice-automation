from datetime import timedelta


from backend.api import db, security, settings
from tests.api.conftest import PW


def test_passwords_are_hashed_with_salt():
    h1, h2 = security.hash_password(PW), security.hash_password(PW)
    assert h1 != h2 and PW not in h1 and h1.startswith("scrypt$")
    assert security.verify_password(PW, h1) and not security.verify_password("wrong", h1)
    assert security.check_password_policy("short") and security.check_password_policy("alllowercase123")
    assert security.check_password_policy(PW) is None
    with db.conn() as c:
        stored = [r[0] for r in c.execute("SELECT password_hash FROM users")]
    assert all(PW not in s and s.startswith("scrypt$") for s in stored)


def test_login_cookie_flags_and_me(app_client):
    c = app_client()
    r = c.post("/api/auth/login", json={"username": "alice", "password": PW})
    assert r.status_code == 200 and r.json()["user"]["role"] == "user"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert c.get("/api/auth/me").json()["user"]["username"] == "alice"
    # DB stores only an HMAC of the token, never the token itself
    token = r.json()["token"]
    with db.conn() as cx:
        ids = [x[0] for x in cx.execute("SELECT id FROM sessions")]
    assert token not in ids and security.token_id(token) in ids


def test_bad_login_and_lockout(app_client):
    c = app_client()
    for _ in range(settings.MAX_LOGIN_FAILURES):
        assert c.post("/api/auth/login", json={"username": "alice", "password": "nope"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "alice", "password": PW}).status_code == 429
    assert c.post("/api/auth/login", json={"username": "ghost", "password": "x"}).status_code in (401, 429)


def test_logout_revokes_session(app_client):
    c = app_client("alice")
    token = c.cookies.get(settings.COOKIE_NAME)
    assert c.post("/api/auth/logout").status_code == 200
    r = app_client().get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_sessions_expire_idle_and_absolute(app_client):
    c = app_client("alice")
    sid = security.token_id(c.cookies.get(settings.COOKIE_NAME))
    old = db.iso(db.now() - timedelta(minutes=settings.SESSION_IDLE_MINUTES + 1))
    with db.conn() as cx:
        cx.execute("UPDATE sessions SET last_seen=? WHERE id=?", (old, sid))
    assert c.get("/api/auth/me").status_code == 401
    c2 = app_client("alice")
    sid2 = security.token_id(c2.cookies.get(settings.COOKIE_NAME))
    with db.conn() as cx:
        cx.execute("UPDATE sessions SET expires_at=? WHERE id=?", (db.iso(db.now() - timedelta(seconds=1)), sid2))
    assert c2.get("/api/auth/me").status_code == 401


def test_deactivated_user_loses_access_immediately(app_client):
    admin, alice = app_client("admin1"), app_client("alice")
    uid = db.user_by_name("alice")["id"]
    assert admin.patch(f"/api/admin/users/{uid}", json={"active": False}).status_code == 200
    assert alice.get("/api/auth/me").status_code == 401
    assert app_client().post("/api/auth/login", json={"username": "alice", "password": PW}).status_code == 401


def test_unauthenticated_requests_rejected(app_client):
    c = app_client()
    for method, url in [("get", "/api/invoices"), ("get", "/api/dashboard"), ("get", "/api/admin/users"),
                        ("get", "/api/admin/daybook/download"), ("post", "/api/invoices/upload")]:
        assert getattr(c, method)(url).status_code == 401, url
    assert c.get("/api/health").status_code == 200


def test_cookie_requests_need_same_origin(app_client):
    c = app_client("alice")
    r = c.post("/api/auth/change-password", json={"current_password": PW, "new_password": "An0ther-Passw0rd"},
               headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_change_password(app_client):
    c = app_client("alice")
    other = app_client("alice")
    assert c.post("/api/auth/change-password", json={"current_password": "bad", "new_password": "An0ther-Passw0rd"}).status_code == 400
    assert c.post("/api/auth/change-password", json={"current_password": PW, "new_password": "weak"}).status_code == 400
    assert c.post("/api/auth/change-password", json={"current_password": PW, "new_password": "An0ther-Passw0rd"}).status_code == 200
    assert other.get("/api/auth/me").status_code == 401            # other sessions revoked
    assert c.get("/api/auth/me").status_code == 200
    assert app_client().post("/api/auth/login", json={"username": "alice", "password": "An0ther-Passw0rd"}).status_code == 200


def test_secret_lives_outside_source(api_instance):
    key = settings.secret_key()
    assert (api_instance / "instance" / "auth_secret.key").read_text().strip().encode() == key
    import pathlib
    src = "".join(p.read_text(encoding="utf-8") for p in pathlib.Path("backend").rglob("*.py"))
    assert key.decode() not in src


def test_env_secret_overrides_file(monkeypatch):
    monkeypatch.setenv("APP_SECRET_KEY", "from-environment")
    assert settings.secret_key() == b"from-environment"


def test_admin_and_user_signed_in_at_the_same_time_in_one_browser(app_client):
    """One browser (ONE cookie jar), two tabs: each tab keeps its own session token."""
    browser = app_client("admin1")                                   # tab 1 signs in as admin (sets the cookie)
    r = browser.post("/api/auth/tab-session")                         # tab 1 gets its own session
    assert r.status_code == 200
    admin_tab = {"Authorization": f"Bearer {r.json()['token']}"}
    r = browser.post("/api/auth/login", json={"username": "alice", "password": PW})   # tab 2: alice (cookie now alice)
    alice_tab = {"Authorization": f"Bearer {r.json()['token']}"}
    assert browser.get("/api/auth/me", headers=admin_tab).json()["user"]["username"] == "admin1"
    assert browser.get("/api/auth/me", headers=alice_tab).json()["user"]["username"] == "alice"
    assert browser.get("/api/admin/stats", headers=admin_tab).status_code == 200        # admin still admin
    assert browser.get("/api/admin/stats", headers=alice_tab).status_code == 403        # alice still a user
    r = browser.post("/api/auth/logout", headers=admin_tab)                              # admin signs out in tab 1
    assert r.status_code == 200 and "aia_session" not in r.headers.get("set-cookie", "")  # alice's cookie kept
    assert browser.get("/api/auth/me", headers=admin_tab).status_code == 401
    assert browser.get("/api/auth/me", headers=alice_tab).json()["user"]["username"] == "alice"
    assert browser.get("/api/auth/me").json()["user"]["username"] == "alice"


def test_tab_session_needs_a_signed_in_same_origin_browser(app_client):
    assert app_client().post("/api/auth/tab-session").status_code == 401
    c = app_client("alice")
    c.headers["Origin"] = "http://evil.example"
    assert c.post("/api/auth/tab-session").status_code == 403
