import { api } from "@/lib/api";
import type { AdminUser, AuditRow, DaybookView, ErrorRecord, HistoryItem, OcrSettingsView, SettingsView } from "@/types/invoice";

export interface NewUserBody { username: string; full_name: string; role: "admin" | "user"; password: string }
export interface UserPatch { full_name?: string; role?: "admin" | "user"; active?: boolean; password?: string }

export const adminService = {
  ocr: () => api<OcrSettingsView>("/admin/ocr"),
  setOcr: (enabled: boolean, password = "") => api<OcrSettingsView>("/admin/ocr", { method: "PUT", json: { enabled, password } }),
  users: () => api<{ items: AdminUser[] }>("/admin/users").then((r) => r.items),
  createUser: (b: NewUserBody) => api<AdminUser>("/admin/users", { method: "POST", json: b }),
  patchUser: (id: number, b: UserPatch) => api<AdminUser>(`/admin/users/${id}`, { method: "PATCH", json: b }),
  daybook: () => api<DaybookView>("/admin/daybook"),
  backupUrl: "/api/admin/backup/download",
  daybookUrl: "/api/admin/daybook/download",
  settings: () => api<SettingsView>("/admin/settings"),
  logs: (lines: number) => api<{ lines: string[] }>(`/admin/logs?lines=${lines}`).then((r) => r.lines),
  errors: () => api<{ items: ErrorRecord[] }>("/admin/errors").then((r) => r.items),
  audit: () => api<{ items: AuditRow[] }>("/admin/audit?limit=200").then((r) => r.items),
  invoices: (q: string, status: string) => {
    const p = new URLSearchParams();
    if (q.trim()) p.set("q", q.trim());
    if (status) p.set("status", status);
    return api<{ items: HistoryItem[]; count: number }>(`/invoices${p.toString() ? `?${p}` : ""}`);
  },
  sourceUrl: (key: string) => `/api/invoices/${encodeURIComponent(key)}/source-pdf`,
};
