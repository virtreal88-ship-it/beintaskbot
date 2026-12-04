# Instagram Direct voice attachments

Meta can acknowledge a voice message sent by the CRM and later return an empty attachment list for its message ID. For new accepted outgoing audio, the gateway keeps the verified upload on the existing private Instagram volume for up to **24 hours**. It keeps at most **128 MiB of encrypted audio** and **256 attachments** per source. The oldest copies expire first when either limit is reached. Each upload is limited to 25 MiB.

The gateway encrypts each copy with AES-256-GCM using a random nonce and a key derived from the source session key. The authenticated metadata binds the file to its company, source, account, generation, peer, thread, provider message, attachment key and accepted operator request. CRM playback, download and manual transcription use the existing permission checks. A failure to retain a copy leaves the delivery receipt intact. A repeated request reads that receipt.

Expiration stops access immediately. The gateway removes expired copies at startup and once per minute while running. A verified deletion, account disconnect or invalidated conversation also revokes the copy. Starting with the provider disabled clears retained audio. When rolling back to a version without the cleanup job, the deployment operator should clear `retained_voice` with SQLite secure deletion enabled once the previous version is serving traffic. Existing history and send receipts live in separate tables.

Incoming voice attachments use the official API’s approved media URLs. An older outgoing clip with no provider URL and no retained upload will remain unavailable.
