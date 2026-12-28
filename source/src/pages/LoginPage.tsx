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
    <div className="flex min-h-full flex-col bg-card">
      <div className="flex flex-1 flex-col items-center px-4 pt-8 pb-10">
        <div className="mb-5 flex items-center gap-2">
          <Receipt className="size-8 text-brand" aria-hidden />
          <span className="text-2xl font-bold tracking-tight">Invoice Automation</span>
        </div>
        <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-lg border border-border p-6" noValidate>
          <div>
            <h1 className="text-[28px] leading-tight">Sign in</h1>
            <p className="mt-1 text-sm text-muted-foreground">Use the account created by your administrator.</p>
          </div>
          {expired && !error && <Alert variant="warning" title="Session ended">Your session expired. Please sign in again.</Alert>}
          {notice && !expired && !error && <Alert variant="info">{notice}</Alert>}
          {error && <Alert variant="error">{error}</Alert>}
          <div className="space-y-1.5">
            <Label htmlFor="username" className="font-bold">Username</Label>
            <Input id="username" autoComplete="username" autoFocus value={username} onChange={(e) => setUsername(e.target.value)} required aria-invalid={!!error} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="password" className="font-bold">Password</Label>
            <PasswordInput id="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required aria-invalid={!!error} />
          </div>
          <Button type="submit" className="w-full" size="lg" loading={busy} disabled={!username.trim() || !password}>Sign in</Button>
        </form>
        <p className="mt-6 max-w-sm text-center text-xs text-muted-foreground">Amazon supplier invoices to GST invoices and DayBook. Upload, review, confirm.</p>
      </div>
      <footer className="border-t border-border bg-muted py-5 text-center text-xs text-muted-foreground">NEW JOTHI STORES LLP</footer>
    </div>
  );
}
