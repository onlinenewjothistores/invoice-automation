import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { PageHeader } from "@/components/PageHeader";
import { ApiError } from "@/lib/api";
import { bulkService } from "@/services/bulk";
import { invoiceService, isUploadJob } from "@/services/invoices";
import type { FinalizeResult, PrecheckResult, UploadJob, UploadResult, ValidationView } from "@/types/invoice";
import { ConfirmStep, type Acks } from "./ConfirmStep";
import { initialEdit, toPayload, type EditState } from "./form";
import { GenerateStep } from "./GenerateStep";
import { ReviewStep } from "./ReviewStep";
import { Stepper } from "./Stepper";
import { ocrMustCheck } from "./OcrReview";
import { ExtractStep, UploadStep, type PrecheckState } from "./UploadStep";

type Err = { kind: string; message: string };
const toErr = (e: unknown): Err =>
  e instanceof ApiError ? { kind: e.kind || "Error", message: e.message } : { kind: "Error", message: "Something went wrong." };
const NO_ACKS: Acks = { reviewed: false, warnings: false, regenerate: false };

/** Guided workflow: upload -> extract -> review -> confirm -> generate. Every rule and calculation runs on the server. */
export function NewInvoicePage() {
  const [step, setStep] = useState(1);
  const [file, setFile] = useState<File | null>(null);
  const [pre, setPre] = useState<PrecheckState>({ loading: false, result: null, error: null });
  const [extracting, setExtracting] = useState(false);
  const [extractErr, setExtractErr] = useState<Err | null>(null);
  const [job, setJob] = useState<UploadJob | null>(null);          // OCR of a scanned PDF (background)
  const [ocrChecked, setOcrChecked] = useState<Set<string>>(new Set());
  const [ocrVerified, setOcrVerified] = useState(false);
  const [up, setUp] = useState<UploadResult | null>(null);
  const [edit, setEditState] = useState<EditState | null>(null);
  const [val, setVal] = useState<ValidationView | null>(null);
  const [valBusy, setValBusy] = useState(false);
  const [valError, setValError] = useState<string | null>(null);
  const [acks, setAcks] = useState<Acks>(NO_ACKS);
  const [confirming, setConfirming] = useState(false);
  const [confirmErr, setConfirmErr] = useState<string | null>(null);
  const [confirmedSig, setConfirmedSig] = useState<string | null>(null);
  const [result, setResult] = useState<FinalizeResult | null>(null);
  const seq = useRef(0);
  const confirmingRef = useRef(false);

  const payload = useMemo(() => (edit ? toPayload(edit) : null), [edit]);
  const sig = useMemo(() => (payload ? JSON.stringify(payload) : ""), [payload]);
  const confirmed = confirmedSig !== null && confirmedSig === sig;

  // keep the server's validation in step with the form (debounced); the server does all the checking
  useEffect(() => {
    if (!up || !payload || step < 3 || step > 4) return;
    const id = ++seq.current;
    setValBusy(true);
    const t = setTimeout(() => {
      invoiceService.validate(up.draft_id, payload)
        .then((r) => { if (id === seq.current) { setVal(r); setValError(null); } })
        .catch((e: unknown) => { if (id === seq.current) setValError(toErr(e).message); })
        .finally(() => { if (id === seq.current) setValBusy(false); });
    }, 450);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [up, sig, step]);

  const reset = useCallback(() => {
    if (up) void invoiceService.discard(up.draft_id).catch(() => undefined);
    seq.current++;
    setStep(1); setFile(null); setPre({ loading: false, result: null, error: null }); setExtracting(false); setExtractErr(null);
    setUp(null); setEditState(null); setVal(null); setValError(null); setAcks(NO_ACKS); setConfirmErr(null); setConfirmedSig(null); setResult(null);
    setJob(null); setOcrChecked(new Set()); setOcrVerified(false); setResuming(null);
  }, [up]);

  async function choose(f: File) {
    if (up) reset();
    setFile(f);
    setPre({ loading: true, result: null, error: null });
    try {
      const r: PrecheckResult = await invoiceService.precheck(f);
      setPre({ loading: false, result: r, error: null });
    } catch (e) {
      setPre({ loading: false, result: null, error: toErr(e) });
    }
  }

  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const base = useLocation().pathname.startsWith("/admin") ? "/admin" : "/app";
  const [bulkCtx, setBulkCtx] = useState<{ batch: string; item: number } | null>(null);   // opened from the bulk queue
  const resumeKey = params.get("resume");
  const [resuming, setResuming] = useState<string | null>(null);      // 'Pending review' invoice being continued

  // opened from a "Continue" link: re-read the saved original PDF (no re-upload) and go to the review step
  useEffect(() => {
    if (!resumeKey) return;
    const b = params.get("bulk"), it = Number(params.get("item"));
    // a bulk Check keeps ?bulk&item in the address so a refresh still knows which batch/invoice this review belongs to
    if (!(b && it)) setParams({}, { replace: true });
    reset();
    setBulkCtx(b && it ? { batch: b, item: it } : null);
    setResuming(resumeKey);
    void extract(resumeKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resumeKey]);

  async function extract(fromKey?: string) {
    if ((!file && !fromKey) || extracting) return;
    setStep(2); setExtracting(true); setExtractErr(null);
    setJob(null);
    try {
      let r = fromKey ? await invoiceService.resume(fromKey) : await invoiceService.upload(file!);
      if (isUploadJob(r)) {                          // scanned PDF: OCR runs on the server, follow its progress
        let j: UploadJob = r;
        setJob(j);
        const mine = seq.current;
        while (j.state === "queued" || j.state === "running") {
          await new Promise((res) => setTimeout(res, 700));
          if (mine !== seq.current) return;          // the user started over
          j = await invoiceService.uploadJob(j.job_id);
          setJob(j);
        }
        if (j.state === "failed" || !j.result) { setExtractErr(j.error ?? { kind: "OCR failed", message: "The scanned PDF could not be read." }); return; }
        r = j.result;
      }
      setUp(r); setEditState(initialEdit(r)); setVal(null); setAcks(NO_ACKS); setConfirmedSig(null); setResult(null);
      setOcrChecked(new Set()); setOcrVerified(false);
      setStep(3);
    } catch (e) {
      setExtractErr(toErr(e));
    } finally {
      setExtracting(false);
    }
  }

  async function confirm() {
    if (!up || !payload || confirmingRef.current) return;       // a double-click must not run a second Confirm
    confirmingRef.current = true;
    setConfirming(true); setConfirmErr(null);
    try {
      await invoiceService.confirm(up.draft_id, { ...payload, reviewed: acks.reviewed, accept_warnings: acks.warnings, regenerate: acks.regenerate,
        ...(up.ocr ? { ocr_verified: ocrVerified, ocr_checked_fields: ocrMustCheck(up.ocr).filter((f) => ocrChecked.has(f)) } : {}) });
      if (bulkCtx) {                                 // bulk: mark it "checked" and go back to the SAME batch (nothing is generated)
        await bulkService.markChecked(bulkCtx.batch, bulkCtx.item, up.draft_id);
        navigate(`${base}/bulk-upload?batch=${encodeURIComponent(bulkCtx.batch)}`);
        return;
      }
      setConfirmedSig(sig);
      setStep(5);
    } catch (e) {
      setConfirmErr(toErr(e).message);
    } finally {
      confirmingRef.current = false;
      setConfirming(false);
    }
  }

  const toggleOcr = (field: string, on: boolean) => setOcrChecked((prev) => {
    const next = new Set(prev);
    if (on) next.add(field); else next.delete(field);
    return next;
  });

  const done = new Set<number>();
  if (pre.result) done.add(1);
  if (up) done.add(2);
  if (up && step > 3) done.add(3);
  if (confirmed && step > 4) done.add(4);
  if (result?.status === "completed") done.add(5);
  const go = (n: number) => { if ((!result || result.status !== "completed") && !(bulkCtx && n > 4)) setStep(n); };   // bulk Check never reaches Generate

  return (
    <>
      <PageHeader title={bulkCtx ? "Check invoice" : "New invoice"} description={bulkCtx ? "Compare with the original PDF and confirm. The invoice is added to the DayBook later, when you press Send all checked." : "Upload one Amazon supplier-copy invoice, review it, then generate the GST invoice."} />
      <Stepper current={step} done={done} onGo={up ? go : undefined} />
      {step === 1 && <UploadStep file={file} pre={pre} onFile={(f) => void choose(f)} onClear={reset} onExtract={() => void extract()} />}
      {resuming && step >= 2 && step < 5 && <p className="mb-3 text-sm text-muted-foreground" data-testid="resume-note">Continuing <b>{resuming}</b> from its saved original PDF.</p>}
      {step === 2 && <ExtractStep running={extracting} error={extractErr} fileName={file?.name ?? resuming ?? ""} job={job}
        onRetry={() => void extract(file ? undefined : resuming ?? undefined)} onBack={() => { setStep(1); setExtractErr(null); setResuming(null); }} />}
      {step === 3 && up && edit && <ReviewStep up={up} e={edit} setE={(fn) => setEditState((p) => (p ? fn(p) : p))} v={val} busy={valBusy} valError={valError} onNext={() => setStep(4)} onCancel={reset}
        ocrChecked={ocrChecked} onOcrToggle={toggleOcr} />}
      {step === 4 && up && edit && <ConfirmStep up={up} e={edit} v={val} busy={valBusy} acks={acks} setAcks={setAcks} confirming={confirming} error={confirmErr} onBack={() => setStep(3)} onCancel={reset} onConfirm={() => void confirm()}
        ocrChecked={ocrChecked} ocrVerified={ocrVerified} setOcrVerified={setOcrVerified} />}
      {step === 5 && up && edit && confirmed && <GenerateStep draftId={up.draft_id} amazonNo={edit.invoice_number} v={val} result={result} setResult={setResult} onNew={reset} onBack={() => setStep(4)} />}
    </>
  );
}
