import { api } from "@/lib/api";
import type { AdminStats, DashboardStats } from "@/types/api";

export const dashboardService = {
  user: () => api<DashboardStats>("/dashboard"),
  admin: () => api<AdminStats>("/admin/stats"),
  adminInvoices: () => api<DashboardStats>("/dashboard"),
};
