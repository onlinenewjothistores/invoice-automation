import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Download, FileText, Layers, Search, X } from "lucide-react";
import { FileLink } from "@/components/FileLink";
import { ContinueLink } from "@/components/InvoiceStatusBadge";
import { PageHeader } from "@/components/PageHeader";
import { ErrorPanel } from "@/components/QueryState";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@/hooks/useQuery";
import { cn } from "@/lib/utils";
import { adminService } from "@/services/admin";
import { invoiceService } from "@/services/invoices";
import { fmtDate } from "@/user/MyInvoicesPage";
import type { HistoryItem } from "@/types/invoice";

const STATUSES = ["Generated", "Pending review", "Partially completed", "Failed"];

const TONE: Record<string, { badge: "success" | "warning" | "danger" | "muted"; dot: string }> = {
  Generated: { badge: "success", dot: "bg-emerald-500" },
  "Pending review": { badge: "muted", dot: "bg-slate-400" },
  "Partially completed": { badge: "warning", dot: "bg-amber-500" },
  Failed: { badge: "danger", dot: "bg-red-500" },
};

const fmtAmount = (v: string | number | null | undefined) => {
  const n = Number(v);
  return v === null || v === undefined || v === "" || Number.isNaN(n)
    ? "—" : n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
};

/** Admin list of every processed invoice. `pdfOnly` turns it into the GST-invoice PDF history. */
export function InvoiceListPage({ pdfOnly = false }: { pdfOnly?: boolean }) {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [owner, setOwner] = useState("");
  const [applied, setApplied] = useState({ q: "", status: "" });
  useEffect(() => { const t = setTimeout(() => setApplied({ q, status }), 300); return () => clearTimeout(t); }, [q, status]);
  const { data, error, loading, reload } = useQuery(() => adminService.invoices(applied.q, applied.status), [applied.q, applied.status]);
  const [first, setFirst] = useState(true);
  useEffect(() => { if (!loading) setFirst(false); }, [loading]);

  const all = data?.items ?? [];
  const owners = useMemo(() => Array.from(new Set(all.map((r) => r.owner ?? "unassigned"))).sort(), [all]);
  const items = all.filter((r) => (!pdfOnly || r.has_pdf) && (!owner || (r.owner ?? "unassigned") === owner));

  // Per-status counts for the tabs, taken from the last unfiltered result so they stay stable while a tab is active.
  const [counts, setCounts] = useState<Record<string, number>>({});
  useEffect(() => {
    if (applied.status || !data) return;
    const c: Record<string, number> = {};
    data.items.forEach((r) => { c[r.status] = (c[r.status] ?? 0) + 1; });
    setCounts(c);
  }, [data, applied.status]);
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const filtered = Boolean(applied.q || applied.status || owner);

  return (
    <>
      <PageHeader title={pdfOnly ? "GST invoice PDFs" : "All invoices"}
        description={pdfOnly ? "Every generated NEW JOTHI STORES LLP GST invoice PDF." : "Every processed invoice across all users."}
        actions={!pdfOnly && (
          <Button asChild size="sm"><Link to="/admin/bulk-upload"><Layers aria-hidden />Bulk upload</Link></Button>
        )} />

      {!pdfOnly && (
        <div role="tablist" aria-label="Filter by status" className="mb-4 flex flex-wrap gap-1.5">
          {[{ label: "All", value: "" }, ...STATUSES.map((s) => ({ label: s, value: s }))].map((t) => {
            const active = status === t.value;
            const n = t.value ? counts[t.value] : total;
            return (
              <button key={t.label} type="button" role="tab" aria-selected={active} onClick={() => setStatus(t.value)}
                className={cn("inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm transition-colors",
                  active ? "border-primary bg-primary text-primary-foreground shadow-sm"
                    : "border-border bg-card text-muted-foreground hover:border-primary/40 hover:text-foreground")}>
                {t.value && <span className={cn("size-2 rounded-full", TONE[t.value]?.dot, active && "ring-2 ring-white/60")} aria-hidden />}
                {t.label}
                {n !== undefined && (
                  <span className={cn("rounded-full px-1.5 text-xs tabular-nums", active ? "bg-white/20" : "bg-muted")}>{n}</span>
                )}
              </button>
            );
          })}
        </div>
      )}

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="relative min-w-60 flex-1 sm:max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input className="bg-card pl-9 pr-9" placeholder="Search invoice, customer, GST invoice, user…" aria-label="Search invoices" value={q} onChange={(e) => setQ(e.target.value)} />
          {q && (
            <button type="button" onClick={() => setQ("")} aria-label="Clear search"
              className="absolute right-2 top-1/2 grid size-6 -translate-y-1/2 place-items-center rounded-full text-muted-foreground hover:bg-muted hover:text-foreground">
              <X className="size-3.5" aria-hidden />
            </button>
          )}
        </div>
        <NativeSelect className="w-44 bg-card" aria-label="Filter by owner" value={owner} onChange={(e) => setOwner(e.target.value)}>
          <option value="">All owners</option>{owners.map((o) => <option key={o}>{o}</option>)}
        </NativeSelect>
        {filtered && (
          <Button variant="ghost" size="sm" onClick={() => { setQ(""); setStatus(""); setOwner(""); }}>Reset filters</Button>
        )}
        <p className="ml-auto text-sm text-muted-foreground" aria-live="polite">
          {loading && !first ? "Updating…" : `${items.length} invoice${items.length === 1 ? "" : "s"}`}
        </p>
      </div>

      {error ? <ErrorPanel message={error} onRetry={reload} /> : first && loading ? (
        <Card className="space-y-2 p-4">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-11 w-full" />)}</Card>
      ) : items.length === 0 ? (
        <Card className="flex flex-col items-center gap-2 p-12 text-center">
          <span className="grid size-12 place-items-center rounded-full bg-muted text-muted-foreground"><FileText className="size-6" aria-hidden /></span>
          <p className="font-medium">{filtered ? "No invoices match your filters" : "No invoices yet"}</p>
          <p className="text-sm text-muted-foreground">{filtered ? "Try a different search or clear the filters." : "Invoices will appear here once they are processed."}</p>
        </Card>
      ) : (
        <Card className={cn("overflow-hidden transition-opacity", loading && "opacity-60")}>
          <div className="max-h-[calc(100vh-20rem)] min-h-64 overflow-auto">
            <table className="w-full min-w-[60rem] border-separate border-spacing-0 text-sm" aria-label={pdfOnly ? "GST invoice PDFs" : "All invoices"}>
              <thead>
                <tr className="text-left text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  {[
                    [pdfOnly ? "GST invoice" : "Amazon invoice", "px-5 text-left"], [pdfOnly ? "Amazon invoice" : "GST invoice", "px-3 text-left"],
                    ["Customer", "px-3 text-left"], ["Invoice date", "px-3 text-left"], ["Amount (₹)", "px-3 text-right"],
                    ["Status", "px-3 text-left"], ["Owner", "px-3 text-left"], ["Actions", "px-5 text-right"],
                  ].map(([h, c]) => (
                    <th key={h} scope="col" className={cn("sticky top-0 z-10 whitespace-nowrap border-b border-border bg-muted py-3", c)}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {items.map((r) => <Row key={r.key} r={r} pdfOnly={pdfOnly} />)}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}

function Row({ r, pdfOnly }: { r: HistoryItem; pdfOnly: boolean }) {
  const a = pdfOnly ? r.output_invoice_no || "—" : r.amazon_invoice_no;
  const b = pdfOnly ? r.amazon_invoice_no : r.output_invoice_no || "—";
  const tone = TONE[r.status] ?? { badge: "muted" as const, dot: "bg-slate-400" };
  const cell = "whitespace-nowrap border-b border-border/60 px-3 py-3 group-last:border-0";
  return (
    <tr className="group transition-colors hover:bg-muted/50">
      <td className={cn(cell, "px-5 font-semibold")}>{a}</td>
      <td className={cn(cell, "font-mono text-xs", b === "—" ? "text-muted-foreground/60" : "text-muted-foreground")}>{b}</td>
      <td className={cn(cell, "max-w-56 truncate font-medium")} title={r.customer}>{r.customer}</td>
      <td className={cn(cell, "text-muted-foreground")}>{fmtDate(r.invoice_date)}</td>
      <td className={cn(cell, "text-right font-medium tabular-nums")}>{fmtAmount(r.amount)}</td>
      <td className={cell}>
        <Badge variant={tone.badge} className="gap-1.5 py-1 pl-2 pr-2.5">
          <span className={cn("size-1.5 rounded-full", tone.dot)} aria-hidden />{r.status}
        </Badge>
      </td>
      <td className={cell}>
        {r.owner ? (
          <span className="inline-flex items-center gap-2">
            <span className="grid size-6 place-items-center rounded-full bg-primary/10 text-[11px] font-semibold uppercase text-primary" aria-hidden>{r.owner[0]}</span>
            {r.owner}
          </span>
        ) : <Badge variant="muted" title="Historical invoice – no reliable owner">unassigned</Badge>}
      </td>
      <td className={cn(cell, "px-5")}>
        <div className="flex items-center justify-end gap-1.5">
          {r.can_resume && (
            <ContinueLink invoiceKey={r.key}
              className="inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-md border border-cta-border bg-cta px-3 text-xs font-medium text-cta-foreground shadow-sm hover:bg-cta-hover" />
          )}
          {r.has_pdf && <Button asChild variant="outline" size="sm"><FileLink href={invoiceService.pdfUrl(r.key)} download aria-label={`Download PDF ${r.amazon_invoice_no}`}><Download aria-hidden />PDF</FileLink></Button>}
          <Button asChild variant="ghost" size="sm" className="text-muted-foreground hover:text-foreground"><FileLink href={adminService.sourceUrl(r.key)} target="_blank" rel="noreferrer" aria-label={`View Amazon PDF ${r.amazon_invoice_no}`}><FileText aria-hidden />Amazon</FileLink></Button>
        </div>
      </td>
    </tr>
  );
}
