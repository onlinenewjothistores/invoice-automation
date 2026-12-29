// Port of src/pdf_extractor.py. Amounts stay as decimal.js values; dates are 'YYYY-MM-DD'.
import { readFileSync } from "node:fs";
import { Decimal, parseMoney, parsePercent } from "./gstCalculator.js";
import { readPdf } from "./pdfReader.js";

export class ExtractionError extends Error { name = "ExtractionError"; }

const CITY_LINE = /^(.+?),\s*([^,]+?),\s*(\d{6})$/;
const STATE_CODE = /State\/UT Code\s*:\s*(\d{1,2})/;
const search = (re, text) => (re.exec(text)?.[1] ?? "").trim();

/** Amazon prints dd.mm.yyyy; '/' and '-' are accepted too. */
function parseDate(value) {
  const m = /^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$/.exec(value);
  if (!m) return null;
  const [d, mo, y] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const date = new Date(Date.UTC(y, mo - 1, d));
  return date.getUTCMonth() === mo - 1 && date.getUTCDate() === d ? date.toISOString().slice(0, 10) : null;
}

const emptyAddress = () => ({ name: "", lines: [], city: "", state: "", pincode: "", country: "", state_code: "" });

/** lines = [name, street..., 'CITY, STATE, PIN', 'IN', 'State/UT Code: NN'] */
function parseAddressBlock(input) {
  const addr = emptyAddress();
  let lines = input.map((l) => l.trim()).filter(Boolean);
  const codeAt = lines.findIndex((l) => STATE_CODE.test(l));
  if (codeAt >= 0) {
    addr.state_code = STATE_CODE.exec(lines[codeAt])[1].padStart(2, "0");
    lines = lines.slice(0, codeAt);
  }
  if (!lines.length) return addr;
  addr.name = lines[0];
  const body = lines.slice(1);
  const pinAt = body.findLastIndex((l) => /\b\d{6}$/.test(l)); // 'CITY, STATE, PIN' may wrap onto two lines
  let match = null, start = null;
  if (pinAt >= 0) {
    match = CITY_LINE.exec(body[pinAt]);
    start = pinAt;
    if (!match && pinAt > 0) {
      match = CITY_LINE.exec(`${body[pinAt - 1]} ${body[pinAt]}`);
      start = pinAt - 1;
    }
  }
  if (!match) {
    addr.lines = body;
    return addr;
  }
  [addr.city, addr.state, addr.pincode] = [match[1].trim(), match[2].trim(), match[3]];
  addr.lines = body.slice(0, start).map((l) => l.replace(/,+$/, "").trim());
  addr.country = body[pinAt + 1] ?? "";
  return addr;
}

function blockBetween(lines, label, stops) {
  const start = lines.findIndex((l) => l.includes(label));
  if (start < 0) return [];
  const first = lines[start].slice(lines[start].indexOf(label) + label.length).replace(/^[ :]+/, "").trim();
  const out = first ? [first] : [];
  for (const line of lines.slice(start + 1)) {
    if (stops.some((re) => re.test(line))) break;
    out.push(line);
    if (STATE_CODE.test(line)) break;
  }
  return out;
}

function extractSeller(left, text) {
  const seller = { name: "", address_lines: [], pan: "", gstin: "" };
  const start = left.findIndex((l) => l.startsWith("Sold By"));
  if (start >= 0) {
    let block = [];
    for (const line of left.slice(start + 1)) {
      if (["PAN No", "GST Registration", "Order Number", "Dynamic QR"].some((p) => line.startsWith(p))) break;
      block.push(line.replace(/^\*+/, "").trim());
    }
    block = block.filter(Boolean);
    if (block.length) [seller.name, ...seller.address_lines] = block;
  }
  seller.pan = search(/PAN No\s*:\s*([A-Z]{5}\d{4}[A-Z])/, text);
  seller.gstin = search(/GST Registration No\s*:\s*(\d{2}[A-Z0-9]{13})/, text);
  return seller;
}

const HEADER_KEYS = {
  "sl. no": "sl", "sl no": "sl", description: "description", "unit price": "unit_price", discount: "discount",
  qty: "qty", quantity: "qty", "net amount": "net_amount", "tax rate": "tax_rate", "tax type": "tax_type",
  "tax amount": "tax_amount", "total amount": "total_amount",
};
const ASIN_SKU = /\b(B0[A-Z0-9]{8})\b\s*(?:\(\s*(.+?)\s*\))?\s*$/;

function headerMap(row) {
  const cols = {};
  row.forEach((cell, i) => {
    const key = (cell ?? "").replace(/\s+/g, " ").trim().toLowerCase();
    if (Object.hasOwn(HEADER_KEYS, key)) cols[HEADER_KEYS[key]] = i;
  });
  return "description" in cols && "net_amount" in cols && "total_amount" in cols ? cols : null;
}

const cellValues = (row, cols, key) =>
  key in cols ? (row[cols[key]] ?? "").split("\n").map((v) => v.trim()).filter(Boolean) : [];

/** One table row -> product line + any stacked charge lines (e.g. Shipping Charges). */
export function parseItemRow(row, cols) {
  const get = (key) => cellValues(row, cols, key);
  const desc = get("description");
  const unitPrices = get("unit_price").map(parseMoney);
  const discounts = get("discount").map(parseMoney);
  const qtys = get("qty").map((v) => new Decimal(v));
  const nets = get("net_amount").map(parseMoney);
  const rates = get("tax_rate").map(parsePercent);
  const types = get("tax_type").map((v) => v.toUpperCase());
  const taxAmounts = get("tax_amount").map(parseMoney);
  const totals = get("total_amount").map(parseMoney);

  const n = nets.length || 1;
  const hsnAt = desc.findIndex((l) => l.toUpperCase().startsWith("HSN"));
  let product, hsn = "", charges;
  if (hsnAt >= 0) {
    product = desc.slice(0, hsnAt);
    hsn = desc[hsnAt].slice(desc[hsnAt].indexOf(":") + 1).trim();
    charges = desc.slice(hsnAt + 1);
  } else {
    const split = desc.length - (n - 1);
    [product, charges] = [desc.slice(0, split), desc.slice(split)];
  }
  if (!(types.length === taxAmounts.length && types.length === rates.length) || (types.length && types.length % n)) {
    throw new ExtractionError("Tax columns could not be aligned with line values.");
  }
  const per = types.length / n;

  return Array.from({ length: n }, (_, i) => {
    let item;
    if (i === 0) {
      const description = product.join(" ");
      const m = ASIN_SKU.exec(description);
      item = { description, hsn, kind: "product", quantity: qtys[0] ?? null, asin: m?.[1] ?? "", sku: m?.[2] ?? "" };
    } else {
      item = { description: charges[i - 1] ?? "", hsn: "", kind: "charge", quantity: null, asin: "", sku: "" };
    }
    return {
      ...item,
      unit_price: unitPrices[i] ?? null, discount: discounts[i] ?? null,
      net_amount: nets[i] ?? null, total_amount: totals[i] ?? null,
      taxes: Array.from({ length: per }, (_, k) => k + i * per)
        .map((j) => ({ tax_type: types[j], rate: rates[j], amount: taxAmounts[j] })),
      include: true, source_description: "", unit: "",
    };
  });
}

function extractItems(pages, invoice) {
  let cols = null;
  for (const row of pages.flatMap((p) => p.tables).flat()) {
    const header = headerMap(row);
    if (header) { cols = header; continue; }
    if (!cols) continue;
    const first = (row[0] ?? "").trim();
    if (/^\d+$/.test(first)) invoice.items.push(...parseItemRow(row, cols));
    else if (first.toUpperCase().startsWith("TOTAL")) {
      invoice.source_tax_total = "tax_amount" in cols ? parseMoney(row[cols.tax_amount]) : null;
      invoice.source_grand_total = parseMoney(row[cols.total_amount]);
    }
  }
  if (!cols) throw new ExtractionError("Line-item table (Description / Net Amount / Total Amount) not found.");
}

/** `source` is a file path or the PDF bytes. */
export function extractInvoice(source) {
  const pages = readPdf(typeof source === "string" ? readFileSync(source) : source);
  const text = pages.map((p) => p.text).join("\n");
  const left = pages.flatMap((p) => p.leftLines);
  const right = pages.flatMap((p) => p.rightLines);
  if (!text.includes("Sold By") || !text.includes("Billing Address")) {
    throw new ExtractionError("This does not look like an Amazon Tax Invoice (no 'Sold By' / 'Billing Address').");
  }
  const rightText = right.join("\n");
  const invoice = {
    seller: extractSeller(left, text),
    billing: parseAddressBlock(blockBetween(right, "Billing Address", [/Shipping Address/, /Place of supply/])),
    shipping: parseAddressBlock(blockBetween(right, "Shipping Address", [/Place of supply/, /Place of delivery/])),
    order_number: search(/Order Number\s*:\s*([0-9-]+)/, text),
    order_date: parseDate(search(/Order Date\s*:\s*([0-9./-]+)/, text)),
    invoice_number: search(/Invoice Number\s*:\s*(\S+)/, text),
    invoice_details: search(/Invoice Details\s*:\s*(\S+)/, text),
    invoice_date: parseDate(search(/Invoice Date\s*:\s*([0-9./-]+)/, text)),
    place_of_supply: search(/Place of supply\s*:\s*(.+)/, rightText),
    place_of_delivery: search(/Place of delivery\s*:\s*(.+)/, rightText),
    items: [], source_tax_total: null, source_grand_total: null,
    amount_in_words: search(/Amount in Words\s*:\s*\n?(.+?)(?:\n|$)/, text),
    page_count: pages.length,
  };
  extractItems(pages, invoice);
  return invoice;
}
