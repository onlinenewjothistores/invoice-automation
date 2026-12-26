import json
import threading

import config
from src.excel_generator import read_register


def upload(c, pdf_bytes, key):
    name, data = pdf_bytes(key)
    return c.post("/api/invoices/upload", files={"file": (name, data, "application/pdf")})


def edits_from(up):
    """What the review form sends back: everything unchanged, with the suggested GST invoice meta."""
    m = up["meta_defaults"]
    return {"items": up["items"], "meta": {"serial": m["serial"], "invoice_date": m["invoice_date"],
                                           "particulars": m["particulars"]}}


def run_to_end(c, pdf_bytes, key):
    up = upload(c, pdf_bytes, key)
    assert up.status_code == 200, up.text
    up = up.json()
    d = up["draft_id"]
    body = edits_from(up)
    v = c.post(f"/api/drafts/{d}/validate", json=body)
    assert v.status_code == 200, v.text
    view = v.json()
    r = c.post(f"/api/drafts/{d}/confirm", json={**body, "reviewed": True, "accept_warnings": True, "regenerate": True})
    assert r.status_code == 200, r.text
    return up, view, d


def test_full_workflow_user(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    alice = app_client("alice")
    up, view, d = run_to_end(alice, pdf_bytes, "PGVN-990")
    assert up["invoice"]["invoice_number"] == "PGVN-990" and up["invoice"]["billing"]["city"] == "BENGALURU"
    assert up["meta_defaults"]["serial"] == "1407" and up["file"]["has_text_layer"]
    # description rule: PC + PRODUCT TYPE + QUANTITY + AMERICAN TRAVELLER
    descs = [i["description"] for i in up["items"] if i["kind"] == "product"]
    assert descs and all(x.startswith("PC ") and "LUGGAGE" in x and x == x.upper() for x in descs), descs   # brand comes from the Amazon title
    assert view["errors"] == 0 and view["totals"]["grand"] and view["daybook_entry"]["vch_no"] == "AMZ/1407/26-27"
    assert view["daybook_entry"]["particulars"].startswith("PGVN-990-")
    assert view["line_checks"] and all(x["ok"] for x in view["line_checks"])

    before = len(read_register().entries)
    fin = alice.post(f"/api/drafts/{d}/finalize").json()
    assert fin["status"] == "completed" and fin["excel_status"] == "appended" and fin["pdf_name"].endswith(".pdf")
    assert len(read_register().entries) == before + 1
    again = alice.post(f"/api/drafts/{d}/finalize").json()                       # retry / double click
    assert again["status"] == "completed" and again["excel_status"] == "already_present"
    assert len(read_register().entries) == before + 1

    # user downloads own PDF, sees own history, cannot get the DayBook
    hist = alice.get("/api/invoices").json()
    assert hist["count"] == 1 and hist["items"][0]["status"] == "Generated" and "owner" not in hist["items"][0]
    pdf = alice.get("/api/invoices/PGVN-990/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-disposition"].startswith("attachment")              # Download PDF
    view = alice.get("/api/invoices/PGVN-990/pdf", params={"inline": 1})             # View PDF (preview)
    assert view.status_code == 200 and view.headers["content-disposition"].startswith("inline") and view.content == pdf.content
    assert alice.get("/api/admin/daybook/download").status_code == 403
    assert alice.get("/api/dashboard").json()["stats"]["Generated"] == 1

    # admin downloads the master workbook containing exactly one new row
    x = app_client("admin1").get("/api/admin/daybook/download")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    dbk = app_client("admin1").get("/api/admin/daybook").json()
    assert sum(e["vch_no"] == "AMZ/1407/26-27" for e in dbk["entries"]) == 1


def test_confirm_requires_acknowledgements_and_blocks_errors(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    c = app_client("alice")
    up = upload(c, pdf_bytes, "PGVN-990").json()
    d, body = up["draft_id"], edits_from(up)
    assert c.post(f"/api/drafts/{d}/confirm", json=body).status_code == 422                 # not reviewed
    assert c.post(f"/api/drafts/{d}/finalize").status_code == 409                           # nothing confirmed
    bad = {**body, "billing": {**up["invoice"]["billing"], "pincode": "12"}}
    r = c.post(f"/api/drafts/{d}/confirm", json={**bad, "reviewed": True, "accept_warnings": True})
    assert r.status_code == 422 and r.json()["error"]["kind"] == "Validation errors"
    badrow = {**body, "items": [{**up["items"][0], "net_amount": "abc"}]}
    assert c.post(f"/api/drafts/{d}/validate", json=badrow).status_code == 422


def test_editing_changes_are_reported_and_edit_after_confirm_needs_reconfirm(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    c = app_client("alice")
    up = upload(c, pdf_bytes, "PGVN-990").json()
    body = edits_from(up)
    body["billing"] = {**up["invoice"]["billing"], "name": "Edited Name"}
    body["meta"]["particulars"] = ""                      # blank -> derived from the (edited) customer name
    v = c.post(f"/api/drafts/{up['draft_id']}/validate", json=body).json()
    assert any(ch["field"].endswith("billing.name") and ch["edited"] == "Edited Name" for ch in v["changes"])
    assert v["daybook_entry"]["particulars"].startswith("PGVN-990-EDITED NAME")


def test_upload_errors(app_client, pdf_bytes):
    c = app_client("alice")
    r = c.post("/api/invoices/upload", files={"file": ("PGVN-994_1292822726535202_RETURN_supplier_copy.pdf", b"%PDF-1.4", "application/pdf")})
    assert r.status_code == 422 and "RETURN" in r.json()["error"]["message"]
    r = c.post("/api/invoices/upload", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 422
    name, _ = pdf_bytes("PGVN-990")
    r = c.post("/api/invoices/upload", files={"file": (name, b"not a pdf", "application/pdf")})
    assert r.status_code == 422 and r.json()["error"]["kind"]


def test_already_in_daybook_is_refused_with_standard_message(app_client, pdf_bytes):
    c = app_client("alice")                                    # PGVN-990 is in the untouched test DayBook
    up = upload(c, pdf_bytes, "PGVN-990").json()
    body = edits_from(up)
    n = len(read_register().entries)
    r = c.post(f"/api/drafts/{up['draft_id']}/confirm", json={**body, "reviewed": True, "accept_warnings": True})
    # billed before the app existed (original DayBook) -> always blocked, with the existing Vch No.
    assert r.status_code == 422
    assert ("Duplicate invoice detected. PGVN-990 was already billed as AMZ/1382/26-27 in the original DayBook. "
            "Generation is blocked.") in json.dumps(r.json())
    assert c.post(f"/api/drafts/{up['draft_id']}/finalize").status_code == 409       # nothing confirmed
    assert len(read_register().entries) == n


def test_simultaneous_finalize_requests_add_one_row(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    c = app_client("alice")
    _, _, d = run_to_end(c, pdf_bytes, "PGVN-990")
    n = len(read_register().entries)
    out = []
    ts = [threading.Thread(target=lambda: out.append(app_client("alice").post(f"/api/drafts/{d}/finalize").json()["excel_status"]))
          for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(out) == ["already_present"] * 3 + ["appended"]
    assert len(read_register().entries) == n + 1


def test_precheck_accepts_eligible_and_rejects_others(app_client, pdf_bytes):
    c = app_client("alice")
    name, data = pdf_bytes("PGVN-982")
    r = c.post("/api/invoices/precheck", files={"file": (name, data, "application/pdf")})
    assert r.status_code == 200 and r.json()["filename_info"]["invoice_number"] == "PGVN-982" and r.json()["pages"] >= 1
    r = c.post("/api/invoices/precheck", files={"file": ("PGVN-994_1292822726535202_RETURN_supplier_copy.pdf", data, "application/pdf")})
    assert r.status_code == 422 and r.json()["error"]["kind"] == "Unsupported invoice"
    r = c.post("/api/invoices/precheck", files={"file": (name, b"junk", "application/pdf")})
    assert r.status_code == 422 and r.json()["error"]["kind"] == "Invalid PDF"
    assert not list(config.INPUT_DIR.glob("*")) if config.INPUT_DIR.exists() else True      # nothing stored


def test_original_daybook_duplicate_blocked_in_production_layout(app_client, pdf_bytes, monkeypatch):
    """Production layout: app DayBook starts empty; PGVN-1006 is only in the ORIGINAL DayBook (as AMZ/1398)."""
    monkeypatch.setattr(config, "MASTER_START_EMPTY", True)
    c = app_client("alice")
    up = upload(c, pdf_bytes, "PGVN-1006").json()
    body = edits_from(up)
    msg = "Duplicate invoice detected. PGVN-1006 was already billed as AMZ/1398/26-27 in the original DayBook."
    v = c.post(f"/api/drafts/{up['draft_id']}/validate", json=body).json()          # shown while reviewing
    assert v["errors"] >= 1 and any(msg in i["message"] for i in v["issues"])
    r = c.post(f"/api/drafts/{up['draft_id']}/confirm", json={**body, "reviewed": True, "accept_warnings": True})
    assert r.status_code == 422 and msg in json.dumps(r.json())
    assert c.post(f"/api/drafts/{up['draft_id']}/finalize").status_code == 409
    assert read_register().entries == [] and not list(config.GST_PDF_DIR.glob("*.pdf"))


def test_blocked_duplicate_leaves_no_pending_record_and_cancel_is_clean(app_client, pdf_bytes, monkeypatch):
    """Already billed in the original DayBook: no 'Pending review' record, no ownership claim; Cancel discards the draft."""
    from backend.api import db
    from src.invoice_history import InvoiceHistory
    monkeypatch.setattr(config, "MASTER_START_EMPTY", True)
    c = app_client("alice")
    up = upload(c, pdf_bytes, "PGVN-1006").json()
    assert InvoiceHistory().get("PGVN-1006") is None and db.owner_of("PGVN-1006") is None
    assert c.get("/api/invoices").json()["count"] == 0
    assert c.delete(f"/api/drafts/{up['draft_id']}").status_code == 200
    assert c.post(f"/api/drafts/{up['draft_id']}/validate", json=edits_from(up)).status_code == 404     # draft gone
    assert not list(config.GST_PDF_DIR.glob("*.pdf")) and read_register().entries == []


def test_cancel_removes_pending_record_and_releases_claim_but_never_a_generated_one(app_client, pdf_bytes, free_invoices):
    from backend.api import db
    from src.invoice_history import InvoiceHistory
    free_invoices("PGVN-990", "PGVN-982")
    c = app_client("alice")
    up = upload(c, pdf_bytes, "PGVN-990").json()                    # pending after upload
    assert InvoiceHistory().get("PGVN-990")["status"] == "Pending review" and db.owner_of("PGVN-990") is not None
    assert c.delete(f"/api/drafts/{up['draft_id']}").status_code == 200
    assert InvoiceHistory().get("PGVN-990") is None and db.owner_of("PGVN-990") is None
    assert app_client("bob").post("/api/invoices/precheck", files={"file": (pdf_bytes("PGVN-990")[0], pdf_bytes("PGVN-990")[1], "application/pdf")}).status_code == 200  # free again
    # a generated invoice survives a later cancel / "process another"
    _, _, d = run_to_end(c, pdf_bytes, "PGVN-982")
    assert c.post(f"/api/drafts/{d}/finalize").json()["status"] == "completed"
    assert c.delete(f"/api/drafts/{d}").status_code == 200
    assert InvoiceHistory().get("PGVN-982")["status"] == "Generated" and db.owner_of("PGVN-982") is not None
