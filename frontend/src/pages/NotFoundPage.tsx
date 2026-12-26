import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { homeFor, useAuth } from "@/hooks/useAuth";

export function NotFoundPage() {
  const { user } = useAuth();
  return (
    <div className="grid h-full place-items-center p-6 text-center">
      <div>
        <p className="text-5xl font-semibold text-primary">404</p>
        <p className="mt-2 text-sm text-muted-foreground">This page does not exist.</p>
        <Button asChild className="mt-4"><Link to={user ? homeFor(user.role) : "/login"}>Back to start</Link></Button>
      </div>
    </div>
  );
}
