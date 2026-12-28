import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OcrSettings } from "@/admin/settings/OcrSettings";
import { ConfirmStep, type Acks } from "@/user/workflow/ConfirmStep";
import { OcrChecklist, ocrMustCheck } from "@/user/workflow/OcrReview";
import { ExtractStep, UploadStep } from "@/user/workflow/UploadStep";
import type { EditState } from "@/user/workflow/form";
import type { OcrInfo, OcrSettingsView, PrecheckResult, UploadResult, ValidationView } from "@/types/invoice";

beforeEach(() => vi.unstubAllGlobals());

const ocr: OcrInfo = {
  used: true, pages: [1], total_pages: 1, seconds: 8.4, mean_confidence: 91.2, min_confidence: 80, words: 300, low_confidence_words: 4,
  currency_marks_removed: 6, per_page: [{ page: 1, seconds: 8.4, words: 300, mean_confidence: 91.2, low_confidence_words: 4, skew_degrees: 0 }],
  fields: [
    { field: "invoice_number", label: "Amazon invoice number", value: "PGVN-990", financial: false, uncertain: false, reasons: [], confidence: null },
    { field: "source_grand_total", label: "Invoice grand total", value: "3686.00", financial: true, uncertain: false, reasons: [], confidence: null },
    { field: "items[1].net_amount", label: "Line 1 net amount", value: "3123.73", financial: true, uncertain: true, reasons: ["low OCR confidence (45%)"], confidence: 45 },
    { field: "billing.pincode", label: "PIN code", value: "", financial: false, uncertain: true, reasons: ["not read"], confidence: null },
  ],
};

describe("OCR check list", () => {
  it("lists every financial and uncertain value with the reason, and counts the ticks", async () => {
    function H() {
      const [s, setS] = useState(new Set<string>());
      return <OcrChecklist ocr={ocr} checked={s} onToggle={(f, on) => setS((p) => { const n = new Set(p); if (on) n.add(f); else n.delete(f); return n; })} />;
    }
    render(<H />);
    expect(ocrMustCheck(ocr)).toEqual(["source_grand_total", "items[1].net_amount", "billing.pincode"]);   // invoice number: certain, not financial
    expect(screen.getByText("0 of 3 checked")).toBeInTheDocument();
    expect(screen.getByText("low OCR confidence (45%)")).toBeInTheDocument();
    expect(screen.getByText("— not read —")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText("Checked Line 1 net amount"));
    expect(screen.getByText("1 of 3 checked")).toBeInTheDocument();
  });
});

const up = { invoice: { invoice_number: "PGVN-990" }, ocr } as unknown as UploadResult;
const edit = { invoice_number: "PGVN-990", order_number: "O-1", meta: { invoice_date: "2026-12-15" }, billing: { name: "C", lines: "A", city: "B", state: "K", pincode: "560067" },
  place_of_supply: "K", items: [] } as unknown as EditState;
const view: ValidationView = { issues: [], errors: 0, warnings: 0, line_checks: [], changes: [], previously_issued: null, invoice_no: "AMZ/1407/26-27",
  totals: null, daybook_entry: null, ocr };

function ConfirmHarness({ checked }: { checked: Set<string> }) {
  const [acks, setAcks] = useState<Acks>({ reviewed: false, warnings: false, regenerate: false });
  const [ok, setOk] = useState(false);
  return <ConfirmStep up={up} e={edit} v={view} busy={false} acks={acks} setAcks={setAcks} confirming={false} error={null} onBack={() => undefined}
    onConfirm={() => undefined} ocrChecked={checked} ocrVerified={ok} setOcrVerified={setOk} />;
}

describe("Confirm step with an OCR invoice", () => {
  it("cannot be confirmed until every highlighted value is ticked AND the comparison is confirmed", async () => {
    const { unmount } = render(<ConfirmHarness checked={new Set(["source_grand_total"])} />);
    await userEvent.click(screen.getByLabelText(/I have reviewed the invoice data/));
    expect(screen.getByText(/2 highlighted value\(s\) are not ticked/)).toBeInTheDocument();
    expect(screen.getByLabelText(/I compared all amounts/)).toBeDisabled();
    expect(screen.getByRole("button", { name: "Confirm invoice data" })).toBeDisabled();
    unmount();

    render(<ConfirmHarness checked={new Set(ocrMustCheck(ocr))} />);
    await userEvent.click(screen.getByLabelText(/I have reviewed the invoice data/));
    expect(screen.getByRole("button", { name: "Confirm invoice data" })).toBeDisabled();   // master tick still missing
    await userEvent.click(screen.getByLabelText(/I compared all amounts/));
    expect(screen.getByRole("button", { name: "Confirm invoice data" })).toBeEnabled();
  });
});

describe("Upload and extraction with OCR", () => {
  const pre = (o: PrecheckResult["ocr"]): PrecheckResult => ({ name: "PGVN-990_1_SHIPMENT_supplier_copy.pdf", size: 1000, pages: 1, has_text_layer: false,
    warnings: [], filename_info: { invoice_number: "PGVN-990", reference: "1", status: "SHIPMENT", document_type: "supplier_copy" }, ocr: o });
  const file = new File(["x"], "PGVN-990_1_SHIPMENT_supplier_copy.pdf", { type: "application/pdf" });

  it("tells the user when OCR is off, and when it will be used", () => {
    const { unmount } = render(<UploadStep file={file} pre={{ loading: false, error: null, result: pre({ needed: true, pages: [1], enabled: false, available: true, estimated_seconds: 10 }) }}
      onFile={() => undefined} onClear={() => undefined} onExtract={() => undefined} />);
    expect(screen.getByText("Scanned PDF – OCR is off")).toBeInTheDocument();
    unmount();
    render(<UploadStep file={file} pre={{ loading: false, error: null, result: pre({ needed: true, pages: [1], enabled: true, available: true, estimated_seconds: 10 }) }}
      onFile={() => undefined} onClear={() => undefined} onExtract={() => undefined} />);
    expect(screen.getByText("Scanned PDF – OCR will be used")).toBeInTheDocument();
  });

  it("shows OCR progress page by page", () => {
    render(<ExtractStep running error={null} fileName="x.pdf" onRetry={() => undefined} onBack={() => undefined}
      job={{ job_id: "j", state: "running", done: 1, total: 2, pages: [1, 2], elapsed_seconds: 9.5, result: null, error: null }} />);
    expect(screen.getByText("OCR: reading scanned page 2 of 2…")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "OCR progress" })).toHaveAttribute("aria-valuenow", "50");
  });
});

describe("Admin OCR switch", () => {
  const settings = (o: Partial<OcrSettingsView> = {}): OcrSettingsView => ({ enabled: false, available: true, version: "5.5.0", language: "eng", dpi: 300,
    min_confidence: 80, error: "", source: "default (off)", updated_at: null, updated_by: null, ...o });

  it("is off by default and needs the password to turn on", async () => {
    const sent: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === "PUT") {
        const body = JSON.parse(String(init.body));
        sent.push(body);
        return new Response(JSON.stringify(settings({ enabled: body.enabled, source: "admin setting", updated_by: "admin" })), { status: 200, headers: { "content-type": "application/json" } });
      }
      return new Response(JSON.stringify(settings()), { status: 200, headers: { "content-type": "application/json" } });
    }));
    render(<OcrSettings />);
    const sw = await screen.findByRole("switch", { name: "OCR for scanned PDFs" });
    expect(sw).toHaveAttribute("aria-checked", "false");
    expect(screen.getByText("OCR is off")).toBeInTheDocument();
    await userEvent.click(sw);
    const turnOn = await screen.findByRole("button", { name: "Turn on OCR" });
    expect(turnOn).toBeDisabled();                                  // password first
    await userEvent.type(screen.getByLabelText("Your password"), "Secret-Pass1");
    await userEvent.click(turnOn);
    expect(await screen.findByText("OCR is on")).toBeInTheDocument();
    expect(sent).toEqual([{ enabled: true, password: "Secret-Pass1" }]);
  });

  it("cannot be turned on when the OCR engine is missing", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(settings({ available: false, version: null, error: "Tesseract OCR is not installed." })),
      { status: 200, headers: { "content-type": "application/json" } })));
    render(<OcrSettings />);
    expect(await screen.findByRole("switch", { name: "OCR for scanned PDFs" })).toBeDisabled();
    expect(screen.getByText("Tesseract OCR is not installed.")).toBeInTheDocument();
  });
});
