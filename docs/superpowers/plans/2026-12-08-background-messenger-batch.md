# Background messenger delivery improvement

Current request: cdfb286e3ec7455eaf593ca880891dd3 — 개선작업 시작해봐.

The previous six-file delivery and its notices are already confirmed. Never
replay them as verification. Current Hanbiro 2.1.284 is running without CDP;
the sender also forces all versions except 2.1.257 through Android.

1. Add an immutable batch executor using the existing per-file/text receipts,
   current-request authorization, one Android connection and exclusive lock.
   Stop on uncertain effects; resume by confirming, never by resending.
2. Move the observed Android room-back and scrolled-file handling into the
   shared adapter, preserving room identity, file hashes and exact selection.
3. Permit the inspected 2.1.284 direct protocol only when its existing loopback
   bridge passes preflight. Add loopback flags to explicit normal PC startup;
   never restart or focus the running user app from background work.
4. Verify syntax and read-only readiness/receipt reconciliation. No tests or
   artificial external sends, per the user's instructions. Register source
   changes, record the journal, review only this patch, commit and push.

Completion evidence must distinguish saved code, runtime activation, read-only
reconciliation, actual new delivery timing and PC direct-send verification.
Current PC direct readiness and new delivery timing may require the user's next
normal app start / real delivery; do not label those verified in advance.
