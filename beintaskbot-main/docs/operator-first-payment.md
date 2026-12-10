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

A refund is a separate transaction, not a replacement of the original row. Declare settled status only after funds are confirmed. The evaluator receives only settled entries after all pages have been read. Missing coverage, missing fields, a changed snapshot, an unauthorized company or a conflicting replay suppresses a payment claim. A finance status verifies only its own records. CAC requires separate verified attribution.

Acceptance needs a sanitized actual response from an authorized test company with a settled original, a renewal, a refund and a documented completeness signal. The running BeinOne projection establishes only the display fields moment, amount, payment_source and optional currency. It does not establish what additional keys Operator may currently send upstream.
