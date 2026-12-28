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
    <div className="flex h-full">
      {open && <div className="fixed inset-0 z-30 bg-black/40 lg:hidden" onClick={() => setOpen(false)} aria-hidden />}
      <aside aria-label="Main navigation"
        className={cn("fixed inset-y-0 left-0 z-40 flex w-64 flex-col bg-sidebar text-sidebar-foreground transition-transform lg:static lg:translate-x-0",
          open ? "translate-x-0" : "-translate-x-full")}>
        <div className="flex h-14 items-center gap-2.5 border-b border-white/10 px-4">
          <div className="grid size-8 place-items-center rounded-md bg-white/10"><Receipt className="size-4.5 text-white" aria-hidden /></div>
          <div className="leading-tight">
            <p className="text-sm font-semibold text-white">Invoice Automation</p>
            <p className="text-[11px] text-sidebar-foreground/70">{area}</p>
          </div>
          <Button variant="ghost" size="icon" className="ml-auto text-white hover:bg-white/10 lg:hidden" onClick={() => setOpen(false)} aria-label="Close menu"><X /></Button>
        </div>
        <nav className="flex-1 space-y-0.5 overflow-y-auto p-3">
          {nav.map(({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end}
              className={({ isActive }) => cn("flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
                isActive ? "bg-sidebar-active font-medium text-white" : "hover:bg-white/5 hover:text-white")}>
              <Icon className="size-4" aria-hidden />{label}
            </NavLink>
          ))}
        </nav>
        <p className="border-t border-white/10 px-4 py-3 text-[11px] text-sidebar-foreground/60">NEW JOTHI STORES LLP</p>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-card px-4 lg:px-6">
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu"><Menu /></Button>
          <h1 className="truncate text-base font-semibold">{current?.label ?? "Invoice Automation"}</h1>
          <div className="ml-auto">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button className="flex items-center gap-2 rounded-md px-2 py-1.5 hover:bg-muted" aria-label="Account menu">
                  <span className="grid size-7 place-items-center rounded-full bg-primary text-[11px] font-semibold text-primary-foreground">{initials}</span>
                  <span className="hidden text-left leading-tight sm:block">
                    <span className="block text-sm font-medium">{user?.full_name || user?.username}</span>
                    <span className="block text-[11px] capitalize text-muted-foreground">{user?.role}</span>
                  </span>
                  <ChevronDown className="size-4 text-muted-foreground" aria-hidden />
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
        <main className="flex-1 overflow-y-auto p-4 lg:p-6"><div className="mx-auto max-w-6xl">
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
