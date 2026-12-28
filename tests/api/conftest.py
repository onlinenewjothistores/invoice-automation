import os
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.api import auth, db, security
from tests.conftest import real_pdf

PW = "Str0ng-Passw0rd"


@pytest.fixture(autouse=True)
def api_instance(tmp_path, monkeypatch):
    """Every test gets its own throw-away PostgreSQL schema inside the SEPARATE Supabase TEST project
    (APP_TEST_DATABASE_URL). The live project (APP_DATABASE_URL) is never used by the tests."""
    url = os.environ.get("APP_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("APP_TEST_DATABASE_URL (Supabase TEST project connection string) is not set")
    schema = "t_" + uuid.uuid4().hex[:12]
    monkeypatch.setenv("APP_DATABASE_URL", url)
    monkeypatch.setenv("APP_DATABASE_SCHEMA", schema)
    monkeypatch.setenv("APP_INSTANCE_DIR", str(tmp_path / "instance"))
    monkeypatch.delenv("APP_SECRET_KEY", raising=False)
    db.init()
    auth.reset_lockouts()
    for name, role in (("admin1", "admin"), ("alice", "user"), ("bob", "user")):
        db.create_user(name, name.title(), role, security.hash_password(PW))
    yield tmp_path
    db.drop_schema(schema)


@pytest.fixture
def app_client():
    from backend.api.main import create_app
    app = create_app()

    def make(username: str | None = None, password: str = PW) -> TestClient:
        from src.excel_generator import ensure_master
        ensure_master()                  # the app does this at start-up (lifespan)
        c = TestClient(app, base_url="http://testserver", headers={"Origin": "http://testserver"})
        if username:
            r = c.post("/api/auth/login", json={"username": username, "password": password})
            assert r.status_code == 200, r.text
        return c
    return make


@pytest.fixture
def pdf_bytes():
    def get(key):
        p = real_pdf(key)
        return p.name, p.read_bytes()
    return get


@pytest.fixture
def free_invoices():
    """The real DayBook already holds the sample invoices; drop them from the test copy so they can be added."""
    from tests.conftest import remove_from_daybook
    import config

    def go(*keys):
        remove_from_daybook(config.EXCEL_TEMPLATE_PATH, *keys)
    return go
