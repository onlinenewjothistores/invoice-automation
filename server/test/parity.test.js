// The Node port must give the same answers as the Python code. Needs the project's .venv (run locally, not on the server).
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import * as gc from "../src/gstCalculator.js";
import * as gs from "../src/gstStates.js";
import { parseAndCheck } from "../src/filenameParser.js";

const root = (p) => fileURLToPath(new URL(`../../${p}`, import.meta.url));
const python = [root(".venv/Scripts/python.exe"), root(".venv/bin/python")].find(existsSync) ?? "python";

const amounts = ["0", "0.005", "0.015", "1", "9.99", "19", "20", "100", "101.01", "228.66", "999.995", "1000",
  "3686", "99999.99", "100000", "123456.5", "10000000", "123456789.45"];
for (let i = 1; i <= 2000; i++) amounts.push(((i * 48611) % 3000017 / 100).toFixed(2), String((i * 7919 % 100000) / 1000));

const names = ["PGVN-990_129256711950202_SHIPMENT_supplier_copy.pdf", "in-7_1_cancel_Supplier_Copy.PDF",
  "C:\\x\\CJB1-12_55_SHIPMENT_supplier_copy.pdf", "MAA4-1_2_RETURN_supplier_copy.pdf",
  "MAA4-1_2_SHIPMENT_customer_copy.pdf", "bad.pdf", "1AB-1_2_SHIPMENT_supplier_copy.pdf"];

const cases = {
  fmtMoney: [...amounts, "-0.001", "-33.90", "-1234567.895"],
  amountInWords: amounts,
  parseMoney: ["₹2,288.14", "-₹33.90", "1,270.34", "Rs. 45", "", "  "],
  financialYear: ["2026-01-01", "2026-03-31", "2026-04-01", "2026-12-29", "1999-04-01", "2099-12-31"],
  displayState: [...Object.values(gs.GST_STATE_CODES).map((s) => s.toUpperCase()), "ORISSA", "Pondicherry",
    "Jammu & Kashmir", "NCT OF DELHI", "  some new place ", "constructor"],
  stateNameForCode: ["1", "01", "33", " 27 ", "25", "99"],
  filename: names,
};
const js = {
  fmtMoney: (v) => gc.fmtMoney(v), amountInWords: (v) => gc.amountInWords(v),
  parseMoney: (v) => gc.parseMoney(v)?.toNumber() ?? null, financialYear: gc.financialYear,
  displayState: gs.displayState, stateNameForCode: gs.stateNameForCode,
  filename: (v) => { try { return parseAndCheck(v); } catch (e) { return { error: e.message }; } },
};

const expected = JSON.parse(execFileSync(python, ["-X", "utf8", fileURLToPath(new URL("parity.py", import.meta.url))],
  { input: JSON.stringify(cases), maxBuffer: 1 << 26 }));

for (const [name, values] of Object.entries(cases)) {
  test(`${name}: same as Python (${values.length} cases)`, () => {
    values.forEach((v, i) => assert.deepEqual(js[name](v), expected[name][i], `input ${JSON.stringify(v)}`));
  });
}
test("whole quantities print as plain numbers", () => {
  assert.deepEqual(["1", "2.0", "10", "100", "1.5"].map(gc.fmtQty), ["1", "2", "10", "100", "1.5"]);
});
