# Ciphertext-only backup proposal (synthetic only)

The actual shared Worker SQL role is postgres and can read across schemas.
Platform AES-at-rest protects disks, not a query run by that role. Do not use the
plaintext sender/receiver or earlier schema. This is a separate path and must
not be confused with the ordinary tenant-authorized CRM history import.

The exact legacy Sandbox has OpenSSL but no age, age-keygen or Go. No package,
paid resource or new service was installed. A separately approved and pinned
age distribution is an alternative. Stock OpenSSL 3.x CMS prototype uses
AuthEnvelopedData with AES-256-GCM and RSA-OAEP/SHA-256/MGF1-SHA-256. Confirm
the Sandbox's exact OpenSSL version/support with synthetic data first.

1. Owner designates an approved offline recovery operator and location that is
   independent of both Worker and old Sandbox. Create a dedicated RSA recipient
   identity locally in that location under existing key-management controls
   (3072 bits or stronger); verify restore independently on synthetic data.
   The prototype expects a mode-0600 PEM key for offline restore. A production
   identity should be independently protected/escrowed and should never be
   entered in chat, a Railway secret, GitHub, or either application container.
   Distribute only the public PEM and check its DER SHA256 via a trusted path.
2. Source operator checks exact tenant and account and known SHA256 digests for
   manifest and SQLite. Seal inside the own Sandbox with the public cert only.
   Source plaintext remains protected and must not leave the Sandbox through
   this backup path. Only the ciphertext can be transferred. Record a separately
   approved random backup UUID, cipher checksum/size, recipient public fingerprint,
   scope and deadline in a trusted, restricted operational record.
3. Use the one-shot mTLS uploader/receiver in tiktok-archive-ciphertext-transfer.py that only accepts
   ciphertext. The receiver validates expected wire hash, port, mutual certificate
   and requested size before SQL, and uses binary COPY to a transient ciphertext
   table, then a checked transaction into tiktok_encrypted_backup. Neither host
   gets the decryption key. Do not repurpose tiktok-archive-transfer.py receive:
   that protocol handles a plaintext archive.
4. Retry only the same ciphertext and backup UUID after checking the exact
   receipt. For a same-UUID row require exact scope, length, ciphertext digest,
   public recipient fingerprint, and deadline; if different, fail closed.
   Do not reseal a retry (randomized encryption gives different ciphertext).
   SQL constraints are integrity checks, not evidence of confidentiality or
   authenticity against SQL superuser. A privileged database user can delete
   or replace ciphertext; independent receipt and source retention are still
   essential. CMS recipient encryption is not a sender signature.
5. Validate recovery in the independently approved off-runtime environment:
   verify the wire hash, authenticated decryption, exact known source SHA256s,
   expected tenant/account, SQLite integrity and retention. Never treat a DB row
   receipt as proof of actual decryptability; recovery is a separate gate.
   Unverified OpenSSL output is held only in memory and discarded on failure.
   Only authorized successful restore writes plaintext (0700/0600).
6. Live upload, exact permission/log approval, production
   escrow, retention deletion and independent recovery exercise are not done.
   No old transport stop or scope sharing is authorized by this prototype.
