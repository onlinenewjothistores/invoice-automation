"""Stage 0 through the real API: concurrent upload + finalization, duplicate filenames, Continue after
unique storage. Isolated data only."""
import threading
from pathlib import Path

import config
from src.excel_generator import read_register
from src.invoice_history import InvoiceHistory
from src.invoice_register import InvoiceRegister
from tests.api.test_workflow import edits_from, upload


def _confirmed(c, pdf_bytes, key):
    up = upload(c, pdf_bytes, key).json()
    body = edits_from(up)
    r = c.post(f"/api/drafts/{up['draft_id']}/confirm", json={**body, "reviewed": True, "accept_warnings": True})
    assert r.status_code == 200, r.text
    return up["draft_id"]


def test_upload_and_finalize_at_the_same_time(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990", "PGVN-982")
    alice, bob = app_client("alice"), app_client("bob")
    d = _confirmed(alice, pdf_bytes, "PGVN-990")
    n = len(read_register().entries)
    out = {}
    go = threading.Barrier(2)

    def fin():
        go.wait(); out["fin"] = alice.post(f"/api/drafts/{d}/finalize")

    def up():
        go.wait(); out["up"] = upload(bob, pdf_bytes, "PGVN-982")
    ts = [threading.Thread(target=fin), threading.Thread(target=up)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert out["fin"].status_code == 200 and out["fin"].json()["status"] == "completed", out["fin"].text
    assert out["up"].status_code == 200, out["up"].text
    h = InvoiceHistory()
    assert h.get("PGVN-990")["status"] == "Generated"            # neither write was lost
    assert h.get("PGVN-982")["status"] == "Pending review"
    assert InvoiceRegister().entry_for_amazon("PGVN-990")["output_invoice_no"] == "AMZ/1407/26-27"
    assert len(read_register().entries) == n + 1


def test_reupload_with_same_name_keeps_both_originals_and_continue_still_works(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-982")
    alice = app_client("alice")
    name, v1 = pdf_bytes("PGVN-982")
    v2 = v1 + b"\n% re-downloaded copy\n"
    assert alice.post("/api/invoices/upload", files={"file": (name, v1, "application/pdf")}).status_code == 200
    assert alice.post("/api/invoices/upload", files={"file": (name, v2, "application/pdf")}).status_code == 200
    stored = sorted(Path(config.INPUT_DIR).glob("PGVN-982_*"))
    assert len(stored) == 2 and {p.read_bytes() for p in stored} == {v1, v2}    # nothing overwritten
    rec = InvoiceHistory().get("PGVN-982")
    assert Path(rec["source_pdf"]).read_bytes() == v2 and "__" in Path(rec["source_pdf"]).name
    # Continue uses the ORIGINAL Amazon filename, even though the stored copy has a unique suffix
    r = alice.post("/api/invoices/PGVN-982/resume")
    assert r.status_code == 200, r.text
    assert r.json()["filename_info"]["invoice_number"] == "PGVN-982"
    assert len(list(Path(config.INPUT_DIR).glob("PGVN-982_*"))) == 2              # resume adds no copy
    src = alice.get("/api/invoices/PGVN-982/source-pdf")                           # original still opens
    assert src.status_code == 200 and src.content == v2
