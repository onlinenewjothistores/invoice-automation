import { Loader2 } from "lucide-react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "@/hooks/useAuth";
import { ForbiddenPage } from "@/pages/ForbiddenPage";
import type { Role } from "@/types/api";

export function FullPageSpinner() {
  return (
    <div className="grid h-full place-items-center" role="status" aria-label="Loading">
      <Loader2 className="size-6 animate-spin text-primary" aria-hidden />
    </div>
  );
}

/** Signed-in users only. The server enforces this too; this only avoids showing screens that would fail. */
export function RequireAuth() {
  const { user, loading } = useAuth();
  const loc = useLocation();
  if (loading) return <FullPageSpinner />;
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
  return <Outlet />;
}

export function RequireRole({ role }: { role: Role }) {
  const { user } = useAuth();
  if (user && user.role !== role) return <ForbiddenPage />;
  return <Outlet />;
}
