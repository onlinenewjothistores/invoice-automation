import { AlertTriangle, CheckCircle2, Loader2, XCircle } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Issue, ValidationView } from "@/types/invoice";

const TITLES: Record<Issue["category"], string> = { extraction: "Required fields", financial: "Financial totals", business: "Business-rule checks" };

/** Shows the backend's validation results as-is. Nothing here changes an amount. */
export function ValidationPanel({ v, busy }: { v: ValidationView | null; busy: boolean }) {
  return (
    <Card aria-label="Validation results">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          Validation {busy && <Loader2 className="size-3.5 animate-spin text-muted-foreground" aria-label="Updating" />}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {!v ? <p className="text-sm text-muted-foreground">Checking…</p> : (
          <>
            <p className="text-sm" data-testid="validation-summary">
              <span className={v.errors ? "font-semibold text-destructive" : "text-success"}>{v.errors} error(s)</span>
              {" · "}
              <span className={v.warnings ? "font-semibold text-warning" : "text-muted-foreground"}>{v.warnings} warning(s)</span>
            </p>
            {(Object.keys(TITLES) as Issue["category"][]).map((cat) => {
              const list = v.issues.filter((i) => i.category === cat);
              return (
                <div key={cat}>
                  <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{TITLES[cat]}</p>
                  {list.length === 0 ? (
                    <p className="flex items-center gap-1.5 text-sm text-success"><CheckCircle2 className="size-4" aria-hidden />No issues</p>
                  ) : (
                    <ul className="space-y-1.5">
                      {list.map((i, n) => (
                        <li key={n} className="flex items-start gap-1.5 text-sm">
                          {i.severity === "error" ? <XCircle className="mt-0.5 size-4 shrink-0 text-destructive" aria-label="error" /> : <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-label="warning" />}
                          <span>{i.message}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })}
          </>
        )}
      </CardContent>
    </Card>
  );
}
