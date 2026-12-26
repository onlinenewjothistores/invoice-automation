"""Bulk: Check one by one -> Confirm -> back to the SAME batch, others untouched, nothing posted until the final send.
5 valid invoices (3 real fixtures + 2 derived by renumbering a real one) + 1 duplicate. Isolated temp data only."""
import pymupdf
import pytest

from backend.api import bulk, drafts
from src.excel_generator import read_register
from src.invoice_history import InvoiceHistory
from tests.api.test_bulk_stage2 import view
from tests.api.test_workflow import edits_from
from tests.conftest import real_pdf

REAL = ("PGVN-990", "PGVN-982", "PGVN-1006")
DERIVED = ("PGVN-1101", "PGVN-1102")
ALL = REAL + DERIVED


@pytest.fixture(autouse=True)
def no_thread(monkeypatch):
    monkeypatch.setenv("APP_BULK_WORKER", "0")


def renumbered(new: str) -> tuple[str, bytes]:
    src = real_pdf("PGVN-990")
    d = pymupdf.open(src)
    for pg in d:
        for r in pg.search_for("PGVN-990"):
            pg.add_redact_annot(r, text=new, fontsize=8, fill=(1, 1, 1))
        pg.apply_redactions()
    return src.name.replace("PGVN-990", new), d.tobytes()


def duplicate_of_990() -> tuple[str, bytes]:
    p = real_pdf("PGVN-990")
    d = pymupdf.open(p)
    d.set_metadata({"title": "second copy"})                     # different bytes, same invoice number
    return p.name.replace("129256711950202", "129256711950203"), d.tobytes()


def build_batch(c) -> str:
    files = [(real_pdf(k).name, real_pdf(k).read_bytes()) for k in REAL] + [renumbered(k) for k in DERIVED] + [duplicate_of_990()]
    bid = c.post("/api/bulk/batches").json()["batch_id"]
    for name, data in files:
        r = c.post(f"/api/bulk/batches/{bid}/items", files={"file": (name, data, "application/pdf")})
        assert r.status_code == 201, r.text
    c.post(f"/api/bulk/batches/{bid}/start")
    bulk.drain()
    return bid


def open_and_confirm(c, key):
    """Check -> the normal review (resume) -> Confirm. Returns the draft id."""
    up = c.post(f"/api/invoices/{key}/resume").json()
    r = c.post(f"/api/drafts/{up['draft_id']}/confirm", json={**edits_from(up), "reviewed": True, "accept_warnings": True})
    assert r.status_code == 200, r.text
    return up["draft_id"]


def mark(c, bid, key, draft):
    item = next(i for i in view(c, bid)["items"] if i["invoice_key"] == key)
    return c.post(f"/api/bulk/batches/{bid}/items/{item['item_id']}/checked", json={"draft_id": draft})


def snapshot(c, bid):
    return {i["position"]: (i["invoice_key"], i["process_status"], i["checked"], i["send_status"]) for i in view(c, bid)["items"]}


def test_check_one_by_one_keeps_the_same_batch_and_posts_nothing(app_client, free_invoices):
    free_invoices(*REAL)
    c = app_client("alice")
    bid = build_batch(c)
    b0 = view(c, bid)
    assert [i["process_status"] for i in b0["items"]] == ["review"] * 5 + ["skipped"]      # duplicate is blocked
    keys = [i["invoice_key"] for i in b0["items"][:5]]
    assert sorted(keys) == sorted(ALL)
    before_rows = len(read_register().entries)
    before_hist = {r["key"]: r["status"] for r in InvoiceHistory().records()}

    # invoice 1: Check -> Confirm -> back to the same batch
    d1 = open_and_confirm(c, keys[0])
    assert mark(c, bid, keys[0], d1).status_code == 200
    assert mark(c, bid, keys[0], d1).status_code == 200                    # double-click: harmless, no duplicate action
    snap = snapshot(c, bid)
    assert [snap[p][2] for p in range(1, 7)] == [True, False, False, False, False, False]
    assert len(c.get("/api/bulk/batches").json()["items"]) == 1            # still ONE batch, nothing new created
    assert view(c, bid)["total_files"] == 6 and view(c, bid)["batch_status"] == "queued"     # list intact, not closed

    # invoice 2 opens ITS OWN review and does not touch invoice 1
    d2 = open_and_confirm(c, keys[1])
    assert d2 != d1
    assert mark(c, bid, keys[1], d1).status_code == 409                    # a stale review of ANOTHER invoice cannot be used
    assert mark(c, bid, keys[1], d2).status_code == 200
    drafts._drafts.clear()                                                 # "refresh / restart": memory gone, DB keeps the statuses
    snap = snapshot(c, bid)
    assert [snap[p][2] for p in range(1, 7)] == [True, True, False, False, False, False]

    for k in keys[2:]:
        assert mark(c, bid, k, open_and_confirm(c, k)).status_code == 200
    final = view(c, bid)
    assert [i["checked"] for i in final["items"]] == [True] * 5 + [False]
    dup = final["items"][5]
    assert dup["process_status"] == "skipped" and dup["checked"] is False
    assert c.post(f"/api/bulk/batches/{bid}/items/{dup['item_id']}/checked", json={"draft_id": open_and_confirm(c, keys[0])}).status_code == 409

    # checking posted NOTHING
    assert len(read_register().entries) == before_rows
    assert {r["key"]: r["status"] for r in InvoiceHistory().records()} == before_hist
    assert all(i["send_status"] == "" for i in final["items"])


def test_failed_item_cannot_be_checked_and_failed_save_is_not_checked(app_client, free_invoices, monkeypatch):
    free_invoices(*REAL)
    c = app_client("alice")
    bid = build_batch(c)
    d = open_and_confirm(c, "PGVN-982")
    bad = view(c, bid)["items"][-1]                                        # skipped duplicate
    assert c.post(f"/api/bulk/batches/{bid}/items/{bad['item_id']}/checked", json={"draft_id": d}).status_code == 409
    # a save that fails (unknown draft) is an error and leaves the status unchecked
    assert mark(c, bid, "PGVN-982", "no-such-draft").status_code == 404
    assert next(i for i in view(c, bid)["items"] if i["invoice_key"] == "PGVN-982")["checked"] is False
    # an unconfirmed review cannot be checked
    up = c.post("/api/invoices/PGVN-990/resume").json()
    assert mark(c, bid, "PGVN-990", up["draft_id"]).status_code == 409


def test_final_send_posts_only_checked_in_order_and_never_the_duplicate(app_client, free_invoices):
    free_invoices(*REAL)
    c = app_client("alice")
    bid = build_batch(c)
    keys = [i["invoice_key"] for i in view(c, bid)["items"][:5]]
    for k in keys[:4]:                                                     # the 5th stays unchecked
        assert mark(c, bid, k, open_and_confirm(c, k)).status_code == 200
    before = len(read_register().entries)
    assert c.post(f"/api/bulk/batches/{bid}/send-all").status_code == 202
    b = view(c, bid)
    assert [i["send_status"] for i in b["items"]] == ["added"] * 4 + ["", ""]
    assert len(read_register().entries) == before + 4
    nums = [i["output_no"] for i in b["items"][:4]]
    assert len(set(nums)) == 4 and nums == sorted(nums)                    # sequential, unique
    assert c.post(f"/api/bulk/batches/{bid}/send-all").status_code == 409  # idempotent: nothing left to send
    assert len(read_register().entries) == before + 4
    assert {r["key"]: r["status"] for r in InvoiceHistory().records()}[keys[4]] == "Pending review"


def _batch_of(c, files):
    bid = c.post("/api/bulk/batches").json()["batch_id"]
    for name, data in files:
        assert c.post(f"/api/bulk/batches/{bid}/items", files={"file": (name, data, "application/pdf")}).status_code == 201
    c.post(f"/api/bulk/batches/{bid}/start")
    bulk.drain()
    return bid


def _check_and_send(c, bid):
    for i in view(c, bid)["items"]:
        assert mark(c, bid, i["invoice_key"], open_and_confirm(c, i["invoice_key"])).status_code == 200
    assert c.post(f"/api/bulk/batches/{bid}/send-all").status_code == 202


def _rows(content):
    import io
    import config
    from openpyxl import load_workbook
    from src import excel_generator as xg
    wb = load_workbook(io.BytesIO(content))
    assert wb.sheetnames == [config.REGISTER_SHEET]
    ws = wb[config.REGISTER_SHEET]
    _, first, total = xg._layout(ws)
    rows = [(xg.invoice_key(str(ws.cell(r, 2).value)), ws.cell(r, 4).value, ws.cell(r, 5).value) for r in range(first, total) if ws.cell(r, 2).value]
    return wb, ws, first, total, rows


def test_download_is_batch_only_and_keeps_the_daybook_format(app_client, free_invoices):
    import hashlib
    import config
    from openpyxl import load_workbook
    from src import excel_generator as xg
    free_invoices(*REAL)
    c = app_client("alice")
    pa = [(real_pdf(k).name, real_pdf(k).read_bytes()) for k in REAL]
    pb = [renumbered(k) for k in DERIVED]
    a, b = _batch_of(c, pa), _batch_of(c, pb)
    zero = _batch_of(c, [duplicate_of_990()])                              # nothing postable in this one
    assert c.get(f"/api/bulk/batches/{a}/daybook-export").status_code == 409          # nothing added yet
    _check_and_send(c, a); _check_and_send(c, b)
    master = xg.ensure_master()
    digest = hashlib.sha256(master.read_bytes()).hexdigest()
    hist = {r["key"]: r for r in InvoiceHistory().records()}

    ra, rb = c.get(f"/api/bulk/batches/{a}/daybook-export"), c.get(f"/api/bulk/batches/{b}/daybook-export")
    assert ra.status_code == rb.status_code == 200
    assert f"Batch_DayBook_{a[:16]}.xlsx" in ra.headers["content-disposition"]
    _, wsa, first, total, rows_a = _rows(ra.content)
    _, _, _, _, rows_b = _rows(rb.content)
    assert sorted(k for k, *_ in rows_a) == sorted(REAL) and sorted(k for k, *_ in rows_b) == sorted(DERIVED)   # 3 and 2, no mixing
    assert not {k for k, *_ in rows_a} & {k for k, *_ in rows_b}
    assert wsa.cell(total, 5).value == float(sum(v for *_, v in rows_a))                                # total matches the rows
    assert c.get(f"/api/bulk/batches/{zero}/daybook-export").status_code == 409                          # zero added: no download
    assert c.get(f"/api/bulk/batches/{a}/daybook-export").content and _rows(c.get(f"/api/bulk/batches/{a}/daybook-export").content)[4] == rows_a   # reopen: same
    assert app_client("bob").get(f"/api/bulk/batches/{a}/daybook-export").status_code == 404
    assert app_client("admin1").get(f"/api/bulk/batches/{a}/daybook-export").status_code == 200         # admin may view

    sty = lambda side: getattr(side, "style", None)
    # format preserved: same sheet, headings, widths, styles as the master
    wm = load_workbook(master)[config.REGISTER_SHEET]
    for r in range(1, first):
        assert [wsa.cell(r, k).value for k in range(1, 7)] == [wm.cell(r, k).value for k in range(1, 7)]
    assert {k: v.width for k, v in wsa.column_dimensions.items()} == {k: v.width for k, v in wm.column_dimensions.items()}
    _, mfirst, mtotal = xg._layout(wm)
    for k in range(1, 7):
        for x, y in ((first, mfirst), (total, mtotal)):
            ca, cm = wsa.cell(x, k), wm.cell(y, k)
            assert (ca.number_format, ca.font.name, ca.font.b, ca.font.sz, ca.alignment.horizontal, sty(ca.border.top), sty(ca.border.bottom)) == \
                   (cm.number_format, cm.font.name, cm.font.b, cm.font.sz, cm.alignment.horizontal, sty(cm.border.top), sty(cm.border.bottom))
    # nothing changed by downloading
    assert hashlib.sha256(master.read_bytes()).hexdigest() == digest
    assert {r["key"]: r["status"] for r in InvoiceHistory().records()} == {k: v["status"] for k, v in hist.items()}


def test_batch_is_completed_only_when_nothing_is_left_to_do(app_client, free_invoices):
    free_invoices(*REAL)
    c = app_client("alice")
    bid = build_batch(c)
    def flags():
        b = view(c, bid)
        return b["completed"], b["summary"]
    done, s = flags()
    assert done is False and s["to_check"] == 5 and s["skipped"] == 1 and s["added"] == 0
    keys = [i["invoice_key"] for i in view(c, bid)["items"][:5]]
    for k in keys:
        assert mark(c, bid, k, open_and_confirm(c, k)).status_code == 200
    done, s = flags()
    assert done is False and s["checked"] == 5 and s["to_check"] == 0              # checked but not sent: still open
    c.post(f"/api/bulk/batches/{bid}/send-all")
    done, s = flags()
    assert done is True and s["added"] == 5 and s["skipped"] == 1                  # skipped never blocks completion
    listed = {b["batch_id"]: b for b in c.get("/api/bulk/batches").json()["items"]}
    assert listed[bid]["completed"] is True and listed[bid]["summary"]["added"] == 5


def test_cancel_named_files_go_through_the_same_check_and_send(app_client, free_invoices):
    """CANCEL and SHIPMENT files follow the identical queue -> Check -> Confirm -> Send path."""
    free_invoices(*REAL)
    c = app_client("alice")
    p990, p982 = real_pdf("PGVN-990"), real_pdf("PGVN-982")
    cancel_name = p982.name.replace("_SHIPMENT_", "_CANCEL_")
    bid = c.post("/api/bulk/batches").json()["batch_id"]
    for name, data in ((p990.name, p990.read_bytes()), (cancel_name, p982.read_bytes())):
        r = c.post(f"/api/bulk/batches/{bid}/items", files={"file": (name, data, "application/pdf")})
        assert r.status_code == 201, r.text
    c.post(f"/api/bulk/batches/{bid}/start")
    bulk.drain()
    assert [i["process_status"] for i in view(c, bid)["items"]] == ["review", "review"]
    for k in ("PGVN-990", "PGVN-982"):
        assert mark(c, bid, k, open_and_confirm(c, k)).status_code == 200
    assert c.post(f"/api/bulk/batches/{bid}/send-all").status_code == 202
    b = view(c, bid)
    assert [i["send_status"] for i in b["items"]] == ["added", "added"] and b["completed"] is True


def test_any_prefix_works_IN_PGVN_and_a_future_one(app_client, free_invoices):
    """IN-30 (real), PGVN-990 (real) and a brand-new prefix (derived) all go through Check -> Send; same number under
    two prefixes stays two different invoices."""
    free_invoices("PGVN-990", "IN-30")
    c = app_client("alice")
    p_in, p_pg = real_pdf("IN-30"), real_pdf("PGVN-990")
    src = pymupdf.open(p_pg)
    for pg in src:
        for r in pg.search_for("PGVN-990"):
            pg.add_redact_annot(r, text="XYZ-990", fontsize=8, fill=(1, 1, 1))
        pg.apply_redactions()
    new_name, new_data = p_pg.name.replace("PGVN-990", "XYZ-990"), src.tobytes()          # same number 990, new prefix
    bid = c.post("/api/bulk/batches").json()["batch_id"]
    for name, data in ((p_in.name, p_in.read_bytes()), (p_pg.name, p_pg.read_bytes()), (new_name, new_data)):
        assert c.post(f"/api/bulk/batches/{bid}/items", files={"file": (name, data, "application/pdf")}).status_code == 201
    c.post(f"/api/bulk/batches/{bid}/start")
    bulk.drain()
    items = view(c, bid)["items"]
    assert [(i["invoice_key"], i["process_status"]) for i in items] == [("IN-30", "review"), ("PGVN-990", "review"), ("XYZ-990", "review")], items
    for i in items:
        assert mark(c, bid, i["invoice_key"], open_and_confirm(c, i["invoice_key"])).status_code == 200
    assert c.post(f"/api/bulk/batches/{bid}/send-all").status_code == 202
    b = view(c, bid)
    assert [i["send_status"] for i in b["items"]] == ["added"] * 3 and b["completed"] is True
    assert {xg_key for xg_key, *_ in _rows(c.get(f"/api/bulk/batches/{bid}/daybook-export").content)[4]} == {"IN-30", "PGVN-990", "XYZ-990"}


def test_prefixes_with_digits_CJB1_and_MAA4(app_client, free_invoices):
    free_invoices("PGVN-990")
    c = app_client("alice")
    p = real_pdf("PGVN-990")
    files = []
    for new in ("CJB1-1301", "MAA4-1302"):
        d = pymupdf.open(p)
        for pg in d:
            for r in pg.search_for("PGVN-990"):
                pg.add_redact_annot(r, text=new, fontsize=8, fill=(1, 1, 1))
            pg.apply_redactions()
        files.append((p.name.replace("PGVN-990", new), d.tobytes()))
    bid = c.post("/api/bulk/batches").json()["batch_id"]
    for name, data in files:
        assert c.post(f"/api/bulk/batches/{bid}/items", files={"file": (name, data, "application/pdf")}).status_code == 201
    c.post(f"/api/bulk/batches/{bid}/start")
    bulk.drain()
    items = view(c, bid)["items"]
    assert [(i["invoice_key"], i["process_status"]) for i in items] == [("CJB1-1301", "review"), ("MAA4-1302", "review")], items
    for i in items:
        assert mark(c, bid, i["invoice_key"], open_and_confirm(c, i["invoice_key"])).status_code == 200
    assert c.post(f"/api/bulk/batches/{bid}/send-all").status_code == 202
    b = view(c, bid)
    assert [i["send_status"] for i in b["items"]] == ["added", "added"] and b["completed"] is True
    assert sorted(k for k, *_ in _rows(c.get(f"/api/bulk/batches/{bid}/daybook-export").content)[4]) == ["CJB1-1301", "MAA4-1302"]
