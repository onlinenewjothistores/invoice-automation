import type * as React from "react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

interface Props {
  id: string; label: string; value: string; onChange: (v: string) => void;
  invalid?: boolean; hint?: string; area?: boolean; type?: string; className?: string; disabled?: boolean;
  ocr?: boolean;                  // value read by OCR: highlighted until checked against the original PDF
  inputMode?: React.HTMLAttributes<HTMLInputElement>["inputMode"];
}

export function Field({ id, label, value, onChange, invalid, hint, area, type, className, disabled, inputMode, ocr }: Props) {
  const common = { id, value, disabled, "aria-invalid": invalid || undefined, onChange: (e: React.ChangeEvent<HTMLInputElement & HTMLTextAreaElement>) => onChange(e.target.value),
    className: ocr ? "bg-amber-50 ring-1 ring-amber-300" : undefined };
  return (
    <div className={cn("space-y-1.5", className)}>
      <Label htmlFor={id}>{label}{ocr && <span className="ml-1.5 rounded bg-amber-100 px-1 text-[10px] font-semibold text-warning">OCR</span>}</Label>
      {area ? <Textarea {...common} /> : <Input {...common} type={type} inputMode={inputMode} />}
      {invalid && !value.trim() && <p className="text-xs text-destructive">Required – missing from the PDF</p>}
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
