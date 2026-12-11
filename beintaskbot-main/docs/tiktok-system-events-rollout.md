# TikTok dialogue system events

This change adds a compact activity timeline to the existing TikTok dialogue.
It combines signed work-state transitions, confirmed AI tool receipts, and
staff-only internal comments. Task and deal creation entries are projected
only when their exact TikTok route is proven and the current employee can read
the document. Event cards contain generic labels, timestamps, and an employee
name where applicable; they do not copy CRM fields or customer message text.

Internal comments use the existing `saas_dialog_internal_comments` store and
the `POST /api/platform/dialog-documents` actions `zernio_notes` and
`zernio_comment`. They are never sent to TikTok. The comment editor appears
only for the employee currently holding the accepted dialogue; the server
rechecks this state and permissions on every write.

## Release order

1. Apply `migrations/zernio_tiktok_direct_work_events.sql` after the TikTok
   signed conversation projection schema is present and before enabling the
   application code. The migration is additive and idempotent. It also provisions
   per-employee read cursors on installations created before unread tracking.
2. Deploy the application commit. If the new event table is not yet present,
   accept/close transitions continue to work and only their timeline entries
   are omitted until the migration is applied.
3. Verify with a synthetic TikTok thread: accept, add an internal comment,
   close, and confirm the timeline entries. Confirm no TikTok send request was
   made by the internal-comment action.

The client keeps reading the same exact scoped TikTok history route. No new
provider transport or message table is introduced.
