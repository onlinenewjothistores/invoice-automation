export type Role = "admin" | "user";

export interface User {
  id: number;
  username: string;
  full_name: string;
  role: Role;
  active: boolean;
}

export interface InvoiceSummary {
  key: string;
  can_resume?: boolean;
  amazon_invoice_no: string;
  status: string;
  customer: string;
  amount: string;
  output_invoice_no: string;
  updated_at: string;
  owner?: string | null;
}

export interface DashboardStats {
  stats: {
    total: number;
    "Pending review": number;
    Generated: number;
    "Partially completed": number;
    Failed: number;
    generated_amount: string;
  };
  recent: InvoiceSummary[];
}

export interface DaybookSummary {
  exists: boolean;
  entries: number;
  total: string | null;
  next_voucher: string | null;
  last_backup: string | null;
  error: string;
}

export interface AdminStats {
  invoices: number;
  by_status: Record<string, number>;
  generated_amount: string;
  unassigned_historical: number;
  users: { total: number; active: number };
  daybook: DaybookSummary;
}
