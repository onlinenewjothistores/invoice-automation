import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { ChevronDown, LogOut, Menu, Receipt, X, type LucideIcon } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { useAuth } from "@/hooks/useAuth";
import { cn } from "@/lib/utils";

export interface NavItem { to: string; label: string; icon: LucideIcon; end?: boolean }

export function AppShell({ nav, area }: { nav: NavItem[]; area: string }) {
  const { user, logout, notice, clearNotice } = useAuth();
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);          // close the mobile drawer after navigating

  const current = [...nav].sort((a, b) => b.to.length - a.to.length).find((n) => pathname === n.to || pathname.startsWith(n.to + "/"));
  const initials = (user?.full_name || user?.username || "?").split(/\s+/).map((s) => s[0]).slice(0, 2).join("").toUpperCase();

  return (
    <div className="flex h-full flex-col">
      {/* top bar: brand on the left, account on the right */}
      <header className="flex h-15 shrink-0 items-center gap-3 bg-topbar px-3 text-white lg:px-4">
        <Button variant="ghost" size="icon" className="hover:bg-white/10 lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu"><Menu /></Button>
        <div className="flex items-center gap-2 rounded-sm border border-transparent px-2 py-1 hover:border-white">
          <Receipt className="size-6 text-brand" aria-hidden />
          <p className="text-lg font-bold tracking-tight">Invoice Automation</p>
        </div>
        <div className="ml-auto">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button className="flex items-center gap-2 rounded-sm border border-transparent px-2 py-1 hover:border-white" aria-label="Account menu">
                <span className="grid size-7 place-items-center rounded-full bg-brand text-[11px] font-bold text-cta-foreground">{initials}</span>
                <span className="hidden text-left leading-tight sm:block">
                  <span className="block text-[11px] capitalize text-white/80">{user?.role}</span>
                  <span className="block text-sm font-bold">{user?.full_name || user?.username}</span>
                </span>
                <ChevronDown className="size-4 text-white/70" aria-hidden />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel>
                <p className="text-sm font-medium">{user?.full_name || user?.username}</p>
                <p className="text-xs text-muted-foreground">@{user?.username}</p>
                <Badge className="mt-1.5 capitalize" variant={user?.role === "admin" ? "default" : "muted"}>{user?.role}</Badge>
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => void logout()}><LogOut aria-hidden />Sign out</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </header>

      {/* second bar: current page */}
      <div className="flex h-10 shrink-0 items-center gap-3 bg-primary px-4 text-primary-foreground lg:px-6">
        <h1 className="truncate text-sm font-bold">{current?.label ?? "Invoice Automation"}</h1>
        <span className="ml-auto text-xs text-white/80">{area}</span>
      </div>

      <div className="flex min-h-0 flex-1">
        {open && <div className="fixed inset-0 z-30 bg-black/60 lg:hidden" onClick={() => setOpen(false)} aria-hidden />}
        <aside aria-label="Main navigation"
          className={cn("fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-border bg-sidebar text-sidebar-foreground transition-transform lg:static lg:w-60 lg:translate-x-0",
            open ? "translate-x-0" : "-translate-x-full")}>
          <div className="flex h-14 shrink-0 items-center justify-between bg-primary px-4 text-primary-foreground lg:hidden">
            <p className="text-base font-bold">Menu</p>
            <Button variant="ghost" size="icon" className="hover:bg-white/10" onClick={() => setOpen(false)} aria-label="Close menu"><X /></Button>
          </div>
          <nav className="flex-1 overflow-y-auto py-3">
            {nav.map(({ to, label, icon: Icon, end }) => (
              <NavLink key={to} to={to} end={end}
                className={({ isActive }) => cn("flex items-center gap-3 px-5 py-2.5 text-sm transition-colors",
                  isActive ? "bg-sidebar-active font-bold shadow-[inset_4px_0_0_var(--color-brand)]" : "hover:bg-sidebar-active")}>
                <Icon className="size-4 text-muted-foreground" aria-hidden />{label}
              </NavLink>
            ))}
          </nav>
          <p className="border-t border-border px-5 py-3 text-[11px] text-muted-foreground">NEW JOTHI STORES LLP</p>
        </aside>

        <main className="min-w-0 flex-1 overflow-y-auto p-4 lg:p-6"><div className="mx-auto max-w-6xl">
          {notice && (
            <Alert variant="warning" title="Account changed" className="mb-4">
              <p>{notice}</p>
              <Button size="sm" variant="outline" className="mt-2" onClick={clearNotice}>OK</Button>
            </Alert>
          )}
          <Outlet />
        </div></main>
      </div>
    </div>
  );
}
