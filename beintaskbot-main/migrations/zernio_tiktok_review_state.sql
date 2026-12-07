-- Opt-in TikTok evaluation only. Does not enable flags or send a message.
CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_review_state (
    tenant_id uuid NOT NULL,
    source_id uuid NOT NULL,
    account_id text NOT NULL,
    incarnation uuid NOT NULL,
    conversation_id text NOT NULL,
    actor bigint NOT NULL CHECK (actor > 0),
    agent_id uuid NOT NULL,
    agent_version bigint NOT NULL CHECK (agent_version > 0),
    revision bigint NOT NULL CHECK (revision > 0),
    active boolean NOT NULL,
    resume_after timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,source_id,account_id,incarnation,conversation_id),
    FOREIGN KEY (tenant_id,source_id,account_id,incarnation,conversation_id)
        REFERENCES saas_zernio_tiktok_direct_work
            (tenant_id,source_id,account_id,incarnation,conversation_id) ON DELETE CASCADE
);
