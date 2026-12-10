# TikTok evidence journal

BeinOne's existing TikTok dialogue route carries the Zernio thread in conversation_id, scoped by tenant and source. Use the existing Zernio authorization when resolving it. Retain the account scope and the stable external identifier. No additional Direct transport is needed.

The initial reader returns unknown. A subsequent writer must verify a provider-owned Paid record with advertiser ID and native Ad ID and a common documented conversation or message key on both sides. A Leads Center row alone is insufficient. Ads Manager spend, matching initials, content, phone and time are insufficient. Keep the exact source record ID, its namespace, verification actor and time. Use append-only corrections and a unique key scoped by tenant, provider account and record ID. Until the provider payload proves the join, keep the write path disabled. An unknown observation must never upgrade itself to organic or paid.

## ERP Cloud C and provider capabilities

For Dec 10, 2026 (account UTC+04:00), TikTok Ads Manager showed six Direct Conversations and zero Direct Leads for ad 1884194697675906. Leads Center returned no lead records with this exact Ad ID and a date range covering the campaign day. TikTok documents Conversations and Leads as different conversion metrics. Conversations count messaging starts. Leads require a lead capture event, such as contact information captured by the supported feature or submission of a lead form. The documented Leads optimization and automatic capture flow is restricted to supported Southeast Asian markets. The empty list is consistent with zero recorded leads and does not invalidate the conversation count.

TikTok Business Messaging documents a native Click-to-Message referral webhook, `im_referral_msg`, with `conversation_id` and `referral.ad.ad_id` plus the advertiser ID. This establishes an official platform-level relation when the event is available to the authorized application. A referral by itself records entry into a conversation. It does not prove an inbound message or establish which of multiple ad referrals should receive credit for a later message.

Zernio documents its own message `conversationId`, the native `platformMessageId`, and a generic `referral.received` event. The public schema does not establish that the existing TikTok account receives the native ad referral or expose a documented relation between the native TikTok conversation ID and the stored Zernio thread for this account. TikTok Instant Form `lead.received` is separate. No actual referral or matching ID pair was verified for C in the current connection.

Release the journal only as an evidence foundation with unknown attribution. Before enabling a writer, use the existing connected account and obtain a read-only provider sample (or written provider contract plus an observed event) with the exact ad ID, advertiser ID, authenticated account scope, and either a common native conversation/message ID or an in-event Zernio conversation ID already mapped to BeinOne. Verify encoding and app/account scope before equating identifiers. Store each independently proven referral with its source ID. Keep repeat touches separate and leave an ambiguous origin unknown. A webhook schema, aggregate count, or Leads Center filter alone cannot promote a dialogue.

- [TikTok Direct conversion definitions](https://ads.tiktok.com/resources/help/article/about-the-lead-optimization-goal)
- [TikTok Business Messaging webhook reference](https://business-api.tiktok.com/portal/docs/subscribe-to-business-messaging-webhook-events-via-webhooks-api/v1.3)
- [Zernio Inbox events](https://docs.zernio.com/webhooks/inbox)
- [Zernio message schema](https://docs.zernio.com/webhooks/inbox/message-received)

## First payment via Operator

The existing /user/history projection provides moment, amount, payment source and optional currency. It does not currently project a stable settled transaction ID or reversal reference. Agree a read-only contract on the existing Operator integration. Require stable transaction and ERP account IDs, stable currency and amount, settled status and settlement time, identity of the linked company, and the original transaction ID for reversals. Treat order or invoice ID as an optional verified allocation, never as a payment substitute. Require historical coverage before calling a company new. Key replay protection by tenant, ERP account and provider transaction ID. Keep full and partial reversals distinct. Verify access, duplicate and late events, prior payments, and refunds in a sandbox before reporting a first paid company. Customer data must not be sent to TikTok from this work.
