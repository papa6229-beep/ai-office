# NateOn File Delivery Implementation Plan

> For agentic workers: execute inline with superpowers:executing-plans. No delegation.

**Goal:** Download a named NateOn group attachment, deliver once, and file after confirmed delivery.
**Architecture:** A durable workflow uses existing Android guest, messenger batch, and file operations.
**Tech Stack:** Python, existing SQLite/file receipts, existing Android public download path.
**Spec:** docs/superpowers/specs/2026-12-10-nateon-file-delivery-design.md

## Global Constraints

- No tests added or run, no completed files resent, no foreground Windows input.
- Preserve existing edits, credentials, source materials, and unknown delivery receipts.
- No new background schedule or automatic external forwarding of unsolicited files.

## Review Focus

- Ambiguous group/file matches stop before download/send.
- Download warnings/errors and pending files are separate from completed downloads.
- Confirmed sent receipts precede delivered-folder moves; unknown sends never replay.
- Image archives are linked, never repacked or automatically forwarded.
- Existing source and destination collisions preserve both originals.

## Tasks

- [x] Add durable NateOn receiving/forwarding/filing runner and structured tool.
- [x] Register natural-language routing and resume only the runner's remaining steps.
- [x] Reduce redundant guest snapshots and record UI step timings.
- [x] Check syntax and read-only real routing/receipt/guest behavior; inspect diff.
- [x] Register saved source for native completion/idle activation.
- [ ] Observe the app's loaded revision after this active work drains.
- [ ] Observe full runtime delivery latency with a newly authorized attachment.

Operational evidence: one snapshot 2547ms before / 2172ms after (129 nodes each,
no lost resource IDs). Exact real attachment selection 17.578s, no download/send.
The already completed November reservation was filed and its original sent receipt
and final file hash reconciled without repeating an external effect. This proves
neither one-second delivery nor a new end-to-end send. No tests were added/run.
