"""History, register and numbering are kept in the database (table app_documents), not in files."""
import config
from backend.api import db
from src.invoice_history import InvoiceHistory
from src.invoice_register import InvoiceRegister


def _doc(name):
    with db.conn() as c:
        r = c.execute("SELECT body FROM app_documents WHERE name=?", (name,)).fetchone()
    return r["body"] if r else None


def test_numbering_and_register_survive_in_the_database(app_client):
    reg = InvoiceRegister()
    reg.record("PGVN-1", "AMZ/1407/26-27", ["a.pdf"])
    assert InvoiceRegister().entry_for_amazon("PGVN-1")["output_invoice_no"] == "AMZ/1407/26-27"   # a new object sees it
    assert InvoiceRegister().get_saved_next() == 1408                                               # numbering continues
    assert '"next_serial": 1408' in _doc("numbering") and "PGVN-1" in _doc("invoice_register")
    assert not config.INVOICE_REGISTER_PATH.exists() and not config.INVOICE_REGISTER_PATH.with_name("numbering.json").exists()


def test_history_is_a_database_document_and_an_explicit_path_still_uses_a_file(app_client, tmp_path):
    h = InvoiceHistory()
    h.record_failure("x.pdf", "Extraction", "bad", "PGVN-9")
    assert "PGVN-9" in _doc("invoice_history") and InvoiceHistory().get("PGVN-9")["status"] == "Failed"
    assert not config.HISTORY_PATH.exists()
    other = InvoiceHistory(tmp_path / "h.json")                      # scripts / unit tests: a plain file, database untouched
    other.record_failure("y.pdf", "Extraction", "bad", "PGVN-8")
    assert (tmp_path / "h.json").exists() and InvoiceHistory().get("PGVN-8") is None


def test_a_missing_document_reads_as_empty(app_client):
    assert InvoiceHistory().records() == [] and InvoiceRegister().get_saved_next() is None
