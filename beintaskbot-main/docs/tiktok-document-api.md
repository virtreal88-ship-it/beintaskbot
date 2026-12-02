# TikTok Gateway v2 document context

Backend only. Mount `POST /api/platform/dialog-documents` with session auth,
same-origin JSON and `expected_tenant_id`, `expected_user_id`.

Every request includes `route: {provider:"tiktok", channel_id:"<account UUID>",
lead_id:0, conversation_id:"<thread>"}`. The server verifies source membership
and asks the configured gateway `GET /v1/dialogs?known=<thread>&proof=1`.
Proof must contain exact `thread`, `peer`, and `generation` (32 lowercase hex).
Client-supplied proof/phone is not accepted. Reconnect generations isolate old
document contexts. Instagram needs its own reviewed proof adapter; it is not
enabled by this implementation.

## Operations

- `action:"list", offset:0, limit:25`: result contains `documents` with arrays
  `deals`, `tasks`, `tickets`, `contacts`, `companies`, plus `route_revision`,
  `next_offset`, `whatsapp`.
- `action:"read", kind, id`: result `document`.
- `action:"create", kind, fields, request_id:<UUID>, expected_route_revision`:
  result `{id,kind,created,route_revision}` (replay returns id/kind/created=false).
  Obtain revision from list. Keep request ID and payload unchanged on retry.
- `action:"link", kind, id`: existing document requires independent read AND
  update authority and source update permission. Result `{id,kind,linked:true}`.
- Optional `parent_document:{kind,id}` on list/read/link must be independently
  readable and already linked to this route. Reads then allow only the root and
  its direct relationships. A contextual child cannot authorize another hop.

Create fields (all other fields rejected):

- contact: name, email (phone supplied only by verified contact-card proof).
- company: name, email, description, responsible_id.
- deal: title, pipeline_id, stage_id, description, responsible_id.
- task: deal_id (must belong to route), text, responsible_id, due_at.
- ticket: title, description, next_steps, priority.

Native writers validate fields/assignees and existing module creation rights.
Creation, native FK inheritance when unambiguous, route links, audit, and retry
receipt share one transaction. Existing local/outbound-sync restrictions apply.
New documents inherit direct links to existing documents of this exact route.

## Read projection for UI

Every item contains `kind`, `id`, `actions:{view:true,update:false,archive:false}`,
`contextual_read_only:true`, and only these fields:

- deal: title, pipeline_id, stage_id, contact_id, company_id, responsible_id, description.
- task: text, deal_id, contact_id, responsible_id, status, due_at.
- contact: display_name, phone, email, company_id.
- company: name, phone, email, description.
- ticket: title, description, status, assigned_to, priority, next_steps, external_route_id.

Use this endpoint to open contextual cards. Global native detail APIs retain
their independent ACL; contextual access does not unlock their writes/history.
No recursive relationship expansion or global permission changes.

WhatsApp result contains authorized existing Connect routes only when proof
has E.164 `confirmed_phone` AND `phone_origin:"tiktok_contact_card"`; existing
identity conflict and route visibility checks still apply. Message text is not
phone proof. No identity writes or automatic dialog merge occurs.

## Integration and rollout

Schema bootstrap adds four external relation/receipt tables, and nullable
external_route_id to existing support tickets. Exclusive CHECK keeps tickets
either genuine Connect-origin or external-origin, never fake Connect records.
External tickets are listed through this API, not the legacy Connect-only inbox;
its counts remain Connect-only. Existing ticket detail returns a safe projection
and no fabricated Connect history. New endpoint has no document update action.

Astra owns gateway proof=1, TikTok UI/messages, and contextual card rendering.
Shared mount is one import and one route in tenant_web_routes.py. There are no
changes to gateway code, WhatsApp transport, AI state, UI, or /webapp.
Deploy gateway proof support before enabling document UI. No deployment or
production data changes performed by this branch.

## Offline integration regression

`python -m pytest tests/test_external_dialog_gateway_integration.py -q`
exercises the real Gateway private HTTP handler and journal, backend proof
verification, document creation/read/retry, confirmed-phone WhatsApp links and
reconnect invalidation. It needs the Gateway v2 code from PR #1190; before that
code is integrated it explicitly skips rather than substituting a mock proof.
All messages, credentials and database rows are synthetic. The regular
`test_external_dialog_documents_postgres.py` suite runs against a disposable
localhost PostgreSQL via `BEINTASKBOT_TEST_POSTGRES_DSN`.

Compatibility with the native task extensions in #1185 preserves their origin,
priority, creation fingerprint and source-task deal promotion logic. The only
native writer addition is an optional borrowed transaction connection. This
endpoint's current task create contract still requires a linked deal; broader
native task origins remain available through their existing APIs.
