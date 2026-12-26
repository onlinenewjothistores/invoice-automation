"""Stage 0 safety: unique original-PDF storage, the shared record lock and atomic JSON writes.
All paths are isolated (tests/conftest.py isolated_outputs); nothing real is touched."""
import json
import os
import threading

import pytest

import config
from src import safe_io
from src.invoice_history import InvoiceHistory
from src.invoice_processor import process_upload
from src.invoice_register import InvoiceRegister
from src.upload_handler import save_upload
from tests.conftest import real_pdf


def _pdf(key="PGVN-990", extra=b""):
    p = real_pdf(key)
    return p.name, p.read_bytes() + extra          # bytes after %%EOF: still a valid PDF, different content


# ---------------------------------------------------------------- unique original storage
def test_same_filename_never_overwrites_an_existing_original(tmp_path):
    name, v1 = _pdf()
    _, v2 = _pdf(extra=b"\n% second version\n")
    _, v3 = _pdf(extra=b"\n% third version\n")
    a = save_upload(name, v1, tmp_path).stored_path
    b = save_upload(name, v2, tmp_path).stored_path
    c = save_upload(name, v3, tmp_path).stored_path
    assert a.name == name                                       # first keeps its original name
    assert len({a, b, c}) == 3 and all(p.parent == tmp_path for p in (a, b, c))
    assert b.name.startswith(a.stem + "__") and b.suffix == a.suffix
    assert a.read_bytes() == v1 and b.read_bytes() == v2 and c.read_bytes() == v3   # every original preserved
    assert len(list(tmp_path.iterdir())) == 3


def test_identical_reupload_reuses_the_stored_copy(tmp_path):
    name, v1 = _pdf()
    _, v2 = _pdf(extra=b"\n% second version\n")
    a = save_upload(name, v1, tmp_path).stored_path
    b = save_upload(name, v2, tmp_path).stored_path
    before = {p.name: p.stat().st_mtime_ns for p in tmp_path.iterdir()}
    assert save_upload(name, v1, tmp_path).stored_path == a     # same bytes -> same file, nothing written
    assert save_upload(name, v2, tmp_path).stored_path == b
    assert {p.name: p.stat().st_mtime_ns for p in tmp_path.iterdir()} == before


def test_existing_real_style_original_is_untouched_by_a_different_upload(tmp_path):
    name, v1 = _pdf()
    existing = tmp_path / name
    existing.write_bytes(b"%PDF-1.4 an earlier original that must survive")
    os.utime(existing, (1_000_000_000, 1_000_000_000))
    stored = save_upload(name, v1, tmp_path).stored_path
    assert stored != existing
    assert existing.read_bytes() == b"%PDF-1.4 an earlier original that must survive"
    assert existing.stat().st_mtime == 1_000_000_000


def test_process_upload_history_points_to_the_newest_original_and_keeps_older_ones():
    name, v1 = _pdf()
    _, v2 = _pdf(extra=b"\n% corrected re-download\n")
    h = InvoiceHistory()
    r1 = process_upload(name, v1, history=h)
    r2 = process_upload(name, v2, history=h)
    assert r1.upload.stored_path != r2.upload.stored_path
    assert r1.upload.stored_path.read_bytes() == v1               # older original preserved
    rec = h.get("PGVN-990")
    assert rec["source_pdf"] == str(r2.upload.stored_path) and rec["filename"] == name
    assert len(h.records()) == 1                                  # still one record, no duplicate


def test_concurrent_uploads_of_same_name_get_distinct_files(tmp_path):
    name, base = _pdf()
    versions = [base + f"\n% v{i}\n".encode() for i in range(12)]
    out, errors = [None] * len(versions), []

    def go(i):
        try:
            out[i] = save_upload(name, versions[i], tmp_path).stored_path
        except Exception as exc:                                   # pragma: no cover - reported below
            errors.append(exc)
    ts = [threading.Thread(target=go, args=(i,)) for i in range(len(versions))]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errors
    assert len(set(out)) == len(versions)
    assert all(out[i].read_bytes() == versions[i] for i in range(len(versions)))


# ---------------------------------------------------------------- shared lock
def test_concurrent_history_and_register_writes_lose_nothing(extracted):
    from src.models import FilenameInfo, OutputMeta  # noqa: F401  (types only)
    from src.filename_parser import parse_and_check
    base = extracted("PGVN-990")
    fn = parse_and_check(real_pdf("PGVN-990").name)
    h, reg = InvoiceHistory(), InvoiceRegister()
    n = 30
    barrier = threading.Barrier(n * 2)

    def hist(i):
        inv = base.clone()
        inv.invoice_number = f"TEST-{i}"
        barrier.wait()
        h.record_processed(fn, inv, None, 0, 0)

    def regw(i):
        barrier.wait()
        reg.record(f"TEST-{i}", f"AMZ/{5000 + i}/26-27", [f"Sales_AMZ_{5000 + i}_26-27.pdf"])
    ts = [threading.Thread(target=hist, args=(i,)) for i in range(n)] + \
         [threading.Thread(target=regw, args=(i,)) for i in range(n)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert {f"TEST-{i}" for i in range(n)} <= set(h.load())        # every history write survived
    assert set(reg.load()) == {f"TEST-{i}" for i in range(n)}      # every register write survived
    assert reg.get_saved_next() == 5000 + n                         # numbering = highest + 1, never lower
    assert not list(config.HISTORY_PATH.parent.glob("*.tmp"))       # no temp files left behind


def test_finalize_and_history_writes_are_serialised():
    """While one thread holds the record lock (e.g. finalizing), a history write waits for it."""
    h = InvoiceHistory()
    started, release, order = threading.Event(), threading.Event(), []

    def holder():
        with safe_io.RECORDS_LOCK:
            started.set()
            release.wait(5)
            order.append("finalize")

    def writer():
        started.wait(5)
        h.record_failure("X-1_1_SHIPMENT_supplier_copy.PDF", "test", "msg")
        order.append("history")
    a, b = threading.Thread(target=holder), threading.Thread(target=writer)
    a.start(); b.start()
    started.wait(5)
    b.join(0.3)
    assert b.is_alive() and order == []                             # blocked by the lock
    release.set(); a.join(); b.join()
    assert order == ["finalize", "history"]


# ---------------------------------------------------------------- atomic writes
def test_register_and_numbering_are_written_atomically(monkeypatch):
    reg = InvoiceRegister()
    reg.record("PGVN-1", "AMZ/1407/26-27", ["a.pdf"])
    good_reg, good_num = config.INVOICE_REGISTER_PATH.read_text(), reg._settings_path.read_text()

    def boom(src, dst):
        raise OSError("simulated crash during replace")
    monkeypatch.setattr(safe_io.os, "replace", boom)
    with pytest.raises(OSError):
        reg.record("PGVN-2", "AMZ/1408/26-27", ["b.pdf"])
    with pytest.raises(OSError):
        reg.set_next_serial(9999)
    assert config.INVOICE_REGISTER_PATH.read_text() == good_reg     # old file intact, never half-written
    assert reg._settings_path.read_text() == good_num
    assert json.loads(good_reg)["PGVN-1"]["output_invoice_no"] == "AMZ/1407/26-27"
    assert not [p for p in config.INVOICE_REGISTER_PATH.parent.iterdir() if p.suffix == ".tmp"]


def test_atomic_write_retries_a_briefly_locked_file(tmp_path, monkeypatch):
    target = tmp_path / "x.json"
    target.write_text("old")
    real, calls = os.replace, []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("file in use")
        real(src, dst)
    monkeypatch.setattr(safe_io.os, "replace", flaky)
    safe_io.atomic_write_text(target, "new")
    assert target.read_text() == "new" and len(calls) == 3
    assert [p.name for p in tmp_path.iterdir()] == ["x.json"]
