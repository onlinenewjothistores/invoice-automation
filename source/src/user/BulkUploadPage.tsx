import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, CheckCircle2, Download, Eye, History, GripVertical, Loader2, Pause, Play, PlayCircle, RotateCcw, Send, UploadCloud, X } from "lucide-react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { PageHeader } from "@/components/PageHeader";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { ApiError } from "@/lib/api";
import { bulkService } from "@/services/bulk";
import type { BulkBatch, BulkItem, BulkRejected, ProcessStatus, SendPreview } from "@/types/bulk";

const msg = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const remembered = {
  get: () => { try { return localStorage.getItem("bulk.lastBatch"); } catch { return null; } },
  set: (id: string | null) => { try { if (id) localStorage.setItem("bulk.lastBatch", id); else localStorage.removeItem("bulk.lastBatch"); } catch { /* storage blocked */ } },
};
const kb = (n: number) => `${(n / 1024).toFixed(0)} KB`;
const LABEL: Record<ProcessStatus, string> = { waiting: "Waiting", processing: "Reading…", review: "To check", failed: "Failed", skipped: "Skipped" };
const VARIANT: Record<ProcessStatus, "muted" | "warning" | "success" | "danger"> = { waiting: "muted", processing: "warning", review: "success", failed: "danger", skipped: "muted" };

/** Bulk upload: a persistent, ordered queue in front of the ONE invoice engine. It only queues, orders, starts/pauses and
 * shows progress; reading, review, confirmation and generation of each invoice are the normal single-invoice workflow. */
export function BulkUploadPage() {
  const base = useLocation().pathname.startsWith("/admin") ? "/admin" : "/app";
  const [batch, setBatch] = useState<BulkBatch | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rejected, setRejected] = useState<BulkRejected[]>([]);
  const [adding, setAdding] = useState<string | null>(null);
  const [dragId, setDragId] = useState<number | null>(null);
  const [preview, setPreview] = useState<SendPreview | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const [params, setParams] = useSearchParams();
  const wanted = params.get("batch") ?? remembered.get();

  // The batch comes back after a refresh, Back, a closed browser or a server restart: the one named in the address
  // (?batch=), else the last one opened here, else the newest. The statuses always come from the backend.
  useEffect(() => {
    let alive = true;
    // the list holds summaries only (no files), so load the newest one in full
    const newest = () => bulkService.list().then((r) => { const open = r.items.find((x) => !x.completed); return open ? bulkService.get(open.batch_id) : null; });
    // a COMPLETED batch lives in Batch history: it is only shown when opened from there (?batch=)
    const inAddress = !!params.get("batch");
    (wanted ? bulkService.get(wanted).then((b) => (b.completed && !inAddress ? newest() : b)).catch(newest) : newest())
      .then((b) => { if (alive) setBatch(b); })
      .catch((e: unknown) => alive && setError(msg(e))).finally(() => alive && setLoading(false));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const batchId = batch?.batch_id;
  const navigate = useNavigate();
  const sentRef = useRef(false);                               // this page started a send: when it ends the batch is complete
  useEffect(() => {
    if (!batch) return;
    if (batch.send_state === "running") sentRef.current = true;
    else if (sentRef.current && batch.completed) { sentRef.current = false; navigate(`${base}/bulk-history`); }
  }, [batch, base, navigate]);
  useEffect(() => {                                           // keep the open batch in the address and in this browser
    if (!batchId) return;
    remembered.set(batchId);
    if (params.get("batch") !== batchId) setParams({ batch: batchId }, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [batchId]);
  const live = batch?.run_state === "running" || (batch?.progress.processing ?? 0) > 0 || batch?.send_state === "running";
  useEffect(() => {
    if (!batchId || !live) return;
    const t = setInterval(() => { bulkService.get(batchId).then(setBatch).catch(() => undefined); }, 2000);
    return () => clearInterval(t);
  }, [batchId, live]);

  const act = useCallback(async (fn: () => Promise<BulkBatch>) => {
    setBusy(true); setError(null);
    try { setBatch(await fn()); } catch (e) { setError(msg(e)); } finally { setBusy(false); }
  }, []);

  async function addFiles(files: FileList | null) {
    if (!files?.length) return;
    const chosen = Array.from(files);                          // copy now: the input is cleared right after this call
    setError(null);
    let b = batch && batch.editable ? batch : null;
    try {
      if (!b) { b = await bulkService.create(); setBatch(b); setRejected([]); }
    } catch (e) { setError(msg(e)); return; }
    const refused: BulkRejected[] = [];
    for (const f of chosen) {                       // one file per request, in the order chosen
      setAdding(f.name);
      try { await bulkService.addFile(b.batch_id, f); }
      catch (e) { refused.push({ filename: f.name, kind: e instanceof ApiError ? e.kind : "", message: msg(e) }); }
    }
    setAdding(null);
    setRejected((r) => [...r, ...refused]);
    try { setBatch(await bulkService.get(b.batch_id)); } catch (e) { setError(msg(e)); }
  }

  const items = batch?.items ?? [];
  const move = (from: number, to: number) => {
    if (!batch || to < 0 || to >= items.length || from === to) return;
    const ids = items.map((i) => i.item_id);
    ids.splice(to, 0, ids.splice(from, 1)[0]);
    void act(() => bulkService.reorder(batch.batch_id, ids));
  };

  async function openSend() {
    if (!batch) return;
    setError(null);
    try { setPreview(await bulkService.sendPreview(batch.batch_id)); setPreviewOpen(true); } catch (e) { setError(msg(e)); }
  }
  async function downloadAdded() {
    if (!batch) return;
    setError(null);
    try { await bulkService.download(batch.batch_id); } catch (e) { setError(msg(e)); }
  }
  async function sendAll() {
    if (!batch) return;
    setPreviewOpen(false);
    sentRef.current = true;
    await act(() => bulkService.sendAll(batch.batch_id));
  }

  const p = batch?.progress;
  const editable = !!batch?.editable;
  const toSend = items.filter((i) => i.process_status === "review" && i.checked && i.send_status !== "added").length;
  const added = items.filter((i) => i.send_status === "added").length;
  const sendFailed = items.filter((i) => i.send_status === "failed").length;
  const toCheck = items.filter((i) => i.process_status === "review" && !i.checked && i.send_status !== "added").length;
  const checkedOpen = toSend;
  const readingLeft = (p?.waiting ?? 0) + (p?.processing ?? 0) > 0;
  const sending = batch?.send_state === "running";
  const canStart = editable && items.length > 0;

  return (
    <>
      <PageHeader title="Bulk upload" description="Queue up to 50 Amazon supplier-copy PDFs. They are read one at a time in your order; you check each invoice, then send all checked invoices to the DayBook together."
        actions={<div className="flex flex-wrap gap-2">
          <Button variant="outline" asChild><Link to={`${base}/bulk-history`}><History aria-hidden />Batch history</Link></Button>
          {batch && !editable && batch.run_state !== "running" && batch.run_state !== "paused" &&
            <Button variant="outline" onClick={() => { remembered.set(null); setParams({}, { replace: true }); setBatch(null); setRejected([]); setError(null); }}>Start a new batch</Button>}
        </div>} />
      {error && <Alert variant="error" className="mb-3">{error}</Alert>}
      {loading ? <p className="text-sm text-muted-foreground" role="status">Loading…</p> : (
        <div className="space-y-4">
          {(!batch || editable) && (
            <Card className="p-4">
              <button type="button" onClick={() => input.current?.click()} disabled={!!adding || items.length >= (batch?.max_files ?? 50)}
                className="flex w-full flex-col items-center gap-2 rounded-lg border-2 border-dashed border-input px-6 py-8 text-center hover:border-primary/60 hover:bg-muted/50 disabled:opacity-50">
                <UploadCloud className="size-8 text-primary" aria-hidden />
                <span className="text-sm font-medium">{adding ? `Adding ${adding}…` : "Choose PDFs to add to the queue"}</span>
                <span className="text-xs text-muted-foreground">Select many files at once · up to {batch?.max_files ?? 50} per batch · added to the end of the queue</span>
              </button>
              <input ref={input} type="file" multiple accept="application/pdf,.pdf" className="sr-only" data-testid="bulk-input"
                onChange={(e) => { void addFiles(e.target.files); e.target.value = ""; }} />
            </Card>
          )}

          {rejected.length > 0 && (
            <Alert variant="warning" title={`${rejected.length} file(s) were not added`}>
              <ul className="list-disc pl-5" aria-label="Files not added">{rejected.map((r, i) => <li key={i}><b>{r.filename}</b> – {r.message}</li>)}</ul>
            </Alert>
          )}

          {batch && p && (
            <Card className="p-4" aria-label="Batch status">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div role="status" data-testid="bulk-progress">
                  <p className="text-sm font-medium">
                    {batch.run_state === "idle" && `${items.length} of ${batch.max_files} files in the queue`}
                    {batch.run_state === "running" && `${p.finished} of ${p.total} read${p.current ? ` · reading ${p.current.filename}` : ""}`}
                    {batch.run_state === "paused" && `Paused · ${p.finished} of ${p.total} read`}
                    {batch.run_state === "done" && `Finished · ${p.finished} of ${p.total} read`}
                  </p>
                  {batch.run_state !== "idle" && (
                    <p className="text-xs text-muted-foreground">{toCheck} to check · {checkedOpen} checked · {p.failed} failed · {p.skipped} skipped · {p.waiting} waiting</p>
                  )}
                </div>
                <div className="flex flex-wrap gap-2">
                  {batch.run_state === "idle" && <Button onClick={() => void act(() => bulkService.start(batch.batch_id))} disabled={!canStart || busy || !!adding}><Play aria-hidden />Start reading</Button>}
                  {batch.run_state === "running" && <Button variant="outline" onClick={() => void act(() => bulkService.pause(batch.batch_id))} disabled={busy}><Pause aria-hidden />Pause</Button>}
                  {batch.run_state === "paused" && <Button onClick={() => void act(() => bulkService.resume(batch.batch_id))} disabled={busy}><Play aria-hidden />Resume</Button>}
                  {(batch.run_state === "paused" || batch.run_state === "done") && p.failed > 0 &&
                    <Button variant="outline" onClick={() => void act(() => bulkService.retryFailed(batch.batch_id))} disabled={busy}><RotateCcw aria-hidden />Retry failed</Button>}
                </div>
              </div>
              {batch.run_state === "running" && p.total > 0 && (
                <div className="mt-3 h-2 overflow-hidden rounded-full bg-muted" aria-hidden><div className="h-full bg-primary transition-all" style={{ width: `${(100 * p.finished) / p.total}%` }} /></div>
              )}
            </Card>
          )}

          {batch?.completed && (
            <Alert variant="success" title="This batch is completed" data-testid="bulk-completed">
              Every invoice was added to the DayBook or skipped. It is kept in <Link className="underline" to={`${base}/bulk-history`}>Batch history</Link>.
            </Alert>
          )}
          {batch && !editable && (toSend > 0 || added > 0 || sendFailed > 0 || toCheck > 0) && (
            <Card className="border-primary/20 bg-primary/[0.03] p-4" aria-label="DayBook">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div role="status" data-testid="bulk-send-status">
                  <p className="text-sm font-medium">
                    {sending ? `Adding to the DayBook… ${added} added` : `${toSend} checked · ${toCheck} still to check · ${added} added to the DayBook${sendFailed ? ` · ${sendFailed} failed` : ""}`}
                  </p>
                  {!sending && toCheck === 0 && toSend > 0 && <p className="text-sm font-medium text-success" data-testid="bulk-ready">All checks completed · Ready to send</p>}
                  {!sending && sendFailed > 0 && <p className="text-xs text-destructive">{sendFailed} invoice(s) were not posted (reason shown on the row). Press Send again to retry only those; added invoices are never posted twice.</p>}
                  <p className="text-xs text-muted-foreground">Open each invoice with <b>Check</b>, compare it with the PDF and press Confirm. Then send all checked invoices to the DayBook together.{toCheck > 0 ? ` ${toCheck} unchecked invoice(s) will not be sent.` : ""}</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button onClick={() => void openSend()} disabled={toSend === 0 || readingLeft || sending || busy} loading={sending}><Send aria-hidden />Send all checked to DayBook ({toSend})</Button>
                  {added > 0 && <Button variant="outline" disabled={sending} onClick={() => void downloadAdded()}><Download aria-hidden />Download this batch ({added})</Button>}
                </div>
              </div>
            </Card>
          )}

          {items.length > 0 && (
            <ol className="space-y-2" aria-label="Upload queue">
              {items.map((it, idx) => (
                <QueueRow key={it.item_id} it={it} index={idx} batchId={batch?.batch_id} last={items.length - 1} editable={editable} busy={busy} base={base} dragging={dragId === it.item_id}
                  onUp={() => move(idx, idx - 1)} onDown={() => move(idx, idx + 1)}
                  onRemove={() => void act(() => bulkService.remove(batch!.batch_id, it.item_id))}
                  onDragStart={() => setDragId(it.item_id)} onDragEnd={() => setDragId(null)}
                  onDrop={() => { const from = items.findIndex((x) => x.item_id === dragId); setDragId(null); move(from, idx); }} />
              ))}
            </ol>
          )}
          {batch && items.length === 0 && editable && <p className="text-sm text-muted-foreground">The queue is empty. Choose PDFs above.</p>}
          {!batch && <p className="text-sm text-muted-foreground">Nothing reaches the DayBook automatically: after reading, open each invoice with <b>Check</b>, confirm it, then use <b>Send all checked to DayBook</b>.</p>}
        </div>
      )}
      <Dialog open={previewOpen} onOpenChange={setPreviewOpen}>
        <DialogContent className="max-w-lg">
          <DialogTitle>Add {preview?.count ?? 0} invoice(s) to the DayBook?</DialogTitle>
          <DialogDescription>
            Each invoice gets its GST invoice PDF and one DayBook entry, one at a time in queue order. Total ₹ {preview?.total}.
            {preview && preview.not_checked > 0 ? ` ${preview.not_checked} invoice(s) are not checked yet and will not be added.` : ""}
          </DialogDescription>
          <ul className="mt-3 max-h-56 space-y-1 overflow-auto text-sm" aria-label="Invoices to add">
            {preview?.items.map((i) => <li key={i.item_id} className="flex justify-between gap-3"><span className="min-w-0 truncate">{i.position}. {i.invoice_key}{i.customer ? ` · ${i.customer}` : ""}</span><span className="shrink-0 text-muted-foreground">{i.voucher}{i.amount ? ` · ₹ ${i.amount}` : ""}</span></li>)}
          </ul>
          <div className="mt-5 flex justify-end gap-2">
            <DialogClose asChild><Button variant="outline">Cancel</Button></DialogClose>
            <Button onClick={() => void sendAll()} disabled={!preview?.count}>Yes, add {preview?.count ?? 0} invoice(s)</Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

/** Left edge colour of a row: green = added, blue = checked, red = failed, grey = skipped, light = still to check. */
function accent(it: BulkItem): string {
  if (it.send_status === "added") return "border-l-success";
  if (it.send_status === "failed" || it.process_status === "failed") return "border-l-destructive";
  if (it.checked) return "border-l-primary";
  if (it.process_status === "skipped") return "border-l-muted-foreground/30";
  if (it.process_status === "review") return "border-l-warning";
  return "border-l-border";
}

const CONF: Record<string, "success" | "warning" | "danger"> = { high: "success", medium: "warning", low: "danger" };

function QueueRow({ it, index, last, editable, busy, base, dragging, batchId, onUp, onDown, onRemove, onDragStart, onDragEnd, onDrop }: {
  it: BulkItem; index: number; last: number; editable: boolean; busy: boolean; base: string; dragging: boolean; batchId?: string;
  onUp: () => void; onDown: () => void; onRemove: () => void; onDragStart: () => void; onDragEnd: () => void; onDrop: () => void;
}) {
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState("");
  async function preview() {
    if (!batchId) return;
    setPreviewing(true); setPreviewError("");
    try { await bulkService.previewInvoice(batchId, it.item_id); }
    catch (e) { setPreviewError(e instanceof Error && e.message ? e.message : "The invoice could not be previewed."); }
    finally { setPreviewing(false); }
  }
  return (
    <li draggable={editable} onDragStart={onDragStart} onDragEnd={onDragEnd} onDragOver={(e) => editable && e.preventDefault()} onDrop={(e) => { e.preventDefault(); if (editable) onDrop(); }}
      className={dragging ? "opacity-50" : undefined}>
      <Card className={`flex items-center gap-3 border-l-4 p-3 transition-shadow hover:shadow-md ${accent(it)}`}>
        {editable && <GripVertical className="hidden size-4 shrink-0 cursor-grab text-muted-foreground sm:block" aria-hidden />}
        <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold tabular-nums" aria-label={`Position ${it.position}`}>{it.position}</span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium" title={it.filename}>{it.filename}</p>
          <p className="text-xs text-muted-foreground">{kb(it.size)}{it.send_message ? ` · ${it.send_message}` : it.message ? ` · ${it.message}` : ""}</p>
          {previewError && <p role="alert" className="text-xs text-destructive">{previewError}</p>}
        </div>
        {!editable && (
          <span className="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
            {it.confidence !== null && it.process_status === "review" && <Badge variant={CONF[it.confidence_level] ?? "muted"} title="Confidence score from the automatic checks">{it.confidence}%</Badge>}
            {it.send_status === "added" ? <Badge variant="success"><CheckCircle2 className="mr-1 size-3" aria-hidden />Added · {it.output_no}</Badge>
              : it.send_status === "failed" ? <Badge variant="danger">Failed</Badge>
              : it.checked ? <Badge variant="success"><CheckCircle2 className="mr-1 size-3" aria-hidden />Checked</Badge>
              : <Badge variant={VARIANT[it.process_status]}>{it.process_status === "processing" && <Loader2 className="mr-1 size-3 animate-spin" aria-hidden />}{LABEL[it.process_status]}</Badge>}
            {it.send_status === "added" && it.invoice_key && (
              <span className="flex items-center gap-1">
                <Button variant="outline" size="sm" className="h-7 gap-1 rounded-full px-2.5 text-xs" title="View the tax invoice" aria-label={`View invoice PDF ${it.output_no}`}
                  onClick={() => { void bulkService.viewInvoice(it.invoice_key as string).catch(() => undefined); }}>
                  <Eye className="size-3.5" aria-hidden />View
                </Button>
                <Button variant="outline" size="sm" className="h-7 gap-1 rounded-full px-2.5 text-xs" title="Download the tax invoice" aria-label={`Download invoice PDF ${it.output_no}`}
                  onClick={() => { void bulkService.downloadInvoice(it.invoice_key as string).catch(() => undefined); }}>
                  <Download className="size-3.5" aria-hidden />Download
                </Button>
              </span>
            )}
            {(it.process_status === "review" || it.process_status === "skipped") && it.send_status !== "added" && (
              <Button variant="outline" size="sm" className="h-7 gap-1 rounded-full px-2.5 text-xs" disabled={previewing}
                title="Preview the tax invoice PDF (nothing is saved or numbered)" aria-label={`Preview tax invoice ${it.filename}`}
                onClick={() => void preview()}>
                {previewing ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : <Eye className="size-3.5" aria-hidden />}Preview
              </Button>
            )}
            {it.process_status === "review" && it.invoice_key && it.send_status !== "added" && (
              <Link to={`${base}/new-invoice?resume=${encodeURIComponent(it.invoice_key)}&bulk=${batchId}&item=${it.item_id}`} aria-label={`${it.checked ? "Re-check" : "Check"} ${it.invoice_key}`}
                className={it.checked ? "inline-flex items-center gap-1 rounded-full border border-input px-2 py-0.5 text-xs font-medium text-muted-foreground hover:bg-muted"
                  : "inline-flex items-center gap-1 rounded-full border border-cta-border bg-cta px-2 py-0.5 text-xs font-medium text-cta-foreground hover:bg-cta-hover"}>
                <PlayCircle className="size-3.5" aria-hidden />{it.checked ? "Re-check" : "Check"}
              </Link>
            )}
          </span>
        )}
        {editable && (
          <span className="flex shrink-0 gap-1">
            <Button variant="ghost" size="icon" aria-label={`Move ${it.filename} up`} disabled={busy || index === 0} onClick={onUp}><ArrowUp aria-hidden /></Button>
            <Button variant="ghost" size="icon" aria-label={`Move ${it.filename} down`} disabled={busy || index === last} onClick={onDown}><ArrowDown aria-hidden /></Button>
            <Button variant="ghost" size="icon" aria-label={`Remove ${it.filename}`} disabled={busy} onClick={onRemove}><X aria-hidden /></Button>
          </span>
        )}
      </Card>
    </li>
  );
}
