// Port of src/filename_parser.py
const PATTERN = /^([A-Za-z][A-Za-z0-9]*)-(\d+)_(\d+)_([A-Za-z]+)_([A-Za-z]+(?:_[A-Za-z]+)*)\.pdf$/i;
export const ALLOWED_STATUSES = ["CANCEL", "SHIPMENT"]; // config.ALLOWED_STATUSES
export const ALLOWED_DOC_TYPES = ["supplier_copy"];     // config.ALLOWED_DOC_TYPES

export class FilenameError extends Error { name = "FilenameError"; }
export class IneligibleInvoiceError extends Error { name = "IneligibleInvoiceError"; }

export function parseFilename(filename) {
  const name = filename.replaceAll("\\", "/").split("/").filter(Boolean).pop() ?? "";
  const m = PATTERN.exec(name);
  if (!m) {
    throw new FilenameError(`Unsupported filename '${name}'. Expected e.g. PGVN-990_129256711950202_SHIPMENT_supplier_copy.pdf`);
  }
  const [, rawPrefix, sequence, reference, status, doctype] = m;
  const prefix = rawPrefix.toUpperCase();
  return {
    filename: name, invoice_prefix: prefix, invoice_sequence: sequence, invoice_number: `${prefix}-${sequence}`,
    reference_number: reference, status: status.toUpperCase(), document_type: doctype.toLowerCase(),
  };
}

export function checkEligibility(info) {
  if (!ALLOWED_STATUSES.includes(info.status)) {
    throw new IneligibleInvoiceError(
      `${info.invoice_number}: status '${info.status}' is not supported (allowed: ${ALLOWED_STATUSES.join(", ")}).`);
  }
  if (!ALLOWED_DOC_TYPES.includes(info.document_type)) {
    throw new IneligibleInvoiceError(
      `${info.invoice_number}: document type '${info.document_type}' is not supported (only supplier_copy).`);
  }
}

export function parseAndCheck(filename) {
  const info = parseFilename(filename);
  checkEligibility(info);
  return info;
}
