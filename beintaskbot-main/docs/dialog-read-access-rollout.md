# Independent dialog read access (pilot)

## Contracts

A short same-origin `POST /api/platform/dialogs/read-access` confirms the exact
provider, source, thread and lead for the current tenant/member. It returns an opaque
scope and a 15-second window measured from the **start** of the request. It does
not return a transcript or CRM data. The Worker uses a separately bounded pool;
the TikTok adapter queries the private gateway journal without opening Chromium
or calling TikTok. The scope on a TikTok history page comes from the same journal
snapshot as the messages. Instagram Direct checks its gateway journal's exact
thread/peer and then the latest tenant/source/lifecycle visibility in a bounded
read-only CRM snapshot; it performs no history, CRM link projection, or employee
list query. Instagram history binds the transcript and gateway identity to one
SQLite snapshot. Provider send endpoints and permissions are unchanged.

The page stores up to ten messages in the existing IndexedDB, scoped to the
user, tenant, exact route and opaque scope. It stores no read permission on disk.
An open route uses one authorization request in flight per tab, starts renewal
at 7 seconds and never extends the last confirmation on a network failure.
Expiry, logout or a permissions signal closes the read window; a late history
response cannot reopen it. Existing message updates/pagination append or patch
rows without recreating the composer. Cold history, the list and CRM side panels
do not determine the lifetime of an authorized open transcript.

## Rollout and rollback

- Both `DIALOG_READ_ACCESS_TENANTS` (tenant IDs) and `DIALOG_READ_ACCESS_PROVIDERS`
  (`connect`, `tiktok`, `instagram`) are CSV allowlists. Both must include the route; unset
  by default. For a single-provider pilot, use `DIALOG_READ_ACCESS_INSTAGRAM_TENANTS`
  or `DIALOG_READ_ACCESS_TIKTOK_TENANTS` (CSV of exact tenant IDs). These are
  additive and do not enable either provider for tenants in the shared flags.
  No new database migration or change to employee rights.
- Group routes are separately enabled by `DIALOG_READ_ACCESS_GROUP_TENANTS`.
  The proof and history bind their scope to the exact currently authorized set
  of group sources. A changed set invalidates the old preview; absent explicit
  source enumeration or on a failed check, the group stays on the legacy path.
  Start with a staging tenant. Merged/aliased routes, archive views, case-scoped access and read-only overview
  paths keep the existing checks. For TikTok, deploy the compatible gateway
  before including `tiktok`; both the private proof and scoped history must be
  available. For Instagram Direct, deploy the compatible Instagram Gateway
  before including `instagram`. Threads without a confirmed peer use the existing
  guarded history flow. Verify the pilot on an operator account, not only owner overview.
- Public comments use a separate account/publication scope. Do not reuse Direct
  confirmations for comments: both providers conditionally reuse fully authorized
  projections only after a fresh server-side validation (`304`). Instagram uses
  one batched lifecycle lookup for linked Direct routes and an isolated capacity
  pool; comment mutation checks are unchanged.
- Record access and history latency separately: p50/p95 time to access
  confirmation and first message paint; 401/403/404/409/503 and pool queue
  saturation; unexpected expiry while an eligible chat is visible. Do not log
  message contents, customer identifiers or tokens. Check both desktop and mobile.
- For rollback, remove the provider or tenant from the Worker flags
  that enabled it (including any dedicated provider allowlist). Once the
  flag change takes effect, the next proof returns `disabled`, and the browser
  switches to the existing guarded flow; new profiles omit the capability.
  If the Worker cannot answer, the old proof still expires at its original
  deadline. Leave the gateway upgrade in place; the scoped path is opt-in.
