// For every sample PDF: same invoice after the output rules, same totals, same warnings, and the same words at the
// same places on the GST PDF. Failures name the file and field only.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import * as mupdf from "mupdf";
import { buildDocument } from "../src/document.js";
import { parseFilename } from "../src/filenameParser.js";
import { applyOutputRules } from "../src/goods.js";
import { Decimal } from "../src/gstCalculator.js";
import { extractInvoice } from "../src/pdfExtractor.js";
import { renderPdf } from "../src/pdfGenerator.js";
import { validateAll } from "../src/validator.js";

const root = (p) => fileURLToPath(new URL(`../../${p}`, import.meta.url));
const python = [root(".venv/Scripts/python.exe"), root(".venv/bin/python")].find(existsSync) ?? "python";
const dir = root("input/invoices");
const files = existsSync(dir) ? readdirSync(dir).filter((f) => /\.pdf$/i.test(f)).map((f) => `${dir}/${f}`) : [];

function differences(a, b, path = "") {
  if (a instanceof Decimal) return typeof b === "string" && a.equals(b) ? [] : [path];
  if (a === null || typeof a !== "object") return a === b ? [] : [path];
  if (b === null || typeof b !== "object") return [path];
  return [...new Set([...Object.keys(a), ...Object.keys(b)])]
    .flatMap((k) => differences(a[k], b[k], path ? `${path}.${k}` : k));
}

function placedWords(bytes) {
  const doc = mupdf.Document.openDocument(bytes, "application/pdf");
  const out = [];
  for (let n = 0; n < doc.countPages(); n++) {
    let word = null;
    doc.loadPage(n).toStructuredText("preserve-whitespace").walk({
      onChar(c, [x, y], _font, _size, quad) {
        if (/\s/.test(c)) { word = null; return; }
        if (!word || Math.abs(y - word.y) > 1 || x - word.end > 1.5 || x < word.x) out.push((word = { text: "", page: n, x, y }));
        word.text += c;
        word.end = quad[2];
      },
    });
  }
  return out;
}

function missingWords(expected, actual) {
  const left = [...actual];
  return expected.filter((e) => {
    const i = left.findIndex((a) => a.text === e.text && a.page === e.page && Math.abs(a.x - e.x) < 1.5 && Math.abs(a.y - e.y) < 1);
    if (i < 0) return true;
    left.splice(i, 1);
    return false;
  }).length + left.length;
}

test(`rules, totals, warnings and GST PDF match Python (${files.length} files)`, { skip: !files.length }, async () => {
  const expected = JSON.parse(execFileSync(python, ["-X", "utf8", fileURLToPath(new URL("documents.py", import.meta.url))],
    { input: JSON.stringify(files), maxBuffer: 1 << 28 }));
  const failures = [];
  for (const [i, file] of files.entries()) {
    const invoice = extractInvoice(file);
    applyOutputRules(invoice);
    const document = buildDocument(invoice, { invoice_no: "AMZ/1500/26-27", invoice_date: "2026-12-29", mode_of_payment: "" });
    const found = [
      ...differences(invoice, expected[i].invoice, "invoice"),
      ...differences(document, expected[i].document, "document"),
      ...differences(validateAll(invoice, parseFilename(file)), expected[i].issues, "issues"),
    ];
    const words = missingWords(placedWords(Buffer.from(expected[i].pdf, "base64")), placedWords(await renderPdf(document)));
    if (words) found.push(`pdf: ${words} word(s) differ or moved`);
    if (found.length) failures.push(`${file.split("/").pop()}: ${found.slice(0, 8).join(", ")}`);
  }
  assert.equal(failures.length, 0, `${failures.length} file(s) differ\n${failures.join("\n")}`);
});
