"""Bulk upload STAGE 2 – sequential processing through the SAME engine as single upload.
Isolated temp database/folders only (never the real DayBook, history or register)."""
import pytest

from backend.api import bulk, db
from src.excel_generator import read_register
from src.invoice_history import InvoiceHistory
from tests.api.test_workflow import edits_from
from tests.conftest import real_pdf

KEYS = ("PGVN-990", "PGVN-982", "PGVN-1006")


@pytest.fixture(autouse=True)
def no_thread(monkeypatch):
    monkeypatch.setenv("APP_BULK_WORKER", "0")          # the tests drive the worker step by step with bulk.drain()


def add_real(c, bid, key):
    p = real_pdf(key)
    return c.post(f"/api/bulk/batches/{bid}/items", files={"file": (p.name, p.read_bytes(), "application/pdf")})


def batch_with(c, *keys):
    bid = c.post("/api/bulk/batches").json()["batch_id"]
    for k in keys:
        assert add_real(c, bid, k).status_code == 201
    return bid


def view(c, bid):
    return c.get(f"/api/bulk/batches/{bid}").json()


def test_processes_in_queue_order_and_leaves_everything_pending(app_client, free_invoices):
    free_invoices(*KEYS)
    c = app_client("alice")
    bid = batch_with(c, "PGVN-990", "PGVN-982", "PGVN-1006")
    ids = [i["item_id"] for i in view(c, bid)["items"]]
    assert c.put(f"/api/bulk/batches/{bid}/order", json={"item_ids": ids[::-1]}).status_code == 200   # user's order
    before = len(read_register().entries)

    r = c.post(f"/api/bulk/batches/{bid}/start")
    assert r.status_code == 200 and r.json()["run_state"] == "running" and r.json()["batch_status"] == "queued"
    assert bulk.process_next() is True                                  # exactly ONE file per step
    mid = view(c, bid)
    assert [i["process_status"] for i in mid["items"]] == ["review", "waiting", "waiting"]
    assert mid["progress"]["finished"] == 1 and mid["run_state"] == "running"
    bulk.drain()

    b = view(c, bid)
    assert b["run_state"] == "done" and b["completed_at"]
    assert [i["invoice_key"] for i in b["items"]] == ["PGVN-1006", "PGVN-982", "PGVN-990"]       # reversed order kept
    assert all(i["process_status"] == "review" for i in b["items"])
    recs = {r["key"]: r for r in InvoiceHistory().records()}
    assert all(recs[k]["status"] == "Pending review" for k in KEYS)
    assert len(read_register().entries) == before                      # bulk never touches the DayBook or numbers
    assert all(db.owner_of(k) == db.user_by_name("alice")["id"] for k in KEYS)


def test_review_and_generate_use_the_normal_single_workflow(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    c = app_client("alice")
    bid = batch_with(c, "PGVN-990")
    c.post(f"/api/bulk/batches/{bid}/start")
    bulk.drain()
    key = view(c, bid)["items"][0]["invoice_key"]
    assert next(i for i in c.get("/api/invoices").json()["items"] if i["key"] == key)["can_resume"] is True
    up = c.post(f"/api/invoices/{key}/resume").json()                  # the Review link = the existing Continue
    assert up["meta_defaults"]["serial"] == "1407"
    d = up["draft_id"]
    assert c.post(f"/api/drafts/{d}/confirm", json={**edits_from(up), "reviewed": True, "accept_warnings": True}).status_code == 200
    fin = c.post(f"/api/drafts/{d}/finalize").json()
    assert fin["status"] == "completed" and fin["invoice_no"] == "AMZ/1407/26-27"


def test_one_bad_file_does_not_stop_the_batch(app_client, free_invoices, monkeypatch):
    free_invoices(*KEYS)
    c = app_client("alice")
    bid = batch_with(c, "PGVN-990", "PGVN-982", "PGVN-1006")
    from backend.api import invoices
    real = invoices.process_for_review

    def flaky(user, name, data, progress=None):
        if name.startswith("PGVN-982"):
            raise RuntimeError("boom")
        return real(user, name, data, progress)
    monkeypatch.setattr(invoices, "process_for_review", flaky)
    c.post(f"/api/bulk/batches/{bid}/start")
    bulk.drain()
    st = [i["process_status"] for i in view(c, bid)["items"]]
    assert st == ["review", "failed", "review"] and view(c, bid)["run_state"] == "done"
    monkeypatch.setattr(invoices, "process_for_review", real)
    r = c.post(f"/api/bulk/batches/{bid}/retry-failed")
    assert r.status_code == 200 and r.json()["run_state"] == "running"
    bulk.drain()
    assert [i["process_status"] for i in view(c, bid)["items"]] == ["review"] * 3


def test_pause_resume_and_restart_recovery(app_client, free_invoices):
    free_invoices(*KEYS)
    c = app_client("alice")
    bid = batch_with(c, "PGVN-990", "PGVN-982", "PGVN-1006")
    c.post(f"/api/bulk/batches/{bid}/start")
    bulk.process_next()
    assert c.post(f"/api/bulk/batches/{bid}/pause").json()["run_state"] == "paused"
    assert bulk.process_next() is False                                 # paused: nothing is taken
    assert c.post(f"/api/bulk/batches/{bid}/pause").status_code == 409
    # simulate a crash while the 2nd file was being read, then a server restart
    with db.conn() as cx:
        cx.execute("UPDATE bulk_batches SET run_state='running' WHERE batch_id=?", (bid,))
        cx.execute("UPDATE bulk_items SET process_status='processing' WHERE batch_id=? AND queue_position=2", (bid,))
    bulk.recover_after_restart()
    b = view(c, bid)
    assert b["run_state"] == "paused"
    assert [i["process_status"] for i in b["items"]] == ["review", "waiting", "waiting"]   # finished work kept
    assert c.post(f"/api/bulk/batches/{bid}/resume").json()["run_state"] == "running"
    bulk.drain()
    assert [i["process_status"] for i in view(c, bid)["items"]] == ["review"] * 3
    assert len(InvoiceHistory().records()) == 3                         # re-reading created no duplicates


def test_duplicates_generated_and_other_owner_are_skipped_or_failed(app_client, free_invoices):
    free_invoices(*KEYS)
    alice, bob = app_client("alice"), app_client("bob")
    b1 = batch_with(alice, "PGVN-990")
    alice.post(f"/api/bulk/batches/{b1}/start")
    bulk.drain()
    # same invoice again (different bytes, same invoice number) in a new batch of bob -> owned by alice -> fails
    p = real_pdf("PGVN-990")
    b2 = bob.post("/api/bulk/batches").json()["batch_id"]
    assert bob.post(f"/api/bulk/batches/{b2}/items", files={"file": (p.name, p.read_bytes(), "application/pdf")}).status_code == 201
    bob.post(f"/api/bulk/batches/{b2}/start")
    bulk.drain()
    it = view(bob, b2)["items"][0]
    assert it["process_status"] == "failed" and "another user" in it["message"]
    # same invoice twice in ONE batch (second copy has different bytes)
    b3 = alice.post("/api/bulk/batches").json()["batch_id"]
    alice.post(f"/api/bulk/batches/{b3}/items", files={"file": (p.name, p.read_bytes(), "application/pdf")})
    alice.post(f"/api/bulk/batches/{b3}/items", files={"file": (p.name.replace("PGVN-990", "PGVN-990"), p.read_bytes() + b"\n%x\n", "application/pdf")})
    alice.post(f"/api/bulk/batches/{b3}/start")
    bulk.drain()
    st = [(i["process_status"], i["message"]) for i in view(alice, b3)["items"]]
    assert st[0][0] == "review" and st[1][0] == "skipped" and "Duplicate in this batch" in st[1][1]


def test_already_generated_is_skipped(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    c = app_client("alice")
    b1 = batch_with(c, "PGVN-990")
    c.post(f"/api/bulk/batches/{b1}/start")
    bulk.drain()
    up = c.post("/api/invoices/PGVN-990/resume").json()
    d = up["draft_id"]
    c.post(f"/api/drafts/{d}/confirm", json={**edits_from(up), "reviewed": True, "accept_warnings": True})
    assert c.post(f"/api/drafts/{d}/finalize").json()["status"] == "completed"
    before = len(read_register().entries)
    p = real_pdf("PGVN-990")
    b2 = c.post("/api/bulk/batches").json()["batch_id"]
    c.post(f"/api/bulk/batches/{b2}/items", files={"file": (p.name, p.read_bytes(), "application/pdf")})
    c.post(f"/api/bulk/batches/{b2}/start")
    bulk.drain()
    it = view(c, b2)["items"][0]
    assert it["process_status"] == "skipped" and "Already generated as AMZ/1407/26-27" in it["message"]
    assert len(read_register().entries) == before


def test_access_rules_and_states(app_client, free_invoices):
    free_invoices("PGVN-990")
    alice, bob, admin = app_client("alice"), app_client("bob"), app_client("admin1")
    empty = alice.post("/api/bulk/batches").json()["batch_id"]
    assert alice.post(f"/api/bulk/batches/{empty}/start").status_code == 409           # nothing to read
    bid = batch_with(alice, "PGVN-990")
    assert bob.post(f"/api/bulk/batches/{bid}/start").status_code == 404               # not bob's
    assert admin.post(f"/api/bulk/batches/{bid}/start").status_code == 404             # admin may view, not control
    assert alice.post(f"/api/bulk/batches/{bid}/resume").status_code == 409            # not paused
    assert alice.post(f"/api/bulk/batches/{bid}/start").status_code == 200
    assert alice.post(f"/api/bulk/batches/{bid}/start").status_code == 409             # already running
    assert alice.post(f"/api/bulk/batches/{bid}/retry-failed").status_code == 409
    assert add_real(alice, bid, "PGVN-982").status_code == 409                         # locked: no more files


def test_stage1_database_is_upgraded_in_place(app_client):
    import sqlite3
    from backend.api import settings
    with sqlite3.connect(settings.db_path()) as cx:            # a stage-1 database: tables without the new columns
        cx.executescript("""CREATE TABLE bulk_batches(batch_id TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL,
            batch_status TEXT NOT NULL DEFAULT 'draft', total_files INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, started_at TEXT, completed_at TEXT);
            INSERT INTO bulk_batches(batch_id, owner_user_id, batch_status, created_at, updated_at) VALUES('old',2,'queued','t','t');""")
    bulk.init_schema()
    with db.conn() as c:
        row = c.execute("SELECT run_state FROM bulk_batches WHERE batch_id='old'").fetchone()
    assert row["run_state"] == "idle"


def test_real_worker_thread_processes_a_batch(app_client, free_invoices, monkeypatch):
    import time
    monkeypatch.setenv("APP_BULK_WORKER", "1")
    free_invoices("PGVN-990")
    c = app_client("alice")
    bid = batch_with(c, "PGVN-990")
    c.post(f"/api/bulk/batches/{bid}/start")
    for _ in range(100):
        if view(c, bid)["run_state"] == "done":
            break
        time.sleep(0.1)
    assert view(c, bid)["items"][0]["process_status"] == "review"
