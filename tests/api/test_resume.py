"""'Continue' for invoices left in 'Pending review': resumes from the saved original PDF, exactly like a fresh upload.
Nothing reaches the DayBook and no GST number is used until confirm + generate. Runs on isolated test data only."""
from backend.api import db
from src.excel_generator import read_register
from tests.api.test_workflow import edits_from, upload


def _pending(c, pdf_bytes, key="PGVN-990"):
    r = upload(c, pdf_bytes, key)              # upload, then walk away -> history says "Pending review"
    assert r.status_code == 200, r.text
    item = next(i for i in c.get("/api/invoices").json()["items"] if i["key"] == key)
    assert item["status"] == "Pending review"
    return item


def test_pending_invoice_can_be_continued_and_finished(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    alice = app_client("alice")
    item = _pending(alice, pdf_bytes)
    assert item["can_resume"] is True
    before = len(read_register().entries)

    r = alice.post("/api/invoices/PGVN-990/resume")
    assert r.status_code == 200, r.text
    up = r.json()
    assert up["invoice"]["invoice_number"] == "PGVN-990" and up["draft_id"]
    assert up["meta_defaults"]["serial"] == "1407"                 # same next number as a fresh upload
    assert len(read_register().entries) == before                  # resume alone writes nothing to the DayBook

    d, body = up["draft_id"], edits_from(up)
    c = alice.post(f"/api/drafts/{d}/confirm", json={**body, "reviewed": True, "accept_warnings": True})
    assert c.status_code == 200, c.text
    fin = alice.post(f"/api/drafts/{d}/finalize").json()
    assert fin["status"] == "completed" and fin["invoice_no"] == "AMZ/1407/26-27"
    assert len(read_register().entries) == before + 1

    item = next(i for i in alice.get("/api/invoices").json()["items"] if i["key"] == "PGVN-990")
    assert item["status"] == "Generated" and item["can_resume"] is False
    again = alice.post("/api/invoices/PGVN-990/resume")             # generated -> cannot be continued again
    assert again.status_code == 409
    assert len(read_register().entries) == before + 1


def test_only_owner_or_admin_can_continue(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    alice = app_client("alice")
    _pending(alice, pdf_bytes)
    assert app_client("bob").post("/api/invoices/PGVN-990/resume").status_code == 404     # not bob's
    assert app_client().post("/api/invoices/PGVN-990/resume").status_code == 401           # not logged in
    assert app_client("admin1").post("/api/invoices/PGVN-990/resume").status_code == 200   # admin may
    assert alice.post("/api/invoices/NOPE-1/resume").status_code == 404


def test_admin_continues_unassigned_invoice_and_it_is_audited(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    _pending(app_client("alice"), pdf_bytes)
    with db.conn() as c:                                            # historical record: no owner
        c.execute("DELETE FROM invoice_owners WHERE amazon_invoice_no='PGVN-990'")
    admin = app_client("admin1")
    item = next(i for i in admin.get("/api/invoices").json()["items"] if i["key"] == "PGVN-990")
    assert item["can_resume"] is True and item["owner"] is None
    r = admin.post("/api/invoices/PGVN-990/resume")
    assert r.status_code == 200, r.text
    assert any(a["action"] == "resume" and a["detail"] == "PGVN-990" for a in db.recent_audit())
