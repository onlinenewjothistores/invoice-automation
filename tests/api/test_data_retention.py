"""Data Management / automatic deletion. Every test runs on an isolated temporary data tree and database
(never the real DayBook, invoices, history or logs). A session guard proves the real data is untouched."""
from __future__ import annotations

import hashlib
import json
import os
import psycopg
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import config
from src import safe_io
from backend.api import data_retention as dr
from tests.api.conftest import PW
from backend.api import db, drafts, settings

REAL_DATA = [config.BASE_DIR / d for d in ("output", "input", "logs", "instance")] + [config.BASE_DIR / "templates" / "DayBook.xlsx"]
NOW = datetime(2026, 12, 24, 3, 0).astimezone()            # after the default 02:00 slot


def _fingerprint() -> str:
    h = hashlib.sha256()
    for root in REAL_DATA:
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []
        for p in files:
            if p.name in ("app.log", "app.db") or p.suffix in (".db-journal", ".db-wal", ".db-shm"):
                continue                                   # live log / db journal of a running app
            st = p.stat()
            h.update(f"{p}|{st.st_size}|{st.st_mtime_ns}".encode())
    return h.hexdigest()


@pytest.fixture(scope="module", autouse=True)
def real_data_untouched():
    before = _fingerprint()
    yield
    assert _fingerprint() == before, "a retention test touched the REAL application data"


@pytest.fixture
def data(tmp_path, monkeypatch, isolated_outputs):
    root = tmp_path / "appdata"
    paths = {"INPUT_DIR": root / "input" / "invoices", "GST_PDF_DIR": root / "output" / "gst_pdf",
             "EXCEL_OUTPUT_DIR": root / "output" / "excel", "EXCEL_BACKUP_DIR": root / "output" / "excel" / "backups",
             "REPORTS_DIR": root / "output" / "reports", "LOG_DIR": root / "logs"}
    for k, p in paths.items():
        p.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(config, k, p)
    monkeypatch.setattr(config, "MASTER_WORKBOOK_PATH", paths["EXCEL_OUTPUT_DIR"] / "DayBook.xlsx")
    monkeypatch.setattr(config, "HISTORY_PATH", paths["REPORTS_DIR"] / "invoice_history.json")
    monkeypatch.setattr(config, "INVOICE_REGISTER_PATH", paths["REPORTS_DIR"] / "invoice_register.json")
    for p in list(paths.values()) + [config.MASTER_WORKBOOK_PATH, config.HISTORY_PATH]:
        assert Path(tmp_path) in Path(p).resolve().parents or Path(tmp_path).parent in Path(p).resolve().parents
        assert config.BASE_DIR.resolve() not in Path(p).resolve().parents
    drafts._drafts.clear()
    yield paths
    drafts._drafts.clear()


def put(path: Path, age_days: float, content: bytes = b"x" * 100) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    ts = (NOW - timedelta(days=age_days)).timestamp()
    os.utime(path, (ts, ts))
    return path


def ago(days: float) -> str:
    return (NOW - timedelta(days=days)).replace(tzinfo=None).isoformat(timespec="seconds")


def activate(days=7, run_time="02:00"):
    dr.enable("admin1", days, run_time, acknowledged=True, confirm_text=dr.ENABLE_PHRASE, now=NOW - timedelta(days=3))
    dr.confirm_first_run("admin1", acknowledged=True, confirm_text=dr.CONFIRM_PHRASE, now=NOW - timedelta(days=3))


# ---------------------------------------------------------------- disabled (default)
def test_disabled_by_default_and_never_deletes(data):
    f = put(data["INPUT_DIR"] / "PGVN-1_1_SHIPMENT_supplier_copy.PDF", 400)
    s = dr.get_settings()
    assert (s["enabled"], s["first_run_confirmed"], dr.state(s)) == (False, False, "disabled")
    for day in range(5):
        assert dr.tick(NOW + timedelta(days=day)) is None
    with pytest.raises(dr.RetentionError):
        dr.run_cleanup(now=NOW)
    assert f.exists() and dr.runs() == [] and dr.next_run(s, NOW) is None


def test_enable_needs_ack_and_phrase(data):
    with pytest.raises(dr.RetentionError):
        dr.enable("admin1", 7, "02:00", acknowledged=False, confirm_text=dr.ENABLE_PHRASE)
    with pytest.raises(dr.RetentionError):
        dr.enable("admin1", 7, "02:00", acknowledged=True, confirm_text="delete")
    with pytest.raises(dr.RetentionError):
        dr.enable("admin1", 5, "02:00", acknowledged=True, confirm_text=dr.ENABLE_PHRASE)
    with pytest.raises(dr.RetentionError):
        dr.enable("admin1", 7, "25:00", acknowledged=True, confirm_text=dr.ENABLE_PHRASE)
    assert not dr.get_settings()["enabled"]


def test_enabled_but_unconfirmed_does_not_delete(data):
    f = put(data["GST_PDF_DIR"] / "Sales_AMZ_1_26-27.pdf", 400)
    dr.enable("admin1", 1, "02:00", acknowledged=True, confirm_text=dr.ENABLE_PHRASE, now=NOW)
    assert dr.state(dr.get_settings()) == "awaiting_confirmation"
    assert dr.tick(NOW + timedelta(days=1)) is None and f.exists()
    with pytest.raises(dr.RetentionError):
        dr.confirm_first_run("admin1", acknowledged=True, confirm_text="yes")


def test_disable_stops_schedule_and_requires_both_confirmations_again(data):
    f = put(data["GST_PDF_DIR"] / "Sales_AMZ_1_26-27.pdf", 400)
    activate()
    dr.disable("admin1")
    s = dr.get_settings()
    assert dr.state(s) == "disabled" and not s["first_run_confirmed"] and dr.next_run(s, NOW) is None
    assert dr.tick(NOW) is None and f.exists()
    dr.enable("admin1", 7, "02:00", acknowledged=True, confirm_text=dr.ENABLE_PHRASE, now=NOW)
    assert dr.state(dr.get_settings()) == "awaiting_confirmation"


# ---------------------------------------------------------------- schedule
def test_confirming_after_todays_slot_waits_for_tomorrow(data):
    f = put(data["INPUT_DIR"] / "a.pdf", 400)
    dr.enable("admin1", 7, "02:00", acknowledged=True, confirm_text=dr.ENABLE_PHRASE, now=NOW)
    dr.confirm_first_run("admin1", acknowledged=True, confirm_text=dr.CONFIRM_PHRASE, now=NOW)   # 03:00 > 02:00
    assert dr.next_run(dr.get_settings(), NOW) == NOW.replace(hour=2) + timedelta(days=1)
    assert dr.tick(NOW + timedelta(hours=5)) is None and f.exists()          # never immediately
    assert dr.tick(NOW + timedelta(hours=22)) is None                          # 01:00 next day: not yet
    run = dr.tick(NOW + timedelta(hours=23, minutes=1))                       # 02:01 next day
    assert run and run["status"] == "success" and not f.exists()
    assert dr.tick(NOW + timedelta(hours=23, minutes=30)) is None             # once per day


def test_respects_configured_time(data):
    put(data["INPUT_DIR"] / "a.pdf", 400)
    activate(run_time="22:30")
    assert dr.tick(NOW.replace(hour=22, minute=29)) is None
    assert dr.tick(NOW.replace(hour=22, minute=31))["status"] == "success"


def test_shortening_retention_requires_reconfirmation(data):
    activate(days=30)
    dr.update_schedule("admin1", 7, "02:00", now=NOW)
    assert dr.state(dr.get_settings()) == "awaiting_confirmation"
    activate(days=1)
    dr.update_schedule("admin1", 30, "04:00", now=NOW)                        # longer = less deleted
    assert dr.state(dr.get_settings()) == "active"


@pytest.mark.parametrize("days,expected_left", [(1, {"h12"}), (7, {"h12", "d2"}), (30, {"h12", "d2", "d8"})])
def test_retention_periods(data, days, expected_left):
    for name, age in (("h12", 0.5), ("d2", 2), ("d8", 8), ("d31", 31)):
        put(data["INPUT_DIR"] / f"{name}.pdf", age)
        put(data["GST_PDF_DIR"] / f"{name}.pdf", age)
    activate(days)
    run = dr.tick(NOW)
    assert run["status"] == "success" and run["retention_days"] == days
    for d in (data["INPUT_DIR"], data["GST_PDF_DIR"]):
        assert {p.stem for p in d.glob("*.pdf")} == expected_left
    assert run["files_deleted"] == 2 * (4 - len(expected_left))


# ---------------------------------------------------------------- full deletion
def test_full_application_data_deletion(data):
    from src import excel_generator as xg
    master = xg.ensure_master()                                               # 79-row copy of the template
    put(master.parent / ".gitkeep", 400, b"")
    keep_ts = master.stat().st_mtime
    old_up, new_up = put(data["INPUT_DIR"] / "PGVN-1_SHIPMENT_supplier_copy.PDF", 10), put(data["INPUT_DIR"] / "new.PDF", 0.1)
    old_pdf, new_pdf = put(data["GST_PDF_DIR"] / "Sales_AMZ_1_26-27.pdf", 10), put(data["GST_PDF_DIR"] / "Sales_AMZ_2_26-27.pdf", 0.1)
    old_bak = put(data["EXCEL_BACKUP_DIR"] / "DayBook_20261201.xlsx", 10)
    stray = put(data["EXCEL_OUTPUT_DIR"] / "master_invoices.xlsx", 10)
    pre_reset = put(data["REPORTS_DIR"] / "pre_reset_backup" / "invoice_history.json", 10, b"{}")
    numbering = put(data["REPORTS_DIR"] / "numbering.json", 10, b'{"next_serial": 1500}')
    tmp_file = put(data["REPORTS_DIR"] / "invoice_history.tmp", 10)
    rotated = put(data["LOG_DIR"] / "app.log.1", 10)
    put(data["INPUT_DIR"] / "notes.txt", 10)                                   # not an approved file type
    safe_io.write_doc("invoice_history", config.HISTORY_PATH, json.dumps({"OLD-1": {"updated_at": ago(10)}, "NEW-1": {"updated_at": ago(0.2)}}))
    safe_io.write_doc("invoice_register", config.INVOICE_REGISTER_PATH, json.dumps({
        "OLD-1": {"output_invoice_no": "AMZ/1407/26-27", "generated_at": ago(10)},
        "OLD-2": {"output_invoice_no": "AMZ/1409/26-27", "generated_at": ago(9)},          # highest: kept
        "NEW-1": {"output_invoice_no": "AMZ/1408/26-27", "generated_at": ago(0.2)}}))
    (data["LOG_DIR"] / "app.log").write_text(
        f"{(NOW - timedelta(days=9)):%Y-%m-%d %H:%M:%S},1 | INFO | old\n  traceback line\n"
        f"{(NOW - timedelta(hours=1)):%Y-%m-%d %H:%M:%S},1 | INFO | new\n", encoding="utf-8")
    old_naive = NOW.replace(tzinfo=None)
    drafts._drafts["old"] = drafts.Draft("old", 1, "a.pdf", b"", None, created=old_naive - timedelta(days=9))
    drafts._drafts["new"] = drafts.Draft("new", 1, "b.pdf", b"", None, created=old_naive - timedelta(hours=1))
    uid = db.user_by_name("alice")["id"]
    utc = lambda d: (NOW - timedelta(days=d)).astimezone(dr.timezone.utc).isoformat(timespec="seconds")
    with db.conn() as c:
        c.execute("INSERT INTO invoice_owners VALUES('OLD-1',?,?)", (uid, utc(10)))
        c.execute("INSERT INTO invoice_owners VALUES('NEW-1',?,?)", (uid, utc(10)))   # old row, recent history: kept
        c.execute("INSERT INTO audit(at,user_id,username,action,detail) VALUES(?,?,?,?,?)", (utc(10), uid, "alice", "x", ""))
    entries = xg.read_register(master).entries
    cutoff = NOW - timedelta(days=7)
    expect_rows = sum(datetime.combine(e.date, datetime.max.time()).astimezone() < cutoff for e in entries)
    assert 0 < expect_rows < len(entries)

    prev = dr.preview(7, now=NOW)
    by = {c["key"]: c for c in prev["categories"]}
    assert by["daybook"]["records"] == expect_rows and by["uploads"]["files"] == 1
    assert all(not c["errors"] for c in prev["categories"]) and old_up.exists()   # preview deletes nothing

    activate(7)
    run = dr.tick(NOW)
    assert run["status"] == "success", run["details"]
    for p in (old_up, old_pdf, old_bak, stray, pre_reset, tmp_file, rotated):
        assert not p.exists(), p
    for p in (new_up, new_pdf, numbering, master, master.parent / ".gitkeep", data["INPUT_DIR"] / "notes.txt",
              config.EXCEL_TEMPLATE_PATH):
        assert p.exists(), p
    assert master.stat().st_mtime != keep_ts
    left = xg.read_register(master)
    assert len(left.entries) == len(entries) - expect_rows
    assert all(datetime.combine(e.date, datetime.max.time()).astimezone() >= cutoff for e in left.entries)
    from openpyxl import load_workbook
    ws = load_workbook(master)[config.REGISTER_SHEET]
    assert ws.cell(left.total_row, 5).value == f"=SUM(E{left.first_row}:E{left.total_row - 1})"
    assert set(json.loads(safe_io.read_doc("invoice_history", config.HISTORY_PATH))) == {"NEW-1"}
    assert set(json.loads(safe_io.read_doc("invoice_register", config.INVOICE_REGISTER_PATH))) == {"OLD-2", "NEW-1"}   # numbering anchor kept
    assert (data["LOG_DIR"] / "app.log").read_text(encoding="utf-8").count("\n") == 1
    assert set(drafts._drafts) == {"new"}
    assert set(db.owners()) == {"NEW-1"}
    assert all(r["action"] != "x" for r in db.recent_audit())
    assert db.user_by_name("alice") and db.user_by_name("admin1")              # users are preserved
    assert run["files_deleted"] == 7 and run["bytes_recovered"] >= 700
    # DayBook rows + history 1 + register 1 (anchor kept) + log lines 2 + draft 1 + owner 1 + audit 1
    assert run["records_deleted"] == expect_rows + 1 + 1 + 2 + 1 + 1 + 1
    t = dr.totals()
    assert (t["files"], t["records"]) == (run["files_deleted"], run["records_deleted"])
    assert dr.next_run(dr.get_settings(), NOW) == NOW.replace(hour=2) + timedelta(days=1)


def test_deleting_every_daybook_row_keeps_an_empty_usable_register(data):
    from src import excel_generator as xg
    master = xg.ensure_master()
    activate(1)
    run = dr.run_cleanup(now=NOW + timedelta(days=60))
    assert run["status"] == "success", run["details"]
    info = xg.read_register(master)
    assert info.entries == [] and info.total_row > info.first_row


# ---------------------------------------------------------------- protection of code / configuration
@pytest.mark.parametrize("attr,rel", [("GST_PDF_DIR", "src"), ("LOG_DIR", "."), ("INPUT_DIR", "templates"),
                                      ("REPORTS_DIR", "backend")])
def test_refuses_roots_that_overlap_application_code(data, monkeypatch, attr, rel):
    monkeypatch.setattr(config, attr, (config.BASE_DIR / rel).resolve())
    with pytest.raises(dr.SafetyError):
        dr.check_root(getattr(config, attr))
    prev = dr.preview(1, now=NOW + timedelta(days=3650))                     # read-only planning
    assert any(c["errors"] for c in prev["categories"])
    assert sum(c["files"] for c in prev["categories"]) == 0 or attr == "INPUT_DIR"


def test_refuses_instance_folder_and_drive_root(data):
    for bad in (settings.instance_dir(), Path(Path.cwd().anchor), Path.home(), config.BASE_DIR):
        with pytest.raises(dr.SafetyError):
            dr.check_root(bad)


def test_fake_project_code_and_config_survive_a_full_run(data, tmp_path, monkeypatch):
    """A fake project tree whose data folders are mis-configured onto code/config folders."""
    proj = tmp_path / "fakeproj"
    code = [put(proj / "src" / "x.py", 400), put(proj / "config.py", 400), put(proj / "templates" / "DayBook.xlsx", 400),
            put(proj / "templates" / "reference" / "Sales.pdf", 400), put(proj / ".venv" / "lib" / "y.pdf", 400)]
    monkeypatch.setattr(config, "BASE_DIR", proj)
    monkeypatch.setattr(config, "TEMPLATE_DIR", proj / "templates")
    monkeypatch.setattr(config, "EXCEL_TEMPLATE_PATH", proj / "templates" / "DayBook.xlsx")
    monkeypatch.setattr(config, "REFERENCE_DIR", proj / "templates" / "reference")
    monkeypatch.setattr(config, "GST_PDF_DIR", proj)                          # project root
    monkeypatch.setattr(config, "INPUT_DIR", proj / "templates")             # template folder
    monkeypatch.setattr(config, "LOG_DIR", proj / ".venv")
    odd = [put(data["REPORTS_DIR"] / "secret.key", 400), put(data["REPORTS_DIR"] / "app.db", 400),
           put(data["REPORTS_DIR"] / "run.py", 400), put(data["REPORTS_DIR"] / ".env", 400)]
    activate(1)
    run = dr.run_cleanup(now=NOW + timedelta(days=1))
    assert run["status"] == "partial"
    errs = " ".join(e for d in run["details"].values() if isinstance(d, dict) for e in d["errors"])
    assert "Refusing" in errs
    for p in code + odd:
        assert p.exists(), p


def test_symlinks_are_never_followed(data, tmp_path):
    outside = put(tmp_path / "outside" / "keep.pdf", 400)
    try:
        os.symlink(outside, data["INPUT_DIR"] / "link.pdf")
        os.symlink(outside.parent, data["INPUT_DIR"] / "linkdir", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this machine")
    activate(1)
    dr.run_cleanup(now=NOW + timedelta(days=1))
    assert outside.exists()


# ---------------------------------------------------------------- failures, concurrency, restart
def test_partial_failure_is_reported_and_other_data_still_cleaned(data, monkeypatch):
    from src import excel_generator as xg
    master = xg.ensure_master()
    (master.parent / f"~${master.name}").write_text("")                      # DayBook open in Excel
    stuck, ok = put(data["GST_PDF_DIR"] / "stuck.pdf", 10), put(data["GST_PDF_DIR"] / "ok.pdf", 10)
    real_unlink = Path.unlink

    def unlink(self, *a, **k):
        if self.name == "stuck.pdf":
            raise PermissionError("in use")
        return real_unlink(self, *a, **k)
    monkeypatch.setattr(Path, "unlink", unlink)
    activate(7)
    run = dr.tick(NOW)
    assert run["status"] == "partial"
    assert any("stuck.pdf" in e for e in run["details"]["gst_pdfs"]["errors"])
    assert any("open in another program" in e for e in run["details"]["daybook"]["errors"])
    assert stuck.exists() and not ok.exists()
    assert len(xg.read_register(master).entries) == 79                        # untouched, not half-written
    assert dr.audit_events(1)[0]["detail"]["status"] == "partial"


def test_disabling_during_a_run_stops_before_the_next_category(data, monkeypatch):
    up, pdf = put(data["INPUT_DIR"] / "a.pdf", 10), put(data["GST_PDF_DIR"] / "b.pdf", 10)
    activate(7)
    real = dr._apply

    def apply(a, cutoff):
        r = real(a, cutoff)
        dr.disable("admin1")
        return r
    monkeypatch.setattr(dr, "_apply", apply)
    run = dr.tick(NOW)
    assert run["status"] == "aborted" and not up.exists() and pdf.exists()


def test_no_simultaneous_jobs(data):
    for i in range(30):
        put(data["INPUT_DIR"] / f"{i}.pdf", 10)
    activate(7)
    results = []
    ts = [threading.Thread(target=lambda: results.append(dr.tick(NOW))) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sum(r is not None for r in results) == 1 and len(dr.runs()) == 1
    with db.conn() as c:                                                      # another process holds the lease
        c.execute("UPDATE retention_settings SET lock_owner='other:1', lock_until=?",
                  ((NOW + timedelta(minutes=10)).isoformat(timespec="seconds"),))
    with pytest.raises(dr.RetentionError, match="already running"):
        dr.run_cleanup(now=NOW)


def test_restart_marks_interrupted_run_and_does_not_rerun_the_same_slot(data):
    activate(7)
    with db.conn() as c:
        c.execute("INSERT INTO retention_runs(started_at,status,trigger,retention_days,cutoff) VALUES(?,?,?,?,?)",
                  (NOW.isoformat(), "running", "schedule", 7, NOW.isoformat()))
        c.execute("UPDATE retention_settings SET lock_owner='dead:1', lock_until=?, last_slot=?",
                  ((NOW - timedelta(minutes=1)).isoformat(timespec="seconds"), NOW.date().isoformat()))
    assert dr.recover(now=NOW) == 1                                           # what Scheduler.start() does
    assert dr.runs()[0]["status"] == "interrupted"
    assert dr.audit_events(1)[0]["event"] == "run_interrupted"
    assert dr.tick(NOW + timedelta(minutes=5)) is None                        # slot already claimed today
    assert dr.tick(NOW + timedelta(days=1))["status"] == "success"            # next day finishes the job


def test_restart_catches_up_a_missed_slot_once(data):
    f = put(data["INPUT_DIR"] / "a.pdf", 10)
    activate(7)                                                               # server was down at 02:00
    assert dr.tick(NOW.replace(hour=9))["status"] == "success" and not f.exists()
    assert dr.tick(NOW.replace(hour=10)) is None


def test_live_lease_of_another_process_is_not_marked_interrupted(data):
    with db.conn() as c:
        dr.init_schema()
        c.execute("INSERT INTO retention_runs(started_at,status,trigger,retention_days,cutoff) VALUES(?,?,?,?,?)",
                  (NOW.isoformat(), "running", "schedule", 7, NOW.isoformat()))
        c.execute("UPDATE retention_settings SET lock_owner='other:2', lock_until=?",
                  ((NOW + timedelta(minutes=20)).isoformat(timespec="seconds"),))
    assert dr.recover(now=NOW) == 0 and dr.runs()[0]["status"] == "running"


def test_audit_log_is_append_only_and_chained(data):
    activate(7)
    assert [e["event"] for e in dr.audit_events()][::-1] == ["enabled", "first_deletion_confirmed"]
    assert dr.verify_audit_chain()
    with db.conn() as c, pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        c.execute("DELETE FROM retention_audit")
    with db.conn() as c, pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        c.execute("UPDATE retention_audit SET actor='x'")
    put(config.LOG_DIR / "x.log.1", 400)
    dr.tick(NOW)
    assert len(dr.audit_events()) == 4                                        # run_started + run_finished kept


def test_scheduler_thread_starts_and_stops_cleanly(data):
    s = dr.Scheduler(poll_seconds=3600)
    s.start()
    s.stop()
    assert not s._thread.is_alive()


# ---------------------------------------------------------------- API
def test_api_is_admin_only_and_get_never_deletes(data, app_client):
    f = put(data["INPUT_DIR"] / "a.pdf", 400)
    user = app_client("alice")
    assert user.get("/api/admin/data-management").status_code == 403
    assert user.post("/api/admin/data-management/enable", json={}).status_code in (403, 422)
    admin = app_client("admin1")
    ov = admin.get("/api/admin/data-management").json()
    assert ov["state"] == "disabled" and ov["settings"]["enabled"] is False and ov["next_run"] is None
    pv = admin.get("/api/admin/data-management/preview", params={"retention_days": 1}).json()
    assert pv["totals"]["files"] >= 1 and f.exists()
    assert admin.post("/api/admin/data-management/run").status_code in (404, 405)   # no manual deletion endpoint
    assert f.exists()


def test_api_enable_confirm_disable_flow(data, app_client):
    admin = app_client("admin1")
    r = admin.post("/api/admin/data-management/enable",
                   json={"retention_days": 7, "run_time": "02:00", "acknowledged": True, "confirm_text": "yes", "password": PW})
    assert r.status_code == 422
    r = admin.post("/api/admin/data-management/enable",
                   json={"retention_days": 7, "run_time": "02:00", "acknowledged": True, "confirm_text": dr.ENABLE_PHRASE, "password": PW})
    assert r.status_code == 200 and r.json()["state"] == "awaiting_confirmation"
    r = admin.post("/api/admin/data-management/confirm", json={"acknowledged": True, "confirm_text": dr.CONFIRM_PHRASE, "password": PW})
    assert r.json()["state"] == "active" and r.json()["next_run"]
    r = admin.put("/api/admin/data-management/schedule", json={"retention_days": 30, "run_time": "23:15", "password": PW})
    assert r.json()["settings"]["run_time"] == "23:15" and r.json()["state"] == "active"
    r = admin.post("/api/admin/data-management/disable")
    assert r.json()["state"] == "disabled"
    events = [e["event"] for e in admin.get("/api/admin/data-management/audit").json()["items"]]
    assert events[0] == "disabled" and "enabled" in events
    assert dr.runs() == []                                                    # nothing was ever deleted


ENABLE = {"retention_days": 7, "run_time": "02:00", "acknowledged": True, "confirm_text": dr.ENABLE_PHRASE}


def test_api_changes_need_the_admins_password(data, app_client):
    admin = app_client("admin1")
    for body in ({**ENABLE}, {**ENABLE, "password": "Wrong-Passw0rd"}):
        r = admin.post("/api/admin/data-management/enable", json=body)
        assert r.status_code == 403 and "Password" in r.json()["error"]["message"]
    assert not dr.get_settings()["enabled"]
    r = admin.put("/api/admin/data-management/schedule", json={"retention_days": 1, "run_time": "02:00", "password": "nope"})
    assert r.status_code == 403 and dr.get_settings()["retention_days"] == 30
    assert [e["event"] for e in dr.audit_events()].count("password_failed") == 3
    assert admin.post("/api/admin/data-management/enable", json={**ENABLE, "password": PW}).status_code == 200
    r = admin.post("/api/admin/data-management/confirm", json={"acknowledged": True, "confirm_text": dr.CONFIRM_PHRASE, "password": "x"})
    assert r.status_code == 403 and not dr.get_settings()["first_run_confirmed"]
    assert admin.post("/api/admin/data-management/disable").status_code == 200       # OFF never needs a password


def test_repeated_wrong_passwords_lock_out(data, app_client):
    admin = app_client("admin1")
    for _ in range(5):
        admin.post("/api/admin/data-management/enable", json={**ENABLE, "password": "Wrong-Passw0rd"})
    r = admin.post("/api/admin/data-management/enable", json={**ENABLE, "password": PW})
    assert r.status_code == 429 and not dr.get_settings()["enabled"]


def test_owner_lock_allows_only_the_named_admin(data, app_client, monkeypatch):
    from backend.api import security
    db.create_user("admin2", "Second", "admin", security.hash_password(PW))
    monkeypatch.setenv("APP_DATA_OWNER", "admin1")
    other = app_client("admin2")
    ov = other.get("/api/admin/data-management").json()
    assert ov["access"] == {"owner": "admin1", "can_change": False, "password_required": True}
    assert other.post("/api/admin/data-management/enable", json={**ENABLE, "password": PW}).status_code == 403
    assert other.put("/api/admin/data-management/schedule", json={"retention_days": 1, "run_time": "02:00", "password": PW}).status_code == 403
    assert not dr.get_settings()["enabled"] and dr.audit_events()[0]["event"] == "change_denied"
    owner = app_client("admin1")
    assert owner.get("/api/admin/data-management").json()["access"]["can_change"] is True
    assert owner.post("/api/admin/data-management/enable", json={**ENABLE, "password": PW}).status_code == 200
    assert other.post("/api/admin/data-management/disable").json()["state"] == "disabled"   # any Admin may switch OFF
