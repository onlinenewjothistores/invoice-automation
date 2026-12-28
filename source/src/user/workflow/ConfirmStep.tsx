import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CheckboxField } from "@/components/ui/checkbox-field";
import type { UploadResult, ValidationView } from "@/types/invoice";
import type { EditState } from "./form";
import { ocrMustCheck } from "./OcrReview";
import { CancelButton } from "./CancelButton";
import { ValidationPanel } from "./ValidationPanel";

export interface Acks { reviewed: boolean; warnings: boolean; regenerate: boolean }

export function ConfirmStep({ up, e, v, busy, acks, setAcks, confirming, error, onBack, onCancel, onConfirm, ocrChecked, ocrVerified = false, setOcrVerified }: {
  up: UploadResult; e: EditState; v: ValidationView | null; busy: boolean; acks: Acks; setAcks: (a: Acks) => void;
  confirming: boolean; error: string | null; onBack: () => void; onCancel?: () => void; onConfirm: () => void;
  ocrChecked?: Set<string>; ocrVerified?: boolean; setOcrVerified?: (b: boolean) => void;
}) {
  const needRegen = !!v?.previously_issued && v.previously_issued !== v.invoice_no;
  const ocrMust = ocrMustCheck(up.ocr);
  const ocrLeft = ocrMust.filter((f) => !ocrChecked?.has(f)).length;
  const ocrOk = !up.ocr || (ocrLeft === 0 && ocrVerified);          // never confirm unverified OCR values
  const ready = !!v && v.errors === 0 && !busy && acks.reviewed && (v.warnings === 0 || acks.warnings) && (!needRegen || acks.regenerate) && ocrOk;
  const included = e.items.filter((r) => r.include);
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
      <div className="min-w-0 space-y-4">
        <Card>
          <CardHeader><CardTitle>Step 4 · Invoice preview</CardTitle></CardHeader>
          <CardContent className="space-y-4 text-sm">
            <div className="grid gap-4 sm:grid-cols-2">
              <div><p className="text-xs text-muted-foreground">GST invoice number</p><p className="font-semibold">{v?.invoice_no || "—"}</p>
                <p className="mt-2 text-xs text-muted-foreground">GST invoice date</p><p>{e.meta.invoice_date || "—"}</p>
                <p className="mt-2 text-xs text-muted-foreground">Amazon invoice / order</p><p>{e.invoice_number} · {e.order_number}</p></div>
              <div><p className="text-xs text-muted-foreground">Buyer</p><p className="font-semibold">{e.billing.name}</p>
                <p className="whitespace-pre-line text-muted-foreground">{e.billing.lines}</p>
                <p className="text-muted-foreground">{e.billing.city}, {e.billing.state} - {e.billing.pincode}</p>
                <p className="mt-1 text-xs text-muted-foreground">Place of supply: {e.place_of_supply}</p></div>
            </div>
            <div className="overflow-x-auto rounded-md border border-border">
              <table className="w-full text-xs" aria-label="Invoice lines">
                <thead className="bg-muted/60 text-left text-muted-foreground">
                  <tr><th className="px-3 py-2">#</th><th className="px-3 py-2">Description of Goods</th><th className="px-3 py-2">HSN</th><th className="px-3 py-2 text-right">Qty</th>
                    <th className="px-3 py-2 text-right">Taxable</th><th className="px-3 py-2">GST (as entered)</th><th className="px-3 py-2 text-right">Total</th></tr>
                </thead>
                <tbody>
                  {included.map((r, i) => {
                    const gst = (["igst", "cgst", "sgst"] as const).filter((t) => String(r[`${t}_amount`] ?? "") !== "")
                      .map((t) => `${t.toUpperCase()} ${String(r[`${t}_rate`])}% · ${String(r[`${t}_amount`])}`);
                    return (
                      <tr key={i} className="border-t border-border">
                        <td className="px-3 py-2">{i + 1}</td><td className="px-3 py-2 font-medium">{String(r.description)}</td><td className="px-3 py-2">{String(r.hsn)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{String(r.quantity)} {String(r.unit ?? "")}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{String(r.net_amount)}</td>
                        <td className="px-3 py-2">{gst.length ? gst.map((g) => <div key={g}>{g}</div>) : "—"}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{String(r.total_amount)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {v?.totals && (
              <dl className="ml-auto grid max-w-xs grid-cols-2 gap-x-4 gap-y-1">
                <dt>Taxable amount</dt><dd className="text-right tabular-nums">₹ {v.totals.taxable}</dd>
                <dt>Total tax ({v.totals.tax_mode.replace("_", "/")})</dt><dd className="text-right tabular-nums">₹ {v.totals.tax}</dd>
                <dt className="font-semibold">Invoice total</dt><dd className="text-right font-semibold tabular-nums" data-testid="preview-total">₹ {v.totals.grand}</dd>
              </dl>
            )}
            {v?.totals && <p className="text-xs text-muted-foreground">{v.totals.amount_words}</p>}
          </CardContent>
        </Card>

        {v?.daybook_entry && (
          <Card>
            <CardHeader><CardTitle>Entry to be added to the DayBook</CardTitle></CardHeader>
            <CardContent className="space-y-2">
              <div className="overflow-x-auto"><table className="w-full text-xs" aria-label="DayBook entry"><thead className="text-left text-muted-foreground">
                <tr><th className="py-1 pr-3">Date</th><th className="pr-3">Particulars</th><th className="pr-3">Vch Type</th><th className="pr-3">Vch No.</th><th className="text-right">Debit</th></tr></thead>
                <tbody><tr className="border-t border-border"><td className="py-1.5 pr-3">{v.daybook_entry.date}</td><td className="pr-3">{v.daybook_entry.particulars}</td>
                  <td className="pr-3">{v.daybook_entry.vch_type}</td><td className="pr-3">{v.daybook_entry.vch_no}</td><td className="text-right tabular-nums">{v.daybook_entry.debit}</td></tr></tbody></table></div>
              {v.daybook_entry.already_in_daybook && <Alert variant="info">This invoice has already been added to the DayBook – it will not be added again.</Alert>}
            </CardContent>
          </Card>
        )}

        {v && v.changes.length > 0 && (
          <details className="rounded-lg border border-border bg-card p-3 text-sm">
            <summary className="cursor-pointer font-medium">Your edits ({v.changes.length})</summary>
            <div className="mt-2 overflow-x-auto"><table className="w-full text-xs"><thead className="text-left text-muted-foreground"><tr><th className="py-1 pr-3">Field</th><th className="pr-3">Extracted</th><th>Edited</th></tr></thead>
              <tbody>{v.changes.map((c) => <tr key={c.field} className="border-t border-border"><td className="py-1 pr-3">{c.field}</td><td className="pr-3">{c.extracted}</td><td className="font-medium">{c.edited}</td></tr>)}</tbody></table></div>
          </details>
        )}

        <Card>
          <CardHeader><CardTitle>Confirmation</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            {error && <Alert variant="error">{error}</Alert>}
            {v && v.errors > 0 && <Alert variant="error">Fix {v.errors} error(s) in the review step before confirming.</Alert>}
            {up.ocr && (
              <div className="space-y-2 rounded-md border border-amber-300 bg-amber-50 p-3" data-testid="ocr-confirm">
                <p className="text-sm font-medium">This invoice was read by OCR from a scanned PDF.</p>
                {ocrLeft > 0
                  ? <Alert variant="error">{ocrLeft} highlighted value(s) are not ticked as checked yet. Go back to the review step and use the OCR check list.</Alert>
                  : <p className="text-xs text-success">All {ocrMust.length} highlighted values are ticked as checked.</p>}
                <CheckboxField label="I compared all amounts and details with the original PDF and corrected any OCR mistakes."
                  checked={ocrVerified} disabled={ocrLeft > 0} onChange={(ev) => setOcrVerified?.(ev.target.checked)} />
              </div>
            )}
            <CheckboxField label="I have reviewed the invoice data and confirm it is correct." checked={acks.reviewed} onChange={(ev) => setAcks({ ...acks, reviewed: ev.target.checked })} />
            {!!v?.warnings && <CheckboxField label={`I accept the ${v.warnings} warning(s) shown on the right.`} checked={acks.warnings} onChange={(ev) => setAcks({ ...acks, warnings: ev.target.checked })} />}
            {needRegen && <CheckboxField label={`${up.invoice.invoice_number} was already issued as ${v?.previously_issued}. Generate it again.`} checked={acks.regenerate} onChange={(ev) => setAcks({ ...acks, regenerate: ev.target.checked })} />}
            <div className="flex justify-between pt-1">
              <div className="flex gap-2"><Button variant="outline" onClick={onBack}>Back to review</Button>{onCancel && <CancelButton onCancel={onCancel} />}</div>
              <Button onClick={onConfirm} disabled={!ready} loading={confirming}>Confirm invoice data</Button>
            </div>
          </CardContent>
        </Card>
      </div>
      <aside className="lg:sticky lg:top-0 lg:self-start"><ValidationPanel v={v} busy={busy} /></aside>
    </div>
  );
}
