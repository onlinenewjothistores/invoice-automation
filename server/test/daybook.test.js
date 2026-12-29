// The same invoices appended by Node and by Python must give the same DayBook. Works only in a temporary folder.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";
import { appendInvoice, DuplicateInvoiceError, findOriginal, nextVoucherSerial, readRegister } from "../src/daybook.js";
import { Decimal } from "../src/gstCalculator.js";

const root = (p) => fileURLToPath(new URL(`../../${p}`, import.meta.url));
const python = [root(".venv/Scripts/python.exe"), root(".venv/bin/python")].find(existsSync) ?? "python";
const tmp = mkdtempSync(join(tmpdir(), "daybook-"));
after(() => rmSync(tmp, { recursive: true, force: true }));
const template = root("templates/DayBook.xlsx");
const files = { master: join(tmp, "node", "DayBook.xlsx"), template, backups: join(tmp, "node", "backups") };
const sha = () => createHash("sha256").update(readFileSync(template)).digest("hex");

const entries = [
  { amazon: "PGVN-5001", name: "First Buyer", vch: "AMZ/1407/26-27", date: "2026-12-28", amount: "1499.00" },
  { amazon: "IN-5002", name: "Second Buyer", vch: "AMZ/1408/26-27", date: "2026-12-29", amount: "2079.50" },
  { amazon: "CJB1-5003", name: "third buyer", vch: "AMZ/1409/26-27", date: "2026-12-29", amount: "333.33" },
];
const add = (e) => appendInvoice({ invoice_number: e.amazon, billing: { name: e.name } },
  { invoice_no: e.vch, invoice_date: e.date }, files, new Decimal(e.amount));

test("DayBook matches Python, and duplicates are refused", async () => {
  const before = sha();
  assert.equal(await nextVoucherSerial(files), 1407);
  for (const e of entries) assert.equal((await add(e)).status, "appended");
  assert.equal((await add(entries[0])).status, "already_present");
  await assert.rejects(add({ ...entries[0], vch: "AMZ/1500/26-27" }), DuplicateInvoiceError);
  await assert.rejects(add({ ...entries[0], amazon: "PGVN-9999" }), DuplicateInvoiceError);

  const register = await readRegister(files.master);
  assert.equal(register.total.toFixed(2), "3911.83");
  assert.equal(register.last_serial, 1409);
  assert.equal(readdirSync(files.backups).length, 3);
  assert.equal(await findOriginal("PGVN-940", files), "AMZ/1328/26-27");
  assert.equal(await findOriginal("PGVN-5001", files), null);
  assert.equal(sha(), before, "the original template must not change");

  const { python: expected, node } = JSON.parse(execFileSync(python,
    ["-X", "utf8", fileURLToPath(new URL("daybook.py", import.meta.url)), files.master, tmp],
    { input: JSON.stringify(entries), maxBuffer: 1 << 26 }));
  const differ = Object.keys(expected.cells).flatMap((ref) =>
    Object.keys(expected.cells[ref]).filter((k) => JSON.stringify(expected.cells[ref][k]) !== JSON.stringify(node.cells[ref]?.[k]))
      .map((k) => `${ref}.${k}: ${JSON.stringify(expected.cells[ref][k])} vs ${JSON.stringify(node.cells[ref]?.[k])}`));
  assert.deepEqual(differ.slice(0, 20), []);
  for (const key of ["total_row", "merged", "widths", "heights"]) assert.deepEqual(node[key], expected[key], key);
});
