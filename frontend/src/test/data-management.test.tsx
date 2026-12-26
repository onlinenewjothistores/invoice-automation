import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DataManagement } from "@/admin/settings/DataManagement";
import type { DataManagementOverview } from "@/services/dataManagement";

type Handler = (init?: RequestInit) => { status?: number; body: unknown };
const calls: { key: string; body?: unknown }[] = [];

function mockApi(map: Record<string, Handler>) {
  calls.length = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${String(url).replace(/^\/api/, "").replace(/\?.*$/, "")}`;
    calls.push({ key, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const r = map[key] ? map[key](init) : { status: 404, body: { error: { message: "not mocked" } } };
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { "content-type": "application/json" } });
  }));
}

const base: DataManagementOverview = {
  settings: { enabled: false, retention_days: 30, run_time: "02:00", enabled_at: null, enabled_by: null, first_run_confirmed: false, confirmed_at: null, confirmed_by: null },
  state: "disabled", state_label: "Disabled", next_run: null, running: false, last_run: null, runs: [],
  totals: { runs: 0, files: 0, records: 0, bytes: 0 }, audit_intact: true, choices: [1, 7, 30],
  enable_phrase: "DELETE DATA", confirm_phrase: "DELETE ALL DATA",
  categories: [{ key: "uploads", label: "Uploaded Amazon supplier invoice PDFs", location: "input/invoices" }],
  preserved: ["Application source code"], timezone: "IST",
};
const preview = {
  retention_days: 30, cutoff: "2026-11-23T03:00:00+05:30", preserved: [],
  categories: [
    { key: "uploads", label: "Uploaded Amazon supplier invoice PDFs", location: "input/invoices", files: 11, records: 0, bytes: 512000, errors: [] },
    { key: "daybook", label: "DayBook records", location: "output/excel", files: 2, records: 79, bytes: 40000, errors: [] },
  ],
  totals: { files: 13, records: 79, bytes: 552000 },
};
const common = { "GET /admin/data-management/preview": () => ({ body: preview }), "GET /admin/data-management/audit": () => ({ body: { items: [], intact: true } }) };

beforeEach(() => vi.unstubAllGlobals());

describe("Data Management", () => {
  it("opens in the disabled, protected state and only reads data", async () => {
    mockApi({ ...common, "GET /admin/data-management": () => ({ body: base }) });
    render(<DataManagement />);
    expect(await screen.findByText("Disabled – all data is protected")).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Automatic data deletion" })).toHaveAttribute("aria-checked", "false");
    expect(screen.getByText("Not scheduled")).toBeInTheDocument();
    expect(calls.every((c) => c.key.startsWith("GET "))).toBe(true);
  });

  it("enabling shows a warning and preview, and needs acknowledgement plus the typed phrase", async () => {
    const enabled = { ...base, state: "awaiting_confirmation" as const, state_label: "Waiting for final confirmation",
      settings: { ...base.settings, enabled: true } };
    mockApi({ ...common, "GET /admin/data-management": () => ({ body: base }), "POST /admin/data-management/enable": () => ({ body: enabled }) });
    render(<DataManagement />);
    await userEvent.click(await screen.findByRole("switch", { name: "Automatic data deletion" }));
    const dlg = await screen.findByRole("dialog");
    expect(within(dlg).getByText(/Enable automatic deletion of ALL application data/)).toBeInTheDocument();
    expect(await within(dlg).findByText("Uploaded Amazon supplier invoice PDFs")).toBeInTheDocument();
    const btn = within(dlg).getByRole("button", { name: "Enable automatic deletion" });
    expect(btn).toBeDisabled();
    await userEvent.click(within(dlg).getByRole("checkbox"));
    await userEvent.type(within(dlg).getByLabelText(/to continue/), "delete data");
    expect(btn).toBeDisabled();
    await userEvent.clear(within(dlg).getByLabelText(/to continue/));
    await userEvent.type(within(dlg).getByLabelText(/to continue/), "DELETE DATA");
    expect(btn).toBeDisabled();                                            // password still missing
    await userEvent.type(within(dlg).getByLabelText("Your password"), "My-Pass-123");
    await userEvent.click(btn);
    expect(await screen.findByText("Waiting for final confirmation", { selector: "p" })).toBeInTheDocument();
    expect(calls.find((c) => c.key === "POST /admin/data-management/enable")?.body)
      .toEqual({ retention_days: 30, run_time: "02:00", acknowledged: true, confirm_text: "DELETE DATA", password: "My-Pass-123" });
  });

  it("requires a second confirmation before the first deletion", async () => {
    const waiting = { ...base, state: "awaiting_confirmation" as const, state_label: "Waiting for final confirmation", settings: { ...base.settings, enabled: true } };
    const active = { ...waiting, state: "active" as const, state_label: "Active", next_run: "2026-12-25T02:00+05:30",
      settings: { ...waiting.settings, first_run_confirmed: true } };
    mockApi({ ...common, "GET /admin/data-management": () => ({ body: waiting }), "POST /admin/data-management/confirm": () => ({ body: active }) });
    render(<DataManagement />);
    await userEvent.click(await screen.findByRole("button", { name: "Review and confirm first deletion" }));
    const dlg = await screen.findByRole("dialog");
    expect((await within(dlg).findAllByText("79")).length).toBeGreaterThan(0);
    await userEvent.click(within(dlg).getByRole("checkbox"));
    await userEvent.type(within(dlg).getByLabelText(/to continue/), "DELETE ALL DATA");
    await userEvent.type(within(dlg).getByLabelText("Your password"), "My-Pass-123");
    await userEvent.click(within(dlg).getByRole("button", { name: "Confirm first deletion" }));
    expect(await screen.findByText("Active – data is being deleted on schedule")).toBeInTheDocument();
  });

  it("reports a partially failed run", async () => {
    const run = { id: 1, started_at: "2026-12-24T02:00:00+05:30", finished_at: "2026-12-24T02:00:05+05:30", status: "partial" as const,
      trigger: "schedule", retention_days: 7, cutoff: "", files_deleted: 4, records_deleted: 10, bytes_recovered: 2048,
      details: { daybook: { label: "DayBook records", files: 0, records: 0, bytes: 0, errors: ["DayBook.xlsx: open in another program"] } } };
    mockApi({ ...common, "GET /admin/data-management": () => ({ body: { ...base, last_run: run, runs: [run], totals: { runs: 1, files: 4, records: 10, bytes: 2048 } } }) });
    render(<DataManagement />);
    expect(await screen.findByText("Last deletion: Partially completed")).toBeInTheDocument();
    expect(screen.getByText(/DayBook.xlsx: open in another program/)).toBeInTheDocument();
    expect(screen.getAllByText("2.0 KB").length).toBeGreaterThan(0);
  });

  it("an Admin who is not the data owner can only view (and switch OFF)", async () => {
    const waiting = { ...base, state: "awaiting_confirmation" as const, state_label: "Waiting for final confirmation",
      settings: { ...base.settings, enabled: true }, access: { owner: "boss", can_change: false, password_required: true } };
    mockApi({ ...common, "GET /admin/data-management": () => ({ body: waiting }) });
    render(<DataManagement />);
    expect(await screen.findByText(/Only the data owner \(boss\)/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Review and confirm first deletion" })).toBeDisabled();
    expect(screen.getByLabelText("Retention period")).toBeDisabled();
    expect(screen.getByRole("switch", { name: "Automatic data deletion" })).toBeEnabled();   // OFF is always allowed
  });

  it("saving the schedule asks for the password", async () => {
    mockApi({ ...common, "GET /admin/data-management": () => ({ body: base }),
      "PUT /admin/data-management/schedule": () => ({ body: { ...base, settings: { ...base.settings, retention_days: 7 } } }) });
    render(<DataManagement />);
    await userEvent.selectOptions(await screen.findByLabelText("Retention period"), "7");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const dlg = await screen.findByRole("dialog");
    await userEvent.type(within(dlg).getByLabelText("Your password"), "My-Pass-123");
    await userEvent.click(within(dlg).getByRole("button", { name: "Save schedule" }));
    expect(await screen.findByText("Schedule saved.")).toBeInTheDocument();
    expect(calls.find((c) => c.key === "PUT /admin/data-management/schedule")?.body).toEqual({ retention_days: 7, run_time: "02:00", password: "My-Pass-123" });
  });

  it("disabling asks once and explains nothing is restored", async () => {
    const active = { ...base, state: "active" as const, state_label: "Active", settings: { ...base.settings, enabled: true, first_run_confirmed: true } };
    mockApi({ ...common, "GET /admin/data-management": () => ({ body: active }), "POST /admin/data-management/disable": () => ({ body: base }) });
    render(<DataManagement />);
    await userEvent.click(await screen.findByRole("switch", { name: "Automatic data deletion" }));
    const dlg = await screen.findByRole("dialog");
    expect(within(dlg).getByText(/not restored/)).toBeInTheDocument();
    await userEvent.click(within(dlg).getByRole("button", { name: "Disable" }));
    await waitFor(() => expect(screen.getByRole("switch", { name: "Automatic data deletion" })).toHaveAttribute("aria-checked", "false"));
  });
});
