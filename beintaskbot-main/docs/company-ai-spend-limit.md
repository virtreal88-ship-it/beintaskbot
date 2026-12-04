# Company AI spending limit

Settings → Company AI access exposes one cumulative USD limit and the remaining
amount after settled calls, outstanding reservations and uncertain attempts.
Existing companies with an environment ceiling start at that amount, without
resetting or migrating the spending ledger. The owner may lower the limit or
restore it up to the existing deployment ceiling. A company without a
deployment ceiling is unchanged. Existing daily request-count safeguards are
separate, do not affect the remaining dollar balance, and are not reset by
editing this setting.

The update and paid admission share the same tenant advisory lock. The owner
and latest revision are checked on save; changing the limit cannot edit
credentials, consent, provider, agent configuration or reply mode. If the cap
is below prior spending, the balance is zero. No historical usage is deleted.

For OpenAI Responses, a missing exact configured price can use one of the
[documented Standard model rate ceilings](https://developers.openai.com/api/docs/pricing)
in the server catalogue. Scheduled and manual routes using a fallback explicitly
request Standard. The estimate is conservative, including long-context and
applicable cache-write rates, and is not the provider's invoice.
An explicit configuration (including a disabled tariff), an unknown model,
or an exhausted shared limit fails closed before the next call. Simulation
and agent tests retain their pre-existing opt-in and separate safety rules.
Auto-send flags and the valid media/approval boundaries do not change.

The production spend ledger remains the single durable source of balance.
For rollback, revert the code without deleting policy or past reservations;
the configured operational ceiling remains the outer bound. If rollback must
preserve a company setting below that ceiling, lower the outer ceiling first.
