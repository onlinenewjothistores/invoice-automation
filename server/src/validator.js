// Port of src/validator.py. Validation never changes the invoice.
import * as config from "./config.js";
import { taxTotal } from "./document.js";
import { goodsDescription } from "./goods.js";
import { Decimal, q2, wordsMatch } from "./gstCalculator.js";
import { stateNameForCode, statesEqual } from "./gstStates.js";

const ZERO = new Decimal(0);
const TOL = new Decimal(config.AMOUNT_TOLERANCE);
const sum = (values) => values.reduce((a, b) => a.plus(b), ZERO);
const money = (v) => v.toFixed(Math.max(2, v.decimalPlaces()));
const issue = (category, severity, field, message) => ({ category, severity, field, message });
const extraction = (field, message) => issue("extraction", "error", field, message);
const financial = (severity, field, message) => issue("financial", severity, field, message);
const business = (severity, field, message) => issue("business", severity, field, message);
const hasAny = (types, list) => list.some((t) => types.has(t));

export function validateExtraction(inv) {
  const out = [];
  const b = inv.billing;
  for (const [value, field, label] of [
    [inv.invoice_number, "invoice_number", "Amazon invoice number"], [inv.invoice_date, "invoice_date", "invoice date"],
    [inv.order_number, "order_number", "order number"], [b.name, "billing.name", "customer (billing) name"],
    [b.lines, "billing.lines", "billing address"], [b.city, "billing.city", "billing city"],
    [b.state, "billing.state", "billing state"], [b.pincode, "billing.pincode", "billing PIN code"],
    [b.state_code, "billing.state_code", "billing state code"], [inv.place_of_supply, "place_of_supply", "place of supply"],
    [inv.source_grand_total, "source_grand_total", "grand total"],
  ]) {
    if (value === null || value === undefined || value === "" || (Array.isArray(value) && !value.length)) {
      out.push(extraction(field, `Missing ${label}.`));
    }
  }
  if (b.pincode && !/^\d{6}$/.test(b.pincode)) out.push(extraction("billing.pincode", "PIN code must be 6 digits."));
  if (!inv.items.length) out.push(extraction("items", "No line items found."));
  inv.items.forEach((it, i) => {
    const n = i + 1, f = `items[${n}]`;
    if (it.kind === "product") {
      if (!it.description.trim()) out.push(extraction(f, `Line ${n}: missing product description.`));
      if (!it.hsn) out.push(extraction(f, `Line ${n}: missing HSN code.`));
      else if (!/^\d{4,8}$/.test(it.hsn)) out.push(extraction(f, `Line ${n}: HSN '${it.hsn}' is not 4–8 digits.`));
      if (it.quantity === null || it.quantity.lte(0) || !it.quantity.isInteger()) {
        out.push(extraction(f, `Line ${n}: invalid quantity '${it.quantity ?? "None"}'.`));
      }
    }
    if (it.net_amount === null) out.push(extraction(f, `Line ${n}: missing taxable (net) amount.`));
    else if (it.net_amount.lt(0)) out.push(extraction(f, `Line ${n}: negative taxable value.`));
    else if (it.kind === "product" && it.net_amount.isZero()) out.push(extraction(f, `Line ${n}: product taxable value is zero.`));
    if (it.total_amount === null) out.push(extraction(f, `Line ${n}: missing line total.`));
    if (!it.taxes.length) out.push(extraction(f, `Line ${n}: no tax details found.`));
    if (it.include && it.kind === "charge" && !it.hsn && !(it.net_amount ?? ZERO).isZero()) {
      out.push(business("warning", f, `Line ${n} ('${it.description}') is a non-zero charge without HSN/SAC; the Tax Analysis will show it without a code.`));
    }
  });
  return out;
}

export function lineChecks(inv) {
  const res = [];
  inv.items.forEach((it, i) => {
    const add = (label, expected, actual) => res.push([i + 1, { label, expected, actual, diff: actual.minus(expected) }]);
    if (it.unit_price !== null && it.net_amount !== null) {
      add("Unit price × qty + discount = net amount",
        q2(it.unit_price.times(it.quantity ?? 1).plus(it.discount ?? ZERO)), it.net_amount);
    }
    for (const t of it.taxes) {
      if (it.net_amount !== null) add(`${t.tax_type} ${t.rate}% of net amount`, q2(it.net_amount.times(t.rate).div(100)), t.amount);
    }
    if (it.net_amount !== null && it.total_amount !== null) {
      add("Net amount + tax = line total", q2(it.net_amount.plus(taxTotal(it))), it.total_amount);
    }
  });
  return res;
}

export function validateFinancial(inv) {
  const out = [];
  for (const [n, c] of lineChecks(inv)) {
    if (c.diff.abs().gt(TOL)) {
      out.push(financial("warning", `items[${n}]`,
        `Line ${n}: ${c.label} – expected ${money(c.expected)}, invoice shows ${money(c.actual)} (diff ${money(c.diff)}).`));
    }
  }
  inv.items.forEach((it, i) => {
    const n = i + 1, f = `items[${n}]`;
    const types = new Set(it.taxes.map((t) => t.tax_type));
    if (types.has("IGST") && hasAny(types, ["CGST", "SGST", "UTGST"])) out.push(financial("error", f, `Line ${n}: mixes IGST with CGST/SGST.`));
    const cg = it.taxes.find((t) => t.tax_type === "CGST");
    const sg = it.taxes.find((t) => t.tax_type === "SGST" || t.tax_type === "UTGST");
    if (Boolean(cg) !== Boolean(sg)) out.push(financial("error", f, `Line ${n}: CGST without SGST/UTGST (or vice versa).`));
    else if (cg && (!cg.rate.equals(sg.rate) || !cg.amount.equals(sg.amount))) out.push(financial("warning", f, `Line ${n}: CGST and SGST differ.`));
  });

  const total = sum(inv.items.map((i) => i.total_amount ?? ZERO));
  const taxable = sum(inv.items.map((i) => i.net_amount ?? ZERO));
  const tax = sum(inv.items.map(taxTotal));
  const grand = inv.source_grand_total;
  if (inv.items.length && grand !== null) {
    if (total.minus(grand).abs().gt(TOL)) out.push(financial("error", "source_grand_total", `Sum of line totals ${money(total)} ≠ invoice grand total ${money(grand)}.`));
    if (taxable.plus(tax).minus(grand).abs().gt(TOL)) out.push(financial("error", "source_grand_total", `Taxable ${money(taxable)} + tax ${money(tax)} ≠ grand total ${money(grand)}.`));
  }
  if (inv.items.length && inv.source_tax_total !== null && tax.minus(inv.source_tax_total).abs().gt(TOL)) {
    out.push(financial("error", "source_tax_total", `Sum of line taxes ${money(tax)} ≠ invoice tax total ${money(inv.source_tax_total)}.`));
  }
  if (inv.amount_in_words && grand !== null && !wordsMatch(inv.amount_in_words, grand)) {
    out.push(financial("warning", "amount_in_words", `Amount in words ('${inv.amount_in_words}') does not match ${money(grand)}.`));
  }
  const excluded = inv.items.flatMap((it, i) => (!it.include && !(it.total_amount ?? ZERO).isZero() ? [i + 1] : []));
  if (excluded.length) {
    out.push(financial("warning", "items", `Excluded line(s) [${excluded.join(", ")}] carry non-zero amounts; output totals will differ from the Amazon invoice.`));
  }
  return out;
}

export function validateBusiness(inv, fn = null) {
  const out = [];
  const company = config.COMPANY_DETAILS;
  const b = inv.billing;
  if (fn && inv.invoice_number && fn.invoice_number.toUpperCase() !== inv.invoice_number.toUpperCase()) {
    out.push(business("error", "invoice_number", `Filename says ${fn.invoice_number} but the PDF says ${inv.invoice_number}.`));
  }
  if (inv.seller.gstin && company.gstin && inv.seller.gstin !== company.gstin) {
    out.push(business("error", "seller.gstin", "Seller GSTIN on the Amazon invoice does not match NEW JOTHI STORES LLP."));
  }
  if (b.state_code) {
    const official = stateNameForCode(b.state_code);
    if (official === null) out.push(business("warning", "billing.state_code", `Unknown GST state code ${b.state_code}.`));
    else if (b.state && !statesEqual(official, b.state)) {
      out.push(business("warning", "billing.state_code", `State code ${b.state_code} is ${official}, but billing state is ${b.state}.`));
    }
  }
  if (inv.place_of_supply && b.state && !statesEqual(inv.place_of_supply, b.state)) {
    out.push(business("warning", "place_of_supply", "Place of supply differs from billing state – buyer block prints place of supply as extracted."));
  }
  inv.items.forEach((it, i) => {
    if (it.kind === "product" && it.include && it.source_description) {
      const g = goodsDescription(it.source_description);
      if (it.description === g.text && g.review.length) {
        out.push(business("warning", `items[${i + 1}]`, `Line ${i + 1} description '${g.text}': ${g.review.join(" ")}`));
      }
    }
  });
  const types = new Set(inv.items.flatMap((it) => it.taxes.map((t) => t.tax_type)));
  if (inv.place_of_supply && company.state_name && types.size) {
    const intra = statesEqual(inv.place_of_supply, company.state_name);
    if (intra && types.has("IGST")) out.push(business("warning", "taxes", "Place of supply is the company's own state but the invoice charges IGST."));
    if (!intra && hasAny(types, ["CGST", "SGST"])) out.push(business("warning", "taxes", "Place of supply is another state but the invoice charges CGST/SGST."));
  }
  return out;
}

export const validateAll = (inv, fn = null) => [...validateExtraction(inv), ...validateFinancial(inv), ...validateBusiness(inv, fn)];
export const hasErrors = (issues) => issues.some((i) => i.severity === "error");
