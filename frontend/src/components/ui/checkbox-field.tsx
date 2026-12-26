import type * as React from "react";
import { cn } from "@/lib/utils";

/** Native checkbox with a label; keeps full keyboard / screen-reader behaviour. */
export function CheckboxField({ label, className, ...p }: Omit<React.InputHTMLAttributes<HTMLInputElement>, "type"> & { label: React.ReactNode }) {
  return (
    <label className={cn("flex cursor-pointer items-start gap-2.5 text-sm", p.disabled && "cursor-not-allowed opacity-60", className)}>
      <input type="checkbox" className="mt-0.5 size-4 shrink-0 rounded border-input accent-[var(--color-primary)]" {...p} />
      <span>{label}</span>
    </label>
  );
}
