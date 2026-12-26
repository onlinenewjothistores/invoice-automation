"""GSTDocument built from the values printed on the approved reference invoice
(Sales_AMZ_1333_26-27.pdf). Used only to compare layout against that reference."""
from datetime import date
from decimal import Decimal as D

import config
from src.field_mapper import DocLine, GSTDocument, TaxRow
from src.gst_calculator import amount_in_words


def reference_document() -> GSTDocument:
    return GSTDocument(
        company=dict(config.COMPANY_DETAILS), invoice_no="AMZ/1333/26-27",
        invoice_date=date(2026, 12, 2), mode_of_payment="",
        buyer_title="PGVN-950-MAHESH KUMAR",
        buyer_address="501,TPWER-2,AURIS SERINTY,OFF LINK ROD, MALAD WEST,MUMBAI,MAHARASHTRA,400064 IN",
        buyer_state_line="Maharashtra - 400064, India", state_name="Maharashtra", state_code="27",
        place_of_supply="Maharashtra",
        lines=[DocLine(1, "SOFT LUGGAGE 28INCH", "42021250", D("18"), D("1"), D("1270.34"), None,
                       D("1270.34"), "product")],
        tax_mode="IGST", tax_totals={"IGST": D("228.66")}, total_quantity=D("1"), unit="PCS",
        taxable_total=D("1270.34"), tax_total=D("228.66"), grand_total=D("1499.00"),
        amount_words=amount_in_words(D("1499.00")), tax_words=amount_in_words(D("228.66")),
        tax_rows=[TaxRow("42021250", D("1270.34"), {"IGST": (D("18"), D("228.66"))}, D("228.66"))],
    )
