import { PageHeader } from "@/components/PageHeader";
import { ErrorPanel } from "@/components/QueryState";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@/hooks/useQuery";
import { adminService } from "@/services/admin";
import { DataManagement } from "@/admin/settings/DataManagement";
import { Button } from "@/components/ui/button";
import { openApiFile } from "@/lib/api";
import { OcrSettings } from "@/admin/settings/OcrSettings";

const LABELS: Record<string, string> = { name: "Company name", address: "Address", address_line2: "Address (line 2)", gstin: "GSTIN", state_name: "State", state_code: "State code", contact: "Contact", email: "E-mail" };

const Dl = ({ rows }: { rows: [string, React.ReactNode][] }) => (
  <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
    {rows.map(([k, v]) => <div key={k}><dt className="text-xs text-muted-foreground">{k}</dt><dd className="font-medium">{v || "—"}</dd></div>)}
  </dl>
);
const yes = (b: boolean) => <Badge variant={b ? "success" : "muted"}>{b ? "On" : "Off"}</Badge>;

export function SettingsPage() {
  const { data, error, loading, reload } = useQuery(adminService.settings);
  return (
    <>
      <PageHeader title="Settings" description="Company and GST configuration used on every generated invoice." />
      <Alert variant="info" className="mb-4">These values are read-only here. They are part of the protected invoice configuration and are changed only by the developer.</Alert>
      {error ? <ErrorPanel message={error} onRetry={reload} /> : loading || !data ? <Skeleton className="h-64 w-full" /> : (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card><CardHeader><CardTitle>Company (NEW JOTHI STORES LLP)</CardTitle></CardHeader>
            <CardContent><Dl rows={Object.entries(LABELS).map(([k, l]) => [l, data.company[k]] as [string, React.ReactNode])} /></CardContent></Card>
          <Card><CardHeader><CardTitle>GST invoice rules</CardTitle></CardHeader>
            <CardContent><Dl rows={[
              ["Invoice number prefix", data.gst.invoice_prefix], ["Reconciliation tolerance (₹)", data.gst.amount_tolerance],
              ["Hide zero-value charge lines", yes(data.gst.hide_zero_value_charges)], ["Merge charges into product line", yes(data.gst.merge_charges_into_product)],
              ["Description of Goods rule (PC + TYPE + QTY + BRAND)", yes(data.gst.goods_description_rule)]]} /></CardContent></Card>
          <Card><CardHeader><CardTitle>Upload limits</CardTitle></CardHeader>
            <CardContent><Dl rows={[["Maximum file size", `${data.limits.max_upload_mb} MB`], ["Maximum pages", data.limits.max_pdf_pages]]} /></CardContent></Card>
          <Card><CardHeader><CardTitle>Application</CardTitle></CardHeader>
            <CardContent><Dl rows={[["Name", data.app.name], ["Version", data.app.version]]} /></CardContent></Card>
        </div>
      )}
      <section id="ocr" aria-labelledby="ocr-heading" className="mt-8 space-y-3">
        <h3 id="ocr-heading" className="text-lg font-semibold tracking-tight">Scanned PDFs (OCR)</h3>
        <OcrSettings />
      </section>
      <section id="backup" aria-labelledby="bk-heading" className="mt-8 space-y-3">
        <h3 id="bk-heading" className="text-lg font-semibold tracking-tight">Backup</h3>
        <Card><CardContent className="flex flex-wrap items-center justify-between gap-3 pt-6">
          <p className="max-w-2xl text-sm text-muted-foreground">Download one dated zip with the database, DayBook, GST PDFs, reports, uploads and voucher counter. Nothing is changed or deleted. Save it to your other drive.</p>
          <Button onClick={() => { void openApiFile(adminService.backupUrl, { download: true }).catch(() => undefined); }}>Backup now</Button>
        </CardContent></Card>
      </section>
      <section id="data-management" aria-labelledby="dm-heading" className="mt-8 space-y-3">
        <h3 id="dm-heading" className="text-lg font-semibold tracking-tight">Data Management</h3>
        <DataManagement />
      </section>
    </>
  );
}
