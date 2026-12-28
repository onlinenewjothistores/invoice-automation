import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MyInvoicesPage } from "@/user/MyInvoicesPage";
import { CancelButton } from "@/user/workflow/CancelButton";
import { ConfirmStep, type Acks } from "@/user/workflow/ConfirmStep";
import { GenerateStep } from "@/user/workflow/GenerateStep";
import { UploadStep } from "@/user/workflow/UploadStep";
import type { EditState } from "@/user/workflow/form";
import type { FinalizeResult, HistoryItem, UploadResult, ValidationView } from "@/types/invoice";

const calls: string[] = [];
function mockFetch(handler: (key: string, init?: RequestInit) => { status?: number; body: unknown } | Promise<{ status?: number; body: unknown }>) {
  calls.length = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${String(url).replace(/^\/api/, "")}`;
    calls.push(key);
    const r = await handler(key, init);
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { "content-type": "application/json" } });
  }));
}
beforeEach(() => vi.unstubAllGlobals());

const item = (o: Partial<HistoryItem>): HistoryItem => ({ key: "PGVN-990", amazon_invoice_no: "PGVN-990", status: "Generated", customer: "Test Customer", invoice_date: "2026-12-15",
  amount: "3,686.00", output_invoice_no: "AMZ/1407/26-27", has_pdf: true, excel_saved: true, updated_at: "", failure: "", ...o });

describe("My invoices", () => {
  it("lists the server's rows, offers PDF download, and passes search/filter to the API", async () => {
    mockFetch((key) => {
      if (key.startsWith("GET /invoices")) {
        const q = new URL("http://x" + key.split(" ")[1]).searchParams;
        const all = [item({}), item({ key: "PGVN-982", amazon_invoice_no: "PGVN-982", customer: "Other", status: "Failed", has_pdf: false })];
        const items = all.filter((r) => (!q.get("q") || r.amazon_invoice_no.includes(q.get("q")!)) && (!q.get("status") || r.status === q.get("status")));
        return { body: { items, count: items.length } };
      }
      return { status: 404, body: { error: { message: "x" } } };
    });
    render(<MemoryRouter><MyInvoicesPage /></MemoryRouter>);
    const table = await screen.findByRole("table", { name: "My invoices" });
    expect(table).toHaveTextContent("PGVN-990");
    expect(table).toHaveTextContent("15 Dec 2026");
    expect(screen.getAllByRole("link", { name: "Download PDF PGVN-990" })[0]).toHaveAttribute("href", "/api/invoices/PGVN-990/pdf");
    expect(screen.queryByRole("link", { name: "Download PDF PGVN-982" })).toBeNull();      // failed invoice has no PDF

    await userEvent.type(screen.getByLabelText("Search invoices"), "982");
    await waitFor(() => expect(screen.getByRole("table", { name: "My invoices" })).not.toHaveTextContent("PGVN-990"));
    expect(calls.some((c) => c.includes("q=982"))).toBe(true);
    await userEvent.clear(screen.getByLabelText("Search invoices"));
    await userEvent.selectOptions(screen.getByLabelText("Filter by status"), "Generated");
    await waitFor(() => expect(calls.some((c) => c.includes("status=Generated"))).toBe(true));
  });

  it("shows an empty state and an API error with retry", async () => {
    mockFetch(() => ({ body: { items: [], count: 0 } }));
    const { unmount } = render(<MemoryRouter><MyInvoicesPage /></MemoryRouter>);
    expect(await screen.findByText("You have not processed any invoices yet.")).toBeInTheDocument();
    unmount();
    mockFetch(() => ({ status: 500, body: { error: { message: "Server error" } } }));
    render(<MemoryRouter><MyInvoicesPage /></MemoryRouter>);
    expect(await screen.findByText("Could not load this data")).toBeInTheDocument();
  });
});

describe("Upload step", () => {
  it("shows the rejection reason and keeps Extract disabled", () => {
    const f = new File(["x"], "PGVN-994_1_CANCEL_supplier_copy.pdf", { type: "application/pdf" });
    render(<UploadStep file={f} pre={{ loading: false, result: null, error: { kind: "Unsupported invoice", message: "CANCEL invoices are not supported." } }}
      onFile={() => undefined} onClear={() => undefined} onExtract={() => undefined} />);
    expect(screen.getByRole("alert")).toHaveTextContent("CANCEL invoices are not supported.");
    expect(screen.getByRole("button", { name: "Extract invoice data" })).toBeDisabled();
  });
});

const up = { invoice: { invoice_number: "PGVN-990" } } as unknown as UploadResult;
const edit = { invoice_number: "PGVN-990", order_number: "O-1", meta: { invoice_date: "2026-12-15" }, billing: { name: "C", lines: "A", city: "B", state: "K", pincode: "560067" },
  place_of_supply: "K", items: [{ include: true, description: "PC LUGGAGE 1PC X", hsn: "4202", quantity: "1", unit: "PCS", net_amount: "100", total_amount: "118", igst_rate: "18", igst_amount: "18" }] } as unknown as EditState;
const view = (o: Partial<ValidationView> = {}): ValidationView => ({ issues: [], errors: 0, warnings: 0, line_checks: [], changes: [], previously_issued: null,
  invoice_no: "AMZ/1407/26-27", totals: { taxable: "100.00", tax: "18.00", grand: "118.00", tax_by_type: { IGST: "18.00" }, tax_mode: "IGST", amount_words: "One Hundred Eighteen Rupees Only" },
  daybook_entry: { date: "15-Dec-26", particulars: "PGVN-990-C", vch_type: "AMAZON SALES", vch_no: "AMZ/1407/26-27", debit: "118.00", credit: "", already_in_daybook: false }, ...o });

function ConfirmHarness({ v, onConfirm }: { v: ValidationView; onConfirm: () => void }) {
  const [acks, setAcks] = useState<Acks>({ reviewed: false, warnings: false, regenerate: false });
  return <ConfirmStep up={up} e={edit} v={v} busy={false} acks={acks} setAcks={setAcks} confirming={false} error={null} onBack={() => undefined} onConfirm={onConfirm} />;
}

describe("Confirm step", () => {
  it("shows the server's totals and requires the review acknowledgement", async () => {
    const onConfirm = vi.fn();
    render(<ConfirmHarness v={view()} onConfirm={onConfirm} />);
    expect(screen.getByTestId("preview-total")).toHaveTextContent("₹ 118.00");
    expect(screen.getByText("Description of Goods")).toBeInTheDocument();
    const btn = screen.getByRole("button", { name: "Confirm invoice data" });
    expect(btn).toBeDisabled();
    await userEvent.click(screen.getByLabelText(/I have reviewed the invoice data/));
    expect(btn).toBeEnabled();
    await userEvent.click(btn);
    expect(onConfirm).toHaveBeenCalledOnce();
  });

  it("needs the warning acknowledgement and blocks on errors", async () => {
    const w = view({ warnings: 1, issues: [{ category: "business", severity: "warning", field: "items", message: "Brand is SKYCARRY" }] });
    const { unmount } = render(<ConfirmHarness v={w} onConfirm={() => undefined} />);
    await userEvent.click(screen.getByLabelText(/I have reviewed/));
    expect(screen.getByRole("button", { name: "Confirm invoice data" })).toBeDisabled();
    expect(screen.getAllByText("Brand is SKYCARRY").length).toBeGreaterThan(0);
    await userEvent.click(screen.getByLabelText(/I accept the 1 warning/));
    expect(screen.getByRole("button", { name: "Confirm invoice data" })).toBeEnabled();
    unmount();
    render(<ConfirmHarness v={view({ errors: 1, issues: [{ category: "extraction", severity: "error", field: "x", message: "Missing order number." }] })} onConfirm={() => undefined} />);
    await userEvent.click(screen.getByLabelText(/I have reviewed/));
    expect(screen.getByRole("button", { name: "Confirm invoice data" })).toBeDisabled();
  });
});

function GenHarness() {
  const [r, setR] = useState<FinalizeResult | null>(null);
  return <GenerateStep draftId="d1" amazonNo="PGVN-990" v={view()} result={r} setResult={setR} onNew={() => undefined} onBack={() => undefined} />;
}
const fin = (o: Partial<FinalizeResult>): FinalizeResult => ({ status: "completed", invoice_no: "AMZ/1407/26-27", amazon_invoice_no: "PGVN-990", pdf_ready: true,
  pdf_name: "Sales_AMZ_1407_26-27.pdf", excel_status: "appended", excel_row: 9, error: "", message: "", ...o });

describe("Generate step", () => {
  it("calls finalize once even on a double click, and shows success only after the backend says completed", async () => {
    let release!: () => void;
    const gate = new Promise<void>((r) => { release = r; });
    mockFetch(async (key) => { if (key === "POST /drafts/d1/finalize") { await gate; return { body: fin({}) }; } return { status: 404, body: {} }; });
    render(<GenHarness />);
    await userEvent.click(screen.getByRole("button", { name: "Generate PDF and save to DayBook" }));
    const yes = await screen.findByRole("button", { name: "Yes, generate" });
    await userEvent.dblClick(yes);
    expect(screen.queryByText(/processed successfully/)).toBeNull();              // nothing shown before the server answers
    release();
    expect(await screen.findByText(/processed successfully/)).toBeInTheDocument();
    expect(calls.filter((c) => c === "POST /drafts/d1/finalize")).toHaveLength(1);
    expect(screen.getByRole("link", { name: /Download PDF/ })).toHaveAttribute("href", "/api/invoices/PGVN-990/pdf");
  });

  it("reports a partial result as a warning with retry, never as success", async () => {
    mockFetch(() => ({ body: fin({ status: "partial", excel_status: null, excel_row: null, error: "DayBook.xlsx is open in another program." }) }));
    render(<GenHarness />);
    await userEvent.click(screen.getByRole("button", { name: "Generate PDF and save to DayBook" }));
    await userEvent.click(await screen.findByRole("button", { name: "Yes, generate" }));
    expect(await screen.findByText("Partially completed")).toBeInTheDocument();
    expect(screen.queryByText(/processed successfully/)).toBeNull();
    expect(screen.getByRole("button", { name: "Retry saving to DayBook" })).toBeInTheDocument();
  });

  it("shows API errors and stays usable", async () => {
    mockFetch(() => ({ status: 409, body: { error: { message: "Confirm the invoice data first." } } }));
    render(<GenHarness />);
    await userEvent.click(screen.getByRole("button", { name: "Generate PDF and save to DayBook" }));
    await userEvent.click(await screen.findByRole("button", { name: "Yes, generate" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Confirm the invoice data first.");
    expect(screen.getByRole("button", { name: "Generate PDF and save to DayBook" })).toBeEnabled();
  });
});

describe("Cancel", () => {
  it("asks for confirmation, then calls onCancel; 'Keep working' does nothing", async () => {
    const onCancel = vi.fn();
    render(<CancelButton onCancel={onCancel} />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(await screen.findByRole("button", { name: "Keep working" }));
    expect(onCancel).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(await screen.findByRole("button", { name: "Yes, cancel invoice" }));
    expect(onCancel).toHaveBeenCalledOnce();
  });
});
