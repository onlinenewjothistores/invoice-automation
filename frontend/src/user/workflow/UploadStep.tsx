import { useRef, useState } from "react";
import { CheckCircle2, FileText, Loader2, UploadCloud, XCircle } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { PrecheckResult, UploadJob } from "@/types/invoice";

export interface PrecheckState { loading: boolean; result: PrecheckResult | null; error: { kind: string; message: string } | null }

const kb = (n: number) => `${(n / 1024).toFixed(1)} KB`;

export function UploadStep({ file, pre, onFile, onClear, onExtract }: {
  file: File | null; pre: PrecheckState; onFile: (f: File) => void; onClear: () => void; onExtract: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const pick = (files: FileList | null) => { if (files?.[0]) onFile(files[0]); };

  return (
    <Card>
      <CardHeader><CardTitle>Step 1 · Upload the Amazon supplier-copy PDF</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        {!file ? (
          <div role="button" tabIndex={0} aria-label="Choose or drop an invoice PDF"
            onClick={() => input.current?.click()} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files); }}
            className={cn("flex cursor-pointer flex-col items-center gap-2 rounded-lg border-2 border-dashed px-6 py-12 text-center transition-colors",
              drag ? "border-primary bg-accent" : "border-input hover:border-primary/60 hover:bg-muted/50")}>
            <UploadCloud className="size-9 text-primary" aria-hidden />
            <p className="text-sm font-medium">Drag and drop the invoice PDF here, or click to browse</p>
            <p className="text-xs text-muted-foreground">One file at a time · e.g. PGVN-990_129256711950202_SHIPMENT_supplier_copy.pdf</p>
          </div>
        ) : (
          <div className="flex items-center gap-3 rounded-lg border border-border bg-muted/40 p-3">
            <FileText className="size-8 shrink-0 text-primary" aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium" data-testid="file-name">{file.name}</p>
              <p className="text-xs text-muted-foreground">{kb(file.size)}</p>
            </div>
            <Button variant="outline" size="sm" onClick={onClear}>Remove</Button>
          </div>
        )}
        <input ref={input} type="file" accept="application/pdf,.pdf" className="sr-only" data-testid="file-input"
          onChange={(e) => { pick(e.target.files); e.target.value = ""; }} />

        {file && pre.loading && <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status"><Loader2 className="size-4 animate-spin" aria-hidden />Checking the file…</p>}
        {pre.result && (
          <ul className="space-y-1.5 text-sm" aria-label="File checks">
            <Check ok>File type is PDF</Check>
            <Check ok>Filename format valid · {pre.result.filename_info.invoice_number} · ref {pre.result.filename_info.reference} · {pre.result.filename_info.status} · {pre.result.filename_info.document_type}</Check>
            <Check ok={pre.result.has_text_layer}>Readable PDF · {pre.result.pages} page(s) · text layer {pre.result.has_text_layer ? "present" : "partial"}</Check>
          </ul>
        )}
        {pre.result?.warnings.map((w) => <Alert key={w} variant="warning">{w}</Alert>)}
        {pre.result?.ocr?.needed && (pre.result.ocr.enabled && pre.result.ocr.available ? (
          <Alert variant="info" title="Scanned PDF – OCR will be used">
            OCR will read page(s) {pre.result.ocr.pages.join(", ")} (about {pre.result.ocr.estimated_seconds} s). OCR values are never accepted
            automatically: you will have to compare every amount with the original PDF before the invoice can be confirmed.
          </Alert>
        ) : (
          <Alert variant="warning" title="Scanned PDF – OCR is off">
            This PDF has no text on page(s) {pre.result.ocr.pages.join(", ")}, so it cannot be read. Upload the original digital PDF from Amazon,
            or ask an administrator to turn on OCR for scanned PDFs.
          </Alert>
        ))}
        {pre.error && <Alert variant="error" title={pre.error.kind}>{pre.error.message}</Alert>}

        <div className="flex justify-end">
          <Button onClick={onExtract} disabled={!pre.result || pre.loading}>Extract invoice data</Button>
        </div>
      </CardContent>
    </Card>
  );
}

const Check = ({ ok, children }: { ok: boolean; children: React.ReactNode }) => (
  <li className="flex items-start gap-2">
    {ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-hidden /> : <XCircle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />}
    <span>{children}</span>
  </li>
);

export function ExtractStep({ running, error, fileName, job, onRetry, onBack }: {
  running: boolean; error: { kind: string; message: string } | null; fileName: string; job?: UploadJob | null; onRetry: () => void; onBack: () => void;
}) {
  const pct = job && job.total ? Math.round((job.done / job.total) * 100) : 0;
  return (
    <Card>
      <CardHeader><CardTitle>Step 2 · Extracting invoice data</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        {running && job && (
          <div className="space-y-2" role="status" aria-live="polite" data-testid="ocr-progress">
            <p className="flex items-center gap-2 text-sm"><Loader2 className="size-4 animate-spin text-primary" aria-hidden />
              {job.state === "queued" ? "Waiting for the OCR service…"
                : job.done < job.total ? `OCR: reading scanned page ${job.done + 1} of ${job.total}…` : "OCR finished – extracting and validating the invoice…"}
            </p>
            <div className="h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label="OCR progress">
              <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${Math.max(pct, 4)}%` }} />
            </div>
            <p className="text-xs text-muted-foreground">{job.elapsed_seconds}s · scanned pages are slower than digital PDFs (about 10 s per page)</p>
          </div>
        )}
        {running && !job && (
          <div className="space-y-2" role="status" aria-live="polite">
            <p className="flex items-center gap-2 text-sm"><Loader2 className="size-4 animate-spin text-primary" aria-hidden />Reading {fileName}, extracting and validating the invoice…</p>
            <div className="h-1.5 overflow-hidden rounded-full bg-muted"><div className="h-full w-1/3 animate-[slide_1.2s_ease-in-out_infinite] rounded-full bg-primary" /></div>
          </div>
        )}
        {error && (
          <>
            <Alert variant="error" title={error.kind}>{error.message}</Alert>
            <div className="flex gap-2"><Button onClick={onRetry}>Try again</Button><Button variant="outline" onClick={onBack}>Choose another file</Button></div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
