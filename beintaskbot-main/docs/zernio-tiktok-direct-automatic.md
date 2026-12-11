# TikTok Direct automatic replies

This backend is default-off and uses only the currently verified company Zernio
receiver and its dedicated Direct Messages credential. The manual composer,
comments, other channels, advertising and retired browser sender are unchanged.

1. Deploy the reviewed commit with the automatic flag absent. Verify health,
   the active receiver and the single-sender fence.
2. From the Worker package directory, run
   `python -m tenant_zernio_automatic_provision`. It reports readiness only.
   Run it with `--apply` once to create the empty, idempotent queue. This does not
   enable automation, import or backfill messages.
3. A controlled first check should use a test account explicitly provided by the
   owner. Set `ZERNIO_TIKTOK_DIRECT_AUTOMATIC_ENABLED=1`, the timezone-aware
   `ZERNIO_TIKTOK_DIRECT_AUTOMATIC_AFTER` to the activation cutoff, and
   `ZERNIO_TIKTOK_DIRECT_AUTOMATIC_ROLLOUT=canary` with
   `ZERNIO_TIKTOK_DIRECT_AUTOMATIC_CANARY_THREAD` set to the exact verified
   native test thread. Do not use a real customer as a test recipient.
4. Verify one new text inbound triggers one automatic reply with a provider
   receipt; no replay after a duplicate, a takeover or an uncertain receipt.
   Apply `ZERNIO_TIKTOK_DIRECT_AUTOMATIC_ROLLOUT=company` only after verification,
   use a new cutoff and remove the test-thread setting.
5. To stop new automatic work, remove its enabled flag. Preserve the queue and
   outbox receipts. Inspect active in-flight leases separately; do not retry
   any ambiguous provider response.

The common company auto-send policy and agent's TikTok scope, current mode,
schedule, response delay, pause/handoff state and spending controls are checked.
Text-only replies; unsupported policy combinations fail closed. The operator
may still take over a conversation using the existing controls.

The same provisioning command also prepares the verified reply-history table.
A bounded periodic read of the dedicated Zernio conversation recovers recent
accepted AI text replies (up to 24 hours). Exact provider receipt, account,
route and payload digest must match. It never re-sends. Current conversation
permissions remain in force; the canonical signed message wins on arrival.
