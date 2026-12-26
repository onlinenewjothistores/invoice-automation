"""Existing invoice records are never deleted by Cancel or by the original-DayBook duplicate block.
Only a 'Pending review' record created by the SAME upload may be removed. Isolated data only."""
import config
from backend.api import db
from src.invoice_history import InvoiceHistory
from tests.api.test_workflow import upload


def _seed_existing_pending(c, pdf_bytes, key):
    """An invoice uploaded earlier and left 'Pending review' (like the real PGVN-990 / PGVN-1008)."""
    assert upload(c, pdf_bytes, key).status_code == 200
    rec = InvoiceHistory().get(key)
    assert rec["status"] == "Pending review"
    return rec


def test_continue_on_existing_pending_duplicate_keeps_the_record(app_client, pdf_bytes, monkeypatch):
    # PGVN-1006 is in the original DayBook. Seed it as an EXISTING pending record (made before the block existed).
    monkeypatch.setattr(config, "MASTER_START_EMPTY", True)
    c = app_client("alice")
    from backend.api import invoices
    with monkeypatch.context() as m:
        m.setattr(invoices, "_is_blocked_duplicate", lambda _no: False)            # the old app had no block
        before = _seed_existing_pending(c, pdf_bytes, "PGVN-1006")
    owner = db.owner_of("PGVN-1006")                                                # block is active again below
    r = c.post("/api/invoices/PGVN-1006/resume")                                    # Continue
    assert r.status_code == 200, r.text
    rec = InvoiceHistory().get("PGVN-1006")
    assert rec is not None and rec["status"] == "Pending review"                    # still there
    assert rec["created_at"] == before["created_at"] and db.owner_of("PGVN-1006") == owner
    assert c.delete(f"/api/drafts/{r.json()['draft_id']}").status_code == 200       # Cancel after Continue
    assert InvoiceHistory().get("PGVN-1006") is not None and db.owner_of("PGVN-1006") == owner
    assert any(i["key"] == "PGVN-1006" for i in c.get("/api/invoices").json()["items"])


def test_cancel_after_reupload_keeps_the_earlier_pending_record(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    c = app_client("alice")
    before = _seed_existing_pending(c, pdf_bytes, "PGVN-990")
    up = upload(c, pdf_bytes, "PGVN-990").json()                                    # same invoice again
    assert c.delete(f"/api/drafts/{up['draft_id']}").status_code == 200             # Cancel
    rec = InvoiceHistory().get("PGVN-990")
    assert rec is not None and rec["created_at"] == before["created_at"] and db.owner_of("PGVN-990") is not None


def test_cancel_after_continue_keeps_the_record(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-982")
    c = app_client("alice")
    _seed_existing_pending(c, pdf_bytes, "PGVN-982")
    r = c.post("/api/invoices/PGVN-982/resume").json()
    assert c.delete(f"/api/drafts/{r['draft_id']}").status_code == 200
    assert InvoiceHistory().get("PGVN-982")["status"] == "Pending review"
    assert any(i["key"] == "PGVN-982" and i["can_resume"] for i in c.get("/api/invoices").json()["items"])


def test_fresh_upload_cancel_still_cleans_up_its_own_record(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-982")
    c = app_client("alice")
    up = upload(c, pdf_bytes, "PGVN-982").json()                                    # brand-new record
    assert InvoiceHistory().get("PGVN-982") is not None
    assert c.delete(f"/api/drafts/{up['draft_id']}").status_code == 200
    assert InvoiceHistory().get("PGVN-982") is None and db.owner_of("PGVN-982") is None
