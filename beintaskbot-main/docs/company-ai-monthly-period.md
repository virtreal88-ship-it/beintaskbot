# Temporary calendar-month company AI budget

This mode is explicitly enabled per workspace via `AI_TENANT_SPEND_PERIODS`,
a JSON object mapping the exact tenant UUID to `"calendar_month_baku"`.
If absent, malformed or not exactly matched, the existing lifetime balance
continues to apply. The existing monetary ceiling and saved owner cap are
unchanged. This setting is not a subscription, invoice or payment event.

Admission uses the Baku month ([start, next start)) of a single database clock
sample taken after the tenant reservation lock. Text and media use the same
window, and the sample is persisted as the new reservation's creation time.
Rows already created within the current month are included. Open and ambiguous
reservations retain their full hold within their original month; late
settlement changes only cost/state, never the creation timestamp. Request-key
uniqueness is not reset by the month boundary. Campaign grants and historical
reporting retain their own existing windows. There is no cron or deletion.

Rollout requires the code on all provider-dispatch workers before setting the
explicit tenant mapping. Removing the mapping restores the existing lifetime
guard and can reduce/close remaining headroom; it does not change stored
ledger rows or create duplicate reservations. Do not alter the $10 ceiling
or automatically enable other tenants as part of enabling the period.
