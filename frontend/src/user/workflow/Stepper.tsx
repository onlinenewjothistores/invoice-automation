import { Check } from "lucide-react";
import { cn } from "@/lib/utils";

export const STEPS = ["Upload", "Extract", "Review & edit", "Confirm", "Generate"];

export function Stepper({ current, done, onGo }: { current: number; done: Set<number>; onGo?: (n: number) => void }) {
  return (
    <ol className="mb-5 flex items-center gap-1 overflow-x-auto rounded-lg border border-border bg-card p-3" aria-label="Progress">
      {STEPS.map((label, idx) => {
        const n = idx + 1;
        const isDone = done.has(n);
        const active = n === current;
        const clickable = !!onGo && isDone && !active;
        return (
          <li key={label} className="flex min-w-0 flex-1 items-center gap-2" aria-current={active ? "step" : undefined}>
            <button type="button" disabled={!clickable} onClick={() => onGo?.(n)}
              className={cn("flex min-w-0 items-center gap-2 rounded-md px-1.5 py-1 text-left", clickable && "hover:bg-muted")}>
              <span className={cn("grid size-6 shrink-0 place-items-center rounded-full text-xs font-semibold",
                isDone ? "bg-success text-white" : active ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}>
                {isDone ? <Check className="size-3.5" aria-label="completed" /> : n}
              </span>
              <span className={cn("hidden truncate text-sm sm:block", active ? "font-semibold" : "text-muted-foreground")}>{label}</span>
            </button>
            {n < STEPS.length && <span className="hidden h-px min-w-3 flex-1 bg-border sm:block" aria-hidden />}
          </li>
        );
      })}
    </ol>
  );
}
