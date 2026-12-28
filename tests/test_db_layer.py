"""Offline tests of the database layer (no database needed): SQL translation, row access, schema splitting."""
import re

import pytest

from backend.api import db


def test_placeholders_and_percent_signs():
    sql, pk = db.translate("SELECT * FROM x WHERE a LIKE '50%' AND b=? AND c IN (?,?)")
    assert sql == "SELECT * FROM x WHERE a LIKE '50%%' AND b=%s AND c IN (%s,%s)" and pk is None


def test_insert_returns_the_new_id_for_tables_with_a_generated_id():
    assert db.translate("INSERT INTO users(a) VALUES(?)") == ("INSERT INTO users(a) VALUES(%s) RETURNING id", "id")
    assert db.translate("INSERT INTO bulk_items(a) VALUES(?)")[1] == "item_id"
    assert db.translate("INSERT INTO sessions VALUES(?,?)")[1] is None                  # no generated id: unchanged
    assert db.translate("INSERT INTO users(a) VALUES(?) RETURNING id")[0].count("RETURNING") == 1


def test_insert_or_ignore_and_begin_immediate():
    assert db.translate("INSERT OR IGNORE INTO invoice_owners VALUES(?,?,?)")[0] == \
        "INSERT INTO invoice_owners VALUES(%s,%s,%s) ON CONFLICT DO NOTHING"
    assert db.translate("BEGIN IMMEDIATE")[0] == "SELECT pg_advisory_xact_lock(7001)"
    assert db.translate("begin   immediate;")[0] == "SELECT pg_advisory_xact_lock(7001)"


def test_row_reads_by_name_and_position():
    r = db.Row(a=1, b="x")
    assert r["a"] == 1 and r[0] == 1 and r[1] == "x" and dict(r) == {"a": 1, "b": "x"}


def test_schema_file_splits_into_whole_statements():
    parts = db.split_sql(db.SCHEMA_FILE.read_text(encoding="utf-8"))
    assert len(parts) > 25
    fn = next(p for p in parts if p.startswith("CREATE OR REPLACE FUNCTION"))
    assert "RAISE EXCEPTION" in fn and fn.rstrip().endswith("LANGUAGE plpgsql")         # the $$ body stayed in one piece
    assert not any(";" in re.sub(r"\$\$.*?\$\$", "", p, flags=re.S) for p in parts)


def test_every_table_is_locked_from_the_public_api():
    text = db.SCHEMA_FILE.read_text(encoding="utf-8")
    tables = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", text)
    assert len(tables) == 11
    for t in tables:
        assert f"ALTER TABLE {t}" in text and "ENABLE ROW LEVEL SECURITY" in text
        assert re.search(rf"\b{t}\b[^;]*FROM anon", text, re.S), t


def test_no_database_configured_gives_a_clear_error(monkeypatch):
    monkeypatch.delenv("APP_DATABASE_URL", raising=False)
    from backend.api import settings
    monkeypatch.setattr(settings, "database_url", lambda: "")
    with pytest.raises(db.DatabaseNotConfigured, match="APP_DATABASE_URL"):
        db.conn().__enter__()
