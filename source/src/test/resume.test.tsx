import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MyInvoicesPage } from "@/user/MyInvoicesPage";
import { InvoiceStatusBadge } from "@/components/InvoiceStatusBadge";
import { NewInvoicePage } from "@/user/workflow/NewInvoicePage";
import type { HistoryItem } from "@/types/invoice";

const calls: string[] = [];
function mockFetch(handler: (key: string) => { status?: number; body: unknown }) {
  calls.length = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${String(url).replace(/^\/api/, "")}`;
    calls.push(key);
    const r = handler(key);
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { "content-type": "application/json" } });
  }));
}
beforeEach(() => vi.unstubAllGlobals());

const item = (o: Partial<HistoryItem>): HistoryItem => ({ key: "PGVN-1005", amazon_invoice_no: "PGVN-1005", status: "Pending review", customer: "Test Customer",
  invoice_date: "2026-12-15", amount: "1,000.00", output_invoice_no: "", has_pdf: false, excel_saved: false, updated_at: "", failure: "", ...o });

describe("Continue button for 'Pending review' invoices", () => {
  it("shows Continue only when the server says the invoice can be continued", async () => {
    mockFetch(() => ({ body: { items: [item({ can_resume: true }), item({ key: "PGVN-990", amazon_invoice_no: "PGVN-990", status: "Generated", can_resume: false })], count: 2 } }));
    render(<MemoryRouter initialEntries={["/app/invoices"]}><MyInvoicesPage /></MemoryRouter>);
    await screen.findByRole("table", { name: "My invoices" });
    expect(screen.getAllByRole("link", { name: "Continue PGVN-1005" })[0]).toHaveAttribute("href", "/app/new-invoice?resume=PGVN-1005");
    expect(screen.queryByRole("link", { name: "Continue PGVN-990" })).toBeNull();

    render(<MemoryRouter initialEntries={["/admin/invoices"]}><InvoiceStatusBadge status="Pending review" resumeKey="PGVN-1005" /></MemoryRouter>);
    expect(screen.getAllByRole("link", { name: "Continue PGVN-1005" }).at(-1)).toHaveAttribute("href", "/admin/new-invoice?resume=PGVN-1005");
  });

  it("resumes from the saved PDF on the server and never uploads anything", async () => {
    mockFetch((key) => key === "POST /invoices/PGVN-1005/resume"
      ? { status: 409, body: { error: { message: "Only invoices in 'Pending review' can be continued." } } }
      : { status: 404, body: { error: { message: "x" } } });
    render(<MemoryRouter initialEntries={["/app/new-invoice?resume=PGVN-1005"]}><NewInvoicePage /></MemoryRouter>);
    await waitFor(() => expect(calls).toContain("POST /invoices/PGVN-1005/resume"));
    expect(calls.some((c) => c.includes("/invoices/upload"))).toBe(false);
    expect(await screen.findByText(/can be continued/)).toBeInTheDocument();
  });
});
