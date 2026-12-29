// Every PDF in input/invoices must give the same data in Node as in Python. Skipped where there are no PDFs.
// Failures name the file and the field only, so customer details are not printed.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { Decimal } from "../src/gstCalculator.js";
import { extractInvoice } from "../src/pdfExtractor.js";

const root = (p) => fileURLToPath(new URL(`../../${p}`, import.meta.url));
const python = [root(".venv/Scripts/python.exe"), root(".venv/bin/python")].find(existsSync) ?? "python";
const dir = root("input/invoices");
const files = existsSync(dir) ? readdirSync(dir).filter((f) => /\.pdf$/i.test(f)).map((f) => `${dir}/${f}`) : [];

/** Field paths where the two differ. Amounts are compared as numbers ("18" = "18.0"). */
function differences(a, b, path = "") {
  if (a instanceof Decimal) return typeof b === "string" && a.equals(b) ? [] : [path];
  if (a === null || typeof a !== "object") return a === b ? [] : [path];
  if (b === null || typeof b !== "object") return [path];
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  return [...keys].flatMap((k) => differences(a[k], b[k], path ? `${path}.${k}` : k));
}

test(`PDF extraction matches Python (${files.length} files)`, { skip: !files.length }, () => {
  const expected = JSON.parse(execFileSync(python, ["-X", "utf8", fileURLToPath(new URL("extract.py", import.meta.url))],
    { input: JSON.stringify(files), maxBuffer: 1 << 26 }));
  const failures = files.flatMap((file, i) => {
    let actual;
    try { actual = extractInvoice(file); } catch (e) { actual = { error: e.message }; }
    const diff = differences(actual, expected[i]);
    return diff.length ? [`${file.split("/").pop()}: ${diff.join(", ")}`] : [];
  });
  assert.equal(failures.length, 0, `${failures.length} file(s) differ\n${failures.join("\n")}`);
});
