import { PlayCircle } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { Badge } from "@/components/ui/badge";

const variant = (s: string) =>
  s === "Generated" ? "success" : s === "Failed" ? "danger" : s === "Partially completed" ? "warning" : "muted";

/** Status badge. For a 'Pending review' invoice that can be continued (resumeKey), also a Continue link that
 * re-opens it at the Review step from the saved original PDF. */
export const InvoiceStatusBadge = ({ status, resumeKey }: { status: string; resumeKey?: string }) => (
  <span className="inline-flex flex-wrap items-center gap-1.5">
    <Badge variant={variant(status)}>{status}</Badge>
    {resumeKey && <ContinueLink invoiceKey={resumeKey} />}
  </span>
);

export function ContinueLink({ invoiceKey, className }: { invoiceKey: string; className?: string }) {
  const base = useLocation().pathname.startsWith("/admin") ? "/admin" : "/app";
  return (
    <Link to={`${base}/new-invoice?resume=${encodeURIComponent(invoiceKey)}`} aria-label={`Continue ${invoiceKey}`}
      className={className ?? "inline-flex items-center gap-1 whitespace-nowrap rounded-full border border-cta-border bg-cta px-2 py-0.5 text-xs font-medium text-cta-foreground hover:bg-cta-hover"}>
      <PlayCircle className="size-3.5" aria-hidden />Continue
    </Link>
  );
}
