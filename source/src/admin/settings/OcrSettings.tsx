import { useEffect, useState } from "react";
import { ScanText } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { PasswordInput } from "@/components/ui/password-input";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import { adminService } from "@/services/admin";
import type { OcrSettingsView } from "@/types/invoice";

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** Admin switch for the optional OCR fallback (scanned PDFs only). OFF by default; turning it on needs the password. */
export function OcrSettings() {
  const [data, setData] = useState<OcrSettingsView | null>(null);
  const [error, setError] = useState("");
  const [dialog, setDialog] = useState<null | "on" | "off">(null);

  useEffect(() => {
    adminService.ocr().then((d) => setData(d && typeof d.enabled === "boolean" ? d : null)).catch((e: unknown) => setError(errMsg(e)));
  }, []);

  if (error) return <Alert variant="error">{error}</Alert>;
  if (!data) return <Skeleton className="h-40 w-full" />;
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle className="flex items-center gap-2"><ScanText className="size-4" aria-hidden />OCR for scanned PDFs</CardTitle>
          <p className="mt-1 text-sm text-muted-foreground">Reads Amazon invoices that were scanned or photocopied (no text in the PDF). Digital PDFs are never affected.</p>
        </div>
        <div className="flex items-center gap-3">
          <Badge variant={data.enabled ? "warning" : "muted"}>{data.enabled ? "On" : "Off"}</Badge>
          <button type="button" role="switch" aria-checked={data.enabled} aria-label="OCR for scanned PDFs"
            disabled={!data.enabled && !data.available} onClick={() => setDialog(data.enabled ? "off" : "on")}
            className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${data.enabled ? "bg-primary" : "bg-input"}`}>
            <span className={`inline-block size-5 rounded-full bg-white shadow transition-transform ${data.enabled ? "translate-x-5" : "translate-x-0.5"}`} />
          </button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {data.enabled
          ? <Alert variant="warning" title="OCR is on">Scanned invoices are read by OCR. Every OCR value must be compared with the original PDF and ticked before the invoice can be confirmed.</Alert>
          : <Alert variant="info" title="OCR is off">Scanned PDFs are refused with a clear message. Digital Amazon PDFs work as usual.</Alert>}
        {!data.available && <Alert variant="error" title="OCR engine not available">{data.error || "Tesseract OCR is not installed."}</Alert>}
        <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-3">
          <div><dt className="text-xs text-muted-foreground">Engine</dt><dd className="font-medium">{data.version ? `Tesseract ${data.version}` : "—"}</dd></div>
          <div><dt className="text-xs text-muted-foreground">Language · resolution</dt><dd className="font-medium">{data.language} · {data.dpi} dpi</dd></div>
          <div><dt className="text-xs text-muted-foreground">Flag words below</dt><dd className="font-medium">{data.min_confidence}% confidence</dd></div>
          <div className="sm:col-span-3"><dt className="text-xs text-muted-foreground">Setting from</dt>
            <dd className="font-medium">{data.source}{data.updated_by ? ` · ${data.updated_by}` : ""}{data.updated_at ? ` · ${new Date(data.updated_at).toLocaleString()}` : ""}</dd></div>
        </dl>
      </CardContent>
      <SwitchDialog mode={dialog} onClose={() => setDialog(null)} onDone={(d) => { setData(d); setDialog(null); }} />
    </Card>
  );
}

function SwitchDialog({ mode, onClose, onDone }: { mode: null | "on" | "off"; onClose: () => void; onDone: (d: OcrSettingsView) => void }) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (mode) { setPassword(""); setError(""); } }, [mode]);
  const submit = async () => {
    setBusy(true); setError("");
    try { onDone(await adminService.setOcr(mode === "on", password)); } catch (e) { setError(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={mode !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogTitle>{mode === "on" ? "Turn on OCR for scanned PDFs?" : "Turn off OCR?"}</DialogTitle>
        <DialogDescription>
          {mode === "on"
            ? "Scanned invoices will be read by OCR. OCR can misread digits, so users must compare every value with the original PDF before confirming. Your password is required."
            : "Scanned PDFs will be refused again. Digital PDFs are not affected."}
        </DialogDescription>
        {mode === "on" && (
          <div className="mt-3 space-y-1.5">
            <Label htmlFor="ocr-password">Your password</Label>
            <PasswordInput id="ocr-password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
          </div>
        )}
        {error && <Alert variant="error" className="mt-3">{error}</Alert>}
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={submit} disabled={mode === "on" && !password} loading={busy}>{mode === "on" ? "Turn on OCR" : "Turn off OCR"}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
