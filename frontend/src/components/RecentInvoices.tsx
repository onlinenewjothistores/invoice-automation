import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { InvoiceStatusBadge } from "@/components/InvoiceStatusBadge";
import type { InvoiceSummary } from "@/types/api";

export function RecentInvoices({ items, showOwner }: { items: InvoiceSummary[]; showOwner?: boolean }) {
  return (
    <Card>
      <CardHeader><CardTitle>Recent invoices</CardTitle></CardHeader>
      <CardContent className="px-0">
        {items.length === 0 ? (
          <p className="px-5 py-8 text-center text-sm text-muted-foreground">No invoices yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-y border-border bg-muted/60 text-left text-xs text-muted-foreground">
                  <th className="px-5 py-2 font-medium">Amazon invoice</th>
                  <th className="px-3 py-2 font-medium">Customer</th>
                  <th className="px-3 py-2 font-medium">GST invoice</th>
                  <th className="px-3 py-2 text-right font-medium">Amount (₹)</th>
                  <th className="px-5 py-2 font-medium">Status</th>
                  {showOwner && <th className="px-3 py-2 font-medium">Owner</th>}
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.key} className="border-b border-border/60 last:border-0">
                    <td className="px-5 py-2 font-medium">{r.amazon_invoice_no}</td>
                    <td className="max-w-56 truncate px-3 py-2">{r.customer}</td>
                    <td className="px-3 py-2 text-muted-foreground">{r.output_invoice_no || "—"}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{r.amount || "—"}</td>
                    <td className="px-5 py-2"><InvoiceStatusBadge status={r.status} resumeKey={r.can_resume ? r.key : undefined} /></td>
                    {showOwner && <td className="px-3 py-2 text-muted-foreground">{r.owner ?? "unassigned"}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
