import os
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.api import auth, db, security
from tests.conftest import real_pdf

PW = "Str0ng-Passw0rd"


@pytest.fixture(scope="session")
def _test_schema():
    """ONE throw-away PostgreSQL schema for the whole run, inside the SEPARATE Supabase TEST project
    (APP_TEST_DATABASE_URL). The live project (APP_DATABASE_URL) is never used by the tests.
    Creating the tables once (not per test) is what keeps the run fast over the network."""
    url = os.environ.get("APP_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("APP_TEST_DATABASE_URL (Supabase TEST project connection string) is not set")
    schema = "t_" + uuid.uuid4().hex[:12]
    saved = {k: os.environ.get(k) for k in ("APP_DATABASE_URL", "APP_DATABASE_SCHEMA")}
    os.environ["APP_DATABASE_URL"], os.environ["APP_DATABASE_SCHEMA"] = url, schema

    def restore():                       # tests that need no database must not inherit this address
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    try:
        db.init()
        restore()
        yield url, schema
    finally:
        os.environ["APP_DATABASE_URL"], os.environ["APP_DATABASE_SCHEMA"] = url, schema
        try:
            db.drop_schema(schema)
        finally:
            restore()


def _empty_all_tables() -> None:
    with db.conn() as c:
        names = [r["table_name"] for r in c.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() AND table_type='BASE TABLE'").fetchall()]
        if names:
            c.execute("TRUNCATE " + ", ".join(f'"{n}"' for n in names) + " RESTART IDENTITY CASCADE")
        for st in db.split_sql(db.SCHEMA_FILE.read_text(encoding="utf-8")):      # put back the rows the schema itself seeds
            if st.lstrip().upper().startswith("INSERT"):
                c.execute(st)


@pytest.fixture(autouse=True)
def api_instance(tmp_path, monkeypatch, _test_schema):
    """Every test starts from empty tables (same schema, kept connections) and its own instance folder."""
    url, schema = _test_schema
    monkeypatch.setenv("APP_DATABASE_URL", url)
    monkeypatch.setenv("APP_DATABASE_SCHEMA", schema)
    monkeypatch.setenv("APP_INSTANCE_DIR", str(tmp_path / "instance"))
    monkeypatch.delenv("APP_SECRET_KEY", raising=False)
    db.ensure_schema()
    _empty_all_tables()
    auth.reset_lockouts()
    for name, role in (("admin1", "admin"), ("alice", "user"), ("bob", "user")):
        db.create_user(name, name.title(), role, security.hash_password(PW))
    yield tmp_path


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
