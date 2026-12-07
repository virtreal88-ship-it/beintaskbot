
# TikTok Direct: on-view AI draft review

This optional scope adds **text suggestions, never sends**. When an authorized
operator is viewing an accepted native TikTok Zernio Direct conversation and
the configured agent is in Review or Automatic mode, they can enable, pause or resume
review. A suggestion is generated only for a new verified incoming text
after enable or resume, and never replaces text that the employee entered.
A human manually decides whether to send it. No offline worker, autonomous
reply, CRM tools, comments, or legacy transport is part of this scope.

Deployment remains off unless explicitly approved. The review route requires
`ZERNIO_TIKTOK_REVIEW_DRAFTS_ENABLED=1`, `AI_AGENTS_ENABLED`, and the existing
verified native staff Direct reply rollout. Also set
`ZERNIO_TIKTOK_REVIEW_SCOPE_SHA256` to the digest of the exact authorized
receiver tuple (see `scope_sha256`); an account, source, tenant or incarnation
change invalidates it automatically. Verify the provider account before pinning.
Apply
`migrations/zernio_tiktok_review_state.sql` only to a provisioned native schema
as an explicit migration; requests never provision tables. Missing flags or
schema leave the current manual draft and reply experience unchanged.
There is no deployment or account change in this review patch.

The selected primary review agent must be explicitly scoped to the TikTok
source and within its schedule. A shared Automatic agent generates drafts only
here, without changing its saved mode or its behavior in any other channel.
Manual agents remain manual. The existing company emergency stop, model,
credential and daily limits apply, and review fails without a spend reservation.
Owner access retains the existing owner-reply switch, work ownership and
current grant. Both generation checks verify current account incarnation, agent,
rights, exact latest inbound and current work/review revision. Resume establishes
a future-only watermark, does not queue old input, and cannot send. Human
reply intent or change to the work episode freezes the exact review row.
Duplicated model attempts use the existing durable request ledger.
