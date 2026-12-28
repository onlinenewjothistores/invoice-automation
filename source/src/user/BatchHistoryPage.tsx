import { useState } from "react";
import { Download, FolderOpen } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { PageHeader } from "@/components/PageHeader";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/hooks/useAuth";
import { useQuery } from "@/hooks/useQuery";
import { ApiError } from "@/lib/api";
import { bulkService } from "@/services/bulk";
import type { BulkBatch } from "@/types/bulk";

const when = (iso: string) => { const d = new Date(iso); return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(); };

/** Every bulk batch, newest first. Completed batches live here: open one to see its invoices, or download only its added DayBook rows. */
export function BatchHistoryPage() {
  const base = useLocation().pathname.startsWith("/admin") ? "/admin" : "/app";
  const { user } = useAuth();
  const admin = user?.role === "admin";
  const { data, error, loading } = useQuery(() => bulkService.list(admin), [admin]);
  const [dlError, setDlError] = useState<string | null>(null);

  async function download(b: BulkBatch) {
    setDlError(null);
    try { await bulkService.download(b.batch_id); } catch (e) { setDlError(e instanceof ApiError ? e.message : "Download failed."); }
  }

  const rows = data?.items ?? [];
  return (
    <>
      <PageHeader title="Batch history" description="Your bulk upload batches. A batch moves here once every invoice in it was added to the DayBook or skipped."
        actions={<Button variant="outline" asChild><Link to={`${base}/bulk-upload`}>Back to Bulk upload</Link></Button>} />
      {(error || dlError) && <Alert variant="error" className="mb-3">{error ?? dlError}</Alert>}
      {loading ? <p className="text-sm text-muted-foreground" role="status">Loading…</p>
        : rows.length === 0 ? <p className="text-sm text-muted-foreground">No batches yet.</p> : (
          <Card className="overflow-x-auto">
            <table className="w-full text-sm" aria-label="Batches">
              <thead>
                <tr className="border-b border-border text-left text-xs uppercase text-muted-foreground">
                  <th className="px-3 py-2">Started</th><th className="px-3 py-2">Batch</th>{admin && <th className="px-3 py-2">Owner</th>}
                  <th className="px-3 py-2 text-right">Files</th><th className="px-3 py-2 text-right">Added</th>
                  <th className="px-3 py-2 text-right">Skipped</th><th className="px-3 py-2 text-right">Open</th>
                  <th className="px-3 py-2">Status</th><th className="px-3 py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((b) => {
                  const s = b.summary;
                  const open = s ? s.to_check + s.checked + s.failed + s.unread : 0;
                  return (
                    <tr key={b.batch_id} className="border-b border-border last:border-0">
                      <td className="px-3 py-2 whitespace-nowrap">{when(b.created_at)}</td>
                      <td className="px-3 py-2 font-mono text-xs">{b.batch_id.slice(0, 8)}</td>
                      {admin && <td className="px-3 py-2">{b.owner ?? ""}</td>}
                      <td className="px-3 py-2 text-right tabular-nums">{b.total_files}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{s?.added ?? 0}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{s?.skipped ?? 0}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{open}</td>
                      <td className="px-3 py-2">{b.completed ? <Badge variant="success">Completed</Badge> : <Badge variant="warning">In progress</Badge>}</td>
                      <td className="px-3 py-2">
                        <span className="flex justify-end gap-2">
                          <Button size="sm" variant="outline" asChild><Link to={`${base}/bulk-upload?batch=${b.batch_id}`} aria-label={`Open batch ${b.batch_id.slice(0, 8)}`}><FolderOpen aria-hidden />Open</Link></Button>
                          {(s?.added ?? 0) > 0 && <Button size="sm" variant="outline" onClick={() => void download(b)} aria-label={`Download batch ${b.batch_id.slice(0, 8)}`}><Download aria-hidden />Download ({s?.added})</Button>}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </Card>
        )}
    </>
  );
}
