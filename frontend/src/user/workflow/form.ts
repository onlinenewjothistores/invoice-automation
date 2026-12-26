import type { EditsPayload } from "@/services/invoices";
import type { InvoiceData, Row, UploadResult } from "@/types/invoice";

/** Editable form state. Values are kept exactly as typed; every calculation stays on the server. */
export interface EditState {
  seller: { name: string; address: string; pan: string; gstin: string };
  billing: { name: string; lines: string; city: string; state: string; pincode: string; country: string; state_code: string };
  place_of_supply: string; place_of_delivery: string;
  order_number: string; order_date: string; invoice_number: string; invoice_details: string; invoice_date: string;
  source_tax_total: string; source_grand_total: string; amount_in_words: string;
  items: Row[];
  meta: { serial: string; invoice_date: string; mode_of_payment: string; particulars: string };
}

const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

export function initialEdit(up: UploadResult): EditState {
  const i: InvoiceData = up.invoice;
  return {
    seller: { name: i.seller.name, address: i.seller.address_lines.join("\n"), pan: i.seller.pan, gstin: i.seller.gstin },
    billing: { name: i.billing.name, lines: i.billing.lines.join("\n"), city: i.billing.city, state: i.billing.state,
      pincode: i.billing.pincode, country: i.billing.country, state_code: i.billing.state_code },
    place_of_supply: i.place_of_supply, place_of_delivery: i.place_of_delivery,
    order_number: i.order_number, order_date: i.order_date ?? "", invoice_number: i.invoice_number,
    invoice_details: i.invoice_details, invoice_date: i.invoice_date ?? "",
    source_tax_total: i.source_tax_total ?? "", source_grand_total: i.source_grand_total ?? "", amount_in_words: i.amount_in_words,
    items: up.items.map((r) => ({ ...r })),
    // particulars stays empty: the server derives "INVOICE-CUSTOMER NAME" from the (possibly edited) customer
    meta: { serial: up.meta_defaults.serial, invoice_date: up.meta_defaults.invoice_date ?? i.invoice_date ?? "", mode_of_payment: "", particulars: "" },
  };
}

export function toPayload(e: EditState): EditsPayload {
  return {
    seller: { name: e.seller.name, address_lines: lines(e.seller.address), pan: e.seller.pan, gstin: e.seller.gstin },
    billing: { name: e.billing.name, lines: lines(e.billing.lines), city: e.billing.city, state: e.billing.state,
      pincode: e.billing.pincode, country: e.billing.country, state_code: e.billing.state_code },
    place_of_supply: e.place_of_supply, place_of_delivery: e.place_of_delivery, order_number: e.order_number,
    invoice_number: e.invoice_number, invoice_details: e.invoice_details,
    order_date: e.order_date || null, invoice_date: e.invoice_date || null,
    source_tax_total: e.source_tax_total, source_grand_total: e.source_grand_total, amount_in_words: e.amount_in_words,
    items: e.items,
    meta: { serial: e.meta.serial, invoice_date: e.meta.invoice_date || null, mode_of_payment: e.meta.mode_of_payment, particulars: e.meta.particulars },
  };
}

export const blankRow = (): Row => ({
  include: true, kind: "product", description: "", hsn: "", quantity: "", unit_price: "", discount: "", net_amount: "",
  igst_rate: "", igst_amount: "", cgst_rate: "", cgst_amount: "", sgst_rate: "", sgst_amount: "", total_amount: "",
  asin: "", sku: "", source_description: "", unit: "PCS",
});

/** server field name ("billing.city") -> does this issue concern it? */
export const hasError = (issues: { severity: string; field: string }[], ...fields: string[]) =>
  issues.some((i) => i.severity === "error" && fields.includes(i.field));
