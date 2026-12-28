import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "@/App";
import { AuthProvider } from "@/hooks/useAuth";
import type { Role } from "@/types/api";

type Handler = (init?: RequestInit) => { status?: number; body: unknown };
let routes: Record<string, Handler> = {};
const calls: string[] = [];

const user = (role: Role) => ({ id: 1, username: role === "admin" ? "boss" : "alice", full_name: role === "admin" ? "Boss Admin" : "Alice User", role, active: true });
const noBatches = { items: [], count: 0 };
const adminStats = { invoices: 0, by_status: {}, generated_amount: "0.00", unassigned_historical: 0, users: { total: 2, active: 2 },
  daybook: { exists: true, entries: 0, total: "0.00", next_voucher: "AMZ/1407", last_backup: null, error: "" } };

function mockApi(map: Record<string, Handler>) {
  routes = map;
  calls.length = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${String(url).replace(/^\/api/, "")}`;
    calls.push(key);
    const h = routes[key];
    const r = h ? h(init) : { status: 404, body: { error: { message: "not mocked" } } };
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { "content-type": "application/json" } });
  }));
}

const unauth: Handler = () => ({ status: 401, body: { error: { message: "Not signed in." } } });
const renderAt = (path: string) => render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);

beforeEach(() => vi.unstubAllGlobals());

describe("routing & auth", () => {
  it("sends an anonymous visitor from a protected URL to the login page", async () => {
    mockApi({ "GET /auth/me": unauth });
    renderAt("/admin/users");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(calls).not.toContain("GET /admin/users");
  });

  it("signs an admin in and shows the admin layout with admin navigation", async () => {
    mockApi({
      "GET /auth/me": unauth,
      "POST /auth/login": () => ({ body: { user: user("admin") } }),
      "GET /admin/stats": () => ({ body: adminStats }),
      "GET /bulk/batches?all=true": () => ({ body: noBatches }),
    });
    renderAt("/login");
    await userEvent.type(await screen.findByLabelText("Username"), "boss");
    await userEvent.type(screen.getByLabelText("Password"), "secret-pass");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Business overview")).toBeInTheDocument();
    const navEl = screen.getByRole("navigation");
    for (const t of ["Users", "DayBook Excel", "Settings", "Logs & errors", "Bulk upload", "Batch history"]) expect(navEl).toHaveTextContent(t);
    expect(navEl).not.toHaveTextContent("All invoices");   // bulk upload is the only way in: batches, not a flat invoice list
  });

  it("signs a normal user in to the user workspace without admin links", async () => {
    mockApi({
      "GET /auth/me": unauth,
      "POST /auth/login": () => ({ body: { user: user("user") } }),
      "GET /bulk/batches": () => ({ body: noBatches }),
    });
    renderAt("/login");
    await userEvent.type(await screen.findByLabelText("Username"), "alice");
    await userEvent.type(screen.getByLabelText("Password"), "secret-pass");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/Welcome, Alice User/)).toBeInTheDocument();
    const navEl = screen.getByRole("navigation");
    expect(navEl).toHaveTextContent("Batch history");
    expect(navEl).not.toHaveTextContent("My invoices");
    for (const t of ["Users", "DayBook Excel", "Settings", "Logs & errors"]) expect(navEl).not.toHaveTextContent(t);
  });

  it("shows the server's message for wrong credentials", async () => {
    mockApi({
      "GET /auth/me": unauth,
      "POST /auth/login": () => ({ status: 401, body: { error: { message: "Invalid username or password." } } }),
    });
    renderAt("/login");
    await userEvent.type(await screen.findByLabelText("Username"), "alice");
    await userEvent.type(screen.getByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid username or password.");
  });

  it("blocks a normal user from admin pages and an admin from user pages", async () => {
    mockApi({ "GET /auth/me": () => ({ body: { user: user("user") } }), "GET /bulk/batches": () => ({ body: noBatches }) });
    renderAt("/admin/users");
    expect(await screen.findByText("Access denied")).toBeInTheDocument();
    expect(calls.some((c) => c.includes("/admin/"))).toBe(false);

    mockApi({ "GET /auth/me": () => ({ body: { user: user("admin") } }) });
    renderAt("/app/invoices");
    expect((await screen.findAllByText("Access denied")).length).toBeGreaterThan(0);
  });

  it("returns to login with a notice when the session expires mid-use", async () => {
    mockApi({ "GET /auth/me": () => ({ body: { user: user("user") } }), "GET /bulk/batches": unauth });
    renderAt("/app");
    expect(await screen.findByText("Session ended")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("shows an error panel with retry when the API fails", async () => {
    mockApi({ "GET /auth/me": () => ({ body: { user: user("user") } }), "GET /bulk/batches": () => ({ status: 500, body: { error: { message: "Server error" } } }) });
    renderAt("/app");
    expect(await screen.findByText("Could not load this data")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("logs out through the API and returns to the login page", async () => {
    mockApi({
      "GET /auth/me": () => ({ body: { user: user("user") } }),
      "GET /bulk/batches": () => ({ body: noBatches }),
      "POST /auth/logout": () => ({ body: { ok: true } }),
    });
    renderAt("/app");
    await userEvent.click(await screen.findByRole("button", { name: "Account menu" }));
    await userEvent.click(await screen.findByText("Sign out"));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument());
    expect(calls).toContain("POST /auth/logout");
  });
});
