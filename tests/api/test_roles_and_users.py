import pytest

from backend.api import db
from tests.api.conftest import PW

ADMIN_GETS = ["/api/admin/users", "/api/admin/stats", "/api/admin/daybook", "/api/admin/daybook/download",
              "/api/admin/settings", "/api/admin/logs", "/api/admin/errors", "/api/admin/audit"]


@pytest.mark.parametrize("url", ADMIN_GETS)
def test_normal_user_cannot_use_admin_endpoints(app_client, url):
    assert app_client("alice").get(url).status_code == 403


def test_normal_user_cannot_manage_users(app_client):
    c = app_client("alice")
    assert c.post("/api/admin/users", json={"username": "evil", "password": PW}).status_code == 403
    assert c.patch("/api/admin/users/1", json={"role": "admin"}).status_code == 403


@pytest.mark.parametrize("url", ADMIN_GETS)
def test_admin_can_use_admin_endpoints(app_client, url):
    assert app_client("admin1").get(url).status_code == 200


def test_admin_user_management(app_client):
    a = app_client("admin1")
    r = a.post("/api/admin/users", json={"username": "carol", "full_name": "Carol", "role": "user", "password": PW})
    assert r.status_code == 201 and "password" not in r.text
    assert a.post("/api/admin/users", json={"username": "carol", "password": PW}).status_code == 409
    assert a.post("/api/admin/users", json={"username": "x", "password": PW}).status_code == 422
    assert a.post("/api/admin/users", json={"username": "dave", "password": "weak"}).status_code == 422
    assert app_client("carol").get("/api/auth/me").status_code == 200
    uid = r.json()["id"]
    assert a.patch(f"/api/admin/users/{uid}", json={"full_name": "Carol B", "password": "N3w-Passw0rd-xx"}).status_code == 200
    assert app_client().post("/api/auth/login", json={"username": "carol", "password": "N3w-Passw0rd-xx"}).status_code == 200
    users = a.get("/api/admin/users").json()["items"]
    assert {u["username"] for u in users} >= {"admin1", "alice", "bob", "carol"}
    assert all("password" not in str(u) for u in users)
    assert any(x["action"] == "user_created" for x in a.get("/api/admin/audit").json()["items"])


def test_last_admin_and_self_protection(app_client):
    a = app_client("admin1")
    me = db.user_by_name("admin1")["id"]
    assert a.patch(f"/api/admin/users/{me}", json={"active": False}).status_code == 409
    assert a.patch(f"/api/admin/users/{me}", json={"role": "user"}).status_code == 409
    assert a.patch("/api/admin/users/9999", json={"active": False}).status_code == 404
