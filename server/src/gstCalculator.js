// Port of src/gst_calculator.py. Money is never a JavaScript number: decimal.js keeps paise exact.
import DecimalBase from "decimal.js";

export const Decimal = DecimalBase.clone({ precision: 28, rounding: DecimalBase.ROUND_HALF_EVEN });
const NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;

export const q2 = (v) => new Decimal(v).toDecimalPlaces(2, Decimal.ROUND_HALF_UP);

export function parseMoney(text) {
  if (text == null) return null;
  const s = String(text).trim().replaceAll("₹", "").replaceAll(",", "").replaceAll("Rs.", "").replaceAll(" ", "");
  if (!s) return null;
  if (!NUMBER.test(s)) throw new RangeError(`Not a monetary value: ${JSON.stringify(text)}`);
  return new Decimal(s);
}

export function parsePercent(text) {
  if (text == null || !String(text).trim()) return null;
  const s = String(text).trim().replace(/%+$/, "").trim();
  if (!NUMBER.test(s)) throw new RangeError(`Not a percentage: ${JSON.stringify(text)}`);
  return new Decimal(s);
}

/** Indian digit grouping: 123456.5 -> 1,23,456.50 */
export function fmtMoney(v) {
  if (v == null) return "";
  const d = q2(v);
  let [whole, frac] = d.abs().toFixed(2).split(".");
  if (whole.length > 3) whole = `${whole.slice(0, -3).replace(/\B(?=(\d{2})+$)/g, ",")},${whole.slice(-3)}`;
  return `${d.lt(0) ? "-" : ""}${whole}.${frac}`;
}

export function fmtQty(v) {
  if (v == null) return "";
  return new Decimal(v).toFixed();
}

/** Indian financial year (April-March) from 'YYYY-MM-DD': 2026-12-02 -> '26-27'. */
export function financialYear(isoDate) {
  const [y, m] = isoDate.split("-").map(Number);
  const start = m >= 4 ? y : y - 1;
  const two = (n) => String(n % 100).padStart(2, "0");
  return `${two(start)}-${two(start + 1)}`;
}

const ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven",
  "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"];
const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];
const two = (n) => (n < 20 ? ONES[n] : TENS[Math.floor(n / 10)] + (n % 10 ? ` ${ONES[n % 10]}` : ""));
const three = (n) =>
  [n >= 100 ? `${ONES[Math.floor(n / 100)]} Hundred` : "", n % 100 ? two(n % 100) : ""].filter(Boolean).join(" ");

export function intToWords(n) {
  if (n === 0) return "Zero";
  const crore = Math.floor(n / 10_000_000);
  const lakh = Math.floor((n % 10_000_000) / 100_000);
  const thousand = Math.floor((n % 100_000) / 1000);
  const rest = n % 1000;
  return [crore && `${intToWords(crore)} Crore`, lakh && `${two(lakh)} Lakh`,
    thousand && `${two(thousand)} Thousand`, rest && three(rest)].filter(Boolean).join(" ");
}

export function amountInWords(v) {
  const d = q2(v);
  if (d.lt(0)) throw new RangeError("Amount in words is only defined for amounts of zero or more.");
  const rupees = d.floor();
  const paise = d.minus(rupees).times(100).toNumber();
  return `INR ${intToWords(rupees.toNumber())}${paise ? ` and ${two(paise)} paise` : ""} Only`;
}

export const normalizeWords = (text) =>
  text.toLowerCase().replaceAll("-", " ").replace(/\b(inr|rupees|only)\b/g, " ").replace(/\s+/g, " ").trim();
export const wordsMatch = (sourceWords, value) => normalizeWords(sourceWords) === normalizeWords(amountInWords(value));
