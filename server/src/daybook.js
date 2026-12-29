// Port of src/excel_generator.py and src/original_daybook.py: the DayBook register, one row per confirmed invoice.
// Paths are passed in as `files` = { master, template, backups } so that storage can be chosen at deployment.
import { copyFile, mkdir, open, readdir, rename, rm, stat, access } from "node:fs/promises";
import { basename, dirname, extname, join } from "node:path";
import ExcelJS from "exceljs";
import { Decimal } from "./gstCalculator.js";

export const REGISTER_SHEET = "AMAZON SALES Register";
const VCH_TYPE = "AMAZON SALES", START_SERIAL = 1407, BACKUP_KEEP = 30, COLS = 6;
export const DUPLICATE_MESSAGE = "This invoice has already been added to the DayBook.";

export class ExcelGenerationError extends Error { name = "ExcelGenerationError"; }
export class WorkbookLockedError extends ExcelGenerationError { name = "WorkbookLockedError"; }
export class DuplicateInvoiceError extends ExcelGenerationError { name = "DuplicateInvoiceError"; }
export class TemplateMissingError extends ExcelGenerationError { name = "TemplateMissingError"; }
export class OriginalDaybookError extends Error { name = "OriginalDaybookError"; }

const exists = (p) => access(p).then(() => true, () => false);

async function load(path) {
  const wb = new ExcelJS.Workbook();
  await wb.xlsx.readFile(path);
  const ws = wb.getWorksheet(REGISTER_SHEET);
  if (!ws) throw new ExcelGenerationError(`Worksheet '${REGISTER_SHEET}' not found in the workbook.`);
  return { wb, ws };
}

const textAt = (ws, row, col) => {
  const v = ws.getCell(row, col).value;
  return v?.richText ? v.richText.map((t) => t.text).join("") : String(v ?? "");
};

function layout(ws) {
  const find = (from, test) => {
    for (let r = from; r <= ws.rowCount; r++) if (test(r)) return r;
    return null;
  };
  const header = find(1, (r) => textAt(ws, r, 2).trim().toLowerCase() === "particulars");
  if (header === null) throw new ExcelGenerationError("Header row ('Particulars') not found in the register.");
  const total = find(header + 1, (r) => textAt(ws, r, 1).trim().toLowerCase().startsWith("total"));
  if (total === null) throw new ExcelGenerationError("'Total:' row not found in the register.");
  let first = header + 1;
  while (first < total && textAt(ws, first, 5).trim().toLowerCase() === "amount") first++; // "Amount" sub-header
  return { header, first, total };
}

export async function readRegister(path) {
  const { ws } = await load(path);
  const { header, first, total } = layout(ws);
  const entries = [];
  for (let r = first; r < total; r++) {
    const particulars = textAt(ws, r, 2);
    if (!particulars) continue;
    const date = ws.getCell(r, 1).value;
    const debit = ws.getCell(r, 5).value;
    entries.push({
      row: r, date: date instanceof Date ? date.toISOString().slice(0, 10) : date, particulars,
      vch_type: textAt(ws, r, 3), vch_no: textAt(ws, r, 4),
      debit: debit === null || debit === "" ? null : new Decimal(String(debit)),
    });
  }
  const serials = entries.map((e) => /\/(\d+)\//.exec(e.vch_no)?.[1]).filter(Boolean).map(Number);
  return {
    header_row: header, first_row: first, total_row: total, entries,
    total: entries.reduce((sum, e) => sum.plus(e.debit ?? 0), new Decimal(0)),
    last_serial: serials.length ? Math.max(...serials) : null,
  };
}

/** 'PGVN-990-DEEKSHA SHETTY' -> 'PGVN-990' */
export const invoiceKey = (particulars) => /^\s*([A-Za-z0-9]+-\d+)/.exec(particulars || "")?.[1].toUpperCase() ?? "";

async function sourcePath(files) {
  if (await exists(files.master)) return files.master;
  if (await exists(files.template)) return files.template;
  throw new TemplateMissingError(`DayBook template not found: ${files.template}`);
}

export const findInEntries = (entries, amazonNo) =>
  entries.find((e) => invoiceKey(e.particulars) === (amazonNo || "").toUpperCase())?.vch_no ?? null;

export async function nextVoucherSerial(files) {
  const { last_serial: last } = await readRegister(await sourcePath(files));
  return last === null ? START_SERIAL : last + 1;
}

/** The ORIGINAL accounting DayBook is only read. If it cannot be read, generation must be blocked. */
export async function findOriginal(amazonNo, files) {
  const key = (amazonNo || "").trim().toUpperCase();
  if (!key) return null;
  let register;
  try {
    register = await readRegister(files.template);
  } catch {
    throw new OriginalDaybookError(`The original DayBook (${basename(files.template)}) could not be read, so duplicates cannot be checked. Generation is blocked. Ask the administrator to check the file.`);
  }
  return register.entries.find((e) => invoiceKey(e.particulars) === key)?.vch_no ?? null;
}

async function atomicSave(wb, path) {
  const tmp = join(dirname(path), `.tmp_${process.pid}_${basename(path)}`);
  try {
    await wb.xlsx.writeFile(tmp);
    await rename(tmp, path);
  } catch (err) {
    if (["EPERM", "EACCES", "EBUSY"].includes(err.code)) {
      throw new WorkbookLockedError(`${basename(path)} is open in another program (Excel?). Close it and retry.`);
    }
    throw err;
  } finally {
    await rm(tmp, { force: true });
  }
}

const rowValues = (ws, r) => Array.from({ length: COLS }, (_, i) => ws.getCell(r, i + 1).value);
const rowStyles = (ws, r) => Array.from({ length: COLS }, (_, i) => structuredClone(ws.getCell(r, i + 1).style));

function writeRow(ws, r, values, styles, height) {
  for (let c = 1; c <= COLS; c++) {
    const cell = ws.getCell(r, c);
    if (styles) cell.style = structuredClone(styles[c - 1]);
    cell.value = values[c - 1];
  }
  if (height) ws.getRow(r).height = height;
}

/** Put the Total row (values, styles, A:D merge) at `to`, with the sum of rows first..to-1. */
function writeTotal(ws, saved, to, first) {
  writeRow(ws, to, saved.values, saved.styles, saved.height);
  ws.getCell(to, 5).value = { formula: `SUM(E${first}:E${to - 1})` };
  ws.mergeCells(`A${to}:D${to}`);
  for (let c = 1; c <= 4; c++) ws.getCell(to, c).style = structuredClone(saved.styles[c - 1]); // merge copies A's style
}

function takeTotal(ws, total) {
  const saved = { values: rowValues(ws, total), styles: rowStyles(ws, total), height: ws.getRow(total).height };
  ws.unMergeCells(`A${total}:D${total}`);
  return saved;
}

/** Remove all invoice rows but keep one blank, formatted row as the style source for the next entry. */
async function stripEntries(path) {
  const { wb, ws } = await load(path);
  const { first, total } = layout(ws);
  const last = total - 1;
  const entry = { styles: rowStyles(ws, last), height: ws.getRow(last).height };
  const saved = takeTotal(ws, total);
  const end = ws.rowCount;
  if (end > first) ws.spliceRows(first + 1, end - first);
  writeRow(ws, first, Array(COLS).fill(null), entry.styles, entry.height);
  writeTotal(ws, saved, first + 1, first);
  await atomicSave(wb, path);
}

export async function ensureMaster(files) {
  if (await exists(files.master)) return files.master;
  if (!(await exists(files.template))) throw new TemplateMissingError(`DayBook template not found: ${files.template}`);
  await mkdir(dirname(files.master), { recursive: true });
  const building = `${files.master}.new`;          // the master appears only once it is completely prepared
  await copyFile(files.template, building);
  await stripEntries(building);
  await rename(building, files.master);
  return files.master;
}

async function withWriteLock(path, work) {
  const lock = `${path}.lock`;
  const deadline = Date.now() + 30_000;
  for (;;) {
    try {
      await (await open(lock, "wx")).close();
      break;
    } catch (err) {
      if (err.code !== "EEXIST") throw err;
      const age = await stat(lock).then((s) => Date.now() - s.mtimeMs, () => 0);
      if (age > 120_000) { await rm(lock, { force: true }); continue; } // left behind by a crash
      if (Date.now() > deadline) throw new ExcelGenerationError("Another save to the DayBook is in progress. Please retry in a moment.");
      await new Promise((r) => setTimeout(r, 100));
    }
  }
  try {
    return await work();
  } finally {
    await rm(lock, { force: true });
  }
}

async function backup(files) {
  await mkdir(files.backups, { recursive: true });
  const ext = extname(files.master), stem = basename(files.master, ext);
  const stamp = new Date().toISOString().replace(/\D/g, "").slice(0, 17);
  const dest = join(files.backups, `${stem}_${stamp}${ext}`);
  await copyFile(files.master, dest);
  const all = (await readdir(files.backups)).filter((f) => f.startsWith(`${stem}_`) && f.endsWith(ext)).sort();
  for (const old of all.slice(0, -BACKUP_KEEP)) await rm(join(files.backups, old), { force: true });
  return dest;
}

export const defaultParticulars = (invoice) => `${invoice.invoice_number}-${(invoice.billing.name || "").trim().toUpperCase()}`;

function insertEntry(ws, values, first, total) {
  if (total - 1 >= first && !textAt(ws, total - 1, 2)) { // blank placeholder row of an empty register
    writeRow(ws, total - 1, values);
    ws.getCell(total, 5).value = { formula: `SUM(E${first}:E${total - 1})` };
    return total - 1;
  }
  const source = total - 1 >= first ? total - 1 : total;
  const style = { styles: rowStyles(ws, source), height: ws.getRow(source).height };
  const saved = takeTotal(ws, total);
  writeRow(ws, total, values, style.styles, style.height);
  writeTotal(ws, saved, total + 1, first);
  return total;
}

/** meta = { invoice_no, invoice_date: 'YYYY-MM-DD', particulars? }; amount is a Decimal. */
export async function appendInvoice(invoice, meta, files, amount) {
  if (amount == null) throw new ExcelGenerationError("Invoice total (debit amount) is required.");
  if (!meta.invoice_date || !meta.invoice_no) throw new ExcelGenerationError("Voucher number and date are required.");
  const path = await ensureMaster(files);
  return withWriteLock(path, async () => {
    const before = await readRegister(path);
    const existing = findInEntries(before.entries, invoice.invoice_number);
    if (existing !== null) {
      if (existing === meta.invoice_no) return { status: "already_present", rows_added: 0, backup: null, row: null };
      throw new DuplicateInvoiceError(`${DUPLICATE_MESSAGE} (${invoice.invoice_number} is recorded as ${existing}.)`);
    }
    if (before.entries.some((e) => e.vch_no === meta.invoice_no)) {
      throw new DuplicateInvoiceError(`Vch No. ${meta.invoice_no} already exists in the register.`);
    }
    if (await exists(join(dirname(path), `~$${basename(path)}`))) {
      throw new WorkbookLockedError(`${basename(path)} is open in another program (Excel?). Close it and retry.`);
    }
    const copy = await backup(files);
    let row;
    try {
      const { wb, ws } = await load(path);
      const { first, total } = layout(ws);
      row = insertEntry(ws, [new Date(`${meta.invoice_date}T00:00:00Z`),
        meta.particulars || defaultParticulars(invoice), VCH_TYPE, meta.invoice_no, amount.toNumber(), null], first, total);
      wb.calcProperties.fullCalcOnLoad = true; // Excel recalculates the Total on open
      await atomicSave(wb, path);
    } catch (err) {
      if (err instanceof ExcelGenerationError) throw err;
      throw new ExcelGenerationError(`Could not update the register: ${err.message}`);
    }
    if (findInEntries((await readRegister(path)).entries, invoice.invoice_number) !== meta.invoice_no) {
      await copyFile(copy, path);
      throw new ExcelGenerationError("Register verification failed – restored from backup.");
    }
    return { status: "appended", rows_added: 1, backup: copy, row };
  });
}
