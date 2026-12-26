import * as React from "react";
import { cn } from "@/lib/utils";

export const NativeSelect = React.forwardRef<HTMLSelectElement, React.SelectHTMLAttributes<HTMLSelectElement>>(({ className, ...p }, ref) => (
  <select ref={ref} className={cn("h-10 w-full rounded-md border border-input bg-card px-2.5 text-sm shadow-sm", className)} {...p} />
));
NativeSelect.displayName = "NativeSelect";
