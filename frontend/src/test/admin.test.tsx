import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { InvoiceListPage } from "@/admin/InvoiceListPage";
import { LogsPage } from "@/admin/LogsPage";
import { SettingsPage } from "@/admin/SettingsPage";
import { UsersPage } from "@/admin/UsersPage";
import { AuthProvider } from "@/hooks/useAuth";
import type { AdminUser, HistoryItem } from "@/types/invoice";

type R = { status?: number; body: unknown };
const calls: { key: string; body?: unknown }[] = [];
function mockFetch(h: (key: string, body?: unknown) => R) {
  calls.length = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${String(url).replace(/^\/api/, "")}`;
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ key, body });
    const r = h(key, body);
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { "content-type": "application/json" } });
  }));
}
beforeEach(() => vi.unstubAllGlobals());
const wrap = (ui: React.ReactNode) => render(<MemoryRouter><AuthProvider>{ui}</AuthProvider></MemoryRouter>);
const ME: AdminUser = { id: 1, username: "boss", full_name: "Boss", role: "admin", active: true, created_at: "", last_login: null };
const ALICE: AdminUser = { id: 2, username: "alice", full_name: "Alice", role: "user", active: true, created_at: "", last_login: "2026-12-23T10:00:00+00:00" };

describe("Users page", () => {
  const base = (key: string, users: AdminUser[]): R | undefined => {
    if (key === "GET /auth/me") return { body: { user: ME } };
    if (key === "GET /admin/users") return { body: { items: users } };
    return undefined;
  };

  it("creates a user and refreshes the list, showing server validation errors first", async () => {
    let users = [ME, ALICE];
    mockFetch((key, body) => {
      const b = base(key, users); if (b) return b;
      if (key === "POST /admin/users") {
        const nb = body as { username: string; password: string };
        if (nb.password === "weak") return { status: 422, body: { error: { message: "Password must be at least 10 characters." } } };
        users = [...users, { ...ALICE, id: 3, username: nb.username, last_login: null }];
        return { status: 201, body: users[2] };
      }
      return { status: 404, body: { error: { message: "x" } } };
    });
    wrap(<UsersPage />);
    expect(await screen.findByText("alice")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add user" }));
    await userEvent.type(screen.getByLabelText("Username"), "carol");
    await userEvent.type(screen.getByLabelText("Initial password"), "weak");
    await userEvent.click(screen.getByRole("button", { name: "Create user" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("at least 10 characters");
    await userEvent.clear(screen.getByLabelText("Initial password"));
    await userEvent.type(screen.getByLabelText("Initial password"), "Str0ng-Passw0rd");
    await userEvent.click(screen.getByRole("button", { name: "Create user" }));
    expect(await screen.findByText("User carol created.")).toBeInTheDocument();
    expect(await screen.findByText("carol")).toBeInTheDocument();
  });

  it("asks for confirmation before deactivating, sends the change, and protects the signed-in admin", async () => {
    mockFetch((key) => {
      const b = base(key, [ME, ALICE]); if (b) return b;
      if (key === "PATCH /admin/users/2") return { body: { ...ALICE, active: false } };
      return { status: 404, body: { error: { message: "x" } } };
    });
    wrap(<UsersPage />);
    await screen.findByText("alice");
    expect(screen.getByRole("button", { name: "Deactivate boss" })).toBeDisabled();           // cannot deactivate yourself
    await userEvent.click(screen.getByRole("button", { name: "Deactivate alice" }));
    expect(calls.some((c) => c.key.startsWith("PATCH"))).toBe(false);                          // nothing sent before confirming
    const dlg = await screen.findByRole("dialog");
    await userEvent.click(within(dlg).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(calls.find((c) => c.key === "PATCH /admin/users/2")?.body).toEqual({ active: false }));
    expect(await screen.findByText("User alice deactivated.")).toBeInTheDocument();
  });

  it("shows the server's message when an edit is refused", async () => {
    mockFetch((key) => {
      const b = base(key, [ME, ALICE]); if (b) return b;
      if (key === "PATCH /admin/users/2") return { status: 409, body: { error: { message: "There must be at least one active administrator." } } };
      return { status: 404, body: { error: { message: "x" } } };
    });
    wrap(<UsersPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Edit alice" }));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("at least one active administrator");
  });
});

const inv = (o: Partial<HistoryItem>): HistoryItem => ({ key: "PGVN-990", amazon_invoice_no: "PGVN-990", status: "Generated", customer: "Cust A", invoice_date: "2026-12-15", amount: "3686.00",
  output_invoice_no: "AMZ/1407/26-27", has_pdf: true, excel_saved: true, updated_at: "", failure: "", owner: "alice", ...o });

describe("Invoice lists", () => {
  const data = [inv({}), inv({ key: "PGVN-900", amazon_invoice_no: "PGVN-900", owner: null, output_invoice_no: "AMZ/1300/26-27" }),
    inv({ key: "PGVN-5", amazon_invoice_no: "PGVN-5", status: "Failed", has_pdf: false, owner: "bob", output_invoice_no: "" })];

  it("shows every invoice with owner (unassigned for historical) and filters by owner", async () => {
    mockFetch(() => ({ body: { items: data, count: 3 } }));
    wrap(<InvoiceListPage />);
    const table = await screen.findByRole("table", { name: "All invoices" });
    expect(table).toHaveTextContent("PGVN-990"); expect(table).toHaveTextContent("PGVN-900"); expect(table).toHaveTextContent("PGVN-5");
    expect(within(table).getByText("unassigned")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Filter by owner"), "bob");
    expect(screen.getByRole("table", { name: "All invoices" })).not.toHaveTextContent("PGVN-990");
    expect(screen.getByRole("table", { name: "All invoices" })).toHaveTextContent("PGVN-5");
  });

  it("PDF history lists only invoices that have a generated PDF, with download links", async () => {
    mockFetch(() => ({ body: { items: data, count: 3 } }));
    wrap(<InvoiceListPage pdfOnly />);
    const table = await screen.findByRole("table", { name: "GST invoice PDFs" });
    expect(table).not.toHaveTextContent("PGVN-5");
    expect(screen.getByRole("link", { name: "Download PDF PGVN-990" })).toHaveAttribute("href", "/api/invoices/PGVN-990/pdf");
  });
});

describe("Settings and logs", () => {
  it("renders the company configuration read-only", async () => {
    mockFetch(() => ({ body: { app: { name: "App", version: "1" }, company: { name: "NEW JOTHI STORES LLP", gstin: "33AAUFN0883C1Z7", address: "x", address_line2: "y", state_name: "Tamil Nadu", state_code: "33", contact: "c", email: "e@x" },
      gst: { invoice_prefix: "AMZ", amount_tolerance: "0.01", hide_zero_value_charges: true, merge_charges_into_product: true, goods_description_rule: true }, limits: { max_upload_mb: 20, max_pdf_pages: 20 } } }));
    wrap(<SettingsPage />);
    expect(await screen.findByText("33AAUFN0883C1Z7")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("shows the error report and switches to the audit trail", async () => {
    mockFetch((key) => {
      if (key === "GET /admin/errors") return { body: { items: [{ key: "PGVN-7", amazon_invoice_no: "PGVN-7", filename: "f.pdf", status: "Failed", failure_stage: "Extraction", failure: "Could not read totals", updated_at: "2026-12-23T10:00:00" }] } };
      if (key.startsWith("GET /admin/audit")) return { body: { items: [{ at: "2026-12-23T10:00:00+00:00", username: "boss", action: "login", detail: "" }] } };
      return { status: 404, body: { error: { message: "x" } } };
    });
    render(<LogsPage />);
    expect(await screen.findByText("Could not read totals")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Audit trail" }));
    expect(await screen.findByRole("table", { name: "Audit trail" })).toHaveTextContent("login");
  });
});
