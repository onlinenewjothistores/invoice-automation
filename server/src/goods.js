// "Description of Goods" from the Amazon title, and the charge rules (src/field_mapper.py, src/invoice_processor.py).
import * as config from "./config.js";
import { Decimal, q2 } from "./gstCalculator.js";

const ASIN_TAIL = /\|?\s*\bB0[A-Z0-9]{8}\b.*$/;
const MATERIALS = [["POLYPROPYLENE", /poly\s*propylene/], ["POLYCARBONATE", /poly\s*carbonate/], ["ABS", /\babs\b/],
  ["ALUMINIUM", /alumin(?:i)?um/], ["NYLON", /\bnylon\b/], ["POLYESTER", /\bpolyester\b/]];
const SOFT_WORDS = /\bsoft[\s-]*(?:case|cases|sided|side|luggage|bag|bags|shell|body)\b|\bsoftcase\b/;
const HARD_WORDS = /\bhard[\s-]*(?:case|cases|sided|side|shell)\b|\bhardcase\b/;
const SIZE_WORDS = { small: 20, medium: 24, large: 28 };
const bucket = (n) => (n >= 20 && n <= 22 ? 20 : n >= 23 && n <= 25 ? 24 : n >= 26 && n <= 28 ? 28 : null);
const fromCm = (n) => (n <= 60 ? 20 : n <= 70 ? 24 : 28);

function softSizeInches(title) {
  const low = (title || "").toLowerCase();
  const notes = [], found = {};
  const inch = /\b(\d{2})\s*(?:inch(?:es)?|in\b|")/.exec(low);
  if (inch) {
    const band = bucket(Number(inch[1]));
    if (band) found.inch = band;
    else notes.push(`${inch[1]} inch is outside the soft-case sizes (20-22 small, 23-25 medium, 26-28 large).`);
  }
  const word = /\b(small|medium|large)\s+size\b/.exec(low);
  if (word) found.word = SIZE_WORDS[word[1]];
  const cm = /\b(\d{2,3})\s*cm\b/.exec(low);
  if (cm) found.cm = fromCm(Number(cm[1]));
  if (new Set(Object.values(found)).size > 1) {
    notes.push(`Size in the title is not consistent (${Object.entries(found).map(([k, v]) => `${k}: ${v} inch`).join(", ")}) – please confirm the size.`);
  }
  const size = found.inch || found.word || found.cm || null;
  if (size === null && !notes.length) notes.push("Size (inch, small / medium / large, or cm) not found in the title.");
  return [size, notes];
}

const SOFT_STOCK_ITEMS = ["SOFT LUGGAGE 20INCH", "SOFT LUGGAGE 24INCH", "SOFT LUGGAGE 28INCH", "SOFT LUGGAGE 2PCS",
  "SOFT LUGGAGE 2PCS SET 20 & 24 INCH", "SOFT LUGGAGE 2PCS SETS", "SOFT LUGGAGE-3001", "SOFT LUGGAGE-3005",
  "SOFT LUGGAGE-3008", "SOFT LUGGAGE 3PCS SET NXST15 STANDARD", "SOFT LUGGAGE 3PCS SET NXST80 STANDARD",
  "SOFT LUGGAGE 3PCS SETS"];
const PC_STOCK_ITEMS = ["PC LUGGAGE 12INCH", "PC Luggage 14inch", "PC LUGGAGE 20INCH", "PC LUGGAGE 2PCS SET",
  "PC LUGGAGE 2PCS SET(22/26)", "PC LUGGAGE 2PCS SET STANDARD", "PC LUGGAGE 3PCS SETS AMERICAN TRAVELLER",
  "PC LUGGAGE 4 PCS SETS", "PC LUGGAGE BAG 20 INCH", "PC LUGGAGE BAG 24", "PC LUGGAGE BAG 28 INCH",
  "PC LUGGAGE BAG 28 INCH ECONOMY", "PC LUGGAGE BAG 2PCS (20/24)", "PC LUGGAGE BAG 2 PCS SET (21/25)",
  "PC LUGGAGE BAG 3PCS SET", "PC LUGGAGE BAG 5PCS SET", "PC LUGGAGE BAGS 3PCS SET (19/23/27)",
  "PC LUGGAGE BAGS 3PCS SET(20/24/28)"];
const PC_SINGLE = { 20: "PC LUGGAGE 20INCH", 24: "PC LUGGAGE BAG 24", 28: "PC LUGGAGE BAG 28 INCH" };
const PC_SET = { 2: "PC LUGGAGE 2PCS SET", 4: "PC LUGGAGE 4 PCS SETS", 5: "PC LUGGAGE BAG 5PCS SET" };

function single(g, title) {
  const [size, notes] = softSizeInches(title);
  g.size_inches = size;
  g.review.push(...notes);
  return size;
}

function softStockItem(g, title) {
  let text = "SOFT LUGGAGE";
  if (g.pieces === 1) {
    const size = single(g, title);
    if (size) text = `SOFT LUGGAGE ${size}INCH`;
  } else if (g.pieces === 2) {
    const sizes = [...new Set([...title.toLowerCase().matchAll(/\b(\d{2,3})\s*cm\b/g)].map((m) => fromCm(Number(m[1]))))].sort();
    text = String(sizes) === "20,24" ? "SOFT LUGGAGE 2PCS SET 20 & 24 INCH" : "SOFT LUGGAGE 2PCS SETS";
  } else if (g.pieces === 3) {
    const model = /\bNXST(15|80)\b/.exec(title.toUpperCase());
    text = model ? `SOFT LUGGAGE 3PCS SET NXST${model[1]} STANDARD` : "SOFT LUGGAGE 3PCS SETS";
  } else if (g.pieces) text = `SOFT LUGGAGE ${g.pieces}PCS SETS`;
  if (!SOFT_STOCK_ITEMS.includes(text)) g.review.push(`'${text}' is not one of the Tally soft-case stock items – please choose the right item.`);
  return text;
}

function pcStockItem(g, title) {
  let text;
  if (g.pieces === 1) text = PC_SINGLE[single(g, title)] ?? "PC LUGGAGE";
  else if (g.pieces === 3) text = "PC LUGGAGE 3PCS SETS" + (g.brand ? ` ${g.brand}` : "");
  else text = PC_SET[g.pieces] ?? `PC LUGGAGE ${g.pieces}PCS SETS`;
  if (!PC_STOCK_ITEMS.includes(text)) g.review.push(`'${text}' is not one of the Tally PC stock items – please choose the right item.`);
  return text;
}

const BRANDS = ["AMERICAN TRAVELLER", "SKYCARRY"];
const NUM_WORDS = { two: 2, three: 3, four: 4, five: 5, six: 6 };

export function goodsDescription(title) {
  const t = (title || "").replace(ASIN_TAIL, "");
  const low = t.toLowerCase();
  const g = { text: "", material: "", product_type: "", pieces: null, brand: "", size_inches: null, case_kind: "PC", review: [] };
  g.material = MATERIALS.find(([, re]) => re.test(low))?.[0] ?? "";
  if (SOFT_WORDS.test(low)) {
    g.case_kind = "SOFT";
    if (HARD_WORDS.test(low)) {
      g.case_kind = "PC";
      g.review.push("Title mentions both hard and soft case – please confirm PC / SOFT.");
    }
  }
  if (/\b(luggage|trolley\s*bags?|suitcases?)\b/.test(low)) g.product_type = "LUGGAGE";
  else g.review.push("Product type (luggage / trolley bag / suitcase) not found in the title.");

  const m = /\bset\s+of\s+(\d+|two|three|four|five|six)\b/.exec(low)
    || /\b(\d+)\s*(?:pcs|pieces|piece|pc)\s*(?:luggage\s*)?set\b/.exec(low)
    || /\b(\d+)\s*-?\s*(?:pcs|pieces)\b/.exec(low);
  if (m) g.pieces = /^\d+$/.test(m[1]) ? Number(m[1]) : NUM_WORDS[m[1]];
  else if (g.product_type && /\b(trolley\s*bag|suitcase|luggage)\b/.test(low) && !low.split(/\s+/).includes("set")) g.pieces = 1;
  else g.review.push("Number of pieces not found in the title.");

  const upper = t.toUpperCase().replace(/\s+/g, " ");
  g.brand = BRANDS.find((b) => upper.includes(b)) ?? "";
  if (!g.brand) g.review.push("Brand not found in the title.");
  else if (g.brand !== "AMERICAN TRAVELLER") g.review.push(`Brand is ${g.brand}, not AMERICAN TRAVELLER – please confirm.`);

  if (g.case_kind === "SOFT") g.text = softStockItem(g, t);
  else if (g.pieces !== null && g.product_type) g.text = pcStockItem(g, t);
  else g.text = [g.case_kind, g.product_type, g.brand].filter(Boolean).join(" ");
  return g;
}

export const goodsUnit = (pieces) => (pieces && pieces > 1 ? "SET" : config.UNIT_OF_MEASURE);

const ZERO = new Decimal(0);
const rateKey = (item) => item.taxes.map((t) => `${t.tax_type}:${t.rate}`).sort().join("|");

function mergeCharge(product, charge) {
  if (rateKey(product) !== rateKey(charge) || product.quantity === null || product.quantity.isZero()) return false;
  product.unit_price = q2((product.unit_price ?? ZERO).plus((charge.unit_price ?? ZERO).div(product.quantity)));
  if (charge.discount && !charge.discount.isZero()) product.discount = (product.discount ?? ZERO).plus(charge.discount);
  product.net_amount = (product.net_amount ?? ZERO).plus(charge.net_amount ?? ZERO);
  product.total_amount = (product.total_amount ?? ZERO).plus(charge.total_amount ?? ZERO);
  for (const t of product.taxes) {
    t.amount = t.amount.plus(charge.taxes.find((c) => c.tax_type === t.tax_type && c.rate.equals(t.rate)).amount);
  }
  return true;
}

/** Changes the invoice in place: stock-item descriptions, and no separate shipping line. */
export function applyOutputRules(invoice) {
  const merged = new Set();
  let lastProduct = null;
  for (const item of invoice.items) {
    if (item.kind === "product") {
      lastProduct = item;
      if (config.GOODS_DESCRIPTION) {
        const g = goodsDescription(item.description);
        item.unit = goodsUnit(g.pieces);
        if (g.text && g.text !== item.description) {
          item.source_description = item.description;
          item.description = g.text;
        }
      }
      continue;
    }
    const zero = [item.net_amount ?? ZERO, item.total_amount ?? ZERO, ...item.taxes.map((t) => t.amount)].every((v) => v.isZero());
    if (config.HIDE_ZERO_VALUE_CHARGE_LINES && zero) item.include = false;
    else if (config.MERGE_CHARGES_INTO_PRODUCT && !zero && lastProduct && mergeCharge(lastProduct, item)) merged.add(item);
  }
  invoice.items = invoice.items.filter((i) => !merged.has(i));
}
