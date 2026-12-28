import { FolderOpen } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { BulkBatch } from "@/types/bulk";

const when = (iso: string) => { const d = new Date(iso); return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(); };

/** Totals shown on the dashboards: everything is counted per batch, because bulk upload is the only way to add invoices. */
export function batchStats(items: BulkBatch[]) {
  const done = items.filter((b) => b.completed).length;
  return {
    batches: items.length,
    completed: done,
    inProgress: items.length - done,
    added: items.reduce((n, b) => n + (b.summary?.added ?? 0), 0),
  };
}

/** The latest batches, newest first. Each row opens the batch in Bulk upload. */
export function RecentBatches({ items, base, showOwner }: { items: BulkBatch[]; base: "/admin" | "/app"; showOwner?: boolean }) {
  const rows = items.slice(0, 8);
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle>Recent batches</CardTitle>
        <Button size="sm" variant="outline" asChild><Link to={`${base}/bulk-history`}>All batches</Link></Button>
      </CardHeader>
      <CardContent className="px-0">
        {rows.length === 0 ? (
          <p className="px-5 py-8 text-center text-sm text-muted-foreground">No batches yet. Start one with Bulk upload.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" aria-label="Recent batches">
              <thead>
                <tr className="border-y border-border bg-muted/60 text-left text-xs text-muted-foreground">
                  <th className="px-5 py-2 font-medium">Started</th>
                  <th className="px-3 py-2 font-medium">Batch</th>
                  {showOwner && <th className="px-3 py-2 font-medium">Owner</th>}
                  <th className="px-3 py-2 text-right font-medium">Files</th>
                  <th className="px-3 py-2 text-right font-medium">Added</th>
                  <th className="px-3 py-2 text-right font-medium">Skipped</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-5 py-2 text-right font-medium">Open</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((b) => (
                  <tr key={b.batch_id} className="border-b border-border/60 last:border-0">
                    <td className="whitespace-nowrap px-5 py-2">{when(b.created_at)}</td>
                    <td className="px-3 py-2 font-mono text-xs">{b.batch_id.slice(0, 8)}</td>
                    {showOwner && <td className="px-3 py-2">{b.owner ?? ""}</td>}
                    <td className="px-3 py-2 text-right tabular-nums">{b.total_files}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{b.summary?.added ?? 0}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{b.summary?.skipped ?? 0}</td>
                    <td className="px-3 py-2">{b.completed ? <Badge variant="success">Completed</Badge> : <Badge variant="warning">In progress</Badge>}</td>
                    <td className="px-5 py-2 text-right">
                      <Button size="sm" variant="outline" asChild><Link to={`${base}/bulk-upload?batch=${b.batch_id}`} aria-label={`Open batch ${b.batch_id.slice(0, 8)}`}><FolderOpen aria-hidden />Open</Link></Button>
                    </td>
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
