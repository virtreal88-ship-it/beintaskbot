# TikTok evidence journal

BeinOne's existing TikTok dialogue route carries the Zernio thread in conversation_id, scoped by tenant and source. Use the existing Zernio authorization when resolving it. Retain the account scope and the stable external identifier. No additional Direct transport is needed.

The initial reader returns unknown. A subsequent writer must verify a provider-owned Paid record with advertiser ID and native Ad ID and a common documented conversation or message key on both sides. A Leads Center row alone is insufficient. Ads Manager spend, matching initials, content, phone and time are insufficient. Keep the exact source record ID, its namespace, verification actor and time. Use append-only corrections and a unique key scoped by tenant, provider account and record ID. Until the provider payload proves the join, keep the write path disabled. An unknown observation must never upgrade itself to organic or paid.

## ERP Cloud C and provider capabilities

For Dec 10, 2026 (account UTC+04:00), TikTok Ads Manager showed six Direct Conversations and zero Direct Leads for ad 1884194697675906. Leads Center returned no lead records with this exact Ad ID and a date range covering the campaign day. TikTok documents Conversations and Leads as different conversion metrics. Conversations count messaging starts. Leads require a lead capture event, such as contact information captured by the supported feature or submission of a lead form. The documented Leads optimization and automatic capture flow is restricted to supported Southeast Asian markets. The empty list is consistent with zero recorded leads and does not invalidate the conversation count.

TikTok Business Messaging documents a native Click-to-Message referral webhook, `im_referral_msg`, with `conversation_id` and `referral.ad.ad_id` plus the advertiser ID. This establishes an official platform-level relation when the event is available to the authorized application. A referral by itself records entry into a conversation. It does not prove an inbound message or establish which of multiple ad referrals should receive credit for a later message.

Zernio documents its own message `conversationId`, the native `platformMessageId`, and a generic `referral.received` event. The public schema does not establish that the existing TikTok account receives the native ad referral or expose a documented relation between the native TikTok conversation ID and the stored Zernio thread for this account. TikTok Instant Form `lead.received` is separate. No actual referral or matching ID pair was verified for C in the current connection.

In the live Zernio workspace, the active Beintaskbot TikTok incoming webhook is subscribed to `message.received` and `comment.received`. `referral.received` is available in the subscription editor and is unchecked. The dashboard showed successful TikTok message deliveries spanning the campaign window, but the viewed log details did not expose a raw TikTok referral with both identifiers. Existing message delivery therefore works, while the connection's ability to forward a native TikTok referral remains unverified. No subscriptions or connection settings were changed.

Release the journal only as an evidence foundation with unknown attribution. Before enabling a writer, use the existing connected account and obtain a read-only provider sample (or written provider contract plus an observed event) with the exact ad ID, advertiser ID, authenticated account scope, and either a common native conversation/message ID or an in-event Zernio conversation ID already mapped to BeinOne. Verify encoding and app/account scope before equating identifiers. Store each independently proven referral with its source ID. Keep repeat touches separate and leave an ambiguous origin unknown. A webhook schema, aggregate count, or Leads Center filter alone cannot promote a dialogue.

- [TikTok Direct conversion definitions](https://ads.tiktok.com/resources/help/article/about-the-lead-optimization-goal)
- [TikTok Business Messaging webhook reference](https://business-api.tiktok.com/portal/docs/subscribe-to-business-messaging-webhook-events-via-webhooks-api/v1.3)
- [Zernio Inbox events](https://docs.zernio.com/webhooks/inbox)
- [Zernio message schema](https://docs.zernio.com/webhooks/inbox/message-received)

## First payment via Operator

The existing /user/history projection provides moment, amount, payment source and optional currency. It does not currently project a stable settled transaction ID or reversal reference. Agree a read-only contract on the existing Operator integration. Require stable transaction and ERP account IDs, stable currency and amount, settled status and settlement time, identity of the linked company, and the original transaction ID for reversals. Treat order or invoice ID as an optional verified allocation, never as a payment substitute. Require historical coverage before calling a company new. Key replay protection by tenant, ERP account and provider transaction ID. Keep full and partial reversals distinct. Verify access, duplicate and late events, prior payments, and refunds in a sandbox before reporting a first paid company. Customer data must not be sent to TikTok from this work.


## Provider confirmation required

Do not enable Zernio's Meta referral subscription for TikTok based on the event name. The public TikTok message webhook documents the internal conversation ID and native message ID, while conversation.started documents the first appearance of a conversation, not a paid entry. The v1 inbox list does not list TikTok among its supported platforms, and the message read schema treats metadata as platform-specific without a TikTok ad referral contract. The existing BeinOne projection preserves normalized message/route IDs, first event ID, quote ID and metadata type, without persisting wholesale metadata or a TikTok ad referral.

Support request for Zernio (no customer details): Does the currently connected TikTok for Business Inbox forward native im_referral_msg for Click-to-Message Ads? If so, which webhook or endpoint and API version expose advertiser_id, ad_id, native conversation_id and the corresponding Zernio conversation ID? Please provide a redacted sample and specify whether native IDs are app-scoped. Can the same fields be retrieved for existing conversations by a read-only request, and what are the retention, permission and region limits? Can this be verified without reconnecting or changing the current subscription?

Before implementation require an authoritative pair scoped to the verified account. Store provider event or record ID, account and advertiser scopes, native and Zernio conversation identifiers, normalized Ad ID, method and observed timestamp. Replay the exact provider record twice and assert a single evidence record; reject conflicting reuse and cross-account joins. Missing evidence remains unknown.


## Order-based advertising conversion

For the current BeinSystems rollout, the first CRM order for a verified company is the acquisition conversion. Resolve the existing source dialogue → task/deal → order links using authorized records and a proven ad attribution. Determine the first order across the company's full accessible business history within the tenant, outside the selected report period as needed. Existing customers and subsequent orders are separate. Where first-order eligibility or the source is unproven, report it as unknown rather than assigning it to an ad.

Show canceled orders separately. If the first order was canceled, exclude it from counted acquisitions and keep later orders separate instead of silently substituting one. Report order totals only within a currency, with canceled totals separate. Cost per acquired customer by order is matching ad spend divided by attributed new companies with a non-canceled first order. Show no ratio for zero conversions. Order amounts are CRM order values. Payment and financial payback are deferred, including PR #1438.


## Zernio support confirmation

Zernio Support (Ana, reply to "TikTok Business Messaging referral attribution") confirmed that Zernio acknowledges TikTok im_referral_msg but does not process or store it. TikTok advertiser_id, ad_id and the native conversation_id from the referral are absent from all Zernio webhooks and the Inbox API, and historical referrals are unavailable. Zernio's documented Inbox referral features apply to Meta (Instagram, Facebook and WhatsApp). Reconnection or subscription changes cannot expose these TikTok fields.

The current Zernio Direct transport cannot prove ad-level attribution. Keep the journal's unknown state, separate Ads Manager aggregate statistics from CRM orders, and leave per-ad order metrics unavailable until a verified provider relation exists. Zernio directed feature requests to https://requests.zernio.com/.
