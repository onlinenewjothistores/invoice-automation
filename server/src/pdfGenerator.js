// Port of src/pdf_generator.py (ReportLab) to PDFKit. Same coordinates, measured in points from the top edge.
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import PDFDocument from "pdfkit";
import * as config from "./config.js";
import { fmtMoney, fmtQty } from "./gstCalculator.js";

const PAGE_W = 595.2755905511812, PAGE_H = 841.8897637795277;
const LAVENDER = "#e0ddff";
const X0 = 23, X1 = 571, REG = "Helvetica", BOLD = "Helvetica-Bold", FS = 8, LH = 9.5;
const ITEM_COLS = [23, 40, 259, 286, 341, 385, 412, 439, 505, 571];
const TABLE_END = 670, CONT_END = 800, ADDRESS_MIN_SCALE = 0.8, SIGN_RIGHT = 560.5, TEXT_SCALE = 0.935, ADDRESS_W = 298;
const DESC_MIN_SCALE = 0.77, DESC_W = ITEM_COLS[2] - 43 - 3;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const ICONS = fileURLToPath(new URL("../../templates/reference/icons/", import.meta.url));

export class PDFGenerationError extends Error { name = "PDFGenerationError"; }

/** '₹' is not in Helvetica: Arial where present (Windows), otherwise the bundled DejaVu. */
function rupeeFont() {
  if (existsSync("C:/Windows/Fonts/arialbd.ttf")) return "C:/Windows/Fonts/arialbd.ttf";
  return createRequire(import.meta.url).resolve("dejavu-fonts-ttf/ttf/DejaVuSans-Bold.ttf");
}

function setFont(doc, font, size) {
  doc.font(font === "Rupee" ? rupeeFont() : font).fontSize(size);
  if (doc._font.font?.getKernPair) doc._font.font.getKernPair = () => 0; // ReportLab does not kern
}

function stringWidth(doc, s, font, size) {
  setFont(doc, font, size);
  return doc.widthOfString(s, { horizontalScaling: 100 });
}

/** Greedy word wrap, like ReportLab's simpleSplit. */
function split(doc, text, font, size, maxWidth) {
  const lines = [];
  let line = "";
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const next = line ? `${line} ${word}` : word;
    if (line && stringWidth(doc, next, font, size) > maxWidth) {
      lines.push(line);
      line = word;
    } else line = next;
  }
  if (line) lines.push(line);
  return lines;
}

function pen(doc) {
  const draw = (x, top, s, font, size, scale, align) => {
    const width = stringWidth(doc, s, font, size) * scale;
    const at = align === "right" ? x - width : align === "center" ? x - width / 2 : x;
    if (s) doc.fillColor("black").text(s, at, top + size * 0.76,
      { lineBreak: false, baseline: "alphabetic", horizontalScaling: scale * 100 });
  };
  const p = {
    text: (x, top, s, { font = REG, size = FS, align = "left" } = {}) => draw(x, top, s, font, size, TEXT_SCALE, align),
    fit: (x, top, s, maxW, { font = REG, size = FS } = {}) => {
      const width = stringWidth(doc, s, font, size);
      draw(x, top, s, font, size, width ? Math.min(TEXT_SCALE, maxW / width) : TEXT_SCALE, "left");
    },
    line: (x0, y0, x1, y1) => doc.moveTo(x0, y0).lineTo(x1, y1).lineWidth(0.5).stroke("black"),
    hline: (top, x0 = X0, x1 = X1) => p.line(x0, top, x1, top),
    vline: (x, top0, top1) => p.line(x, top0, x, top1),
    fill: (x0, top0, x1, top1) => doc.rect(x0, top0, x1 - x0, top1 - top0).fill(LAVENDER),
    icon: (name, x0, top0, x1, top1) => {
      const path = `${ICONS}${name}.png`;
      if (existsSync(path)) doc.image(path, x0, top0, { width: x1 - x0, height: top1 - top0 });
    },
    money: (xRight, top, value, { rupee = false } = {}) => {
      const s = fmtMoney(value);
      p.text(xRight, top, s, { font: BOLD, align: "right" });
      if (rupee) {
        const w = stringWidth(doc, s, BOLD, FS) * TEXT_SCALE + 2;
        p.text(xRight - w, top, "₹", { font: "Rupee", align: "right" });
      }
    },
  };
  return p;
}

const bold = { font: BOLD }, centre = { align: "center" }, right = { align: "right" };
const boldRight = { font: BOLD, align: "right" };

function header(doc, p, d) {
  const co = d.company;
  p.fill(X0, 17, X1, 31);
  p.text(292.4, 20, "Tax Invoice", { font: BOLD, align: "center" });
  p.fill(X0, 32, X1, 72);
  p.text(290.6, 37.8, co.name, { font: BOLD, size: 16, align: "center" });
  p.text(288.5, 53, co.address, centre);
  p.text(293.9, 62, co.address_line2, centre);
  p.hline(72);
  p.fill(X0, 72, X1, 101);
  p.icon("gstin", 88, 75, 99, 86);
  p.text(110, 76, "GSTIN/UIN:");
  p.text(159, 76, co.gstin);
  p.icon("phone", 331, 75, 342, 86);
  p.text(353, 76, "Contact:");
  p.fit(389, 76, co.contact, 106);
  p.icon("email", 331, 87, 342, 98);
  p.text(353, 88, "E-Mail:");
  p.text(384, 88, co.email);
  p.hline(101);

  p.fill(X0, 104, 351, 113);
  p.text(26, 105, "Buyer (Bill to)", bold);
  let top = 115;
  for (const line of split(doc, d.buyer_title, BOLD, FS, 325)) { p.text(26, top, line, bold); top += 9; }
  for (const line of split(doc, d.buyer_address, REG, FS, ADDRESS_W / ADDRESS_MIN_SCALE)) { p.fit(26, top, line, ADDRESS_W); top += 9; }
  if (d.buyer_state_line) { p.text(26, top, d.buyer_state_line); top += 10; }
  p.text(26, top, "State Name:");
  p.text(77, top, d.state_name);
  p.text(128, top, "Code:");
  p.text(155, top, d.state_code);
  top += 9;
  p.text(26, top, "Place of Supply:");
  p.text(90, top, d.place_of_supply);
  top += 11;

  const [y, m, day] = d.invoice_date.split("-").map(Number);
  p.text(360, 105, "Invoice No.:");
  p.text(408, 105, d.invoice_no, bold);
  p.text(360, 115, "Dated:");
  p.text(390, 115, `${day}-${MONTHS[m - 1]}-${String(y % 100).padStart(2, "0")}`, bold);
  p.text(360, 124, "Mode/Terms of Payment:");
  if (d.mode_of_payment) p.text(455, 124, d.mode_of_payment, bold);
  return Math.max(163, top);
}

function itemsFrame(p, t, end) {
  p.fill(X0, t, X1, t + 18);
  p.hline(t);
  p.hline(t + 18);
  const c = ITEM_COLS;
  p.text(26, t + 1, "Sl");
  p.text(26, t + 10, "No.", { size: 6.5 });
  p.text((c[1] + c[2]) / 2, t + 1, "Description of Goods", centre);
  p.text(264, t + 1, "GST");
  p.text(264, t + 10, "Rate");
  [[3, "Quantity"], [4, "Rate"], [5, "per"], [7, "Disc Amt"], [8, "Amount"]]
    .forEach(([i, label]) => p.text((c[i] + c[i + 1]) / 2, t + 1, label, centre));
  p.text((c[6] + c[7]) / 2, t + 1.5, "Disc. %", { size: 6.5, align: "center" });
  for (const x of c) p.vline(x, t, end + 10);
  p.hline(end);
  p.hline(end + 10);
}

const descLines = (doc, text) =>
  stringWidth(doc, text, BOLD, FS) * DESC_MIN_SCALE <= DESC_W ? [text] : split(doc, text, BOLD, FS, DESC_W / DESC_MIN_SCALE);
const blockHeight = (doc, line) => Math.max(1, descLines(doc, line.description).length) * LH + 1;

function drawItem(doc, p, top, line, defaultUnit) {
  const unit = line.unit || defaultUnit;
  const c = ITEM_COLS;
  p.text(c[1] - 3, top, String(line.sl), right);
  descLines(doc, line.description).forEach((s, i) => p.fit(43, top + i * LH, s, DESC_W, bold));
  if (!line.gst_rate.isZero()) p.text(265, top, `${fmtQty(line.gst_rate)} %`);
  if (line.quantity !== null) {
    p.text(c[4] - 2, top, `${fmtQty(line.quantity)} ${unit}`, boldRight);
    p.text((c[5] + c[6]) / 2, top, unit, centre);
  }
  if (line.rate !== null) p.text(c[5] - 6, top, fmtMoney(line.rate), right);
  if (line.disc_amount) p.text(c[8] - 2, top, fmtMoney(line.disc_amount), right);
  p.money(c[9] - 3, top, line.amount);
  return top + blockHeight(doc, line);
}

function bottom(p, d, b) {
  const c = ITEM_COLS;
  p.text(c[2] - 4, b + 2, "Total", boldRight);
  p.text(c[4] - 2, b + 2, `${fmtQty(d.total_quantity)} ${d.unit}`.trim(), boldRight);
  p.money(c[9] - 3, b + 2, d.grand_total, { rupee: true });

  p.fill(X0, b + 11, X1, b + 20);
  p.text(26, b + 11, "Amount Chargeable (in words):");
  p.text(144, b + 12, d.amount_words, bold);
  p.text(568, b + 11, "E. & O.E", right);
  p.vline(X0, b + 10, b + 20);
  p.vline(X1, b + 10, b + 20);
  p.hline(b + 20);

  const igst = d.tax_mode === "IGST";
  const xs = igst ? [23, 330, 396, 439, 505, 571] : [23, 235, 300, 335, 400, 435, 505, 571];
  const kinds = igst ? ["IGST"] : ["CGST", "SGST"];
  const mid = (a, z) => (xs.at(a) + xs.at(z)) / 2;
  const t = b + 22;
  p.fill(X0, t + 1, X1, t + 10);
  p.hline(t);
  p.hline(t + 10);
  p.text(297, t + 2, "Tax Analysis", { font: BOLD, align: "center" });
  const h = t + 10;
  p.text(mid(0, 1), h + 1, "HSN/SAC", centre);
  p.text(mid(1, 2), h + 1, "Taxable", centre);
  p.text(mid(1, 2), h + 11, "Value", centre);
  kinds.forEach((kind, k) => {
    const [a, m, z] = xs.slice(2 + 2 * k, 5 + 2 * k);
    p.text((a + z) / 2, h + 1, kind === "SGST" ? "SGST/UTGST" : kind, centre);
    p.hline(h + 9, a, z);
    p.text((a + m) / 2, h + 11, "Rate", centre);
    p.text((m + z) / 2, h + 11, "Amount", centre);
  });
  p.text(mid(-2, -1), h + 1, "Total", centre);
  p.text(mid(-2, -1), h + 11, "Tax Amount", centre);
  let r = h + 19;
  p.hline(r);
  for (const row of d.tax_rows) {
    p.text(26, r + 1, row.hsn);
    p.text(xs[2] - 2, r + 1, fmtMoney(row.taxable), right);
    kinds.forEach((kind, k) => {
      const [rate, amount] = row.components[kind] ?? [null, null];
      p.text(xs[3 + 2 * k] - 4, r + 1, rate === null ? "" : `${fmtQty(rate)}%`, right);
      p.text(xs[4 + 2 * k] - 2, r + 1, fmtMoney(amount), right);
    });
    p.text(xs.at(-1) - 3, r + 1, fmtMoney(row.total_tax), right);
    r += 9;
  }
  p.hline(r);
  p.text(xs[1] - 2, r + 2, "Total", boldRight);
  p.text(xs[2] - 2, r + 2, fmtMoney(d.taxable_total), boldRight);
  kinds.forEach((kind, k) => p.text(xs[4 + 2 * k] - 2, r + 2, fmtMoney(d.tax_totals[kind]), boldRight));
  p.text(xs.at(-1) - 3, r + 2, fmtMoney(d.tax_total), boldRight);
  p.hline(r + 10);
  const mids = new Set(kinds.map((_, k) => xs[3 + 2 * k]));
  for (const x of xs.slice(1, -1)) p.vline(x, mids.has(x) ? h + 9 : h, r + 10);
  const w = r + 10;
  p.fill(X0, w + 1, 118, w + 10);
  p.text(26, w + 2, "Tax Amount (in words):", bold);
  p.text(122, w + 2, d.tax_words, bold);
  p.hline(w + 11);
  p.vline(X0, t, w + 11);
  p.vline(X1, t, w + 11);

  const s = w + 14;
  p.text(26, s, "Declaration", bold);
  p.fit(26, s + 9, config.DECLARATION_TEXT, 388);
  p.text(SIGN_RIGHT, s + 19, `for ${d.company.name}`, boldRight);
  p.text(26, s + 53, "Customer\u2019s Seal and Signature", bold);
  p.text(SIGN_RIGHT + 1.5, s + 52, "Authorised Signatory", boldRight);
  p.text(288.8, s + 63, config.FOOTER_TEXT, centre);
}

function plan(doc, d, tableTop) {
  const lastEnd = TABLE_END - (Math.max(1, d.tax_rows.length) - 1) * 9;
  const bodyTop = tableTop + 19;
  const pages = [];
  let current = [], y = bodyTop;
  for (const line of d.lines) {
    const h = blockHeight(doc, line);
    if (y + h > CONT_END - 12 && current.length) {
      pages.push({ lines: current, last: false });
      current = [];
      y = bodyTop;
    }
    current.push(line);
    y += h;
  }
  if (y + 10.5 + LH * Object.keys(d.tax_totals).length > lastEnd - 2 && current.length) {
    pages.push({ lines: current, last: false });
    current = [];
  }
  pages.push({ lines: current, last: true });
  return { pages, lastEnd };
}

const newDocument = (info) => new PDFDocument({ size: [PAGE_W, PAGE_H], margin: 0, autoFirstPage: false, info });

export function renderPdf(d) {
  const probeDoc = newDocument({});
  probeDoc.addPage();
  const probe = header(probeDoc, pen(probeDoc), d);
  const { pages, lastEnd } = plan(probeDoc, d, probe);
  if (lastEnd - (probe + 19) < 40) throw new PDFGenerationError("Buyer block / tax analysis too large for the page layout.");

  const doc = newDocument({ Title: `Tax Invoice ${d.invoice_no}`, Author: d.company.name });
  const chunks = [];
  const done = new Promise((resolve, reject) => {
    doc.on("data", (c) => chunks.push(c));
    doc.on("end", () => resolve(Buffer.concat(chunks)));
    doc.on("error", reject);
  });
  const p = pen(doc);
  pages.forEach((page, i) => {
    doc.addPage();
    const t = header(doc, p, d);
    const end = page.last ? lastEnd : CONT_END;
    itemsFrame(p, t, end);
    let y = t + 19;
    for (const line of page.lines) y = drawItem(doc, p, y, line, d.unit);
    if (page.last) {
      y += 10.5;
      for (const [kind, amount] of Object.entries(d.tax_totals)) {
        const label = kind === "SGST" && Object.keys(d.tax_totals).length > 1 ? "SGST/UTGST" : kind;
        p.text(ITEM_COLS[2] - 7, y, label, boldRight);
        p.money(ITEM_COLS[9] - 3, y, amount);
        y += LH;
      }
      bottom(p, d, end);
    } else p.text(ITEM_COLS[9] - 3, end + 2, `continued to page ${i + 2}`, right);
    if (pages.length > 1) p.text(568, 8, `Page ${i + 1} of ${pages.length}`, { size: 6.5, align: "right" });
  });
  doc.end();
  return done;
}
