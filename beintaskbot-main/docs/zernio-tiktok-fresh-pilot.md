# Fresh TikTok owner read pilot

This runbook is for the **new** `@beinclo` Zernio connection. Do not import, query,
rename or delete the retired gateway data. Do not enable message sending,
automation, comment actions or old-browser fallback. Other tenants and sources
are out of scope. Start only on the exact reviewed Worker revision. Nothing in
this file is a deployment trigger.

## 1. Confirm the scope independently

- Use the authorized company owner and verify their current membership, company
  UUID, numeric owner ID and the already known CRM source UUID through trusted
  CRM administration. Verify the exact Zernio ObjectId associated with the
  approved `@beinclo` connection separately. Never choose by display name
  or by whichever account is first in the provider list.
- Ensure the old sender is not active for this exact source. The tool refuses
  an enabled legacy configuration if assigned to this tenant (or unknown).
  Do not shut down shared resources to meet this check.
- Verify in the provider dashboard that the account is on the approved plan and
  there is no charge or card requirement. Account health is not proof of inbox
  operation, pricing, webhook delivery, comment coverage or send permission.
- Create no paid resource and do not pass credentials on a command line, in
  the shell history, in Git or in the chat. Use only the established authorized
  secret injection path on the trusted Worker; the tool reads an existing
  `ZERNIO_API_KEY` in memory, uses only the list and health GETs and never
  prints response bodies. See
  [List accounts](https://docs.zernio.com/accounts/list-accounts) and
  [Account health](https://docs.zernio.com/accounts/get-account-health).

## 2. Dry plan, then stage

Run from the reviewed Beintaskbot Worker module directory using its Python.
The values below are placeholders for the independently confirmed IDs. Run on
the authorized environment only; do not use a laptop variable dump.

```sh
python -m tenant_zernio_pilot_provision plan \
  --tenant '<crm-company-uuid>' --source '<existing-crm-source-uuid>' \
  --account '<zernio-object-id>' --owner '<current-crm-owner-id>'
```

`plan` is offline and explicitly doesn't open a database. Independently pin
`ZERNIO_TIKTOK_TENANT_ID`, `ZERNIO_TIKTOK_SOURCE_ID` and
`ZERNIO_TIKTOK_ACCOUNT_ID` in the Worker environment. Keep all Zernio feature
flags off for staging. Use an owner-only operations directory (0700) and a fresh
absolute receipt path. Use the same scope arguments for both applying steps:

```sh
python -m tenant_zernio_pilot_provision stage --apply \
  --tenant '<crm-company-uuid>' --source '<existing-crm-source-uuid>' \
  --account '<zernio-object-id>' --owner '<current-crm-owner-id>' \
  --receipt '/absolute/private-ops/fresh-tiktok-receipt.json'
```

Only after exact Zernio positive proof and current owner membership, this adds
the inbox, scoped read model, and one staged association in the private CRM
PostgreSQL. No old history, source replacement, table drops or send queues.
The utility sets the association to staged and generates its random
incarnation; do not guess it from the source or reuse an older one. Read just
the incarnation field from the private receipt through authorized operations
into the Worker secret configuration. The receipt (0600) contains no recovery
key, API key or webhook secret. It is nevertheless restricted scope metadata.
A lost receipt can be recreated at a fresh path for the same staged tuple
without rotating the incarnation; the utility refuses to overwrite receipts
or touch an existing different, active or disabled tuple.

## 3. Prove receipt, then activate reads only

- Set exactly the stored incarnation, distinct approved opaque receiver
  ID and webhook secret, then enable the exact signed callback. Keep any
  outbound flags absent/off. Configure the provider account and incoming
  DM/comment events via its authorized dashboard, not this utility. Avoid
  unscoped subscriptions; get consent for the one controlled test account
  or publication, never send test traffic to actual customers.
- A provider handshake by itself cannot make the binding active. The signed
  callback must durably store at least one exact-account native incoming DM
  or comment while staged. Check only aggregate existence or an approved
  fixture; don't print payloads or replay historical messages as new.
- Enable the projection flag and at least one owner read flag in the deployed
  Worker. Until activation the projection refuses to drain and the UI/API
  refuses to read. This is the intentional gate, not a delivery failure:
  `ZERNIO_TIKTOK_WEBHOOK_ENABLED=1`,
  `ZERNIO_TIKTOK_PROJECTION_ENABLED=1`,
  `ZERNIO_TIKTOK_FRESH_READ_ENABLED=1` (optional Direct),
  `ZERNIO_TIKTOK_COMMENTS_READ_ENABLED=1` (optional Comments).
- Re-run the same approved Worker command with `activate --apply`, same
  identifiers and exact private receipt path. The command re-checks Zernio
  proof, CRM owner, tuple, stored signed event and current runtime flags.
- Verify the controlled event shows once in the owner pane, that staff and
  other companies can't see it, and that old routes, sends, AI and retries
  weren't touched. If available, verify both incoming DM and comment
  independently. Events sent before fresh reception are not imported.
- To pause without data deletion, turn off only this pilot's new webhook,
  projection and read flags through the approved change process, then verify
  they are off. This utility does not disable or rotate other bindings. Do
  not remove connectivity or data for any other tenant. A read-only pilot is
  not evidence of production readiness for replies or support workflows.
