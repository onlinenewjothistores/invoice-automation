export interface Address { name: string; lines: string[]; city: string; state: string; pincode: string; country: string; state_code: string }
export interface Seller { name: string; address_lines: string[]; pan: string; gstin: string }
export interface InvoiceData {
  seller: Seller; billing: Address; shipping: Address;
  order_number: string; order_date: string | null; invoice_number: string; invoice_details: string; invoice_date: string | null;
  place_of_supply: string; place_of_delivery: string;
  source_tax_total: string | null; source_grand_total: string | null; amount_in_words: string;
}
export type Row = Record<string, string | boolean>;
export interface Issue { category: "extraction" | "financial" | "business"; severity: "error" | "warning"; field: string; message: string }
export interface MetaDefaults { serial: string; serial_already_issued: boolean; issued_number: string | null; invoice_date: string | null; particulars: string }

export interface OcrField { field: string; label: string; value: string; financial: boolean; uncertain: boolean; reasons: string[]; confidence: number | null }
/** Present only when the optional OCR fallback read a scanned PDF. OCR values are never accepted without a manual check. */
export interface OcrInfo {
  used: boolean; pages: number[]; total_pages: number; seconds: number; mean_confidence: number; min_confidence: number;
  words: number; low_confidence_words: number; currency_marks_removed: number;
  per_page: { page: number; seconds: number; words: number; mean_confidence: number; low_confidence_words: number; skew_degrees: number }[];
  fields: OcrField[];
}
export interface UploadJob {
  job_id: string; state: "queued" | "running" | "done" | "failed"; done: number; total: number; pages: number[]; elapsed_seconds: number;
  result: UploadResult | null; error: { kind: string; message: string } | null;
}
export interface PrecheckResult {
  name: string; size: number; pages: number; has_text_layer: boolean; warnings: string[];
  ocr?: { needed: boolean; pages: number[]; enabled: boolean; available: boolean; estimated_seconds: number } | null;
  filename_info: { invoice_number: string; reference: string; status: string; document_type: string };
}
export interface UploadResult {
  draft_id: string;
  file: { name: string; size: number; pages: number; has_text_layer: boolean; warnings: string[] };
  filename_info: { invoice_number: string; reference: string; status: string };
  invoice: InvoiceData; items: Row[];
  auto_formatting: { field: string; amazon: string; invoice: string }[];
  issues: Issue[];
  previous_generation: { output_invoice_no: string } | null;
  meta_defaults: MetaDefaults;
  ocr?: OcrInfo | null;
}
export interface DaybookEntry { date: string; particulars: string; vch_type: string; vch_no: string; debit: string; credit: string; already_in_daybook: boolean }
export interface ValidationView {
  issues: Issue[]; errors: number; warnings: number;
  totals: { taxable: string; tax: string; grand: string; tax_by_type: Record<string, string>; tax_mode: string; amount_words: string } | null;
  line_checks: { line: number; check: string; expected: string; printed: string; difference: string; ok: boolean }[];
  changes: { field: string; extracted: string; edited: string }[];
  invoice_no: string; daybook_entry: DaybookEntry | null; previously_issued: string | null;
  ocr?: OcrInfo | null;
}
export interface FinalizeResult {
  status: "completed" | "partial" | "failed"; invoice_no: string; amazon_invoice_no: string;
  pdf_ready: boolean; pdf_name: string | null; excel_status: string | null; excel_row: number | null; error: string; message: string;
}
export interface HistoryItem {
  key: string; amazon_invoice_no: string; status: string; customer: string; invoice_date: string; amount: string;
  output_invoice_no: string; has_pdf: boolean; excel_saved: boolean; updated_at: string; failure: string; owner?: string | null; can_resume?: boolean;
}

export interface AdminUser { id: number; username: string; full_name: string; role: "admin" | "user"; active: boolean; created_at: string; last_login: string | null }
export interface DaybookEntryRow { row: number; date: string | null; particulars: string; vch_type: string; vch_no: string; debit: string }
export interface DaybookView {
  summary: { exists: boolean; entries: number; total: string | null; next_voucher: string | null; last_backup: string | null; error: string };
  entries: DaybookEntryRow[];
}
export interface SettingsView {
  app: { name: string; version: string };
  company: Record<string, string | null>;
  gst: { invoice_prefix: string; amount_tolerance: string; hide_zero_value_charges: boolean; merge_charges_into_product: boolean; goods_description_rule: boolean };
  limits: { max_upload_mb: number; max_pdf_pages: number };
}
export interface ErrorRecord { key: string; amazon_invoice_no: string; filename: string; status: string; failure_stage: string; failure: string; updated_at: string }
export interface AuditRow { at: string; username: string | null; action: string; detail: string }
export interface OcrSettingsView {
  enabled: boolean; available: boolean; version: string | null; language: string; dpi: number; min_confidence: number;
  error: string; source: string; updated_at: string | null; updated_by: string | null;
}
