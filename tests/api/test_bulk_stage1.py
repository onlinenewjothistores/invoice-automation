"""Bulk upload STAGE 1 – persistent queue only. Isolated temp database + temp folders (tests/api/conftest.py
sets APP_INSTANCE_DIR to a temp dir; tests/conftest.py isolates every output path)."""
import hashlib
import threading
from pathlib import Path

import pytest

import config
from backend.api import bulk, db, settings
from src.excel_generator import read_register
from src.invoice_history import InvoiceHistory
from tests.conftest import real_pdf

class SimulatedFailure(Exception):
    pass


_BASE = []


def base_pdf() -> bytes:
    """A real supplier-copy PDF (loaded on first use, so a missing sample skips the test instead of breaking collection)."""
    if not _BASE:
        _BASE.append(real_pdf("PGVN-990").read_bytes())
    return _BASE[0]


def pdf(i: int, name: str | None = None, data: bytes | None = None):
    """A valid, DIFFERENT Amazon supplier-copy PDF per i (bytes after %%EOF keep it a valid PDF)."""
    name = name or f"PGVN-{2000 + i}_{129000000000000 + i}_SHIPMENT_supplier_copy.PDF"
    return name, data if data is not None else base_pdf() + f"\n% test copy {i}\n".encode()


def add(c, bid, i=0, name=None, data=None):
    n, d = pdf(i, name, data)
    return c.post(f"/api/bulk/batches/{bid}/items", files={"file": (n, d, "application/pdf")})


def new_batch(c):
    r = c.post("/api/bulk/batches")
    assert r.status_code == 201, r.text
    return r.json()["batch_id"]


def order(c, bid):
    return [i["item_id"] for i in c.get(f"/api/bulk/batches/{bid}").json()["items"]]


def files_in(bid):
    d = bulk.bulk_root() / bid
    return sorted(d.iterdir()) if d.exists() else []


# ---------------------------------------------------------------- basics
def test_create_batch_and_add_one_pdf(app_client):
    c = app_client("alice")
    bid = new_batch(c)
    b = c.get(f"/api/bulk/batches/{bid}").json()
    assert b["batch_status"] == "draft" and b["total_files"] == 0 and b["items"] == [] and b["max_files"] == 50
    r = add(c, bid, 1)
    assert r.status_code == 201, r.text
    it = r.json()
    n, d = pdf(1)
    assert it["position"] == 1 and it["filename"] == n and it["invoice_number"] == "PGVN-2001"
    assert it["size"] == len(d) and it["sha256"] == hashlib.sha256(d).hexdigest() and it["status"] == "uploaded"
    b = c.get(f"/api/bulk/batches/{bid}").json()
    assert b["batch_status"] == "ready" and b["total_files"] == 1
    stored = files_in(bid)
    assert len(stored) == 1 and stored[0].read_bytes() == d
    assert stored[0].resolve().parent == (settings.instance_dir() / "bulk" / bid).resolve()   # own folder
    assert not any(Path(config.INPUT_DIR).glob("*")) if Path(config.INPUT_DIR).exists() else True   # not single-upload storage


def test_fifty_files_then_the_51st_is_refused(app_client):
    c = app_client("alice")
    bid = new_batch(c)
    for i in range(50):
        r = add(c, bid, i)
        assert r.status_code == 201, (i, r.text)
    r = add(c, bid, 50)
    assert r.status_code == 409 and r.json()["error"]["kind"] == "Batch full"
    b = c.get(f"/api/bulk/batches/{bid}").json()
    assert b["total_files"] == 50 and [i["position"] for i in b["items"]] == list(range(1, 51))
    assert [i["filename"] for i in b["items"]] == [pdf(i)[0] for i in range(50)]   # upload order kept
    assert len(files_in(bid)) == 50                                                 # refused file not stored


@pytest.mark.parametrize("name,data,kind,text", [
    ("PGVN-2001_129000000000001_SHIPMENT_supplier_copy.PDF", b"", "Invalid PDF", "empty"),
    ("PGVN-2001_129000000000001_SHIPMENT_supplier_copy.PDF", b"hello, not a pdf", "Invalid PDF", "%PDF"),
    ("PGVN-2001_129000000000001_SHIPMENT_supplier_copy.PDF", b"%PDF-1.4\n garbage", "Invalid PDF", "could not be opened"),
    ("PGVN-2001_129000000000001_SHIPMENT_supplier_copy.txt", None, "Invalid filename", "Unsupported filename"),
    ("invoice.pdf", None, "Invalid filename", "Unsupported filename"),
    ("PGVN-2001_129000000000001_RETURN_supplier_copy.PDF", None, "Unsupported invoice", "RETURN"),
])
def test_invalid_files_are_refused_with_the_reason_and_nothing_is_stored(app_client, name, data, kind, text):
    c = app_client("alice")
    bid = new_batch(c)
    r = add(c, bid, 1, name=name, data=data if data is not None else pdf(1)[1])
    assert r.status_code == 422, r.text
    assert r.json()["error"]["kind"] == kind and text in r.json()["error"]["message"]
    assert files_in(bid) == [] and c.get(f"/api/bulk/batches/{bid}").json()["total_files"] == 0


def test_oversized_file_is_refused(app_client, monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 1)
    c = app_client("alice")
    bid = new_batch(c)
    r = add(c, bid, 1, data=base_pdf() + b"\n%" + b"0" * (1024 * 1024 + 10) + b"\n")
    assert r.status_code == 413 and r.json()["error"]["kind"] == "File too large"
    assert files_in(bid) == []


def test_path_traversal_name_is_sanitised(app_client):
    c = app_client("alice")
    bid = new_batch(c)
    n, d = pdf(1)
    r = add(c, bid, 1, name="..\\..\\..\\" + n)
    assert r.status_code == 201 and r.json()["filename"] == n
    (f,) = files_in(bid)
    assert f.resolve().parent == (bulk.bulk_root() / bid).resolve()


# ---------------------------------------------------------------- duplicates
def test_same_filename_different_content_keeps_both(app_client):
    c = app_client("alice")
    bid = new_batch(c)
    n = pdf(1)[0]
    a, b = add(c, bid, 1, name=n, data=base_pdf() + b"\n% A\n"), add(c, bid, 1, name=n, data=base_pdf() + b"\n% B\n")
    assert a.status_code == b.status_code == 201
    stored = files_in(bid)
    assert len(stored) == 2 and {p.read_bytes() for p in stored} == {base_pdf() + b"\n% A\n", base_pdf() + b"\n% B\n"}


def test_exact_duplicate_file_is_identified_not_silently_dropped(app_client):
    c = app_client("alice")
    bid = new_batch(c)
    first = add(c, bid, 1).json()
    r = add(c, bid, 1, name="PGVN-2999_129000000009999_SHIPMENT_supplier_copy.PDF", data=pdf(1)[1])   # same bytes
    assert r.status_code == 409
    e = r.json()["error"]
    assert e["kind"] == "Duplicate file" and e["duplicate_of"] == first["item_id"] and "position 1" in e["message"]
    assert len(files_in(bid)) == 1 and c.get(f"/api/bulk/batches/{bid}").json()["total_files"] == 1
    # after removing it, the same file may be added again
    c.delete(f"/api/bulk/batches/{bid}/items/{first['item_id']}")
    assert add(c, bid, 1).status_code == 201


# ---------------------------------------------------------------- remove / reorder / lock
def test_remove_item_closes_the_gap_and_keeps_the_file(app_client):
    c = app_client("alice")
    bid = new_batch(c)
    ids = [add(c, bid, i).json()["item_id"] for i in range(4)]
    r = c.delete(f"/api/bulk/batches/{bid}/items/{ids[1]}")
    assert r.status_code == 200
    b = r.json()
    assert [i["item_id"] for i in b["items"]] == [ids[0], ids[2], ids[3]]
    assert [i["position"] for i in b["items"]] == [1, 2, 3] and b["total_files"] == 3
    assert [i["item_id"] for i in b["removed_items"]] == [ids[1]] and b["removed_items"][0]["position"] is None
    assert len(files_in(bid)) == 4                                          # nothing deleted from disk
    assert c.delete(f"/api/bulk/batches/{bid}/items/{ids[1]}").status_code == 404     # already removed
    for i in (0, 2, 3):
        c.delete(f"/api/bulk/batches/{bid}/items/{ids[i]}")
    assert c.get(f"/api/bulk/batches/{bid}").json()["batch_status"] == "draft"


def test_reorder_and_order_survives_a_reload(app_client):
    c = app_client("alice")
    bid = new_batch(c)
    ids = [add(c, bid, i).json()["item_id"] for i in range(5)]
    new = [ids[4], ids[0], ids[3], ids[1], ids[2]]
    r = c.put(f"/api/bulk/batches/{bid}/order", json={"item_ids": new})
    assert r.status_code == 200 and [i["item_id"] for i in r.json()["items"]] == new
    for bad in ([ids[0]], new + [ids[0]], new[:-1] + [99999], [ids[0]] * 5):
        x = c.put(f"/api/bulk/batches/{bid}/order", json={"item_ids": bad})
        assert x.status_code == 422 and x.json()["error"]["kind"] == "Invalid order"
    # "server restart": a brand-new app + client on the same database
    c2 = app_client("alice")
    assert order(c2, bid) == new
    with db.conn() as raw:
        assert [r[0] for r in raw.execute("SELECT item_id FROM bulk_items WHERE batch_id=? AND item_status='uploaded' "
                                          "ORDER BY queue_position", (bid,))] == new


def test_queued_batch_is_locked(app_client):
    c = app_client("alice")
    bid = new_batch(c)
    assert c.post(f"/api/bulk/batches/{bid}/queue").status_code == 409              # empty batch cannot queue
    ids = [add(c, bid, i).json()["item_id"] for i in range(3)]
    q = c.post(f"/api/bulk/batches/{bid}/queue")
    assert q.status_code == 200 and q.json()["batch_status"] == "queued" and q.json()["editable"] is False
    assert q.json()["started_at"] is None and q.json()["completed_at"] is None       # Stage 1: nothing processed
    for r in (add(c, bid, 9), c.delete(f"/api/bulk/batches/{bid}/items/{ids[0]}"),
              c.put(f"/api/bulk/batches/{bid}/order", json={"item_ids": ids[::-1]}),
              c.post(f"/api/bulk/batches/{bid}/queue"), c.delete(f"/api/bulk/batches/{bid}")):
        assert r.status_code == 409 and r.json()["error"]["kind"] == "Batch locked", r.text
    assert order(c, bid) == ids and len(files_in(bid)) == 3


def test_delete_only_an_empty_unstarted_batch(app_client):
    c = app_client("alice")
    bid = new_batch(c)
    it = add(c, bid, 1).json()
    r = c.delete(f"/api/bulk/batches/{bid}")
    assert r.status_code == 409 and r.json()["error"]["kind"] == "Batch not empty"
    c.delete(f"/api/bulk/batches/{bid}/items/{it['item_id']}")
    assert c.delete(f"/api/bulk/batches/{bid}").status_code == 200
    assert c.get(f"/api/bulk/batches/{bid}").status_code == 404
    assert len(files_in(bid)) == 1                                         # stored file is never deleted


# ---------------------------------------------------------------- security
def test_other_users_cannot_see_or_change_a_batch(app_client):
    alice, bob = app_client("alice"), app_client("bob")
    bid = new_batch(alice)
    it = add(alice, bid, 1).json()
    for r in (bob.get(f"/api/bulk/batches/{bid}"), add(bob, bid, 2),
              bob.delete(f"/api/bulk/batches/{bid}/items/{it['item_id']}"),
              bob.put(f"/api/bulk/batches/{bid}/order", json={"item_ids": [it["item_id"]]}),
              bob.post(f"/api/bulk/batches/{bid}/queue"), bob.delete(f"/api/bulk/batches/{bid}")):
        assert r.status_code == 404, r.text                                 # same as a missing batch
    assert bob.get("/api/bulk/batches").json()["count"] == 0
    assert bob.get("/api/bulk/batches", params={"all": True}).json()["count"] == 0     # ?all is admin-only
    assert alice.get(f"/api/bulk/batches/{bid}").json()["total_files"] == 1


def test_admin_can_inspect_all_batches_but_not_change_them(app_client):
    alice, bob, admin = app_client("alice"), app_client("bob"), app_client("admin1")
    a, b = new_batch(alice), new_batch(bob)
    add(alice, a, 1)
    allb = admin.get("/api/bulk/batches", params={"all": True}).json()
    assert {x["batch_id"] for x in allb["items"]} >= {a, b}
    assert {x["owner"] for x in allb["items"] if x["batch_id"] in (a, b)} == {"alice", "bob"}
    assert admin.get("/api/bulk/batches").json()["count"] == 0                  # own list by default
    d = admin.get(f"/api/bulk/batches/{a}")
    assert d.status_code == 200 and d.json()["owner"] == "alice" and len(d.json()["items"]) == 1
    assert add(admin, a, 2).status_code == 404 and admin.post(f"/api/bulk/batches/{a}/queue").status_code == 404


def test_every_endpoint_requires_login(app_client):
    anon, alice = app_client(), app_client("alice")
    bid = new_batch(alice)
    for r in (anon.post("/api/bulk/batches"), anon.get("/api/bulk/batches"), anon.get(f"/api/bulk/batches/{bid}"),
              add(anon, bid, 1), anon.delete(f"/api/bulk/batches/{bid}/items/1"),
              anon.put(f"/api/bulk/batches/{bid}/order", json={"item_ids": []}),
              anon.post(f"/api/bulk/batches/{bid}/queue"), anon.delete(f"/api/bulk/batches/{bid}")):
        assert r.status_code == 401, r.text


# ---------------------------------------------------------------- concurrency / rollback
def test_concurrent_uploads_never_exceed_50_and_store_every_file_safely(app_client):
    alice = app_client("alice")
    bid = new_batch(alice)
    for i in range(45):
        assert add(alice, bid, i).status_code == 201
    clients = [app_client("alice") for _ in range(10)]
    codes, go = [None] * 10, threading.Barrier(10)

    def up(k):
        go.wait()
        codes[k] = add(clients[k], bid, 100 + k).status_code
    ts = [threading.Thread(target=up, args=(k,)) for k in range(10)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert codes.count(201) == 5 and codes.count(409) == 5, codes
    b = alice.get(f"/api/bulk/batches/{bid}").json()
    assert b["total_files"] == 50 and [i["position"] for i in b["items"]] == list(range(1, 51))
    stored = files_in(bid)
    assert len(stored) == 50                                                # refused ones left no file
    by_hash = {hashlib.sha256(p.read_bytes()).hexdigest() for p in stored}
    assert by_hash == {i["sha256"] for i in b["items"]}


def test_failed_database_write_rolls_back_and_removes_the_new_file(app_client, monkeypatch):
    c = app_client("alice")
    bid = new_batch(c)
    add(c, bid, 1)
    real_touch = bulk._touch

    def boom(conn, batch_id):
        real_touch(conn, batch_id)
        raise SimulatedFailure("simulated failure mid-transaction")
    monkeypatch.setattr(bulk, "_touch", boom)
    with pytest.raises(SimulatedFailure):
        add(c, bid, 2)
    monkeypatch.setattr(bulk, "_touch", real_touch)
    b = c.get(f"/api/bulk/batches/{bid}").json()
    assert b["total_files"] == 1 and len(b["items"]) == 1 and len(files_in(bid)) == 1     # nothing half-done
    with db.conn() as raw:
        assert raw.execute("SELECT COUNT(*) FROM bulk_items WHERE batch_id=?", (bid,)).fetchone()[0] == 1


# ---------------------------------------------------------------- separation from the single workflow
def test_stage1_never_touches_invoices_history_or_daybook(app_client, pdf_bytes):
    c = app_client("alice")
    before = len(read_register().entries)
    bid = new_batch(c)
    name, data = pdf_bytes("PGVN-990")
    assert c.post(f"/api/bulk/batches/{bid}/items", files={"file": (name, data, "application/pdf")}).status_code == 201
    c.post(f"/api/bulk/batches/{bid}/queue")
    assert InvoiceHistory().records() == []                                 # no history record
    assert db.owner_of("PGVN-990") is None                                  # no invoice claimed
    assert len(read_register().entries) == before                           # DayBook untouched
    assert not (Path(config.INPUT_DIR).exists() and any(Path(config.INPUT_DIR).iterdir()))   # single storage untouched
    assert c.get("/api/invoices").json()["count"] == 0
    # the single upload still works normally alongside
    r = c.post("/api/invoices/upload", files={"file": (name, data, "application/pdf")})
    assert r.status_code == 200 and r.json()["invoice"]["invoice_number"] == "PGVN-990"
