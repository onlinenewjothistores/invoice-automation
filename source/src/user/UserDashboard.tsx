import { CheckCircle2, Clock, FileText, Layers, Package } from "lucide-react";
import { Link } from "react-router-dom";
import { ErrorPanel } from "@/components/QueryState";
import { PageHeader } from "@/components/PageHeader";
import { RecentBatches, batchStats } from "@/components/RecentBatches";
import { StatCard } from "@/components/StatCard";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/useAuth";
import { useQuery } from "@/hooks/useQuery";
import { bulkService } from "@/services/bulk";

export function UserDashboard() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useQuery(() => bulkService.list(false));
  const items = data?.items ?? [];
  const s = batchStats(items);
  return (
    <>
      <PageHeader title={`Welcome, ${user?.full_name || user?.username}`} description="Your bulk upload batches and where each one stands."
        actions={<Button asChild><Link to="/app/bulk-upload"><Layers aria-hidden />Bulk upload</Link></Button>} />
      {error ? <ErrorPanel message={error} onRetry={reload} /> : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Batches" value={data ? s.batches : undefined} icon={Package} loading={loading} />
            <StatCard label="In progress" value={data ? s.inProgress : undefined} hint="Still to read, check or send" icon={Clock} loading={loading} />
            <StatCard label="Completed" value={data ? s.completed : undefined} icon={CheckCircle2} loading={loading} />
            <StatCard label="Invoices added" value={data ? s.added : undefined} hint="Added to the DayBook" icon={FileText} loading={loading} />
          </div>
          {!loading && data && <RecentBatches items={items} base="/app" />}
        </div>
      )}
    </>
  );
}
