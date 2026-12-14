# Messenger fast workflow implementation plan

> Execute inline with superpowers:executing-plans. The user approved the preceding measured bottleneck report with “응 고쳐”. Do not reopen that approval.

**Goal:** Execute received completion files, organization, group delivery and sample-admin completion as one durable code operation; reduce repeated Android/cache work.

**Architecture:** Extend the existing registered workflow and retain current-request checks, immutable file/recipient manifests and per-effect receipts. Reuse the existing Ego sample-admin writer. Each actual follow-up has its own operation identity bound to the live root request. Preserve uncertain sends instead of retrying them.

**Tech stack:** Existing Python runtimes, Android adapters, official Ego API, installed Hanbiro client.

## Constraints

- No Astra or new agents. No automated tests unless the user asks; use syntax, read-only operational checks and visible preparation without external dispatch.
- Do not retransmit completed materials for verification, restart an active user messenger, alter login/security settings, or bypass the 2.1.288 direct-connection guard.
- Preserve concurrent edits, DB/settings, credentials and attachments. Save live-source changes through self_edit and register them with the current request.
- PC version 2.1.288 has a recorded exit with the previous debug connection flags. Verify a supported replacement before enabling direct sends; static IPC declarations do not establish runtime readiness.

## Tasks

- [x] Determine the Hanbiro 2.1.288 connection boundary from shipped artifacts and existing runtime evidence. It remains unsupported; no version whitelist or launch protection change.
- [x] Register compound completion requests, including the configured product group and explicit admin-update clause; keep ordinary send-only requests compatible.
- [x] Select the completion attachment bundle, including the observed five-ms-separated HSY/GXP attachments, without selecting earlier submissions.
- [x] Add reusable admin discovery/planning through one Ego space and connect the existing guarded updater after confirmed delivery. Actual observation verified; no new status write performed for verification.
- [x] Give follow-up operations separate durable identities while validating the actual current root request and input revision. Reviewed source; no outward follow-up execution repeated.
- [x] Reuse unchanged per-operation cache observations; keep forced identity refresh immediately before each external effect.
- [x] Add same-room multi-file NateOn preparation/delivery with per-file confirmation and no automatic replay of attempted groups. Actual two-file selection, exact recipient and final dialog cancellation verified; dispatch remains unmeasured.
- [x] Wire the selected next-assignment structured plan to batch delivery, delivered-folder filing and guarded admin update in one operation. No completed assignment replayed for verification.
- [x] Publish scoped source receipts and register with the existing completion/drain reload broker; inspect actual runtime revisions. Running server still uses the prior revisions until this native turn completes.
- [ ] Confirm the post-completion server load and next authorized new delivery's complete timing. Do not fake a completed native turn or dispatch old files to obtain this evidence.

## Verification contract

Use current read-only state and normal plan/prepare entrypoints. No new message/file dispatch is authorized merely by this repair request. Distinguish code installed, read-only/prepare behavior, direct connection readiness and actual new external delivery speed. Keep final business-delivery validation pending for the next explicitly authorized new transfer if no such transfer is supplied during this repair.

## Observed verification

- Thirteen changed Python modules parsed; the Ego module passed Node syntax inspection. No automated test suite added or run.
- The actual completion request routes to `messenger_file_workflow` with `admin_update=true`; the repair request does not route to any sender.
- Actual cache observation: first read 1.187 s; unchanged read after 3.2 s 0.015 s; one parse and one hit. This is a cache measurement, not an end-to-end delivery improvement measurement.
- Actual latest completion selection contains both HSY/GXP workbooks.
- Actual official NateOn multi-share preparation and cancellation: two original workbooks, exact configured group, `sent=false`, 36.390 s. No delivery receipt created for this preparation.
- Actual official Ego read-only sample observation: 58 rows, 5.578 s, Space 7 successfully finished. No status setter used.
- PC direct status remains `unsupported_version` for Hanbiro 2.1.288. The active PC client was not restarted or patched.
- Source registration is `awaiting_completion`, not server activation. The last observed server revisions were still tools v7, routine v13 and registered workflow v3.
