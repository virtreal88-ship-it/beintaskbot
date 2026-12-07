# Zernio TikTok: manual public replies

This slice extends the Comments pane for the owner and employees assigned to
the exact TikTok source with existing Dialogues view permission. Posting a
public reply also requires existing Dialogues update permission. A private
Direct claim is not a prerequisite for the public inbox. This does not grant
new employee permissions, reply automatically, open Direct, or offer moderation.
Imported-only history remains read-only. Existing read flags continue to work
without any of the write flags.

Every press checks the current caller, selected TikTok source and generation,
and the exact signed organic target before contacting Zernio. A bounded
provider read checks account, post, parent/branch, comment, author, and reply
availability. Missing authority, an own comment, a hidden comment, an ad or
an absent exact match does not permit sending. An absent webhook owner flag
is never evidence of a different author. The provider permission check runs
outside the database transaction; the signed target and retirement fence are
checked again before a durable one-time permit is committed.

A confirmed response follows the [reply endpoint documentation](https://docs.zernio.com/comments/reply-to-inbox-post):
the synchronous response to that exact POST must contain true success,
true isReply and a distinct native comment ID. A contradictory scope echo
or missing positive reply receipt does not count as confirmation. Unknown
provider outcomes are never automatically replayed, even with a new request
ID. On success the UI re-reads that comment's replies; a stale upstream GET
page is not proof that the reply was not posted.

## Enable only after review

- Verify write permission in a dedicated Zernio credential limited to the
  approved TikTok profile (not the shared, read or Direct credential).
  Verify the exact account association, organic write access, and the current
  live response metadata; use only an agreed test thread for a live write.
- Apply the additive `tenant_zernio_public_reply.migrate(cur)` migration out of
  band. The GET and POST never create or change their table schema.
- Provision the credential privately as `ZERNIO_TIKTOK_COMMENT_WRITE_API_KEY`.
  Enable `ZERNIO_TIKTOK_PUBLIC_REPLY_ENABLED` and
  `ZERNIO_TIKTOK_PUBLIC_REPLY_DISPATCH_ENABLED` only after approval and store
  `ZERNIO_TIKTOK_PUBLIC_REPLY_SCOPE_SHA256` from the reviewed scope and credential
  using `approval_fingerprint(scope, key)`. Remove either flag to stop new
  public replies. Do not reset unknown/submitted rows to make them retry.
