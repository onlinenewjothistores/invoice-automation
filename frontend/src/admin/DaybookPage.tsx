import { useMemo, useState } from "react";
import { Download, Search, X } from "lucide-react";
import { FileLink } from "@/components/FileLink";
import { PageHeader } from "@/components/PageHeader";
import { ErrorPanel } from "@/components/QueryState";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { StatCard } from "@/components/StatCard";
import { useQuery } from "@/hooks/useQuery";
import { adminService } from "@/services/admin";
import { FileSpreadsheet, Hash, IndianRupee, ListOrdered } from "lucide-react";

const fmt = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "2-digit" }) : "");

export function DaybookPage() {
  const { data, error, loading, reload } = useQuery(adminService.daybook);
  const [q, setQ] = useState("");
  const rows = useMemo(() => {
    const all = data?.entries ?? [];
    const s = q.trim().toLowerCase();
    return s ? all.filter((e) => `${e.particulars} ${e.vch_no}`.toLowerCase().includes(s)) : all;
  }, [data, q]);
  const s = data?.summary;
  return (
    <>
      <PageHeader title="DayBook Excel" description="The one master workbook. Entries are added only by confirmed invoices; nothing here edits or deletes a record."
        actions={<Button asChild><FileLink href={adminService.daybookUrl}><Download aria-hidden />Download DayBook.xlsx</FileLink></Button>} />
      {error ? <ErrorPanel message={error} onRetry={reload} /> : (
        <div className="space-y-4">
          {s?.error && <Alert variant="error" title="DayBook problem">{s.error}</Alert>}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Entries" value={s?.entries} icon={ListOrdered} loading={loading} />
            <StatCard label="Debit total (₹)" value={s?.total ?? "—"} icon={IndianRupee} loading={loading} />
            <StatCard label="Next voucher" value={s?.next_voucher ?? "—"} icon={Hash} loading={loading} />
            <StatCard label="Last backup" value={s?.last_backup ? "Available" : "None yet"} hint={s?.last_backup ?? "Created before the first change"} icon={FileSpreadsheet} loading={loading} />
          </div>
          <Card>
            <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>Register entries</CardTitle>
                {!loading && data && <p className="mt-0.5 text-xs text-muted-foreground">{q.trim() ? `${rows.length} of ${data.entries.length} entries match` : `${data.entries.length} entries · in voucher order`}</p>}
              </div>
              <div className="relative w-full sm:w-72">
                <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-muted-foreground" aria-hidden />
                <Input className="h-9 pl-9 pr-9" placeholder="Search particulars or Vch No." aria-label="Search DayBook" value={q} onChange={(e) => setQ(e.target.value)} />
                {q && <button type="button" onClick={() => setQ("")} aria-label="Clear search"
                  className="absolute right-2 top-2 grid size-5 place-items-center rounded text-muted-foreground hover:bg-muted hover:text-foreground"><X className="size-3.5" aria-hidden /></button>}
              </div>
            </CardHeader>
            <CardContent className="px-0">
              {loading ? <div className="space-y-2 px-5">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-8 w-full" />)}</div>
                : rows.length === 0 ? <p className="px-5 py-8 text-center text-sm text-muted-foreground">{q ? "No entries match." : "The DayBook has no entries yet. They appear here as invoices are confirmed."}</p> : (
                <div className="max-h-[65vh] overflow-auto">
                  <table className="w-full min-w-[40rem] text-sm" aria-label="DayBook entries">
                    <thead className="sticky top-0 z-10"><tr className="border-y border-border bg-muted text-left text-xs uppercase tracking-wide text-muted-foreground">
                      <th className="px-5 py-2.5 font-medium">Date</th><th className="px-3 font-medium">Particulars</th><th className="px-3 font-medium">Vch Type</th>
                      <th className="px-3 font-medium">Vch No.</th><th className="px-5 text-right font-medium">Debit (₹)</th></tr></thead>
                    <tbody>{rows.map((e) => (
                      <tr key={e.row} className="border-b border-border/60 transition-colors last:border-0 even:bg-muted/30 hover:bg-primary/5">
                        <td className="whitespace-nowrap px-5 py-2.5 text-muted-foreground tabular-nums">{fmt(e.date)}</td>
                        <td className="px-3 font-medium">{e.particulars}</td>
                        <td className="px-3"><Badge variant="muted" className="whitespace-nowrap">{e.vch_type}</Badge></td>
                        <td className="whitespace-nowrap px-3 font-semibold tabular-nums">{e.vch_no}</td>
                        <td className="whitespace-nowrap px-5 text-right font-medium tabular-nums">{e.debit}</td></tr>))}</tbody>
                    {!q.trim() && s?.total && <tfoot className="sticky bottom-0"><tr className="border-t-2 border-border bg-muted font-semibold">
                      <td className="px-5 py-2.5" colSpan={4}>Total ({data?.entries.length ?? 0} entries)</td>
                      <td className="whitespace-nowrap px-5 text-right tabular-nums">₹ {s.total}</td></tr></tfoot>}
                  </table>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </>
  );
}
