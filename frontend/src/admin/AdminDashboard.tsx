import { CheckCircle2, Clock, Download, FileSpreadsheet, FileText, Package, Users } from "lucide-react";
import { FileLink } from "@/components/FileLink";
import { ErrorPanel } from "@/components/QueryState";
import { PageHeader } from "@/components/PageHeader";
import { RecentBatches, batchStats } from "@/components/RecentBatches";
import { StatCard } from "@/components/StatCard";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useQuery } from "@/hooks/useQuery";
import { bulkService } from "@/services/bulk";
import { dashboardService } from "@/services/dashboard";

export function AdminDashboard() {
  const stats = useQuery(dashboardService.admin);
  const batches = useQuery(() => bulkService.list(true));
  const s = stats.data;
  const error = stats.error ?? batches.error;
  const items = batches.data?.items ?? [];
  const b = batchStats(items);
  return (
    <>
      <PageHeader title="Business overview" description="All users, their bulk upload batches and the master DayBook."
        actions={<Button asChild variant="outline"><FileLink href="/api/admin/daybook/download"><Download aria-hidden />Download DayBook.xlsx</FileLink></Button>} />
      {error ? <ErrorPanel message={error} onRetry={() => { stats.reload(); batches.reload(); }} /> : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Batches" value={batches.data ? b.batches : undefined} icon={Package} loading={batches.loading} />
            <StatCard label="In progress" value={batches.data ? b.inProgress : undefined} hint="Still to read, check or send" icon={Clock} loading={batches.loading} />
            <StatCard label="Completed" value={batches.data ? b.completed : undefined} icon={CheckCircle2} loading={batches.loading} />
            <StatCard label="Invoices added" value={batches.data ? b.added : undefined} hint="Added to the DayBook" icon={FileText} loading={batches.loading} />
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
              </CardContent>
            </Card>
          </div>
          {!batches.loading && batches.data && <RecentBatches items={items} base="/admin" showOwner />}
        </div>
      )}
    </>
  );
}
