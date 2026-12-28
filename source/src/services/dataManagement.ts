import { api } from "@/lib/api";

export type RetentionState = "disabled" | "awaiting_confirmation" | "active";

export interface RunCategory { label: string; files: number; records: number; bytes: number; errors: string[] }
export interface RetentionRun {
  id: number;
  started_at: string;
  finished_at: string | null;
  status: "running" | "success" | "partial" | "failed" | "aborted" | "interrupted";
  trigger: string;
  retention_days: number;
  cutoff: string;
  files_deleted: number;
  records_deleted: number;
  bytes_recovered: number;
  details: Record<string, RunCategory | string>;
}

export interface DataManagementOverview {
  settings: {
    enabled: boolean; retention_days: number; run_time: string; enabled_at: string | null; enabled_by: string | null;
    first_run_confirmed: boolean; confirmed_at: string | null; confirmed_by: string | null;
  };
  state: RetentionState;
  state_label: string;
  next_run: string | null;
  running: boolean;
  last_run: RetentionRun | null;
  runs: RetentionRun[];
  totals: { runs: number; files: number; records: number; bytes: number };
  audit_intact: boolean;
  choices: number[];
  enable_phrase: string;
  confirm_phrase: string;
  categories: { key: string; label: string; location: string }[];
  preserved: string[];
  timezone: string;
  access?: { owner: string | null; can_change: boolean; password_required: boolean };
}

export interface PreviewCategory { key: string; label: string; location: string; files: number; records: number; bytes: number; errors: string[] }
export interface DataPreview {
  retention_days: number;
  cutoff: string;
  categories: PreviewCategory[];
  totals: { files: number; records: number; bytes: number };
  preserved: string[];
}

export interface AuditEvent { id: number; at: string; actor: string; event: string; detail: Record<string, unknown> }

const base = "/admin/data-management";
export const dataManagementService = {
  overview: () => api<DataManagementOverview>(base),
  preview: (days: number) => api<DataPreview>(`${base}/preview?retention_days=${days}`),
  enable: (body: { retention_days: number; run_time: string; acknowledged: boolean; confirm_text: string; password: string }) =>
    api<DataManagementOverview>(`${base}/enable`, { method: "POST", json: body }),
  confirm: (body: { acknowledged: boolean; confirm_text: string; password: string }) =>
    api<DataManagementOverview>(`${base}/confirm`, { method: "POST", json: body }),
  disable: () => api<DataManagementOverview>(`${base}/disable`, { method: "POST" }),
  schedule: (body: { retention_days: number; run_time: string; password: string }) =>
    api<DataManagementOverview>(`${base}/schedule`, { method: "PUT", json: body }),
  audit: () => api<{ items: AuditEvent[]; intact: boolean }>(`${base}/audit`),
};

export function formatBytes(n: number): string {
  if (!n) return "0 B";
  const u = ["B", "KB", "MB", "GB"];
  const i = Math.min(u.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${u[i]}`;
}

export function formatWhen(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}
