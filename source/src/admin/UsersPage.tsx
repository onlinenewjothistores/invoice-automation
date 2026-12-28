import { useState, type FormEvent } from "react";
import { KeyRound, Pencil, Power, UserPlus } from "lucide-react";
import { PageHeader } from "@/components/PageHeader";
import { ErrorPanel } from "@/components/QueryState";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/useAuth";
import { useQuery } from "@/hooks/useQuery";
import { ApiError } from "@/lib/api";
import { adminService, type UserPatch } from "@/services/admin";
import type { AdminUser } from "@/types/invoice";

const when = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) + " UTC" : "Never");
const msg = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const HINT = "At least 10 characters with upper-case, lower-case and a digit.";

export function UsersPage() {
  const { user: me } = useAuth();
  const { data, error, loading, reload } = useQuery(adminService.users);
  const [dialog, setDialog] = useState<{ kind: "add" } | { kind: "edit"; u: AdminUser } | { kind: "toggle"; u: AdminUser } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const done = (text: string) => { setDialog(null); setNotice(text); reload(); };

  return (
    <>
      <PageHeader title="Users" description="Accounts that can sign in. Deactivating a user ends their sessions immediately."
        actions={<Button onClick={() => setDialog({ kind: "add" })}><UserPlus aria-hidden />Add user</Button>} />
      {notice && <Alert variant="success" className="mb-3" role="status">{notice}</Alert>}
      {error ? <ErrorPanel message={error} onRetry={reload} /> : loading && !data ? <Card className="space-y-2 p-4">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-9 w-full" />)}</Card> : (
        <Card className="overflow-x-auto">
          <table className="w-full min-w-[44rem] text-sm" aria-label="Users">
            <thead><tr className="border-b border-border bg-muted/60 text-left text-xs text-muted-foreground">
              <th className="px-4 py-2.5 font-medium">Username</th><th className="px-3 font-medium">Name</th><th className="px-3 font-medium">Role</th>
              <th className="px-3 font-medium">Status</th><th className="px-3 font-medium">Last sign-in</th><th className="px-4 text-right font-medium">Actions</th></tr></thead>
            <tbody>{data?.map((u) => (
              <tr key={u.id} className="border-b border-border/60 last:border-0">
                <td className="px-4 py-2.5 font-medium">{u.username}{u.id === me?.id && <span className="ml-1.5 text-xs text-muted-foreground">(you)</span>}</td>
                <td className="px-3">{u.full_name || "—"}</td>
                <td className="px-3"><Badge variant={u.role === "admin" ? "default" : "muted"} className="capitalize">{u.role}</Badge></td>
                <td className="px-3"><Badge variant={u.active ? "success" : "danger"}>{u.active ? "Active" : "Deactivated"}</Badge></td>
                <td className="whitespace-nowrap px-3 text-muted-foreground">{when(u.last_login)}</td>
                <td className="px-4"><div className="flex justify-end gap-1.5">
                  <Button variant="outline" size="sm" onClick={() => setDialog({ kind: "edit", u })} aria-label={`Edit ${u.username}`}><Pencil aria-hidden />Edit</Button>
                  <Button variant="ghost" size="sm" disabled={u.id === me?.id} onClick={() => setDialog({ kind: "toggle", u })}
                    aria-label={`${u.active ? "Deactivate" : "Activate"} ${u.username}`}><Power aria-hidden />{u.active ? "Deactivate" : "Activate"}</Button>
                </div></td>
              </tr>))}</tbody>
          </table>
        </Card>
      )}
      {dialog?.kind === "add" && <AddDialog onClose={() => setDialog(null)} onDone={(n) => done(`User ${n} created.`)} />}
      {dialog?.kind === "edit" && <EditDialog u={dialog.u} self={dialog.u.id === me?.id} onClose={() => setDialog(null)} onDone={() => done(`User ${dialog.u.username} updated.`)} />}
      {dialog?.kind === "toggle" && <ToggleDialog u={dialog.u} onClose={() => setDialog(null)} onDone={() => done(`User ${dialog.u.username} ${dialog.u.active ? "deactivated" : "activated"}.`)} />}
    </>
  );
}

function AddDialog({ onClose, onDone }: { onClose: () => void; onDone: (name: string) => void }) {
  const [f, setF] = useState({ username: "", full_name: "", role: "user" as "admin" | "user", password: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try { await adminService.createUser(f); onDone(f.username); } catch (x) { setErr(msg(x)); setBusy(false); }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent>
        <DialogTitle>Add user</DialogTitle>
        <form onSubmit={submit} className="mt-3 space-y-3">
          {err && <Alert variant="error">{err}</Alert>}
          <div className="space-y-1.5"><Label htmlFor="nu-username">Username</Label><Input id="nu-username" autoComplete="off" value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} required /></div>
          <div className="space-y-1.5"><Label htmlFor="nu-name">Full name</Label><Input id="nu-name" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></div>
          <div className="space-y-1.5"><Label htmlFor="nu-role">Role</Label>
            <NativeSelect id="nu-role" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value as "admin" | "user" })}><option value="user">User</option><option value="admin">Administrator</option></NativeSelect></div>
          <div className="space-y-1.5"><Label htmlFor="nu-pw">Initial password</Label><PasswordInput id="nu-pw" autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} required /><p className="text-xs text-muted-foreground">{HINT}</p></div>
          <div className="flex justify-end gap-2 pt-1"><DialogClose asChild><Button type="button" variant="outline" disabled={busy}>Cancel</Button></DialogClose>
            <Button type="submit" loading={busy} disabled={!f.username.trim() || !f.password}>Create user</Button></div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function EditDialog({ u, self, onClose, onDone }: { u: AdminUser; self: boolean; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState(u.full_name);
  const [role, setRole] = useState(u.role);
  const [pw, setPw] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    const patch: UserPatch = { full_name: name, role };
    if (pw) patch.password = pw;
    try { await adminService.patchUser(u.id, patch); onDone(); } catch (x) { setErr(msg(x)); setBusy(false); }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent>
        <DialogTitle>Edit {u.username}</DialogTitle>
        <form onSubmit={submit} className="mt-3 space-y-3">
          {err && <Alert variant="error">{err}</Alert>}
          <div className="space-y-1.5"><Label htmlFor="eu-name">Full name</Label><Input id="eu-name" value={name} onChange={(e) => setName(e.target.value)} /></div>
          <div className="space-y-1.5"><Label htmlFor="eu-role">Role</Label>
            <NativeSelect id="eu-role" value={role} disabled={self} onChange={(e) => setRole(e.target.value as "admin" | "user")}><option value="user">User</option><option value="admin">Administrator</option></NativeSelect>
            {self && <p className="text-xs text-muted-foreground">You cannot change your own role.</p>}</div>
          <div className="space-y-1.5"><Label htmlFor="eu-pw" className="flex items-center gap-1.5"><KeyRound className="size-3.5" aria-hidden />Reset password (optional)</Label>
            <PasswordInput id="eu-pw" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /><p className="text-xs text-muted-foreground">Leave blank to keep the current password. Resetting signs the user out everywhere. {HINT}</p></div>
          <div className="flex justify-end gap-2 pt-1"><DialogClose asChild><Button type="button" variant="outline" disabled={busy}>Cancel</Button></DialogClose><Button type="submit" loading={busy}>Save changes</Button></div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ToggleDialog({ u, onClose, onDone }: { u: AdminUser; onClose: () => void; onDone: () => void }) {
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function go() {
    setBusy(true); setErr(null);
    try { await adminService.patchUser(u.id, { active: !u.active }); onDone(); } catch (x) { setErr(msg(x)); setBusy(false); }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent>
        <DialogTitle>{u.active ? "Deactivate" : "Activate"} {u.username}?</DialogTitle>
        <DialogDescription>{u.active ? "They will be signed out immediately and cannot sign in again until reactivated. Their invoices are kept." : "They will be able to sign in again."}</DialogDescription>
        {err && <Alert variant="error" className="mt-3">{err}</Alert>}
        <div className="mt-5 flex justify-end gap-2"><DialogClose asChild><Button variant="outline" disabled={busy}>Cancel</Button></DialogClose>
          <Button variant={u.active ? "destructive" : "default"} loading={busy} onClick={() => void go()}>{u.active ? "Deactivate" : "Activate"}</Button></div>
      </DialogContent>
    </Dialog>
  );
}
