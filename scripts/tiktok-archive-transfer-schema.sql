-- Review and provision separately, as the approved private backup role.
-- Never expose this schema through the CRM runtime or a public API.
BEGIN;
CREATE SCHEMA zernio_archive_private;
REVOKE ALL ON SCHEMA zernio_archive_private FROM PUBLIC;
CREATE TABLE zernio_archive_private.tiktok_backup (
    tenant_id uuid NOT NULL,
    account_id uuid NOT NULL,
    archive_sha256 text NOT NULL,
    manifest_sha256 text NOT NULL,
    retain_until timestamptz NOT NULL,
    captured_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
    manifest bytea NOT NULL,
    archive bytea NOT NULL,
    PRIMARY KEY(tenant_id,account_id,archive_sha256,manifest_sha256),
    CHECK (archive_sha256=encode(sha256(archive),'hex')),
    CHECK (manifest_sha256=encode(sha256(manifest),'hex')),
    CHECK (octet_length(manifest) BETWEEN 1 AND 256000),
    CHECK (octet_length(archive) BETWEEN 1 AND 8388608),
    CHECK (retain_until BETWEEN captured_at AND captured_at + interval '14 days 5 minutes')
);
REVOKE ALL ON zernio_archive_private.tiktok_backup FROM PUBLIC;
COMMIT;
