import { ShieldAlert } from "lucide-react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { homeFor, useAuth } from "@/hooks/useAuth";

export function ForbiddenPage() {
  const { user } = useAuth();
  return (
    <div className="grid h-full place-items-center p-6 text-center">
      <div className="max-w-sm">
        <ShieldAlert className="mx-auto size-10 text-destructive" aria-hidden />
        <h2 className="mt-3 text-xl font-semibold">Access denied</h2>
        <p className="mt-1 text-sm text-muted-foreground">Your account does not have permission to open this page.</p>
        <Button asChild className="mt-4"><Link to={user ? homeFor(user.role) : "/login"}>Go to my dashboard</Link></Button>
      </div>
    </div>
  );
}
