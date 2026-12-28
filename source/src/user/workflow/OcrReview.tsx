import { AlertTriangle, Eye, ScanText } from "lucide-react";
import { FileLink } from "@/components/FileLink";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CheckboxField } from "@/components/ui/checkbox-field";
import type { OcrInfo } from "@/types/invoice";

/** Every OCR financial value and every uncertain value must be compared with the original PDF (the server enforces it too). */
export const ocrMustCheck = (o: OcrInfo | null | undefined) => (o ? o.fields.filter((f) => f.financial || f.uncertain).map((f) => f.field) : []);

export function OcrBanner({ ocr, sourceUrl }: { ocr: OcrInfo; sourceUrl: string }) {
  const uncertain = ocr.fields.filter((f) => f.uncertain).length;
  return (
    <Alert variant="warning" title="Read by OCR from a scanned PDF – check every highlighted value" data-testid="ocr-banner">
      <p>
        Page{ocr.pages.length > 1 ? "s" : ""} {ocr.pages.join(", ")} had no text, so the values were read from the image
        (average confidence {ocr.mean_confidence}%, {ocr.seconds}s). OCR can misread digits. Nothing is accepted automatically:
        compare each value below with the original PDF and tick it. Amounts are highlighted in the form.
      </p>
      {uncertain > 0 && <p className="mt-1 font-medium">{uncertain} value(s) are uncertain and must be checked carefully.</p>}
      <Button variant="outline" size="sm" className="mt-2" asChild>
        <FileLink href={sourceUrl} target="_blank" rel="noreferrer"><Eye aria-hidden />Open the original PDF</FileLink>
      </Button>
    </Alert>
  );
}

export function OcrChecklist({ ocr, checked, onToggle }: { ocr: OcrInfo; checked: Set<string>; onToggle: (field: string, on: boolean) => void }) {
  const must = ocr.fields.filter((f) => f.financial || f.uncertain);
  const done = must.filter((f) => checked.has(f.field)).length;
  return (
    <Card data-testid="ocr-checklist">
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle className="flex items-center gap-2"><ScanText className="size-4" aria-hidden />OCR check list</CardTitle>
        <Badge variant={done === must.length ? "success" : "warning"}>{done} of {must.length} checked</Badge>
      </CardHeader>
      <CardContent className="space-y-1">
        <p className="mb-2 text-xs text-muted-foreground">
          Values exactly as read from the scan. If one is wrong, correct it in the form below, then tick it here.
        </p>
        <ul className="divide-y divide-border rounded-md border border-border">
          {must.map((f) => (
            <li key={f.field} className={`flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm ${f.uncertain ? "bg-amber-50" : ""}`}>
              <CheckboxField className="min-w-0 flex-1" checked={checked.has(f.field)} onChange={(e) => onToggle(f.field, e.target.checked)}
                aria-label={`Checked ${f.label}`}
                label={<span><span className="text-muted-foreground">{f.label}: </span><b className="tabular-nums">{f.value || "— not read —"}</b></span>} />
              {f.uncertain && (
                <span className="flex items-center gap-1 text-xs font-medium text-warning">
                  <AlertTriangle className="size-3.5" aria-hidden />{f.reasons.join("; ")}
                </span>
              )}
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
