import { BarChart3, FileText, FileSpreadsheet, Files, History, Layers, ScrollText, Settings, Users } from "lucide-react";
import type { NavItem } from "@/layouts/AppShell";

export const adminNav: NavItem[] = [
  { to: "/admin", label: "Dashboard", icon: BarChart3, end: true },
  { to: "/admin/bulk-upload", label: "Bulk upload", icon: Layers },
  { to: "/admin/bulk-history", label: "Batch history", icon: History },
  { to: "/admin/invoices", label: "All invoices", icon: Files },
  { to: "/admin/daybook", label: "DayBook Excel", icon: FileSpreadsheet },
  { to: "/admin/pdfs", label: "GST invoice PDFs", icon: FileText },
  { to: "/admin/users", label: "Users", icon: Users },
  { to: "/admin/settings", label: "Settings", icon: Settings },
  { to: "/admin/logs", label: "Logs & errors", icon: ScrollText },
];
