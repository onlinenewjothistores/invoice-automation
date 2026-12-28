import { Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CheckboxField } from "@/components/ui/checkbox-field";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import type { Row, ValidationView } from "@/types/invoice";
import { blankRow } from "./form";

const NUM: [string, string][] = [
  ["hsn", "HSN code"], ["quantity", "Quantity"], ["unit_price", "Unit price"], ["discount", "Discount"], ["net_amount", "Taxable amount"],
  ["igst_rate", "IGST %"], ["igst_amount", "IGST amount"], ["cgst_rate", "CGST %"], ["cgst_amount", "CGST amount"],
  ["sgst_rate", "SGST %"], ["sgst_amount", "SGST amount"], ["total_amount", "Line total"],
];

export function ProductLines({ items, onChange, v, ocr = false }: { items: Row[]; onChange: (r: Row[]) => void; v: ValidationView | null; ocr?: boolean }) {
  const set = (i: number, k: string, val: string | boolean) => onChange(items.map((r, n) => (n === i ? { ...r, [k]: val } : r)));
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle>Products and GST</CardTitle>
        <Button variant="outline" size="sm" onClick={() => onChange([...items, blankRow()])}><Plus aria-hidden />Add line</Button>
      </CardHeader>
      <CardContent className="space-y-4">
        {items.map((r, i) => {
          const checks = v?.line_checks.filter((c) => c.line === i + 1) ?? [];
          const bad = checks.filter((c) => !c.ok);
          return (
            <fieldset key={i} className="rounded-lg border border-border p-3" aria-label={`Line ${i + 1}`}>
              <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-2">
                <span className="text-sm font-semibold">Line {i + 1}</span>
                <NativeSelect className="h-8 w-28 text-xs" aria-label={`Line ${i + 1} type`} value={String(r.kind)} onChange={(e) => set(i, "kind", e.target.value)}>
                  <option value="product">Product</option><option value="charge">Charge</option>
                </NativeSelect>
                <NativeSelect className="h-8 w-24 text-xs" aria-label={`Line ${i + 1} unit`} value={String(r.unit ?? "")} onChange={(e) => set(i, "unit", e.target.value)}>
                  <option value="PCS">PCS</option><option value="SET">SET</option><option value="">—</option>
                </NativeSelect>
                <CheckboxField label="Include on invoice" checked={Boolean(r.include)} onChange={(e) => set(i, "include", e.target.checked)} />
                <Button variant="ghost" size="sm" className="ml-auto text-destructive hover:bg-red-50" onClick={() => onChange(items.filter((_, n) => n !== i))} aria-label={`Remove line ${i + 1}`}><Trash2 aria-hidden />Remove</Button>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor={`desc-${i}`}>Description of Goods</Label>
                <Textarea id={`desc-${i}`} value={String(r.description)} onChange={(e) => set(i, "description", e.target.value)} className="min-h-14 font-medium uppercase" />
                {String(r.source_description) && <p className="text-xs text-muted-foreground">Amazon title: {String(r.source_description)}</p>}
              </div>
              <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
                {NUM.map(([k, label]) => (
                  <div key={k} className="space-y-1">
                    <Label htmlFor={`${k}-${i}`} className="text-xs text-muted-foreground">{label}{ocr && <span className="ml-1 rounded bg-amber-100 px-1 text-[10px] font-semibold text-warning">OCR</span>}</Label>
                    <Input id={`${k}-${i}`} inputMode={k === "hsn" ? "numeric" : "decimal"} className={`h-9 tabular-nums ${ocr ? "bg-amber-50 ring-1 ring-amber-300" : ""}`}
                      data-ocr={ocr || undefined} value={String(r[k] ?? "")} onChange={(e) => set(i, k, e.target.value)} />
                  </div>
                ))}
              </div>
              {checks.length > 0 && (
                <p className={`mt-2 text-xs ${bad.length ? "text-destructive" : "text-success"}`}>
                  {bad.length ? `Tax check: ${bad.map((c) => `${c.check} – expected ${c.expected}, printed ${c.printed}`).join("; ")}` : "Tax check: all line amounts reconcile"}
                </p>
              )}
            </fieldset>
          );
        })}
        {items.length === 0 && <p className="text-sm text-muted-foreground">No lines. Add a line to continue.</p>}
      </CardContent>
    </Card>
  );
}
