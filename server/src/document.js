// build_document from src/field_mapper.py: the confirmed view used by the GST PDF and the DayBook.
import * as config from "./config.js";
import { amountInWords, Decimal, q2 } from "./gstCalculator.js";
import { displayState } from "./gstStates.js";

const ZERO = new Decimal(0);
const sum = (values) => values.reduce((a, b) => a.plus(b), ZERO);
export const taxTotal = (item) => sum(item.taxes.map((t) => t.amount));
export const gstRate = (item) => sum(item.taxes.map((t) => t.rate));
export const safeInvoiceNo = (no) => no.replace(/[^A-Za-z0-9-]/g, "_");

export function buildBuyerLines(inv) {
  const b = inv.billing;
  const sep = config.BUYER_ADDRESS_SEPARATOR;
  const parts = [...b.lines.filter((l) => l.trim()), ...[b.city, b.state, b.pincode].filter(Boolean)];
  const joined = parts.map((p) => p.trim().replace(/^,+|,+$/g, "")).join(sep);
  const address = joined.replace(/\s*,[\s,]*/g, sep) + (b.country ? ` ${b.country}` : "");
  return [`${inv.invoice_number}${config.BUYER_TITLE_SEPARATOR}${b.name}`, address,
    b.state ? `${displayState(b.state)} - ${b.pincode}, India` : ""];
}

/** meta = { invoice_no, invoice_date: 'YYYY-MM-DD', mode_of_payment } */
export function buildDocument(inv, meta) {
  if (!meta.invoice_date) throw new RangeError("Output invoice date is required.");
  const included = inv.items.filter((i) => i.include);
  if (!included.length) throw new RangeError("No line items selected for output.");
  const types = new Set(included.flatMap((i) => i.taxes.map((t) => t.tax_type)));
  if (types.has("IGST") && ["CGST", "SGST", "UTGST"].some((t) => types.has(t))) {
    throw new RangeError("Invoice mixes IGST and CGST/SGST – cannot render a single tax layout.");
  }
  const taxMode = types.has("IGST") || !types.size ? "IGST" : "CGST_SGST";

  const lines = included.map((it, n) => ({
    sl: n + 1, description: it.description, hsn: it.hsn, gst_rate: gstRate(it), quantity: it.quantity,
    rate: it.unit_price, disc_amount: it.discount && !it.discount.isZero() ? it.discount.abs() : null,
    amount: it.net_amount ?? ZERO, kind: it.kind,
    unit: it.kind === "product" ? it.unit || config.UNIT_OF_MEASURE : "",
  }));
  const units = new Set(lines.filter((l) => l.kind === "product").map((l) => l.unit));

  const keys = taxMode === "IGST" ? ["IGST"] : ["CGST", "SGST"];
  const taxTotals = Object.fromEntries(keys.map((k) => [k, ZERO]));
  const rows = new Map();
  for (const it of included) {
    const key = `${it.hsn}|${gstRate(it)}`;
    if (!rows.has(key)) {
      rows.set(key, { hsn: it.hsn, taxable: ZERO, total_tax: ZERO,
        components: Object.fromEntries(keys.map((k) => [k, [ZERO, ZERO]])) });
    }
    const row = rows.get(key);
    row.taxable = row.taxable.plus(it.net_amount ?? ZERO);
    for (const t of it.taxes) {
      const k = t.tax_type === "SGST" || t.tax_type === "UTGST" ? "SGST" : t.tax_type;
      taxTotals[k] = taxTotals[k].plus(t.amount);
      row.components[k] = [t.rate, row.components[k][1].plus(t.amount)];
      row.total_tax = row.total_tax.plus(t.amount);
    }
  }

  const taxable = sum(included.map((i) => i.net_amount ?? ZERO));
  const tax = sum(included.map(taxTotal));
  const grand = sum(included.map((i) => i.total_amount ?? ZERO));
  const [title, address, stateLine] = buildBuyerLines(inv);
  return {
    company: { ...config.COMPANY_DETAILS }, invoice_no: meta.invoice_no, invoice_date: meta.invoice_date,
    mode_of_payment: meta.mode_of_payment ?? "", buyer_title: title, buyer_address: address, buyer_state_line: stateLine,
    state_name: inv.billing.state ? displayState(inv.billing.state) : "", state_code: inv.billing.state_code,
    place_of_supply: inv.place_of_supply ? displayState(inv.place_of_supply) : "",
    lines, tax_mode: taxMode, tax_totals: taxTotals,
    total_quantity: sum(lines.filter((l) => l.kind === "product").map((l) => l.quantity ?? ZERO)),
    unit: units.size === 1 ? [...units][0] : "",
    taxable_total: q2(taxable), tax_total: q2(tax), grand_total: q2(grand),
    amount_words: amountInWords(grand), tax_words: amountInWords(tax), tax_rows: [...rows.values()],
    amazon_invoice_no: inv.invoice_number, amazon_order_no: inv.order_number,
  };
}
