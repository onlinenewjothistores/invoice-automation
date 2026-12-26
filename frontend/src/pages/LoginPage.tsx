import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { Receipt } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { Label } from "@/components/ui/label";
import { homeFor, useAuth } from "@/hooks/useAuth";
import { ApiError } from "@/lib/api";

export function LoginPage() {
  const { user, loading, expired, notice, login } = useAuth();
  const nav = useNavigate();
  const loc = useLocation() as { state?: { from?: string } };
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!loading && user) return <Navigate to={homeFor(user.role)} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const u = await login(username.trim(), password);
      const from = loc.state?.from;
      const allowed = from && from.startsWith(u.role === "admin" ? "/admin" : "/app");
      nav(allowed ? from : homeFor(u.role), { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Sign-in failed. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-full lg:grid-cols-2">
      <div className="hidden flex-col justify-between bg-sidebar p-10 text-sidebar-foreground lg:flex">
        <div className="flex items-center gap-2.5 text-white">
          <div className="grid size-9 place-items-center rounded-md bg-white/10"><Receipt className="size-5" aria-hidden /></div>
          <span className="text-lg font-semibold">Invoice Automation</span>
        </div>
        <div>
          <h2 className="max-w-md text-3xl font-semibold leading-tight text-white">Amazon supplier invoices to GST invoices and DayBook, in one reviewed workflow.</h2>
          <p className="mt-4 max-w-md text-sm text-sidebar-foreground/80">Upload, review, confirm. Each confirmed invoice produces the GST PDF and exactly one DayBook entry.</p>
        </div>
        <p className="text-xs text-sidebar-foreground/60">NEW JOTHI STORES LLP</p>
      </div>

      <div className="flex items-center justify-center p-6">
        <form onSubmit={submit} className="w-full max-w-sm space-y-5" noValidate>
          <div>
            <div className="mb-6 flex items-center gap-2 lg:hidden">
              <div className="grid size-8 place-items-center rounded-md bg-primary"><Receipt className="size-4 text-white" aria-hidden /></div>
              <span className="font-semibold">Invoice Automation</span>
            </div>
            <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
            <p className="mt-1 text-sm text-muted-foreground">Use the account created by your administrator.</p>
          </div>
          {expired && !error && <Alert variant="warning" title="Session ended">Your session expired. Please sign in again.</Alert>}
          {notice && !expired && !error && <Alert variant="info">{notice}</Alert>}
          {error && <Alert variant="error">{error}</Alert>}
          <div className="space-y-1.5">
            <Label htmlFor="username">Username</Label>
            <Input id="username" autoComplete="username" autoFocus value={username} onChange={(e) => setUsername(e.target.value)} required aria-invalid={!!error} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="password">Password</Label>
            <PasswordInput id="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required aria-invalid={!!error} />
          </div>
          <Button type="submit" className="w-full" size="lg" loading={busy} disabled={!username.trim() || !password}>Sign in</Button>
        </form>
      </div>
    </div>
  );
}
