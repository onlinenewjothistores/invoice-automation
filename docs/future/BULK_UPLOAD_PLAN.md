# Future enhancement: bulk upload queue (up to 50 PDFs)

**Status (2026-12-24): IMPLEMENTED as a queue in front of the single-invoice engine.** The worker calls
`invoices.process_for_review` (the same function single upload uses); bulk has no extraction, GST, PDF, numbering or
DayBook code. Not built: staged-file cleanup, admin view of other users' batches in the UI.
*Original proposal note:* PROPOSAL ONLY – NOT APPROVED, NOT IMPLEMENTED.
Decision 2026-12-24: keep the approved single-invoice workflow (one PDF upload, individual review,
individual generation, one DayBook entry at a time). Reconsider bulk upload only after final production testing.

## Goal
Accept up to 50 Amazon supplier-copy PDFs in a reorderable queue and read them **one at a time, in the
user's order**, saving each as *Pending review*. Bulk upload must NOT mean bulk generation: every invoice is
still opened, reviewed, confirmed and generated individually (no "Generate selected", no automatic generation).
Digital PDFs use the existing pipeline; OCR stays an optional fallback for rare scanned PDFs.

## What already exists (reuse unchanged)
| Need | Existing piece |
|---|---|
| Filename / cancelled-invoice / PDF checks | `parse_and_check`, `validate_and_inspect` (same as `/invoices/precheck`) |
| Read one PDF, keep original, record *Pending review* | `process_upload` (stores original in `input/invoices/`, history keyed by invoice number) |
| Open a pending invoice for review | `POST /invoices/{key}/resume` (Continue button) |
| Ownership | `_check_owner` / `_claim` |
| GST number only at Generate, one at a time | `finalize_invoice` + `_finalize_lock` |
| Background progress pattern | OCR upload jobs (in memory only) |

Extraction, field mapping, GST, validation, PDF, DayBook and history logic stay unchanged.

## Proposed new work
- **Database (new tables only):**
  - `bulk_batches(id, user_id, created_at, state[draft/running/paused/done], counts)`
  - `bulk_items(batch_id, position, filename, size, staged_path, status, invoice_no, message, updated_at)`
- **Staging folder:** `instance/bulk/<batch>/`. Staged copies are removed only after a successful read.
  There is no automatic deletion of anything else.
- **API (`backend/api/bulk.py`):**
  - create batch
  - add one file per request (51st refused)
  - save order
  - remove file (before start only)
  - start / pause / resume
  - batch status
  - list my batches
- **Worker:** one app-wide background worker, so only one invoice is read at a time across all users.
- **Frontend "Bulk upload" page:**
  - Queue with position numbers, filename, size and check result.
  - Remove (✕) button for each file.
  - Drag-and-drop reorder plus ↑/↓ buttons (browser drag-and-drop does not work on touch screens).
  - Progress display ("12 of 50 · reading <file>").
  - Status for each file, and a Review link for each (uses the Continue feature).

## Queue order and restart recovery
- Files keep the order they were added in. Reordering saves positions, and pressing Start locks the order.
  The worker always takes the lowest `position` still `waiting`.
- Each file's result is written to the database immediately, so finished files are never lost.
- Browser refresh or close: processing is server-side, and the page reloads the unfinished batch.
- Server restart: files that were being read go back to `waiting` and the batch becomes `paused`
  (recommended: the user clicks Resume).
- Re-reading an interrupted file is safe: history has one record per invoice number, and no GST number is involved.

## Duplicates and numbering
- Same file or invoice twice in one batch: the second is skipped as "Duplicate in this batch".
- Already Generated: skipped as "Already generated as AMZ/xxxx".
- Already Pending: updated (not duplicated), with a Review link.
- Owned by another user: refused with the existing ownership message.
- Bulk upload never allocates numbers. Numbers are given only at Generate, one at a time, under the existing lock.

## Stages and tests (isolated test data only; never the real DayBook)
1. Tables, staging and batch API: 50 limit, invalid-file reasons, ownership, other users' batches invisible.
2. Worker: order respected, a failure in the middle does not stop the batch, never two at once,
   single upload still works during a batch.
3. Restart recovery and Pause/Resume: no duplicates, finished files kept, resumes at the right file.
4. Duplicate rules: same file twice, already generated, another owner, nothing written to the DayBook.
5. Frontend queue page (desktop and mobile): reorder, remove, progress, Review links, refresh recovery.
6. Full regression run, screenshots, and a check that real data is unchanged.

## Risks and required changes
1. **`invoice_history.json` write collisions.** It is read, changed and written as a whole, so concurrent
   single-upload and bulk-worker writes could lose an update. Fix: one shared lock around `process_upload`
   in the API layer (no change to `src/`).
2. **Same filename overwrites the stored original** in `input/invoices/` (existing behaviour).
   Check for duplicate filenames before processing.
3. **Upload size:** 50 × 20 MB is the worst case. Upload one file per request.
4. **Abandoned staging files:** list them for admin cleanup; no automatic deletion.
5. **Scanned PDFs in a batch:** with OCR off, they fail with the existing clear message. With OCR on, they
   are flagged OCR and still need the manual comparison with the original PDF.

## Decisions confirmed by the user (2026-12-24)
- Up to 50 PDFs per batch.
- Dynamic drag-and-drop ordering, plus ↑/↓ buttons for mobile.
- Sequential processing, one PDF at a time.
- Each invoice is saved as Pending Review.
- After a server restart the batch pauses; the user resumes it manually.
- Available to Admin and normal users.
- Individual review and generation only. No automatic generation and no bulk GST numbering.
- Original PDFs and DayBook data are protected.

## Development order (agreed)
1. Complete the single-invoice application (UI, workflow and logic testing).
2. Approve single-invoice production readiness.
3. Plan bulk upload, using this document as the starting specification.
4. Build bulk upload in separate stages, without disturbing the single-invoice workflow.
