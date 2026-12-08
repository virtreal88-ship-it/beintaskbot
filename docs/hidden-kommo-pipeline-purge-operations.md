# Exact CRM-only purge of the hidden Kommo pipeline

Deployment, configuration and execution are separate approvals. This command
does not call Kommo. Do not publish or apply from an unreviewed tree.

1. Deploy additive history, task-marker and lead-marker schemas and **all**
   replay fences together, with `CRM_RETAINED_KOMMO_CHAT_TENANT` and
   `CRM_HIDDEN_PIPELINE_PURGE_TENANT` unset. The markers protect normal and
   deleted source sync, the unbound cache writer, and derived native import.
   Both task/lead markers and the purge serialize on the same tenant row.
2. Privately set `CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_KEY` to a service-held secret
   of at least 32 characters. Invoke `scripts/purge_hidden_kommo_pipeline.py`
   with verified `--tenant`, `--actor`, `--account`, numeric `--pipeline`, and
   `--name Sövdələşmələr --mode receipt --receipt-file <private-file>`.
   Record that receipt **before** the global completed task purge. Keep the file
   owner-readable only on the Worker; never attach it to a conversation or log it.
   Configure only its private path via `CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_FILE` and
   its verified numeric pipeline via `CRM_HIDDEN_PIPELINE_PURGE_PIPELINE_ID`.
   An environment redeploy can discard an ephemeral file. Configure the path,
   key and approved activation before creating the file on the designated
   Worker instance; do not restart or swap instances between the two applies.
   The integrated completed-task apply refuses without a valid receipt and
   checks every one of the 1,163 scoped completed tasks is in its confirmed set.
   It stores scoped SHA-256 identities, revisions and the authenticated exact
   original cohort, not provider IDs, tokens, raw records, or message text.
3. Run `--mode preview --receipt-file <private-file>`. Require no blockers,
   5,790 candidate deals, all 55 open tasks, and exactly 1,218 linked tasks
   including only already-purged completed identities individually attested
   by the original receipt and the exact-account task marker. Require five
   retained legacy threads and 39 unchanged existing messages. A missing
   receipt or logically linked commands/records cannot be ignored.
4. With separately reviewed approval, scope both tenant flags to that one
   tenant and use `--mode apply --receipt-file <private-file> --confirm <fresh-preview-fingerprint>`.
   Pipeline apply also refuses unless all 1,163 exact overlapping tasks have
   already been physically purged and have matching identity markers.
   Any manifest/snapshot mismatch, timeout, reference blocker or changed
   source fails closed. No partial apply, provider write, archive fallback
   or broad fetch. One transaction captures history scopes, inserts
   content-free replay markers and removes only the verified local cache
   records and their exact provenance.
5. In-transaction apply verification checks physical absence of exact deal/task
   IDs, matching returned deletion IDs, unchanged aggregate fingerprint of
   all 39 complete message rows, and exact presence of all five retained
   scopes with their expected source revisions. Retest an existing authorized
   exact chat URL and attachment reference with ordinary CRM permissions, and
   a denied employee; no new elevated session. The existing provider-backed
   attachment download requires the original current OAuth binding; after
   disconnect, stored text is preserved but files aren't downloaded/copied.
6. After one ordinary full sync (including its deleted phase), use a **read-only**
   tenant-scoped comparison: reauthenticate the receipt MAC and scope;
   compare marker keys in both tables to every expected receipt digest
   (`lead_markers` and the first field of each `task_facts` entry); join
   current cache rows to exact provenance, compute account-bound marker
   digests using the expected account, and require zero receipt intersections
   in both cache tables, except independently proven different-account rows.
   Require all five retained scopes and the same 39 message identities,
   count, and fingerprints. Avoid reporting individual hashes, row IDs,
   bodies or credentials in operator output. Neither manually force a
   Kommo call nor change the user's connection for verification.

Run the localhost native PostgreSQL fixture for lock/timeout validation, and
execute a read-only production preflight before enabling. PGlite by itself
does not verify multi-connection lock behavior. If overlapping purge already happened without
a receipt, do not infer the missing subset from counts or global markers.
