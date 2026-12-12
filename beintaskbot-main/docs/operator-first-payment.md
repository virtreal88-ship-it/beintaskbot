# Operator first payment adapter contract

The existing /user/history integration projects moment, amount, payment_source and optional currency. That projection does not establish company-scoped transaction identity, settled status, links from refunds to their original payment, a renewal classification or complete historical coverage.

The existing Operator adapter must supply these fields before using the evaluator. Bind entries to the verified ERP company in the tenant context and deduplicate on the stable Operator transaction ID within that ledger. Financial amounts use integer minor units in the original currency. Only settled events are admitted. A refund retains the original currency and links to its original settlement. A full refund removes eligibility; a partial refund retains it. Renewals do not establish a first acquisition. Orders are outside this interface. Complete coverage must come from Operator, not from a successful request or a page count. A None result alone does not establish absence of payments. Keep this evaluator disconnected until the API contract is verified on an approved test company.

## Proposed additive response to /user/history

Keep the current response unchanged for existing callers. An authorized request with `ledger_version: 1` adds a `ledger` object with these fields:

- `version` integer equal to 1.
- `company_id` immutable ERP company ID. It must match the company mapped to the requested account under the tenant's existing authorization.
- `snapshot_at` UTC ISO 8601 timestamp. All pages for one run refer to the same snapshot.
- `coverage_from` UTC ISO 8601 timestamp or null. Set `complete_from_company_start` to true only if settlements and all related reversals are covered from company inception.
- `next_cursor` opaque cursor or null at the final page. The cursor is scoped to the same authorized company and snapshot.
- `entries` objects with `transaction_id` (stable scoped string), `status` (pending, settled, failed, canceled), `kind` (initial, renewal, refund), `currency` (ISO 4217 code), `amount_minor` (positive integer), `settled_at` (UTC ISO 8601 or null when unsettled), and `original_transaction_id` (required for a refund, otherwise null).

### Identity, pagination and adjustments

- The existing request account remains the authorization scope. Echo its stable ERP `account_id` in `ledger` alongside the canonical `company_id`. Operator must validate this relationship on every page. When one company can have several ERP accounts, the completeness signal must cover the entire canonical company, or remain false. A display handle, phone or company name is not an ID.
- For an order-level claim, return an optional immutable `order_id` only when Operator has the allocation. A confirmed company payment without an allocation remains usable at company level. Return an optional `subscription_id` when it explains a renewal.
- Keep transaction identity stable across pages, retries and status transitions. A chargeback or post-settlement cancellation must be returned as a separate refund/reversal entry with its own ID and original settlement reference. Unsettled charges cannot establish acquisition. Return all qualifying refunds in the same snapshot, even when the original payment lies on another page. Never signal completeness when the original payment cannot be resolved.
- Return an explicit failure for missing authorization, expired or mismatched cursors, and an unsupported version. Never substitute an unverified empty ledger for one of these cases. Page ordering must be deterministic at the snapshot. Reconcile amounts in the original currency and never reinterpret a renewal as a first acquisition.

### Acceptance

The available BeinOne session showed a company named `test`, but `Texniki dəstək test` had no linked company in Payments. It did not exercise the Operator ledger. No raw Operator response schema was verified. Use an already authorized Operator test account and capture only field names and a sanitized, internally consistent sample. Verify a pending or canceled charge, a settled first charge, a renewal, partial and full reversals, duplicate pages, and a company with a prior payment. Check a company with incomplete coverage and deny a mismatched company/cursor. Compare with Operator's own settled balance or transaction view before connecting the evaluator.

A refund is a separate transaction, not a replacement of the original row. Declare settled status only after funds are confirmed. The evaluator receives only settled entries after all pages have been read. Missing coverage, missing fields, a changed snapshot, an unauthorized company or a conflicting replay suppresses a payment claim. A finance status verifies only its own records. CAC requires separate verified attribution.

Acceptance needs a sanitized actual response from an authorized test company with a settled original, a renewal, a refund and a documented completeness signal. The running BeinOne projection establishes only the display fields moment, amount, payment_source and optional currency. It does not establish what additional keys Operator may currently send upstream.


## Request for a verified Operator sample

Use the existing authenticated JSON read path POST /user/history with body {"account":"<authorized test ERP account>"} and existing Operator credentials handled by the integration. First capture the upstream shape in a restricted test environment before BeinOne applies its projection. Keep field names, types and internally consistent pseudonymous IDs only. Never copy authentication material. If the current endpoint cannot prove the transactions below, request the additive ledger_version:1 contract and repeat with {"account":"<authorized test ERP account>","ledger_version":1}; follow only the documented same-snapshot cursor.

Please supply a company with complete history, a settled initial charge, a settled renewal and a settled refund linked to the original transaction. Include the original currency, minor-unit amounts, settlement timestamps, stable account/company/transaction IDs and the completeness signal. Prefer examples of a partial refund and a full reversal, plus the exact pagination and authorization behavior. Reconcile against the Operator transaction ledger. A completed order alone does not meet acceptance. No CAC use until that sample is validated.
