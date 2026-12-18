"""Additive PostgreSQL migration slice; executed inside the shared transaction."""

from tenant_crm_deletion_schema import migrate_crm_deletions
from tenant_crm_identity_schema import migrate_crm_identity_schema
from tenant_crm_native_schema import migrate_native_contacts
from tenant_crm_relation_schema import migrate_relation_schema
from tenant_crm_scalar_schema import migrate_scalar_schema
from tenant_crm_sync_history_schema import migrate_history_indexes
from tenant_beinsystems_operator_schema import migrate_operator_identity_links
from tenant_deal_dialog_link_schema import migrate as migrate_deal_dialog_links

def migrate_crm_schema(cur) -> None:
    from tenant_board_columns import migrate as migrate_board_columns
    from tenant_kommo_board_provenance import migrate as migrate_board_provenance
    migrate_board_provenance(cur)
    from tenant_kommo_task_offline_archive import migrate as migrate_kommo_task_archives
    migrate_kommo_task_archives(cur)
    from tenant_kommo_local_state import migrate as migrate_local_kommo
    migrate_local_kommo(cur)
    from tenant_task_purge_marker import migrate as migrate_task_purge_marker
    migrate_task_purge_marker(cur)
    from tenant_lead_purge_marker import migrate as migrate_lead_purge_marker
    migrate_lead_purge_marker(cur)
    from tenant_kommo_message_purge_marker import migrate as migrate_kommo_message_purge_marker
    migrate_kommo_message_purge_marker(cur)
    from tenant_retained_kommo_chat_scope import migrate as migrate_retained_kommo_chat
    migrate_retained_kommo_chat(cur)
    from tenant_task_customer import migrate as migrate_task_customer
    migrate_task_customer(cur)
    from tenant_task_deal_binding import migrate as migrate_task_deal_binding
    migrate_task_deal_binding(cur)
    migrate_board_columns(cur)
    migrate_crm_identity_schema(cur)
    migrate_native_contacts(cur)
    from tenant_native_final_stages import migrate as migrate_final_stages
    migrate_final_stages(cur)
    from tenant_moizvonki_calls import migrate as migrate_moizvonki
    migrate_moizvonki(cur)
    migrate_relation_schema(cur)
    migrate_deal_dialog_links(cur)
    migrate_scalar_schema(cur)
    migrate_history_indexes(cur)
    migrate_operator_identity_links(cur)
    from tenant_dialog_company_set import migrate as migrate_dialog_companies
    migrate_dialog_companies(cur)
    from tenant_task_operator_kommo import migrate as migrate_task_operator_companies
    migrate_task_operator_companies(cur)
    from tenant_dialog_quick_reply_schema import migrate as migrate_quick_reply_dismissals
    migrate_quick_reply_dismissals(cur)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS crm_linear_news (
            id UUID PRIMARY KEY,
            source_issue_id TEXT NOT NULL UNIQUE,
            identifier TEXT NOT NULL DEFAULT '',
            project_key TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            body TEXT NOT NULL DEFAULT '',
            account TEXT NOT NULL DEFAULT '',
            environment TEXT NOT NULL DEFAULT '',
            source_created_at TIMESTAMPTZ NULL,
            done_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL,
            source_url TEXT NOT NULL DEFAULT '',
            raw JSONB NOT NULL DEFAULT '{}'::jsonb,
            telegram_message_id BIGINT NULL,
            telegram_published_at TIMESTAMPTZ NULL,
            approval_status TEXT NOT NULL DEFAULT 'approved',
            media_url TEXT NOT NULL DEFAULT '',
            media_type TEXT NOT NULL DEFAULT '',
            reviewed_at TIMESTAMPTZ NULL,
            first_published_at TIMESTAMPTZ NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    # Keep existing installations compatible with the Telegram news
    # publisher without requiring a destructive migration.
    cur.execute("ALTER TABLE crm_linear_news ADD COLUMN IF NOT EXISTS telegram_message_id BIGINT NULL")
    cur.execute("ALTER TABLE crm_linear_news ADD COLUMN IF NOT EXISTS telegram_published_at TIMESTAMPTZ NULL")
    cur.execute("ALTER TABLE crm_linear_news ADD COLUMN IF NOT EXISTS approval_status TEXT NOT NULL DEFAULT 'approved'")
    cur.execute("ALTER TABLE crm_linear_news ADD COLUMN IF NOT EXISTS media_url TEXT NOT NULL DEFAULT ''")
    cur.execute("ALTER TABLE crm_linear_news ADD COLUMN IF NOT EXISTS media_type TEXT NOT NULL DEFAULT ''")
    cur.execute("ALTER TABLE crm_linear_news ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ NULL")
    cur.execute("ALTER TABLE crm_linear_news ADD COLUMN IF NOT EXISTS first_published_at TIMESTAMPTZ NULL")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS saas_tenant_webhook_events (
            tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
            fingerprint TEXT NOT NULL,
            received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, fingerprint)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS crm_linear_news_migrations (
            migration_key TEXT PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS saas_crm_deals_list_idx ON saas_crm_deals(tenant_id, pipeline_id, status_id, last_message_at DESC NULLS LAST, synced_at DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS saas_crm_tasks_list_idx ON saas_crm_tasks(tenant_id, responsible_id, completed, due_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS saas_crm_messages_list_idx ON saas_crm_messages(tenant_id, kommo_lead_id, happened_at DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS saas_notifications_list_idx ON saas_tenant_notifications(tenant_id, telegram_id, read_at, created_at DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS crm_linear_news_project_idx ON crm_linear_news(project_key, done_at DESC)")
    cur.execute("CREATE INDEX IF NOT EXISTS crm_linear_news_expiry_idx ON crm_linear_news(expires_at)")
    migrate_crm_deletions(cur)

    from tenant_scoped_access_schema import migrate_scoped_access_schema
    migrate_scoped_access_schema(cur)
