import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { InvoiceStatusBadge } from "@/components/InvoiceStatusBadge";
import { PageHeader } from "@/components/PageHeader";
import { ErrorPanel } from "@/components/QueryState";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@/hooks/useQuery";
import { adminService } from "@/services/admin";
import { cn } from "@/lib/utils";

type Tab = "errors" | "log" | "audit";
const TABS: [Tab, string][] = [["errors", "Error report"], ["log", "Processing log"], ["audit", "Audit trail"]];

export function LogsPage() {
  const [tab, setTab] = useState<Tab>("errors");
  return (
    <>
      <PageHeader title="Logs & errors" description="Failed invoices, the application log and who did what." />
      <div role="tablist" className="mb-3 inline-flex rounded-md border border-border bg-card p-0.5">
        {TABS.map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={cn("rounded px-3 py-1.5 text-sm", tab === k ? "bg-primary font-medium text-primary-foreground" : "text-muted-foreground hover:bg-muted")}>{l}</button>
        ))}
      </div>
      {tab === "errors" && <Errors />}{tab === "log" && <LogView />}{tab === "audit" && <Audit />}
    </>
  );
}

const Empty = ({ children }: { children: string }) => <Card className="p-10 text-center text-sm text-muted-foreground">{children}</Card>;
const Loading = () => <Card className="space-y-2 p-4">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-8 w-full" />)}</Card>;

function Errors() {
  const { data, error, loading, reload } = useQuery(adminService.errors);
  if (error) return <ErrorPanel message={error} onRetry={reload} />;
  if (loading) return <Loading />;
  if (!data?.length) return <Empty>No failed or partially completed invoices.</Empty>;
  return (
    <Card className="overflow-x-auto"><table className="w-full min-w-[40rem] text-sm" aria-label="Error report">
      <thead><tr className="border-b border-border bg-muted/60 text-left text-xs text-muted-foreground"><th className="px-4 py-2.5 font-medium">Invoice / file</th><th className="px-3 font-medium">Status</th><th className="px-3 font-medium">Stage</th><th className="px-3 font-medium">Problem</th><th className="px-4 font-medium">When</th></tr></thead>
      <tbody>{data.map((e) => (
        <tr key={e.key} className="border-b border-border/60 align-top last:border-0">
          <td className="px-4 py-2.5 font-medium">{e.amazon_invoice_no || e.filename}</td><td className="px-3"><InvoiceStatusBadge status={e.status} /></td>
          <td className="px-3">{e.failure_stage || "—"}</td><td className="px-3">{e.failure || "—"}</td><td className="whitespace-nowrap px-4 text-muted-foreground">{e.updated_at.replace("T", " ")}</td></tr>))}</tbody></table></Card>
  );
}

function LogView() {
  const [lines, setLines] = useState(200);
  const { data, error, loading, reload } = useQuery(() => adminService.logs(lines), [lines]);
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <NativeSelect className="w-40" aria-label="Number of lines" value={lines} onChange={(e) => setLines(Number(e.target.value))}>
          {[100, 200, 500, 1000].map((n) => <option key={n} value={n}>Last {n} lines</option>)}</NativeSelect>
        <Button variant="outline" onClick={reload}><RefreshCw aria-hidden />Refresh</Button>
      </div>
      {error ? <ErrorPanel message={error} onRetry={reload} /> : loading ? <Loading /> : !data?.length ? <Empty>The log is empty.</Empty> : (
        <pre className="max-h-[32rem] overflow-auto rounded-lg border border-border bg-sidebar p-4 text-xs leading-relaxed text-sidebar-foreground" aria-label="Application log">{data.join("\n")}</pre>
      )}
    </div>
  );
}

function Audit() {
  const { data, error, loading, reload } = useQuery(adminService.audit);
  if (error) return <ErrorPanel message={error} onRetry={reload} />;
  if (loading) return <Loading />;
  if (!data?.length) return <Empty>No activity yet.</Empty>;
  return (
    <Card className="overflow-x-auto"><table className="w-full min-w-[36rem] text-sm" aria-label="Audit trail">
      <thead><tr className="border-b border-border bg-muted/60 text-left text-xs text-muted-foreground"><th className="px-4 py-2.5 font-medium">When (UTC)</th><th className="px-3 font-medium">User</th><th className="px-3 font-medium">Action</th><th className="px-4 font-medium">Detail</th></tr></thead>
      <tbody>{data.map((a, i) => (<tr key={i} className="border-b border-border/60 last:border-0"><td className="whitespace-nowrap px-4 py-2 text-muted-foreground">{a.at.replace("T", " ").slice(0, 19)}</td><td className="px-3">{a.username ?? "—"}</td><td className="px-3 font-medium">{a.action}</td><td className="px-4 text-muted-foreground">{a.detail}</td></tr>))}</tbody></table></Card>
  );
}
