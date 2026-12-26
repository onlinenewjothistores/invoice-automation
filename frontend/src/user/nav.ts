import { Files, History, Layers, LayoutDashboard } from "lucide-react";
import type { NavItem } from "@/layouts/AppShell";

export const userNav: NavItem[] = [
  { to: "/app", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/app/bulk-upload", label: "Bulk upload", icon: Layers },
  { to: "/app/bulk-history", label: "Batch history", icon: History },
  { to: "/app/invoices", label: "My invoices", icon: Files },
];
