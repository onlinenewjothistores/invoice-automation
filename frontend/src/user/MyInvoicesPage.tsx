import { useEffect, useState } from "react";
import { FileLink } from "@/components/FileLink";
import { Download, Search } from "lucide-react";
import { InvoiceStatusBadge } from "@/components/InvoiceStatusBadge";
import { PageHeader } from "@/components/PageHeader";
import { ErrorPanel } from "@/components/QueryState";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@/hooks/useQuery";
import { invoiceService } from "@/services/invoices";
import type { HistoryItem } from "@/types/invoice";

const STATUSES = ["Generated", "Pending review", "Partially completed", "Failed"];
export const fmtDate = (iso: string) => (iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }) : "—");

function PdfButton({ r }: { r: HistoryItem }) {
  return r.has_pdf
    ? <Button asChild variant="outline" size="sm"><FileLink href={invoiceService.pdfUrl(r.key)} download aria-label={`Download PDF ${r.amazon_invoice_no}`}><Download aria-hidden />PDF</FileLink></Button>
    : <span className="text-xs text-muted-foreground">—</span>;
}

export function MyInvoicesPage() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [applied, setApplied] = useState({ q: "", status: "" });
  useEffect(() => { const t = setTimeout(() => setApplied({ q, status }), 300); return () => clearTimeout(t); }, [q, status]);
  const { data, error, loading, reload } = useQuery(() => invoiceService.list(applied.q, applied.status), [applied.q, applied.status]);
  const [first, setFirst] = useState(true);
  useEffect(() => { if (!loading) setFirst(false); }, [loading]);   // skeleton only on the very first load
  const items = data?.items ?? [];

  return (
    <>
      <PageHeader title="My invoices" description="Invoices you have uploaded and processed." />
      <div className="mb-3 flex flex-wrap gap-2">
        <div className="relative min-w-56 flex-1 sm:max-w-sm">
          <Search className="pointer-events-none absolute left-3 top-3 size-4 text-muted-foreground" aria-hidden />
          <Input className="pl-9" placeholder="Search invoice number, customer, GST invoice…" aria-label="Search invoices" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <NativeSelect className="w-48" aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>{STATUSES.map((s) => <option key={s}>{s}</option>)}
        </NativeSelect>
      </div>
      {error ? <ErrorPanel message={error} onRetry={reload} /> : first && loading ? (
        <Card className="space-y-2 p-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-9 w-full" />)}</Card>
      ) : items.length === 0 ? (
        <Card className="p-10 text-center text-sm text-muted-foreground">{applied.q || applied.status ? "No invoices match your search." : "You have not processed any invoices yet."}</Card>
      ) : (
        <>
          <Card className="hidden overflow-hidden md:block">
            <table className="w-full text-sm" aria-label="My invoices">
              <thead><tr className="border-b border-border bg-muted/60 text-left text-xs text-muted-foreground">
                <th className="px-4 py-2.5 font-medium">Amazon invoice</th><th className="px-3 font-medium">Customer</th><th className="px-3 font-medium">Invoice date</th>
                <th className="px-3 text-right font-medium">Amount (₹)</th><th className="px-3 font-medium">GST invoice</th><th className="px-3 font-medium">Status</th><th className="px-4 font-medium">PDF</th></tr></thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.key} className="border-b border-border/60 last:border-0">
                    <td className="px-4 py-2.5 font-medium">{r.amazon_invoice_no}</td>
                    <td className="max-w-56 truncate px-3">{r.customer}</td>
                    <td className="px-3 whitespace-nowrap">{fmtDate(r.invoice_date)}</td>
                    <td className="px-3 text-right tabular-nums">{r.amount || "—"}</td>
                    <td className="px-3 text-muted-foreground">{r.output_invoice_no || "—"}</td>
                    <td className="px-3"><InvoiceStatusBadge status={r.status} resumeKey={r.can_resume ? r.key : undefined} /></td>
                    <td className="px-4"><PdfButton r={r} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <ul className="space-y-2 md:hidden" aria-label="My invoices">
            {items.map((r) => (
              <li key={r.key}><Card className="p-3">
                <div className="flex items-start justify-between gap-2"><div><p className="font-medium">{r.amazon_invoice_no}</p><p className="text-sm text-muted-foreground">{r.customer}</p></div><InvoiceStatusBadge status={r.status} resumeKey={r.can_resume ? r.key : undefined} /></div>
                <dl className="mt-2 grid grid-cols-2 gap-1 text-xs"><dt className="text-muted-foreground">Invoice date</dt><dd className="text-right">{fmtDate(r.invoice_date)}</dd>
                  <dt className="text-muted-foreground">Amount</dt><dd className="text-right tabular-nums">₹ {r.amount || "—"}</dd>
                  <dt className="text-muted-foreground">GST invoice</dt><dd className="text-right">{r.output_invoice_no || "—"}</dd></dl>
                <div className="mt-2 flex justify-end"><PdfButton r={r} /></div>
              </Card></li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-muted-foreground">{data?.count} invoice(s)</p>
        </>
      )}
    </>
  );
}
