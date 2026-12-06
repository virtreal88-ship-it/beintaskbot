# TikTok comments through Zernio: coverage and rollout

The current CRM list reads a local webhook-backed journal. It only knows about
posts and replies received in signed events, not the full connected account.
The API reports `coverage=observed_only` and `sync_complete=false` explicitly.

## Read recovery (provider API; not implemented by this slice)

1. On the exact opted-in account, verify the current connection lane and comment
   read scope before scheduling recovery. Discover Zernio-authored and synced
   native posts separately using [List posts](https://docs.zernio.com/posts/list-posts)
   with the exact account, TikTok filter, and `source=zernio` or `source=external`.
   For external posts, use numbered page/limit pagination and stop if coverage
   cannot be proven. The service documents a bounded synced history, not all
   historical TikTok videos. Confirm native posts on this account with a
   read-only result before assuming coverage. Deduplicate by exact native TikTok
   video ID, never by title, caption, link text, or Zernio's internal post ID.
2. [TikTok Inbox](https://docs.zernio.com/platforms/tiktok/inbox) reads comments by
   native TikTok video ID. Follow the response cursor for roots and separately for
   each `commentId` branch. Three inline replies are not the whole branch. Keep
   bounded task/page quotas and checkpoint exact account/post/branch/cursor,
   deduplicate, and flag incomplete pagination; no automatic reply on imports.
   Signed events remain the real-time source. The [changelog](https://docs.zernio.com/changelog)
   documents a provider cache (up to 10 minutes) on comment reads; missing items
   never imply deletion or expose a reason to retry a public write.
3. Read image comments when a validated provider attachment declares image type;
   raw URLs do not become arbitrary client assets or backend fetch inputs.
   Advertised commenter metadata is sparse: a portable author ID does not prove
   display name, avatar, ownership, or a matching Direct user.
4. [TikTok Ads](https://docs.zernio.com/platforms/tiktok-ads) uses a separate
   `/v1/ads/{adId}/comments` family, including dark posts, with separately proven
   account/advertiser/creative permissions. Never send an ordinary video ID
   to Ads endpoints or use ordinary comment proof for ad moderation.

## Public replies and moderation

This slice supplies an additive, operator-provisioned queue migration, exact
owner authorization and an **unregistered** queue-only HTTP controller factory.
It does not read/write external credentials, mount a production mutation route,
call Zernio, expose UI buttons, or deliver comments. Enabled read and reply
flags, matching same-origin owner scope, current binding, a proven native
ordinary comment from an active-generation signed event, and an explicit exact
provider capability gate are all mandatory. Reply work cannot be dispatched
again after becoming submitted or unknown. A confirmed receipt ID matches an
own echo only for the same current generation and post. The webhook may lack
ownership, so neither an unknown author nor an unconfirmed echo may trigger
a reply; automated comments are not enabled.

Before mounting: choose a least-privilege write credential, verify current
provider permissions and account/post/author capability, connect the one-shot
dispatcher with a positive receipt contract, return authoritative states,
track unresolved submissions without automatic retries, and add UI availability
per action. Perform the first real public test only on an agreed test thread.
Also cover top-level public comment creation, reply, like, hide/unhide,
top-level pin/unpin, and own-comment deletion independently against the provider.
Expose unlike/other operations only as documented for TikTok and verified on the
account; never offer foreign deletion on the organic path. No TikTok
comment-to-Direct automation is in scope.
