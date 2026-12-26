import json

import config
from backend.api import db
from tests.api.test_workflow import run_to_end, upload


def test_users_only_see_their_own_invoices(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990", "PGVN-982")
    alice, bob, admin = app_client("alice"), app_client("bob"), app_client("admin1")
    up_a, _, d_a = run_to_end(alice, pdf_bytes, "PGVN-990")
    assert alice.post(f"/api/drafts/{d_a}/finalize").json()["status"] == "completed"
    _, _, d_b = run_to_end(bob, pdf_bytes, "PGVN-982")
    assert bob.post(f"/api/drafts/{d_b}/finalize").json()["status"] == "completed"

    assert [i["amazon_invoice_no"] for i in alice.get("/api/invoices").json()["items"]] == ["PGVN-990"]
    assert [i["amazon_invoice_no"] for i in bob.get("/api/invoices").json()["items"]] == ["PGVN-982"]
    # other user's invoice: 404 for detail, pdf, source pdf (indistinguishable from missing)
    for suffix in ("", "/pdf", "/source-pdf"):
        assert bob.get(f"/api/invoices/PGVN-990{suffix}").status_code == 404
        assert alice.get(f"/api/invoices/PGVN-982{suffix}").status_code == 404
    assert alice.get("/api/invoices/PGVN-990/pdf").status_code == 200
    assert alice.get("/api/invoices?q=PGVN-982").json()["count"] == 0
    # drafts are private too
    assert bob.post(f"/api/drafts/{d_a}/finalize").status_code == 404
    assert bob.get(f"/api/drafts/{d_a}/source-pdf").status_code == 404
    # re-uploading someone else's invoice is refused
    assert upload(bob, pdf_bytes, "PGVN-990").status_code == 409
    # admin sees everything with the owner shown
    items = {i["amazon_invoice_no"]: i for i in admin.get("/api/invoices").json()["items"]}
    assert items["PGVN-990"]["owner"] == "alice" and items["PGVN-982"]["owner"] == "bob"
    assert admin.get("/api/invoices/PGVN-982/pdf").status_code == 200
    assert admin.get("/api/dashboard").json()["stats"]["Generated"] == 2
    assert alice.get("/api/dashboard").json()["stats"]["Generated"] == 1


def test_historical_invoices_without_ownership_are_admin_only(app_client):
    hist = {"PGVN-900": {"key": "x", "amazon_invoice_no": "PGVN-900", "status": "Generated", "customer": "Old Customer",
                         "amount": "100.00", "output_invoice_no": "AMZ/1300/26-27", "updated_at": "2026-12-01T00:00:00"}}
    config.HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.HISTORY_PATH.write_text(json.dumps(hist), encoding="utf-8")
    alice, admin = app_client("alice"), app_client("admin1")
    assert alice.get("/api/invoices").json()["count"] == 0
    assert alice.get("/api/invoices/PGVN-900").status_code == 404
    assert alice.get("/api/dashboard").json()["stats"]["total"] == 0
    row = admin.get("/api/invoices").json()["items"][0]
    assert row["amazon_invoice_no"] == "PGVN-900" and row["owner"] is None
    assert admin.get("/api/admin/stats").json()["unassigned_historical"] == 1
    assert db.owner_of("PGVN-900") is None                         # never auto-assigned


def test_admin_upload_is_owned_by_admin_and_hidden_from_users(app_client, pdf_bytes, free_invoices):
    free_invoices("PGVN-990")
    admin = app_client("admin1")
    run_to_end(admin, pdf_bytes, "PGVN-990")
    assert app_client("alice").get("/api/invoices").json()["count"] == 0
    assert admin.get("/api/invoices").json()["items"][0]["owner"] == "admin1"
