import { useEffect, useRef, useState } from "react";
import { FileLink } from "@/components/FileLink";
import { CheckCircle2, Download, Eye, FilePlus2, X } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { ApiError, apiFileObjectUrl } from "@/lib/api";
import { invoiceService } from "@/services/invoices";
import type { FinalizeResult, ValidationView } from "@/types/invoice";

export function GenerateStep({ draftId, amazonNo, v, result, setResult, onNew, onBack }: {
  draftId: string; amazonNo: string; v: ValidationView | null; result: FinalizeResult | null;
  setResult: (r: FinalizeResult | null) => void; onNew: () => void; onBack: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [viewing, setViewing] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const previewKey = result?.pdf_ready ? result.amazon_invoice_no : null;
  useEffect(() => {                                   // fetched with THIS tab's sign-in, shown from memory
    if (!viewing || !previewKey) return;
    let url: string | null = null, alive = true;
    setPreviewUrl(null); setPreviewError(null);
    apiFileObjectUrl(`${invoiceService.pdfUrl(previewKey)}?inline=1`)
      .then((u) => { url = u; if (alive) setPreviewUrl(u); else URL.revokeObjectURL(u); })
      .catch((e: unknown) => alive && setPreviewError(e instanceof ApiError ? e.message : "Could not load the PDF."));
    return () => { alive = false; if (url) URL.revokeObjectURL(url); };
  }, [viewing, previewKey]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false);                    // blocks double-clicks even before React re-renders

  async function run() {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try {
      setResult(await invoiceService.finalize(draftId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Generation failed.");
    } finally {
      inFlight.current = false;
      setBusy(false);
      setOpen(false);
    }
  }

  const done = result?.status === "completed";
  const partial = result?.status === "partial";
  const entry = v?.daybook_entry;
  return (
    <Card>
      <CardHeader><CardTitle>Step 5 · Generate</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        {done && (
          <Alert variant="success" title={`${result.invoice_no} processed successfully`}>
            {result.excel_status === "appended" ? `GST invoice PDF saved and DayBook entry added (row ${result.excel_row}).` : "GST invoice PDF saved; the invoice was already in the DayBook, so no duplicate was added."}
          </Alert>
        )}
        {partial && <Alert variant="warning" title="Partially completed">PDF saved but the DayBook was not updated: {result.error} Close the DayBook in Excel if it is open, then retry. No duplicate can be created.</Alert>}
        {result?.status === "failed" && <Alert variant="error" title="Nothing was saved">{result.error}</Alert>}
        {error && <Alert variant="error">{error}</Alert>}

        {!done && (
          <>
            <p className="text-sm text-muted-foreground">Ready to generate <b className="text-foreground">{v?.invoice_no}</b> for <b className="text-foreground">{amazonNo}</b>: one GST invoice PDF and exactly one DayBook entry{entry ? ` (₹ ${entry.debit})` : ""}.</p>
            <div className="flex justify-between">
              <Button variant="outline" onClick={onBack} disabled={busy}>Back</Button>
              <Button onClick={() => setOpen(true)} disabled={busy} loading={busy}>{partial ? "Retry saving to DayBook" : "Generate PDF and save to DayBook"}</Button>
            </div>
          </>
        )}
        {(done || partial) && result?.pdf_ready && (
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-muted/40 p-3">
            <CheckCircle2 className="size-5 text-success" aria-hidden />
            <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{result.pdf_name}</p><p className="text-xs text-muted-foreground">GST invoice PDF</p></div>
            <Button variant="outline" onClick={() => setViewing(true)}><Eye aria-hidden />View PDF</Button>
            <Button asChild><FileLink href={invoiceService.pdfUrl(result.amazon_invoice_no)} download={result.pdf_name ?? undefined}><Download aria-hidden />Download PDF</FileLink></Button>
          </div>
        )}

        {result?.pdf_ready && (
          <Dialog open={viewing} onOpenChange={setViewing}>
            <DialogContent className="flex h-[92vh] max-w-5xl flex-col gap-3 p-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <DialogTitle>{result.pdf_name}</DialogTitle>
                  <DialogDescription>GST invoice {result.invoice_no}</DialogDescription>
                </div>
                <div className="flex gap-2">
                  <Button asChild size="sm"><FileLink href={invoiceService.pdfUrl(result.amazon_invoice_no)} download={result.pdf_name ?? undefined}><Download aria-hidden />Download</FileLink></Button>
                  <DialogClose asChild><Button size="sm" variant="outline" aria-label="Close preview"><X aria-hidden />Close</Button></DialogClose>
                </div>
              </div>
              {previewError && <Alert variant="error">{previewError}</Alert>}
              {viewing && !previewError && !previewUrl && <p className="text-sm text-muted-foreground">Loading PDF…</p>}
              {viewing && previewUrl && <iframe title="GST invoice PDF preview" src={previewUrl}
                className="min-h-0 w-full flex-1 rounded-md border border-border bg-white" />}
            </DialogContent>
          </Dialog>
        )}
        {done && <div className="flex justify-end"><Button variant="outline" onClick={onNew}><FilePlus2 aria-hidden />Process another invoice</Button></div>}

        <Dialog open={open} onOpenChange={(o) => !busy && setOpen(o)}>
          <DialogContent>
            <DialogTitle>Generate this invoice?</DialogTitle>
            <DialogDescription>
              This creates the GST invoice PDF {v?.invoice_no} and adds one entry to the master DayBook. Use Back if anything still needs checking.
            </DialogDescription>
            <div className="mt-5 flex justify-end gap-2">
              <DialogClose asChild><Button variant="outline" disabled={busy}>Cancel</Button></DialogClose>
              <Button onClick={() => void run()} loading={busy}>Yes, generate</Button>
            </div>
          </DialogContent>
        </Dialog>
      </CardContent>
    </Card>
  );
}
