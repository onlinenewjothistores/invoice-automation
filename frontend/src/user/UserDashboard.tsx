import { AlertTriangle, CheckCircle2, Clock, Layers, IndianRupee } from "lucide-react";
import { Link } from "react-router-dom";
import { ErrorPanel } from "@/components/QueryState";
import { PageHeader } from "@/components/PageHeader";
import { RecentInvoices } from "@/components/RecentInvoices";
import { StatCard } from "@/components/StatCard";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { useQuery } from "@/hooks/useQuery";
import { dashboardService } from "@/services/dashboard";

export function UserDashboard() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useQuery(dashboardService.user);
  const s = data?.stats;
  return (
    <>
      <PageHeader title={`Welcome, ${user?.full_name || user?.username}`} description="Your invoices and their processing status."
        actions={<Button asChild><Link to="/app/bulk-upload"><Layers aria-hidden />Bulk upload</Link></Button>} />
      {error ? <ErrorPanel message={error} onRetry={reload} /> : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Generated" value={s?.Generated} icon={CheckCircle2} loading={loading} />
            <StatCard label="Pending review" value={s?.["Pending review"]} icon={Clock} loading={loading} />
            <StatCard label="Need attention" value={s ? s.Failed + s["Partially completed"] : undefined} hint="Failed or partially completed" icon={AlertTriangle} loading={loading} />
            <StatCard label="Generated value" value={s ? `₹ ${s.generated_amount}` : undefined} icon={IndianRupee} loading={loading} />
          </div>
          {!loading && data && <RecentInvoices items={data.recent} />}
        </div>
      )}
    </>
  );
}
