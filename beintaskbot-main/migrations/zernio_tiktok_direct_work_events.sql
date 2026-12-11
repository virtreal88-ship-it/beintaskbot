-- Apply alongside the TikTok system-event release. Contains no message text.
CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_direct_work_events (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    source_id uuid NOT NULL,
    account_id text NOT NULL,
    incarnation uuid NOT NULL,
    conversation_id text NOT NULL,
    actor_id bigint NOT NULL,
    action text NOT NULL CHECK (action IN ('accept','close','dismiss','start')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (tenant_id,source_id,account_id,conversation_id)
      REFERENCES saas_zernio_tiktok_conversations(tenant_id,source_id,account_id,conversation_id)
      ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS zernio_tiktok_direct_work_events_route_idx
  ON saas_zernio_tiktok_direct_work_events
    (tenant_id,source_id,account_id,incarnation,conversation_id,created_at,id);

-- Upgrades of existing TikTok installations also need per-employee read cursors.
CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_dialog_reads(
    tenant_id uuid NOT NULL, source_id uuid NOT NULL, account_id text NOT NULL,
    incarnation uuid NOT NULL, conversation_id text NOT NULL, actor bigint NOT NULL,
    observed_at timestamptz NOT NULL, message_id text NOT NULL,
    PRIMARY KEY(tenant_id,source_id,account_id,incarnation,conversation_id,actor),
    FOREIGN KEY(tenant_id,source_id,account_id) REFERENCES
        saas_zernio_tiktok_bindings(tenant_id,source_id,account_id) ON DELETE CASCADE
);
