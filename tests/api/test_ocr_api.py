"""OCR fallback through the API: admin switch (off by default), background job with progress, job ownership,
and the manual-verification gates (an OCR result is never confirmed or generated unverified)."""
import time

import config
from backend.api import drafts
from src import ocr_fallback
from src.excel_generator import read_register
from tests.api.conftest import PW
from tests.conftest import real_pdf
from tests.ocr_helpers import needs_tesseract, scan

NAME = "PGVN-990_129256711950202_SHIPMENT_supplier_copy.pdf"


def scanned():
    return scan(real_pdf("PGVN-990").read_bytes())


def post_scan(c):
    return c.post("/api/invoices/upload", files={"file": (NAME, scanned(), "application/pdf")})


def wait_job(c, job_id, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        j = c.get(f"/api/invoices/upload-jobs/{job_id}").json()
        if j["state"] in ("done", "failed"):
            return j
        time.sleep(0.3)
    raise AssertionError("OCR job did not finish")


# ---------------------------------------------------------------- admin switch
def test_ocr_switch_is_off_by_default_and_admin_only(app_client):
    admin, alice = app_client("admin1"), app_client("alice")
    v = admin.get("/api/admin/ocr").json()
    assert v["enabled"] is False and v["source"] == "default (off)"
    assert alice.get("/api/admin/ocr").status_code == 403
    assert alice.put("/api/admin/ocr", json={"enabled": True, "password": PW}).status_code == 403
    assert alice.get("/api/ocr/status").json()["enabled"] is False


def test_turning_ocr_on_needs_the_password_and_is_audited(app_client):
    admin = app_client("admin1")
    assert admin.put("/api/admin/ocr", json={"enabled": True}).status_code == 403
    assert admin.put("/api/admin/ocr", json={"enabled": True, "password": "wrong"}).status_code == 403
    r = admin.put("/api/admin/ocr", json={"enabled": True, "password": PW})
    if not ocr_fallback.status()["available"]:
        assert r.status_code == 422                       # cannot be switched on without Tesseract
        return
    assert r.status_code == 200 and r.json()["enabled"] is True and r.json()["updated_by"] == "admin1"
    off = admin.put("/api/admin/ocr", json={"enabled": False})       # turning off needs no password
    assert off.status_code == 200 and off.json()["enabled"] is False and off.json()["source"] == "admin setting"
    actions = [a["action"] for a in admin.get("/api/admin/audit").json()["items"]]
    assert "ocr_enabled" in actions and "ocr_disabled" in actions and "ocr_password_failed" in actions


# ---------------------------------------------------------------- OCR off: behaviour unchanged, clear message
def test_scanned_upload_with_ocr_off_is_refused_clearly(app_client):
    alice = app_client("alice")
    pre = alice.post("/api/invoices/precheck", files={"file": (NAME, scanned(), "application/pdf")}).json()
    assert pre["ocr"]["needed"] and pre["ocr"]["enabled"] is False and pre["ocr"]["pages"] == [1]
    r = post_scan(alice)
    assert r.status_code == 422 and "OCR is turned off" in r.json()["error"]["message"]


def test_digital_upload_is_unchanged_when_ocr_is_on(app_client, pdf_bytes, monkeypatch):
    monkeypatch.setattr(config, "OCR_ENABLED", True)
    alice = app_client("alice")
    name, data = pdf_bytes("PGVN-990")
    r = alice.post("/api/invoices/upload", files={"file": (name, data, "application/pdf")})
    assert r.status_code == 200 and r.json()["ocr"] is None            # synchronous, no OCR


# ---------------------------------------------------------------- OCR on: job, ownership, verification gates
@needs_tesseract
def test_scanned_invoice_full_flow_requires_manual_verification(app_client, free_invoices, monkeypatch):
    free_invoices("PGVN-990")
    monkeypatch.setattr(config, "OCR_ENABLED", True)       # same as APP_OCR_ENABLED=1
    alice, bob = app_client("alice"), app_client("bob")

    start = post_scan(alice)
    assert start.status_code == 202 and start.json()["total"] == 1
    job_id = start.json()["job_id"]
    assert bob.get(f"/api/invoices/upload-jobs/{job_id}").status_code == 404          # not bob's job
    job = wait_job(alice, job_id)
    assert job["state"] == "done", job
    up = job["result"]
    o = up["ocr"]
    assert o["used"] and o["pages"] == [1] and o["mean_confidence"] > 0
    financial = [f["field"] for f in o["fields"] if f["financial"]]
    must = [f["field"] for f in o["fields"] if f["financial"] or f["uncertain"]]
    assert "source_grand_total" in financial and "items[1].net_amount" in financial

    d = up["draft_id"]
    m = up["meta_defaults"]
    body = {"items": up["items"], "meta": {"serial": m["serial"], "invoice_date": m["invoice_date"], "particulars": m["particulars"]},
            "reviewed": True, "accept_warnings": True, "regenerate": True}
    assert alice.post(f"/api/drafts/{d}/validate", json=body).json()["ocr"]["used"]

    # 1. no OCR verification at all -> refused
    r = alice.post(f"/api/drafts/{d}/confirm", json=body)
    assert r.status_code == 422 and r.json()["error"]["kind"] == "OCR not verified"
    # 2. master tick but one highlighted field not ticked -> refused, and it says which
    r = alice.post(f"/api/drafts/{d}/confirm", json={**body, "ocr_verified": True, "ocr_checked_fields": must[1:]})
    assert r.status_code == 422 and r.json()["error"]["missing"] == must[:1]
    # 3. every field ticked but no master tick -> refused
    assert alice.post(f"/api/drafts/{d}/confirm", json={**body, "ocr_checked_fields": must}).status_code == 422
    # nothing was generated by the refused attempts
    assert alice.post(f"/api/drafts/{d}/finalize").status_code == 409

    # 4. fully verified -> confirmed and generated into the ISOLATED test DayBook
    r = alice.post(f"/api/drafts/{d}/confirm", json={**body, "ocr_verified": True, "ocr_checked_fields": must})
    assert r.status_code == 200, r.text
    before = len(read_register().entries)
    fin = alice.post(f"/api/drafts/{d}/finalize").json()
    assert fin["status"] == "completed" and len(read_register().entries) == before + 1
    audit = [(a["action"], a["detail"]) for a in app_client("admin1").get("/api/admin/audit").json()["items"]]
    assert ("upload", "PGVN-990 (OCR)") in audit and any(a == "confirm" and "OCR values checked" in x for a, x in audit)


@needs_tesseract
def test_finalize_refuses_an_unverified_ocr_draft_even_if_confirmed_state_is_tampered(app_client, free_invoices, monkeypatch):
    free_invoices("PGVN-990")
    monkeypatch.setattr(config, "OCR_ENABLED", True)
    alice = app_client("alice")
    job = wait_job(alice, post_scan(alice).json()["job_id"])
    d = drafts.get(job["result"]["draft_id"], 2)
    from backend.api.drafts import EditsIn, apply_edits
    inv, meta = apply_edits(d, EditsIn())
    d.confirmed_invoice, d.confirmed_meta, d.confirmed_sig = inv, meta, "x"     # bypassing the confirm endpoint
    r = alice.post(f"/api/drafts/{d.id}/finalize")
    assert r.status_code == 409 and "not been verified" in r.json()["error"]["message"]
