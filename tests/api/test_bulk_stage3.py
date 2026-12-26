"""Bulk STAGE 3 – confidence score, one-by-one check (Confirm), and ONE 'Send all checked to the DayBook'.
Isolated temp data only. Generation uses the same single-invoice Generate step; numbers are given in queue order."""
import pytest

from backend.api import bulk
from src.excel_generator import read_register
from src.invoice_history import InvoiceHistory
from tests.api.test_bulk_stage2 import add_real, batch_with, view
from tests.api.test_workflow import edits_from

KEYS = ("PGVN-990", "PGVN-982", "PGVN-1006")


@pytest.fixture(autouse=True)
def no_thread(monkeypatch):
    monkeypatch.setenv("APP_BULK_WORKER", "0")


def check(c, bid, key):
    """The person's review in the normal screen: Review link (= resume) -> Confirm -> 'checked' in the queue."""
    up = c.post(f"/api/invoices/{key}/resume").json()
    d = up["draft_id"]
    r = c.post(f"/api/drafts/{d}/confirm", json={**edits_from(up), "reviewed": True, "accept_warnings": True})
    assert r.status_code == 200, r.text
    item = next(i for i in view(c, bid)["items"] if i["invoice_key"] == key)
    return c.post(f"/api/bulk/batches/{bid}/items/{item['item_id']}/checked", json={"draft_id": d})


def read_all(c, bid):
    c.post(f"/api/bulk/batches/{bid}/start")
    bulk.drain()


def test_confidence_score_is_set_for_each_read_invoice(app_client, free_invoices):
    free_invoices(*KEYS)
    c = app_client("alice")
    bid = batch_with(c, "PGVN-990", "PGVN-982")
    read_all(c, bid)
    for it in view(c, bid)["items"]:
        assert it["process_status"] == "review"
        assert isinstance(it["confidence"], int) and 0 <= it["confidence"] <= 100
        assert it["confidence_level"] in ("high", "medium", "low") and it["message"].startswith(f"Confidence {it['confidence']}%")
        assert it["checked"] is False


def test_send_all_adds_only_checked_invoices_in_queue_order(app_client, free_invoices):
    free_invoices(*KEYS)
    c = app_client("alice")
    bid = batch_with(c, "PGVN-990", "PGVN-982", "PGVN-1006")
    ids = [i["item_id"] for i in view(c, bid)["items"]]
    c.put(f"/api/bulk/batches/{bid}/order", json={"item_ids": [ids[1], ids[2], ids[0]]})     # 982, 1006, 990
    read_all(c, bid)
    before = len(read_register().entries)

    # nothing checked yet -> nothing to send
    assert c.post(f"/api/bulk/batches/{bid}/send-all").status_code == 409
    # the person checks 990 and 982 one by one (1006 stays unchecked)
    assert check(c, bid, "PGVN-990").status_code == 200
    assert check(c, bid, "PGVN-982").status_code == 200
    assert len(read_register().entries) == before                          # checking writes nothing

    pv = c.get(f"/api/bulk/batches/{bid}/send-preview").json()
    assert pv["count"] == 2 and pv["not_checked"] == 1
    assert [i["invoice_key"] for i in pv["items"]] == ["PGVN-982", "PGVN-990"]            # queue order
    assert [i["voucher"] for i in pv["items"]] == ["AMZ/1407", "AMZ/1408"]
    assert all(i["customer"] for i in pv["items"])                          # customer names in the summary

    r = c.post(f"/api/bulk/batches/{bid}/send-all")
    assert r.status_code == 202, r.text
    b = view(c, bid)
    by_key = {i["invoice_key"]: i for i in b["items"]}
    assert by_key["PGVN-982"]["send_status"] == "added" and by_key["PGVN-982"]["output_no"] == "AMZ/1407/26-27"
    assert by_key["PGVN-990"]["send_status"] == "added" and by_key["PGVN-990"]["output_no"] == "AMZ/1408/26-27"
    assert by_key["PGVN-1006"]["send_status"] == ""                       # unchecked: never sent
    assert b["send_state"] == "done"
    assert len(read_register().entries) == before + 2                      # exactly the two DayBook rows
    recs = {r["key"]: r for r in InvoiceHistory().records()}
    assert recs["PGVN-982"]["status"] == "Generated" and recs["PGVN-1006"]["status"] == "Pending review"
    assert c.post(f"/api/bulk/batches/{bid}/send-all").status_code == 409  # nothing left to send


def test_check_requires_a_confirmed_review_and_the_right_invoice(app_client, free_invoices):
    free_invoices(*KEYS)
    c = app_client("alice")
    bid = batch_with(c, "PGVN-990", "PGVN-982")
    read_all(c, bid)
    items = {i["invoice_key"]: i for i in view(c, bid)["items"]}
    up = c.post("/api/invoices/PGVN-990/resume").json()                    # opened but NOT confirmed
    url = lambda k: f"/api/bulk/batches/{bid}/items/{items[k]['item_id']}/checked"
    assert c.post(url("PGVN-990"), json={"draft_id": up["draft_id"]}).status_code == 409
    c.post(f"/api/drafts/{up['draft_id']}/confirm", json={**edits_from(up), "reviewed": True, "accept_warnings": True})
    assert c.post(url("PGVN-982"), json={"draft_id": up["draft_id"]}).status_code == 409   # wrong invoice
    assert c.post(url("PGVN-990"), json={"draft_id": "nope"}).status_code == 404
    assert app_client("bob").post(url("PGVN-990"), json={"draft_id": up["draft_id"]}).status_code == 404


def test_one_failure_does_not_stop_send_and_it_can_be_retried(app_client, free_invoices, monkeypatch):
    free_invoices(*KEYS)
    c = app_client("alice")
    bid = batch_with(c, "PGVN-990", "PGVN-982")
    read_all(c, bid)
    check(c, bid, "PGVN-990"); check(c, bid, "PGVN-982")
    from backend.api import invoices
    real = invoices.finalize_draft

    def flaky(user, d):
        if d.result.invoice.invoice_number == "PGVN-990":
            raise invoices.HTTPException(422, {"message": "disk full"})
        return real(user, d)
    monkeypatch.setattr(invoices, "finalize_draft", flaky)
    c.post(f"/api/bulk/batches/{bid}/send-all")
    st = {i["invoice_key"]: (i["send_status"], i["send_message"]) for i in view(c, bid)["items"]}
    assert st["PGVN-990"] == ("failed", "disk full") and st["PGVN-982"][0] == "added"
    monkeypatch.setattr(invoices, "finalize_draft", real)
    before = len(read_register().entries)
    assert c.post(f"/api/bulk/batches/{bid}/send-all").status_code == 202      # sends only the failed one again
    assert {i["invoice_key"]: i["send_status"] for i in view(c, bid)["items"]} == {"PGVN-990": "added", "PGVN-982": "added"}
    assert len(read_register().entries) == before + 1


def test_checked_survives_server_restart_and_draft_expiry(app_client, free_invoices):
    free_invoices(*KEYS)
    c = app_client("alice")
    bid = batch_with(c, "PGVN-990")
    read_all(c, bid)
    check(c, bid, "PGVN-990")
    from backend.api import drafts
    drafts._drafts.clear()                                                  # restart / 2-hour expiry: memory is gone
    assert view(c, bid)["items"][0]["checked"] is True
    assert c.post(f"/api/bulk/batches/{bid}/send-all").status_code == 202
    assert view(c, bid)["items"][0]["send_status"] == "added"
