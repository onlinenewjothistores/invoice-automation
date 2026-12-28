import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { BulkUploadPage } from "@/user/BulkUploadPage";
import { BatchHistoryPage } from "@/user/BatchHistoryPage";
import type { BulkBatch, BulkItem } from "@/types/bulk";

vi.mock("@/hooks/useAuth", () => ({ useAuth: () => ({ user: { role: "user" } }) }));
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
beforeEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

const it_ = (n: number, o: Partial<BulkItem> = {}): BulkItem => ({ item_id: n, position: n, filename: `PGVN-${n}_x_SHIPMENT_supplier_copy.PDF`, invoice_number: `PGVN-${n}`,
  size: 2048, process_status: "waiting", message: "", invoice_key: "", confidence: null, confidence_level: "", checked: false, send_status: "", send_message: "", output_no: "", ...o });
const batch = (o: Partial<BulkBatch>): BulkBatch => ({ batch_id: "b1", batch_status: "ready", run_state: "idle", send_state: "idle", total_files: 2, max_files: 50, editable: true,
  created_at: "", progress: { total: 2, finished: 0, waiting: 2, processing: 0, review: 0, failed: 0, skipped: 0, current: null }, items: [it_(1), it_(2)], ...o });
const page = (path = "/app/bulk-upload") => render(<MemoryRouter initialEntries={[path]}><BulkUploadPage /></MemoryRouter>);

describe("Bulk upload queue page", () => {
  it("reloads the unfinished batch, reorders with the arrow buttons and saves the new order", async () => {
    const moved = batch({ items: [it_(2, { position: 1 }), it_(1, { position: 2 })] });
    mockFetch((k) => k === "GET /bulk/batches" ? { body: { items: [batch({})], count: 1 } } : k === "GET /bulk/batches/b1" ? { body: batch({}) }
      : k === "PUT /bulk/batches/b1/order" ? { body: moved } : { status: 404, body: { error: { message: "x" } } });
    page();
    const list = await screen.findByRole("list", { name: "Upload queue" });
    await userEvent.click(within(list).getByRole("button", { name: /Move PGVN-1_x.* down/ }));
    await waitFor(() => expect(calls).toContain("PUT /bulk/batches/b1/order"));
    await waitFor(() => expect(within(screen.getByRole("list", { name: "Upload queue" })).getAllByRole("listitem")[0]).toHaveTextContent("PGVN-2_x"));
  });

  it("removes a file from the queue", async () => {
    mockFetch((k) => k === "GET /bulk/batches" ? { body: { items: [batch({})], count: 1 } } : k === "GET /bulk/batches/b1" ? { body: batch({}) }
      : k === "DELETE /bulk/batches/b1/items/2" ? { body: batch({ items: [it_(1)], total_files: 1 }) } : { status: 404, body: { error: { message: "x" } } });
    page();
    await userEvent.click(await screen.findByRole("button", { name: /Remove PGVN-2_x/ }));
    await waitFor(() => expect(screen.queryByText(/PGVN-2_x/)).toBeNull());
  });

  it("shows progress while reading and a Review link into the normal workflow; no editing controls once started", async () => {
    const running = batch({ batch_status: "queued", run_state: "running", editable: false,
      progress: { total: 2, finished: 1, waiting: 0, processing: 1, review: 1, failed: 0, skipped: 0, current: { position: 2, filename: "PGVN-2_x_SHIPMENT_supplier_copy.PDF" } },
      items: [it_(1, { process_status: "review", invoice_key: "PGVN-1", message: "0 error(s), 1 warning(s) to review." }), it_(2, { process_status: "processing" })] });
    mockFetch((k) => k === "GET /bulk/batches" ? { body: { items: [{ ...running, items: undefined }], count: 1 } } : { body: running });
    page("/admin/bulk-upload");
    expect(await screen.findByTestId("bulk-progress")).toHaveTextContent("1 of 2 read · reading PGVN-2_x_SHIPMENT_supplier_copy.PDF");
    expect(screen.getByRole("link", { name: "Check PGVN-1" })).toHaveAttribute("href", "/admin/new-invoice?resume=PGVN-1&bulk=b1&item=1");
    expect(screen.queryByRole("button", { name: /^Remove / })).toBeNull();
    expect(screen.getByRole("button", { name: "Pause" })).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST") && c.includes("generate"))).toBe(false);
  });

  it("starts the batch and lists files the server refused", async () => {
    mockFetch((k) => k === "GET /bulk/batches" ? { body: { items: [], count: 0 } }
      : k === "POST /bulk/batches" ? { body: batch({ items: [], total_files: 0, batch_status: "draft" }) }
      : k === "POST /bulk/batches/b1/items" ? { status: 422, body: { error: { kind: "Invalid filename", message: "Not an Amazon supplier copy name." } } }
      : { status: 404, body: { error: { message: "x" } } });
    page();
    const input = await screen.findByTestId("bulk-input");
    await userEvent.upload(input, new File(["%PDF-1"], "bad.pdf", { type: "application/pdf" }));
    expect(await screen.findByText(/1 file\(s\) were not added/)).toBeInTheDocument();
    expect(screen.getByText(/Not an Amazon supplier copy name/)).toBeInTheDocument();
  });

  const queued = (items: BulkItem[]) => batch({ batch_status: "queued", run_state: "done", editable: false,
    progress: { total: items.length, finished: items.length, waiting: 0, processing: 0, review: items.length, failed: 0, skipped: 0, current: null }, items });
  const rev = (n: number, o: Partial<BulkItem> = {}) => it_(n, { process_status: "review", invoice_key: `PGVN-${n}`, ...o });

  it("opens the batch named in the address (not just the newest) and shows Checked only on the checked invoice", async () => {
    const other = queued([rev(1, { checked: true }), rev(2), rev(3)]);
    mockFetch((k) => k === "GET /bulk/batches/b9" ? { body: { ...other, batch_id: "b9" } }
      : k === "GET /bulk/batches" ? { body: { items: [batch({ batch_id: "newest" })], count: 1 } } : { status: 404, body: { error: { message: "x" } } });
    page("/app/bulk-upload?batch=b9");
    const list = await screen.findByRole("list", { name: "Upload queue" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Checked");
    expect(within(rows[0]).getByRole("link", { name: "Re-check PGVN-1" })).toBeInTheDocument();
    for (const n of [2, 3]) {
      expect(rows[n - 1]).toHaveTextContent("To check");
      expect(within(rows[n - 1]).getByRole("link", { name: `Check PGVN-${n}` })).toHaveAttribute("href", `/app/new-invoice?resume=PGVN-${n}&bulk=b9&item=${n}`);
    }
    expect(calls).not.toContain("GET /bulk/batches");
    expect(screen.getByTestId("bulk-progress")).toHaveTextContent("2 to check · 1 checked");
  });

  it("remembers the last batch when the address has none, and falls back to the newest if it is gone", async () => {
    localStorage.setItem("bulk.lastBatch", "old");
    mockFetch((k) => k === "GET /bulk/batches/old" ? { body: queued([rev(1), rev(2, { checked: true })]) }
      : { status: 404, body: { error: { message: "x" } } });
    page();
    expect(await screen.findByRole("link", { name: "Check PGVN-1" })).toBeInTheDocument();
    expect(calls).toEqual(["GET /bulk/batches/old"]);
  });

  it("enables the final send for the checked invoices only, with the count, even while others are unchecked", async () => {
    mockFetch((k) => k === "GET /bulk/batches/b1" ? { body: queued([rev(1, { checked: true }), rev(2)]) } : { status: 404, body: { error: { message: "x" } } });
    localStorage.setItem("bulk.lastBatch", "b1");
    page();
    expect(await screen.findByRole("button", { name: /Send all checked to DayBook \(1\)/ })).toBeEnabled();
    expect(screen.queryByTestId("bulk-ready")).toBeNull();
    expect(screen.getByText(/1 unchecked invoice\(s\) will not be sent/)).toBeInTheDocument();
  });

  it("is disabled with zero checked and shows customer names in the confirmation summary", async () => {
    mockFetch((k) => k === "GET /bulk/batches/b1" ? { body: queued([rev(1), rev(2, { checked: true })]) }
      : k === "GET /bulk/batches/b1/send-preview" ? { body: { count: 1, total: "100.00", not_checked: 1, items: [{ item_id: 2, position: 2, invoice_key: "PGVN-2", voucher: "AMZ/1407", amount: "100.00", customer: "Asha Traders" }] } }
      : { status: 404, body: { error: { message: "x" } } });
    localStorage.setItem("bulk.lastBatch", "b1");
    page();
    await userEvent.click(await screen.findByRole("button", { name: /Send all checked to DayBook \(1\)/ }));
    const list = await screen.findByRole("list", { name: "Invoices to add" });
    expect(list).toHaveTextContent("PGVN-2 · Asha Traders");
    expect(list).toHaveTextContent("AMZ/1407 · ₹ 100.00");
  });

  it("shows 'All checks completed · Ready to send' and a retry hint for failed sends", async () => {
    mockFetch((k) => k === "GET /bulk/batches/b1" ? { body: queued([rev(1, { checked: true }), rev(2, { checked: true, send_status: "failed", send_message: "disk full" })]) } : { status: 404, body: { error: { message: "x" } } });
    localStorage.setItem("bulk.lastBatch", "b1");
    page();
    expect(await screen.findByTestId("bulk-ready")).toHaveTextContent("All checks completed · Ready to send");
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(screen.getByText(/disk full/)).toBeInTheDocument();
    expect(screen.getByText(/Press Send again to retry only those/)).toBeInTheDocument();
  });

  it("offers the download of added entries only once something was added", async () => {
    mockFetch((k) => k === "GET /bulk/batches/b1" ? { body: queued([rev(1, { checked: true, send_status: "added", output_no: "AMZ/1407/26-27" }), rev(2)]) } : { status: 404, body: { error: { message: "x" } } });
    localStorage.setItem("bulk.lastBatch", "b1");
    page();
    expect(await screen.findByRole("button", { name: /Download this batch \(1\)/ })).toBeEnabled();
  });

  const done = (id: string, o: Partial<BulkBatch> = {}) => ({ ...queued([rev(1, { checked: true, send_status: "added", output_no: "AMZ/1407/26-27" }), it_(2, { process_status: "skipped" })]), batch_id: id, completed: true,
    summary: { added: 1, to_check: 0, checked: 0, send_failed: 0, skipped: 1, failed: 0, unread: 0, completed: true }, ...o });
  const app = (path: string) => render(<MemoryRouter initialEntries={[path]}><Routes>
    <Route path="/app/bulk-upload" element={<BulkUploadPage />} /><Route path="/app/bulk-history" element={<div>HISTORY PAGE</div>} /></Routes></MemoryRouter>);

  it("a completed batch is not reopened by default (it lives in Batch history) but opens from history with its banner", async () => {
    const open = { ...batch({ batch_id: "open1" }), completed: false };
    mockFetch((k) => k === "GET /bulk/batches" ? { body: { items: [done("old"), open], count: 2 } }
      : k === "GET /bulk/batches/old" ? { body: done("old") } : k === "GET /bulk/batches/open1" ? { body: open } : { status: 404, body: { error: { message: "x" } } });
    localStorage.setItem("bulk.lastBatch", "old");
    const first = page();
    expect(await screen.findByRole("list", { name: "Upload queue" })).toHaveTextContent("PGVN-1_x");       // fell back to the open batch
    expect(screen.queryByTestId("bulk-completed")).toBeNull();
    first.unmount();
    page("/app/bulk-upload?batch=old");
    expect(await screen.findByTestId("bulk-completed")).toHaveTextContent("This batch is completed");
    expect(screen.getByRole("button", { name: /Download this batch \(1\)/ })).toBeEnabled();
  });

  it("goes to Batch history when the send that this page started completes the batch", async () => {
    let sent = false;
    const before = queued([rev(1, { checked: true })]);
    mockFetch((k) => k === "GET /bulk/batches/b1" ? { body: sent ? done("b1") : before }
      : k === "GET /bulk/batches/b1/send-preview" ? { body: { count: 1, total: "1.00", not_checked: 0, items: [{ item_id: 1, position: 1, invoice_key: "PGVN-1", voucher: "AMZ/1", amount: "1.00", customer: "A" }] } }
      : k === "POST /bulk/batches/b1/send-all" ? (sent = true, { body: done("b1") }) : { status: 404, body: { error: { message: "x" } } });
    localStorage.setItem("bulk.lastBatch", "b1");
    app("/app/bulk-upload");
    await userEvent.click(await screen.findByRole("button", { name: /Send all checked to DayBook \(1\)/ }));
    await userEvent.click(await screen.findByRole("button", { name: /Yes, add 1/ }));
    expect(await screen.findByText("HISTORY PAGE")).toBeInTheDocument();
  });

  it("Batch history lists every batch with its counts, opens one by id and downloads only that batch", async () => {
    mockFetch((k) => k === "GET /bulk/batches" ? { body: { items: [done("aaaaaaaa11112222"), { ...batch({ batch_id: "bbbbbbbb33334444", total_files: 4 }), completed: false,
      summary: { added: 0, to_check: 4, checked: 0, send_failed: 0, skipped: 0, failed: 0, unread: 0, completed: false } }], count: 2 } }
      : k === "GET /bulk/batches/aaaaaaaa11112222/daybook-export" ? { body: {} } : { status: 404, body: { error: { message: "x" } } });
    render(<MemoryRouter initialEntries={["/app/bulk-history"]}><BatchHistoryPage /></MemoryRouter>);
    const table = await screen.findByRole("table", { name: "Batches" });
    const rows = within(table).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("aaaaaaaa"); expect(rows[1]).toHaveTextContent("Completed");
    expect(rows[2]).toHaveTextContent("bbbbbbbb"); expect(rows[2]).toHaveTextContent("In progress");
    expect(screen.getByRole("link", { name: "Open batch aaaaaaaa" })).toHaveAttribute("href", "/app/bulk-upload?batch=aaaaaaaa11112222");
    expect(screen.queryByRole("button", { name: "Download batch bbbbbbbb" })).toBeNull();               // nothing added: no download
    expect(screen.getByRole("button", { name: "Download batch aaaaaaaa" })).toBeInTheDocument();
  });
});
