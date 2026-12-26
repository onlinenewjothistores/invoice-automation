import { Eye } from "lucide-react";
import { FileLink } from "@/components/FileLink";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { invoiceService } from "@/services/invoices";
import type { UploadResult, ValidationView } from "@/types/invoice";
import { CancelButton } from "./CancelButton";
import { Field } from "./Field";
import { hasError, type EditState } from "./form";
import { OcrBanner, OcrChecklist } from "./OcrReview";
import { ProductLines } from "./ProductLines";
import { ValidationPanel } from "./ValidationPanel";

const Grid = ({ children, cols = 2 }: { children: React.ReactNode; cols?: 2 | 3 }) =>
  <div className={`grid gap-3 sm:grid-cols-2 ${cols === 3 ? "lg:grid-cols-3" : ""}`}>{children}</div>;
const Section = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <Card><CardHeader><CardTitle>{title}</CardTitle></CardHeader><CardContent>{children}</CardContent></Card>
);

export function ReviewStep({ up, e, setE, v, busy, valError, onNext, onCancel, ocrChecked, onOcrToggle }: {
  up: UploadResult; e: EditState; setE: (fn: (p: EditState) => EditState) => void;
  v: ValidationView | null; busy: boolean; valError: string | null; onNext: () => void; onCancel: () => void;
  ocrChecked?: Set<string>; onOcrToggle?: (field: string, on: boolean) => void;
}) {
  const ocr = up.ocr ?? null;
  const iss = v?.issues ?? up.issues;
  const bill = (k: keyof EditState["billing"]) => (val: string) => setE((p) => ({ ...p, billing: { ...p.billing, [k]: val } }));
  const sell = (k: keyof EditState["seller"]) => (val: string) => setE((p) => ({ ...p, seller: { ...p.seller, [k]: val } }));
  const top = (k: keyof EditState) => (val: string) => setE((p) => ({ ...p, [k]: val }));
  const meta = (k: keyof EditState["meta"]) => (val: string) => setE((p) => ({ ...p, meta: { ...p.meta, [k]: val } }));

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
      <div className="min-w-0 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">Step 3 · Review and edit the extracted data. Amounts are never changed automatically.</p>
          <Button variant="outline" size="sm" asChild><FileLink href={invoiceService.draftSourceUrl(up.draft_id)} target="_blank" rel="noreferrer"><Eye aria-hidden />View original PDF</FileLink></Button>
        </div>
        {ocr && <OcrBanner ocr={ocr} sourceUrl={invoiceService.draftSourceUrl(up.draft_id)} />}
        {ocr && onOcrToggle && <OcrChecklist ocr={ocr} checked={ocrChecked ?? new Set()} onToggle={onOcrToggle} />}
        {up.previous_generation && <Alert variant="info">This invoice was already generated as <b>{up.previous_generation.output_invoice_no}</b>.</Alert>}
        {valError && <Alert variant="error" title="Check the entered values">{valError}</Alert>}

        <Section title="Buyer (Bill To)">
          <Grid>
            <Field id="b-name" label="Customer name" value={e.billing.name} onChange={bill("name")} invalid={hasError(iss, "billing.name")} />
            <Field id="b-city" label="City" value={e.billing.city} onChange={bill("city")} invalid={hasError(iss, "billing.city")} />
            <Field id="b-lines" label="Billing address (one line per row)" area value={e.billing.lines} onChange={bill("lines")} invalid={hasError(iss, "billing.lines")} />
            <div className="grid grid-cols-2 gap-3">
              <Field id="b-state" label="State" value={e.billing.state} onChange={bill("state")} invalid={hasError(iss, "billing.state")} />
              <Field id="b-code" label="State code" value={e.billing.state_code} onChange={bill("state_code")} invalid={hasError(iss, "billing.state_code")} />
              <Field id="b-pin" label="PIN code" inputMode="numeric" value={e.billing.pincode} onChange={bill("pincode")} invalid={hasError(iss, "billing.pincode")} />
              <Field id="b-country" label="Country" value={e.billing.country} onChange={bill("country")} />
            </div>
            <Field id="pos" label="Place of supply" value={e.place_of_supply} onChange={top("place_of_supply")} invalid={hasError(iss, "place_of_supply")} />
            <Field id="pod" label="Place of delivery" value={e.place_of_delivery} onChange={top("place_of_delivery")} />
          </Grid>
        </Section>

        <Section title="Seller (as printed by Amazon)">
          <Grid>
            <Field id="s-name" label="Seller name" value={e.seller.name} onChange={sell("name")} />
            <Field id="s-addr" label="Seller address" area value={e.seller.address} onChange={sell("address")} />
            <Field id="s-pan" label="PAN" value={e.seller.pan} onChange={sell("pan")} />
            <Field id="s-gstin" label="GSTIN" value={e.seller.gstin} onChange={sell("gstin")} />
          </Grid>
        </Section>

        <Section title="Invoice and order information">
          <Grid cols={3}>
            <Field id="i-no" label="Amazon invoice number" value={e.invoice_number} onChange={top("invoice_number")} invalid={hasError(iss, "invoice_number")} />
            <Field id="i-date" label="Amazon invoice date" type="date" value={e.invoice_date} onChange={top("invoice_date")} invalid={hasError(iss, "invoice_date")} />
            <Field id="i-ref" label="Invoice reference" value={e.invoice_details} onChange={top("invoice_details")} />
            <Field id="o-no" label="Order number" value={e.order_number} onChange={top("order_number")} invalid={hasError(iss, "order_number")} />
            <Field id="o-date" label="Order date" type="date" value={e.order_date} onChange={top("order_date")} />
          </Grid>
        </Section>

        <Section title="GST invoice (NEW JOTHI STORES LLP)">
          <Grid cols={3}>
            <Field id="m-serial" label="Invoice serial number" inputMode="numeric" value={e.meta.serial} onChange={meta("serial")}
              hint={up.meta_defaults.serial_already_issued ? `Already issued as ${up.meta_defaults.issued_number}` : "Continues from the DayBook"} />
            <Field id="m-date" label="GST invoice date" type="date" value={e.meta.invoice_date} onChange={meta("invoice_date")} />
            <Field id="m-mode" label="Mode / terms of payment" value={e.meta.mode_of_payment} onChange={meta("mode_of_payment")} />
            <Field id="m-part" label="DayBook particulars" className="sm:col-span-2 lg:col-span-3" value={e.meta.particulars} onChange={meta("particulars")}
              hint={v?.daybook_entry ? `Leave blank to use: ${v.daybook_entry.particulars}` : "Leave blank to use INVOICE-CUSTOMER NAME"} />
          </Grid>
          <p className="mt-3 text-sm">GST invoice number: <b data-testid="out-no">{v?.invoice_no || "—"}</b></p>
        </Section>

        <ProductLines items={e.items} onChange={(items) => setE((p) => ({ ...p, items }))} v={v} ocr={!!ocr} />

        {up.auto_formatting.length > 0 && (
          <details className="rounded-lg border border-border bg-card p-3 text-sm">
            <summary className="cursor-pointer font-medium">Automatic formatting applied ({up.auto_formatting.length})</summary>
            <div className="mt-2 overflow-x-auto"><table className="w-full text-xs">
              <thead><tr className="text-left text-muted-foreground"><th className="py-1 pr-3">Field</th><th className="pr-3">Amazon PDF</th><th>On GST invoice</th></tr></thead>
              <tbody>{up.auto_formatting.map((a) => <tr key={a.field} className="border-t border-border"><td className="py-1 pr-3">{a.field}</td><td className="pr-3">{a.amazon}</td><td className="font-medium">{a.invoice}</td></tr>)}</tbody>
            </table></div>
          </details>
        )}

        <Section title="Invoice totals">
          <div className="grid gap-4 lg:grid-cols-2">
            <div>
              <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Calculated by the system</p>
              {v?.totals ? (
                <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm" data-testid="totals">
                  <dt>Taxable amount</dt><dd className="text-right tabular-nums">₹ {v.totals.taxable}</dd>
                  {Object.entries(v.totals.tax_by_type).map(([k, val]) => <><dt key={`${k}t`}>{k}</dt><dd key={`${k}v`} className="text-right tabular-nums">₹ {val}</dd></>)}
                  <dt>Total tax</dt><dd className="text-right tabular-nums">₹ {v.totals.tax}</dd>
                  <dt className="font-semibold">Invoice total</dt><dd className="text-right font-semibold tabular-nums">₹ {v.totals.grand}</dd>
                </dl>
              ) : <p className="text-sm text-muted-foreground">{busy ? "Calculating…" : "Totals appear when the lines are valid."}</p>}
            </div>
            <div className="space-y-3">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">As printed by Amazon</p>
              <Field id="t-tax" label="Tax total" inputMode="decimal" value={e.source_tax_total} onChange={top("source_tax_total")} ocr={!!ocr} />
              <Field id="t-grand" label="Grand total" inputMode="decimal" value={e.source_grand_total} onChange={top("source_grand_total")} invalid={hasError(iss, "source_grand_total")} ocr={!!ocr} />
              <Field id="t-words" label="Amount in words" value={e.amount_in_words} onChange={top("amount_in_words")} ocr={!!ocr} />
            </div>
          </div>
        </Section>

        <div className="flex justify-between">
          <CancelButton onCancel={onCancel} />
          <Button onClick={onNext} disabled={busy || !v || v.errors > 0}>Continue to confirmation</Button>
        </div>
      </div>
      <aside className="space-y-3 lg:sticky lg:top-0 lg:self-start"><ValidationPanel v={v} busy={busy} /></aside>
    </div>
  );
}
