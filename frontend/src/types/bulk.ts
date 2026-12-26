export type ProcessStatus = "waiting" | "processing" | "review" | "failed" | "skipped";
export type RunState = "idle" | "running" | "paused" | "done";

export interface BulkItem {
  item_id: number; position: number; filename: string; invoice_number: string; size: number;
  process_status: ProcessStatus; message: string; invoice_key: string;
  confidence: number | null; confidence_level: "high" | "medium" | "low" | ""; checked: boolean;
  send_status: "" | "added" | "failed"; send_message: string; output_no: string;
}
export interface SendPreview {
  count: number; total: string; not_checked: number;
  items: { item_id: number; position: number; invoice_key: string; voucher: string; amount: string; customer?: string }[];
}
export interface BulkProgress {
  total: number; finished: number; waiting: number; processing: number; review: number; failed: number; skipped: number;
  current: { position: number; filename: string } | null;
}
export interface BulkBatch {
  batch_id: string; batch_status: "draft" | "ready" | "queued"; run_state: RunState; send_state: "idle" | "running" | "done"; total_files: number; max_files: number;
  editable: boolean; progress: BulkProgress; created_at: string; items?: BulkItem[];
  owner?: string | null; completed?: boolean; summary?: BulkSummary;
}
export interface BulkSummary { added: number; to_check: number; checked: number; send_failed: number; skipped: number; failed: number; unread: number; completed: boolean }
export interface BulkRejected { filename: string; kind: string; message: string }
