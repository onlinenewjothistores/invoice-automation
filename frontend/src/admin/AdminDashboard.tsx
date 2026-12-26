import { AlertTriangle, CheckCircle2, Download, FileSpreadsheet, Files, IndianRupee, Users } from "lucide-react";
import { FileLink } from "@/components/FileLink";
import { ErrorPanel } from "@/components/QueryState";
import { PageHeader } from "@/components/PageHeader";
import { RecentInvoices } from "@/components/RecentInvoices";
import { StatCard } from "@/components/StatCard";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useQuery } from "@/hooks/useQuery";
import { dashboardService } from "@/services/dashboard";

export function AdminDashboard() {
  const stats = useQuery(dashboardService.admin);
  const recent = useQuery(dashboardService.adminInvoices);
  const s = stats.data;
  const error = stats.error ?? recent.error;
  return (
    <>
      <PageHeader title="Business overview" description="All users, invoices and the master DayBook."
        actions={<Button asChild variant="outline"><FileLink href="/api/admin/daybook/download"><Download aria-hidden />Download DayBook.xlsx</FileLink></Button>} />
      {error ? <ErrorPanel message={error} onRetry={() => { stats.reload(); recent.reload(); }} /> : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Invoices" value={s?.invoices} icon={Files} loading={stats.loading} />
            <StatCard label="Generated" value={s?.by_status.Generated} icon={CheckCircle2} loading={stats.loading} />
            <StatCard label="Need attention" value={s ? (s.by_status.Failed ?? 0) + (s.by_status["Partially completed"] ?? 0) : undefined}
              hint="Failed or partially completed" icon={AlertTriangle} loading={stats.loading} />
            <StatCard label="Generated value" value={s ? `₹ ${s.generated_amount}` : undefined} icon={IndianRupee} loading={stats.loading} />
          </div>
          <div className="grid gap-3 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader><CardTitle className="flex items-center gap-2"><FileSpreadsheet className="size-4" aria-hidden />Master DayBook</CardTitle></CardHeader>
              <CardContent>
                {s?.daybook.error && <Alert variant="error" className="mb-3">{s.daybook.error}</Alert>}
                <dl className="grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
                  <div><dt className="text-xs text-muted-foreground">Entries</dt><dd className="font-semibold tabular-nums">{s?.daybook.entries ?? "—"}</dd></div>
                  <div><dt className="text-xs text-muted-foreground">Debit total (₹)</dt><dd className="font-semibold tabular-nums">{s?.daybook.total ?? "—"}</dd></div>
                  <div><dt className="text-xs text-muted-foreground">Next voucher</dt><dd className="font-semibold">{s?.daybook.next_voucher ?? "—"}</dd></div>
                  <div><dt className="text-xs text-muted-foreground">Last backup</dt><dd className="truncate font-semibold" title={s?.daybook.last_backup ?? ""}>{s?.daybook.last_backup ? "Available" : "None yet"}</dd></div>
                </dl>
              </CardContent>
            </Card>
            <Card>
              <CardHeader><CardTitle className="flex items-center gap-2"><Users className="size-4" aria-hidden />Users</CardTitle></CardHeader>
              <CardContent>
                <p className="text-2xl font-semibold tabular-nums">{s?.users.active ?? "—"}<span className="text-sm font-normal text-muted-foreground"> active of {s?.users.total ?? "—"}</span></p>
                {!!s?.unassigned_historical && <p className="mt-2 text-xs text-muted-foreground">{s.unassigned_historical} historical invoice(s) have no owner.</p>}
              </CardContent>
            </Card>
          </div>
          {!recent.loading && recent.data && <RecentInvoices items={recent.data.recent} showOwner />}
        </div>
      )}
    </>
  );
}
