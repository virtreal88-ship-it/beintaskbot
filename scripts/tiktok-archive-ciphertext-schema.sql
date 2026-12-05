-- Review only. This must never be deployed by the legacy plaintext transfer.
-- No customer-domain content, manifest, plain SQLite or decryption keys here.
BEGIN;
CREATE SCHEMA IF NOT EXISTS zernio_archive_private;
REVOKE ALL ON SCHEMA zernio_archive_private FROM PUBLIC;
CREATE TABLE zernio_archive_private.tiktok_encrypted_backup (
    backup_id uuid PRIMARY KEY, -- preapproved opaque operation ID; retry exact ciphertext under same ID
    tenant_id uuid NOT NULL,
    account_id uuid NOT NULL,
    recipient_cert_sha256 text NOT NULL CHECK (recipient_cert_sha256 ~ '^[0-9a-f]{64}$'),
    ciphertext_sha256 text NOT NULL,
    retain_until timestamptz NOT NULL,
    captured_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
    ciphertext bytea NOT NULL,
    CHECK (ciphertext_sha256 = encode(sha256(ciphertext), 'hex')),
    CHECK (octet_length(ciphertext) BETWEEN 1 AND 8677392),
    CHECK (retain_until BETWEEN captured_at AND captured_at + interval '14 days 5 minutes')
);
REVOKE ALL ON zernio_archive_private.tiktok_encrypted_backup FROM PUBLIC;
COMMIT;
