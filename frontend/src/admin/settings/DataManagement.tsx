import { useEffect, useState } from "react";
import { AlertTriangle, CalendarClock, Clock, Database, Eye, HardDrive, History, ShieldCheck, Trash2 } from "lucide-react";
import { ErrorPanel } from "@/components/QueryState";
import { StatCard } from "@/components/StatCard";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CheckboxField } from "@/components/ui/checkbox-field";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@/hooks/useQuery";
import { ApiError } from "@/lib/api";
import {
  dataManagementService as svc, formatBytes, formatWhen,
  type DataManagementOverview, type DataPreview, type RetentionRun, type RunCategory,
} from "@/services/dataManagement";

const STATUS_TEXT: Record<RetentionRun["status"], string> = {
  running: "Running", success: "Completed", partial: "Partially completed", failed: "Failed",
  aborted: "Stopped (disabled)", interrupted: "Interrupted",
};
const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** Admin -> Settings -> Data Management. Opening this page never deletes anything (all reads are dry runs). */
export function DataManagement() {
  const q = useQuery(svc.overview);
  const [data, setData] = useState<DataManagementOverview | null>(null);
  const [days, setDays] = useState(30);
  const [time, setTime] = useState("02:00");
  const [dialog, setDialog] = useState<null | "enable" | "confirm" | "preview" | "disable" | "schedule">(null);
  const [notice, setNotice] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (q.data?.settings) {
      setData(q.data);
      setDays(q.data.settings.retention_days);
      setTime(q.data.settings.run_time);
    }
  }, [q.data]);

  if (q.error) return <ErrorPanel message={q.error} onRetry={q.reload} />;
  if (q.data && !q.data.settings) return <ErrorPanel message="Unexpected response from the server." onRetry={q.reload} />;
  if (!data) return <Card className="p-5"><Skeleton className="h-40 w-full" /></Card>;

  const s = data.settings;
  const dirty = days !== s.retention_days || time !== s.run_time;
  const apply = (o: DataManagementOverview, text: string) => { setData(o); setNotice({ kind: "success", text }); setDialog(null); };

  const canChange = data.access?.can_change ?? true;
  const saveSchedule = async (password: string) => {
    setSaving(true);
    try {
      const o = await svc.schedule({ retention_days: days, run_time: time, password });
      apply(o, o.state === "awaiting_confirmation" && data.state === "active"
        ? "Schedule saved. A shorter retention period deletes more data, so the final confirmation is required again."
        : "Schedule saved.");
    } catch (e) { throw e; } finally { setSaving(false); }
  };

  const last = data.last_run;
  return (
    <div className="space-y-4">
      {notice && <Alert variant={notice.kind} onClick={() => setNotice(null)}>{notice.text}</Alert>}
      {!canChange && (
        <Alert variant="info" title="View only">
          Only the data owner{data.access?.owner ? ` (${data.access.owner})` : ""} can change Data Management. You can still switch automatic deletion OFF.
        </Alert>
      )}
      {!data.audit_intact && <Alert variant="error" title="Audit log check failed">The deletion audit log failed its integrity check.</Alert>}

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2"><Trash2 className="size-4" aria-hidden />Automatic data deletion</CardTitle>
            <p className="mt-1 text-sm text-muted-foreground">
              Permanently deletes ALL stored application data older than the retention period, every day at the set time.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <StateBadge state={data.state} label={data.state_label} />
            <button type="button" role="switch" aria-checked={s.enabled} aria-label="Automatic data deletion"
              disabled={!s.enabled && !canChange}
              onClick={() => setDialog(s.enabled ? "disable" : "enable")}
              className={`relative inline-flex h-6 w-11 shrink-0 disabled:cursor-not-allowed disabled:opacity-50 items-center rounded-full transition-colors ${s.enabled ? "bg-destructive" : "bg-input"}`}>
              <span className={`inline-block size-5 rounded-full bg-white shadow transition-transform ${s.enabled ? "translate-x-5" : "translate-x-0.5"}`} />
            </button>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {data.state === "disabled" && (
            <Alert variant="info" title="Disabled – all data is protected">
              No data is deleted automatically. Invoices, PDFs, the DayBook, history and users are preserved.
            </Alert>
          )}
          {data.state === "awaiting_confirmation" && (
            <Alert variant="warning" title="Waiting for final confirmation">
              <p>Automatic deletion is enabled but will not run until you review the affected data and confirm the first deletion.</p>
              <Button size="sm" variant="destructive" className="mt-2" disabled={!canChange} onClick={() => setDialog("confirm")}>Review and confirm first deletion</Button>
            </Alert>
          )}
          {data.state === "active" && (
            <Alert variant="warning" title="Active – data is being deleted on schedule">
              Data older than {s.retention_days} day(s) is permanently deleted every day at {s.run_time} ({data.timezone}).
            </Alert>
          )}

          <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
            <div className="space-y-1.5">
              <Label htmlFor="dm-days">Retention period</Label>
              <NativeSelect id="dm-days" disabled={!canChange} value={days} onChange={(e) => setDays(Number(e.target.value))}>
                {data.choices.map((d) => <option key={d} value={d}>{d === 1 ? "1 day" : `${d} days`}</option>)}
              </NativeSelect>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="dm-time">Daily deletion time</Label>
              <Input id="dm-time" type="time" disabled={!canChange} value={time} onChange={(e) => setTime(e.target.value)} />
            </div>
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => setDialog("preview")}><Eye aria-hidden />Preview</Button>
              <Button onClick={() => setDialog("schedule")} disabled={!dirty || !canChange} loading={saving}>Save</Button>
            </div>
          </div>
        </CardContent>
      </Card>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <StatCard label="Last deletion" value={last ? formatWhen(last.finished_at ?? last.started_at) : "Never"}
          hint={last ? STATUS_TEXT[last.status] : undefined} icon={History} />
        <StatCard label="Next scheduled deletion" value={data.next_run ? formatWhen(data.next_run) : "Not scheduled"}
          hint={data.state === "awaiting_confirmation" ? "Needs final confirmation" : undefined} icon={CalendarClock} />
        <StatCard label="Files deleted" value={data.totals.files} hint={last ? `${last.files_deleted} in last run` : "All runs"} icon={Trash2} />
        <StatCard label="Records deleted" value={data.totals.records} hint={last ? `${last.records_deleted} in last run` : "All runs"} icon={Database} />
        <StatCard label="Storage recovered" value={formatBytes(data.totals.bytes)} hint={last ? `${formatBytes(last.bytes_recovered)} in last run` : "All runs"} icon={HardDrive} />
      </div>

      {last && (last.status === "partial" || last.status === "failed" || last.status === "interrupted" || last.status === "aborted") && (
        <Alert variant={last.status === "aborted" ? "warning" : "error"} title={`Last deletion: ${STATUS_TEXT[last.status]}`}>
          <RunProblems run={last} />
        </Alert>
      )}

      <div className="grid gap-3 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle className="flex items-center gap-2"><Clock className="size-4" aria-hidden />Recent deletion runs</CardTitle></CardHeader>
          <CardContent>
            {data.runs.length === 0 ? <p className="text-sm text-muted-foreground">No deletion has ever run.</p> : (
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-muted-foreground"><th className="py-1">When</th><th>Status</th><th className="text-right">Files</th><th className="text-right">Records</th><th className="text-right">Recovered</th></tr></thead>
                <tbody>
                  {data.runs.map((r) => (
                    <tr key={r.id} className="border-t border-border">
                      <td className="py-1.5">{formatWhen(r.started_at)}</td><td>{STATUS_TEXT[r.status]}</td>
                      <td className="text-right tabular-nums">{r.files_deleted}</td><td className="text-right tabular-nums">{r.records_deleted}</td>
                      <td className="text-right tabular-nums">{formatBytes(r.bytes_recovered)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle className="flex items-center gap-2"><ShieldCheck className="size-4" aria-hidden />Never deleted</CardTitle></CardHeader>
          <CardContent>
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">{data.preserved.map((p) => <li key={p}>{p}</li>)}</ul>
          </CardContent>
        </Card>
      </div>

      <AuditLog key={data.runs.length + String(s.enabled) + String(s.first_run_confirmed)} />

      <EnableDialog open={dialog === "enable"} onClose={() => setDialog(null)} days={days} time={time} phrase={data.enable_phrase}
        onDone={(o) => apply(o, "Automatic deletion enabled. Nothing will be deleted until you confirm the first deletion.")} />
      <ConfirmDialog open={dialog === "confirm"} onClose={() => setDialog(null)} days={s.retention_days} time={s.run_time} phrase={data.confirm_phrase}
        onDone={(o) => apply(o, `First deletion confirmed. It runs at the next scheduled time: ${formatWhen(o.next_run)}.`)} />
      <PreviewDialog open={dialog === "preview"} onClose={() => setDialog(null)} days={days} />
      <PasswordDialog open={dialog === "schedule"} onClose={() => setDialog(null)} onSubmit={saveSchedule} />
      <DisableDialog open={dialog === "disable"} onClose={() => setDialog(null)}
        onDone={(o) => apply(o, "Automatic deletion disabled. All remaining data is protected. Data already deleted is not restored.")} />
    </div>
  );
}

function StateBadge({ state, label }: { state: DataManagementOverview["state"]; label: string }) {
  const cls = state === "active" ? "border-red-200 bg-red-50 text-red-800" : state === "awaiting_confirmation"
    ? "border-amber-200 bg-amber-50 text-amber-900" : "border-emerald-200 bg-emerald-50 text-emerald-800";
  return <Badge className={cls}>{label}</Badge>;
}

function RunProblems({ run }: { run: RetentionRun }) {
  if (run.status === "interrupted") return <p>The run was interrupted (for example the server stopped). The next scheduled run completes it.</p>;
  const cats = Object.entries(run.details).filter(([k]) => !k.startsWith("_")) as [string, RunCategory][];
  const errs = cats.flatMap(([, c]) => c.errors.map((e) => `${c.label}: ${e}`));
  return (
    <div className="space-y-1">
      <p>{run.files_deleted} file(s) and {run.records_deleted} record(s) were deleted; the items below were NOT deleted.</p>
      {typeof run.details._aborted === "string" && <p>{run.details._aborted}</p>}
      {typeof run.details._error === "string" && <p>{run.details._error}</p>}
      {errs.length > 0 && <ul className="list-disc pl-5">{errs.slice(0, 12).map((e) => <li key={e}>{e}</li>)}</ul>}
      {errs.length > 12 && <p>…and {errs.length - 12} more.</p>}
    </div>
  );
}

function PreviewTable({ days }: { days: number }) {
  const p = useQuery(() => svc.preview(days), [days]);
  if (p.error) return <Alert variant="error">{p.error}</Alert>;
  if (p.loading || !p.data) return <Skeleton className="h-40 w-full" />;
  if (!Array.isArray(p.data.categories)) return <Alert variant="error">Unexpected response from the server.</Alert>;
  const d: DataPreview = p.data;
  return (
    <div className="space-y-2">
      <p className="text-xs text-muted-foreground">Data last changed before <strong>{formatWhen(d.cutoff)}</strong> — counted now; nothing is deleted by this preview.</p>
      <table className="w-full text-sm" aria-label="Data that would be deleted">
        <thead><tr className="text-left text-xs text-muted-foreground"><th className="py-1">Category</th><th className="pl-3 text-right">Files</th><th className="pl-3 text-right">Records</th><th className="pl-3 text-right">Size</th></tr></thead>
        <tbody>
          {d.categories.map((c) => (
            <tr key={c.key} className="border-t border-border align-top">
              <td className="py-1.5">{c.label}<div className="text-xs text-muted-foreground">{c.location}</div>
                {c.errors.map((e) => <div key={e} className="text-xs text-destructive">{e}</div>)}</td>
              <td className="pl-3 text-right tabular-nums">{c.files}</td><td className="pl-3 text-right tabular-nums">{c.records}</td>
              <td className="pl-3 text-right tabular-nums">{formatBytes(c.bytes)}</td>
            </tr>
          ))}
          <tr className="border-t-2 border-border font-semibold">
            <td className="py-1.5">Total</td><td className="pl-3 text-right tabular-nums">{d.totals.files}</td>
            <td className="pl-3 text-right tabular-nums">{d.totals.records}</td><td className="pl-3 text-right tabular-nums">{formatBytes(d.totals.bytes)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function PhraseConfirm({ phrase, ack, setAck, text, setText, ackLabel, password, setPassword }: {
  phrase: string; ack: boolean; setAck: (v: boolean) => void; text: string; setText: (v: string) => void; ackLabel: string;
  password: string; setPassword: (v: string) => void;
}) {
  return (
    <div className="space-y-3">
      <CheckboxField label={ackLabel} checked={ack} onChange={(e) => setAck(e.target.checked)} />
      <div className="space-y-1.5">
        <Label htmlFor="dm-phrase">Type <span className="font-mono font-semibold">{phrase}</span> to continue</Label>
        <Input id="dm-phrase" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="dm-password">Your password</Label>
        <PasswordInput id="dm-password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
      </div>
    </div>
  );
}

function useConfirmForm(open: boolean) {
  const [ack, setAck] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [password, setPassword] = useState("");
  useEffect(() => { if (open) { setAck(false); setText(""); setError(""); setPassword(""); } }, [open]);
  return { ack, setAck, text, setText, busy, setBusy, error, setError, password, setPassword };
}

function EnableDialog({ open, onClose, days, time, phrase, onDone }: {
  open: boolean; onClose: () => void; days: number; time: string; phrase: string; onDone: (o: DataManagementOverview) => void;
}) {
  const f = useConfirmForm(open);
  const submit = async () => {
    f.setBusy(true); f.setError("");
    try { onDone(await svc.enable({ retention_days: days, run_time: time, acknowledged: f.ack, confirm_text: f.text, password: f.password })); }
    catch (e) { f.setError(errMsg(e)); } finally { f.setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogTitle className="flex items-center gap-2 text-destructive"><AlertTriangle className="size-5" aria-hidden />Enable automatic deletion of ALL application data?</DialogTitle>
        <DialogDescription>Step 1 of 2. This can delete accounting records.</DialogDescription>
        <Alert variant="error" className="mt-3" title="Permanent deletion">
          Every day at {time}, all invoices, GST PDFs, DayBook records, history, drafts and logs older than {days === 1 ? "1 day" : `${days} days`} are
          permanently deleted. Deleted data cannot be recovered, and disabling later does not restore it. Keep your own copy of the DayBook first.
        </Alert>
        <h3 className="mt-4 mb-2 text-sm font-semibold">Data that would be deleted today</h3>
        {open && <PreviewTable days={days} />}
        <div className="mt-4">
          <PhraseConfirm phrase={phrase} ackLabel="I understand that this permanently deletes invoices, PDFs and DayBook records." {...f} />
        </div>
        {f.error && <Alert variant="error" className="mt-3">{f.error}</Alert>}
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button variant="destructive" disabled={!f.ack || f.text.trim() !== phrase || !f.password} loading={f.busy} onClick={submit}>Enable automatic deletion</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function ConfirmDialog({ open, onClose, days, time, phrase, onDone }: {
  open: boolean; onClose: () => void; days: number; time: string; phrase: string; onDone: (o: DataManagementOverview) => void;
}) {
  const f = useConfirmForm(open);
  const submit = async () => {
    f.setBusy(true); f.setError("");
    try { onDone(await svc.confirm({ acknowledged: f.ack, confirm_text: f.text, password: f.password })); }
    catch (e) { f.setError(errMsg(e)); } finally { f.setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogTitle className="flex items-center gap-2 text-destructive"><AlertTriangle className="size-5" aria-hidden />Confirm the first full deletion</DialogTitle>
        <DialogDescription>Step 2 of 2. After this, deletion runs automatically every day at {time}.</DialogDescription>
        <div className="mt-3">{open && <PreviewTable days={days} />}</div>
        <Alert variant="error" className="mt-3">The first run deletes the data above at the next scheduled time. This cannot be undone.</Alert>
        <div className="mt-4">
          <PhraseConfirm phrase={phrase} ackLabel="I have reviewed the data above and confirm it will be permanently deleted." {...f} />
        </div>
        {f.error && <Alert variant="error" className="mt-3">{f.error}</Alert>}
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button variant="destructive" disabled={!f.ack || f.text.trim() !== phrase || !f.password} loading={f.busy} onClick={submit}>Confirm first deletion</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function PreviewDialog({ open, onClose, days }: { open: boolean; onClose: () => void; days: number }) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogTitle>Deletion preview – {days === 1 ? "1 day" : `${days} days`} retention</DialogTitle>
        <DialogDescription>What a deletion run would remove right now. This is a count only; nothing is deleted.</DialogDescription>
        <div className="mt-3">{open && <PreviewTable days={days} />}</div>
        <div className="mt-5 flex justify-end"><Button variant="outline" onClick={onClose}>Close</Button></div>
      </DialogContent>
    </Dialog>
  );
}

function DisableDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (o: DataManagementOverview) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async () => {
    setBusy(true); setError("");
    try { onDone(await svc.disable()); } catch (e) { setError(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogTitle>Disable automatic deletion?</DialogTitle>
        <DialogDescription>
          Scheduled deletion stops immediately and all remaining data is protected. Data that was already deleted is not restored.
          Enabling again requires both confirmations.
        </DialogDescription>
        {error && <Alert variant="error" className="mt-3">{error}</Alert>}
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={submit} loading={busy}>Disable</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function AuditLog() {
  const a = useQuery(svc.audit);
  const [open, setOpen] = useState(false);
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle className="flex items-center gap-2"><ShieldCheck className="size-4" aria-hidden />Deletion audit log</CardTitle>
        <Button variant="ghost" size="sm" onClick={() => setOpen((v) => !v)} aria-expanded={open}>{open ? "Hide" : "Show"}</Button>
      </CardHeader>
      {open && (
        <CardContent>
          <p className="mb-2 text-xs text-muted-foreground">Append-only and hash-chained. {a.data ? (a.data.intact ? "Integrity check passed." : "Integrity check FAILED.") : ""}</p>
          {a.error && <Alert variant="error">{a.error}</Alert>}
          {a.data?.items?.length === 0 && <p className="text-sm text-muted-foreground">No events yet.</p>}
          <ul className="space-y-1 text-sm">
            {a.data?.items?.map((e) => (
              <li key={e.id} className="flex flex-wrap gap-x-3 border-t border-border py-1">
                <span className="tabular-nums text-muted-foreground">{formatWhen(e.at)}</span>
                <span className="font-medium">{e.event.replace(/_/g, " ")}</span>
                <span className="text-muted-foreground">by {e.actor}</span>
                {Object.keys(e.detail).length > 0 && <span className="text-xs text-muted-foreground">{Object.entries(e.detail).map(([k, v]) => `${k}=${String(v)}`).join(", ")}</span>}
              </li>
            ))}
          </ul>
        </CardContent>
      )}
    </Card>
  );
}

function PasswordDialog({ open, onClose, onSubmit }: { open: boolean; onClose: () => void; onSubmit: (password: string) => Promise<void> }) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (open) { setPassword(""); setError(""); } }, [open]);
  const submit = async () => {
    setBusy(true); setError("");
    try { await onSubmit(password); } catch (e) { setError(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogTitle>Confirm with your password</DialogTitle>
        <DialogDescription>Changing the deletion schedule needs your password.</DialogDescription>
        <div className="mt-3 space-y-1.5">
          <Label htmlFor="dm-schedule-password">Your password</Label>
          <PasswordInput id="dm-schedule-password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        </div>
        {error && <Alert variant="error" className="mt-3">{error}</Alert>}
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={submit} disabled={!password} loading={busy}>Save schedule</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
