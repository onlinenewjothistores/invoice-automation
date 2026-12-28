import { api } from "@/lib/api";
import type { FinalizeResult, HistoryItem, PrecheckResult, UploadJob, UploadResult, ValidationView } from "@/types/invoice";

export type EditsPayload = Record<string, unknown>;
const form = (file: File) => { const f = new FormData(); f.append("file", file); return f; };

export const invoiceService = {
  precheck: (file: File) => api<PrecheckResult>("/invoices/precheck", { method: "POST", body: form(file) }),
  /** Digital PDF: the extracted invoice. Scanned PDF with OCR on: a background job to follow with uploadJob(). */
  upload: (file: File) => api<UploadResult | UploadJob>("/invoices/upload", { method: "POST", body: form(file) }),
  /** Continue a 'Pending review' invoice from its saved original PDF (same result as upload). */
  resume: (key: string) => api<UploadResult | UploadJob>(`/invoices/${encodeURIComponent(key)}/resume`, { method: "POST" }),
  uploadJob: (jobId: string) => api<UploadJob>(`/invoices/upload-jobs/${encodeURIComponent(jobId)}`),
  validate: (id: string, edits: EditsPayload) => api<ValidationView>(`/drafts/${id}/validate`, { method: "POST", json: edits }),
  confirm: (id: string, body: EditsPayload) => api<{ confirmed: boolean; confirmed_at: string }>(`/drafts/${id}/confirm`, { method: "POST", json: body }),
  finalize: (id: string) => api<FinalizeResult>(`/drafts/${id}/finalize`, { method: "POST" }),
  discard: (id: string) => api<{ ok: boolean }>(`/drafts/${id}`, { method: "DELETE" }),
  list: (q: string, status: string) => {
    const p = new URLSearchParams();
    if (q.trim()) p.set("q", q.trim());
    if (status) p.set("status", status);
    return api<{ items: HistoryItem[]; count: number }>(`/invoices${p.toString() ? `?${p}` : ""}`);
  },
  pdfUrl: (key: string) => `/api/invoices/${encodeURIComponent(key)}/pdf`,
  draftSourceUrl: (id: string) => `/api/drafts/${id}/source-pdf`,
};

export const isUploadJob = (r: UploadResult | UploadJob): r is UploadJob => "job_id" in r;
