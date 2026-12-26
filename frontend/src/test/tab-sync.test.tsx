import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "@/App";
import { AuthProvider } from "@/hooks/useAuth";

const admin = { id: 1, username: "boss", full_name: "Boss Admin", role: "admin", active: true };
const alice = { id: 2, username: "alice", full_name: "Alice User", role: "user", active: true };
let who: typeof admin | null = admin;

const stats = { invoices: 0, by_status: {}, generated_amount: "0.00", unassigned_historical: 0, users: { total: 2, active: 2 },
  daybook: { exists: true, entries: 0, total: "0.00", next_voucher: "AMZ/1407", last_backup: null, error: "" } };
const dash = { stats: { total: 0, "Pending review": 0, Generated: 0, "Partially completed": 0, Failed: 0, generated_amount: "0.00" }, recent: [] };

function mock() {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const path = String(url).replace(/^\/api/, "");
    const body = path === "/auth/me" ? (who ? { user: who } : { error: { message: "Not signed in." } })
      : path === "/admin/stats" ? stats : path === "/dashboard" ? dash : { error: { message: "not mocked" } };
    const status = path === "/auth/me" && !who ? 401 : 200;
    return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  }));
}
const otherTabChanged = () => act(() => { window.dispatchEvent(new StorageEvent("storage", { key: "aia-auth-changed", newValue: String(Math.random()) })); });

beforeEach(() => { vi.unstubAllGlobals(); who = admin; mock(); });

describe("one browser, several tabs", () => {
  it("sign-out then sign-in as a user on another tab is reported as an account change", async () => {
    render(<MemoryRouter initialEntries={["/admin"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
    expect(await screen.findByText("Business overview")).toBeInTheDocument();
    who = null;
    await otherTabChanged();
    expect(await screen.findByText("You were signed out on another tab of this browser.")).toBeInTheDocument();
    who = alice;
    await otherTabChanged();
    expect(await screen.findByText(/Alice User signed in on another tab/)).toBeInTheDocument();
    expect(await screen.findByText(/Welcome, Alice User/)).toBeInTheDocument();
  });

  it("an admin tab switches to the user's workspace when a user signs in on another tab", async () => {
    render(<MemoryRouter initialEntries={["/admin"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
    expect(await screen.findByText("Business overview")).toBeInTheDocument();
    who = alice;                                          // another tab: signed out admin, signed in alice
    await otherTabChanged();
    expect(await screen.findByText(/Alice User signed in on another tab/)).toBeInTheDocument();
    expect(screen.queryByText("Business overview")).toBeNull();
    expect(screen.getByRole("navigation")).not.toHaveTextContent("Users");   // no admin menu any more
  });

  it("a tab goes to the sign-in page when another tab signs out", async () => {
    render(<MemoryRouter initialEntries={["/admin"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
    expect(await screen.findByText("Business overview")).toBeInTheDocument();
    who = null;
    await otherTabChanged();
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByText("You were signed out on another tab of this browser.")).toBeInTheDocument();
  });
});
