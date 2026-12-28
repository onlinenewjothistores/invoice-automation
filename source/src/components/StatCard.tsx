import type { LucideIcon } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

export function StatCard({ label, value, hint, icon: Icon, loading }: { label: string; value?: string | number; hint?: string; icon: LucideIcon; loading?: boolean }) {
  return (
    // min-w-0 lets a long value or hint shorten with "…" instead of stretching the grid (and the page) sideways.
    <Card className="min-w-0 p-4 transition-shadow hover:shadow-md">
      <div className="flex items-start justify-between gap-2">
        <p className="truncate text-xs font-medium text-muted-foreground">{label}</p>
        <span className="grid size-7 shrink-0 place-items-center rounded-md bg-primary/10 text-primary"><Icon className="size-4" aria-hidden /></span>
      </div>
      {loading ? <Skeleton className="mt-2 h-7 w-20" />
        : <p className="mt-1 truncate text-2xl font-semibold tabular-nums" title={typeof value === "string" ? value : undefined}>{value ?? "—"}</p>}
      {hint && !loading && <p className="mt-0.5 truncate text-xs text-muted-foreground" title={hint}>{hint}</p>}
    </Card>
  );
}
