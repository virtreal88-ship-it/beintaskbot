"""Additive native CRM contacts, independent of Kommo IDs."""
def migrate_native_contacts(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_native_contacts (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        display_name TEXT NOT NULL,
        phone TEXT NOT NULL DEFAULT '',
        email TEXT NOT NULL DEFAULT '',
        archived_at TIMESTAMPTZ NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        CHECK (length(trim(display_name)) > 0)
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_contacts_tenant_idx
        ON saas_crm_native_contacts(tenant_id, updated_at DESC)""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_contacts_phone_exact_idx
        ON saas_crm_native_contacts(tenant_id,regexp_replace(phone,'[^0-9]','','g'),id)
        WHERE archived_at IS NULL AND phone<>''""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_crm_native_contacts_tenant_id_idx
        ON saas_crm_native_contacts(tenant_id,id)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_native_companies (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        name TEXT NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 240),
        phone TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
        responsible_id BIGINT NULL,
        archived_at TIMESTAMPTZ NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        FOREIGN KEY (tenant_id,responsible_id) REFERENCES saas_tenant_members(tenant_id,telegram_id)
    )""")
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS saas_crm_native_companies_tenant_id_idx ON saas_crm_native_companies(tenant_id,id)")
    cur.execute("ALTER TABLE saas_crm_native_companies ADD COLUMN IF NOT EXISTS work_started_on DATE")
    cur.execute("ALTER TABLE saas_crm_native_companies ADD COLUMN IF NOT EXISTS work_started_on_set BOOLEAN NOT NULL DEFAULT FALSE")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_companies_started_idx
        ON saas_crm_native_companies(tenant_id, work_started_on)
        WHERE archived_at IS NULL AND work_started_on IS NOT NULL""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_companies_phone_exact_idx
        ON saas_crm_native_companies(tenant_id,regexp_replace(phone,'[^0-9]','','g'),id)
        WHERE archived_at IS NULL AND phone<>''""")
    cur.execute("CREATE INDEX IF NOT EXISTS saas_crm_native_companies_search_idx ON saas_crm_native_companies(tenant_id,lower(name)) WHERE archived_at IS NULL")
    cur.execute("ALTER TABLE saas_crm_native_contacts ADD COLUMN IF NOT EXISTS company_id UUID NULL")
    cur.execute("ALTER TABLE saas_crm_native_contacts DROP CONSTRAINT IF EXISTS saas_crm_native_contacts_company_fk")
    cur.execute("ALTER TABLE saas_crm_native_contacts ADD CONSTRAINT saas_crm_native_contacts_company_fk FOREIGN KEY(tenant_id,company_id) REFERENCES saas_crm_native_companies(tenant_id,id)")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_native_contact_company_links (
        tenant_id UUID NOT NULL, contact_id UUID NOT NULL, company_id UUID NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, contact_id, company_id),
        FOREIGN KEY (tenant_id, contact_id) REFERENCES saas_crm_native_contacts(tenant_id,id) ON DELETE CASCADE,
        FOREIGN KEY (tenant_id, company_id) REFERENCES saas_crm_native_companies(tenant_id,id) ON DELETE CASCADE
    )""")
    # A provider identity is distinct from a display name.  Keep a tenant
    # scoped identity map so the same verified WhatsApp number across channels
    # resolves to one native contact without merging on names.
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_native_contact_identities (
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        identity_type TEXT NOT NULL,
        identity_value TEXT NOT NULL,
        contact_id UUID NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,identity_type,identity_value),
        FOREIGN KEY (tenant_id,contact_id) REFERENCES saas_crm_native_contacts(tenant_id,id) ON DELETE CASCADE
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_native_contact_conversations (
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        provider TEXT NOT NULL,
        channel_id UUID NOT NULL,
        conversation_id TEXT NOT NULL,
        contact_id UUID NOT NULL,
        first_message_id TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,provider,channel_id,conversation_id),
        FOREIGN KEY (tenant_id,contact_id) REFERENCES saas_crm_native_contacts(tenant_id,id) ON DELETE CASCADE
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_native_deals (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        contact_id UUID NULL,
        title TEXT NOT NULL,
        pipeline_id TEXT NOT NULL,
        stage_id TEXT NOT NULL,
        responsible_id BIGINT NULL,
        channel_id UUID NULL,
        conversation_id TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '',
        archived_at TIMESTAMPTZ NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        FOREIGN KEY (tenant_id,contact_id) REFERENCES saas_crm_native_contacts(tenant_id,id),
        FOREIGN KEY (tenant_id,pipeline_id,stage_id)
          REFERENCES saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id),
        FOREIGN KEY (tenant_id,responsible_id)
          REFERENCES saas_tenant_members(tenant_id,telegram_id),
        CHECK (length(trim(title)) > 0),
        CHECK ((channel_id IS NULL AND conversation_id='') OR (channel_id IS NOT NULL AND conversation_id<>''))
    )""")
    cur.execute("ALTER TABLE saas_crm_native_deals ADD COLUMN IF NOT EXISTS company_id UUID NULL")
    cur.execute("ALTER TABLE saas_crm_native_deals ADD COLUMN IF NOT EXISTS dialog_phone TEXT NOT NULL DEFAULT ''")
    cur.execute("ALTER TABLE saas_crm_native_deals ADD COLUMN IF NOT EXISTS client_name_override TEXT, ADD COLUMN IF NOT EXISTS client_phone_override TEXT, ADD COLUMN IF NOT EXISTS budget TEXT")
    cur.execute("ALTER TABLE saas_crm_native_deals DROP CONSTRAINT IF EXISTS saas_crm_native_deals_company_fk")
    cur.execute("ALTER TABLE saas_crm_native_deals ADD CONSTRAINT saas_crm_native_deals_company_fk FOREIGN KEY(tenant_id,company_id) REFERENCES saas_crm_native_companies(tenant_id,id)")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_deals_tenant_idx
        ON saas_crm_native_deals(tenant_id,updated_at DESC) WHERE archived_at IS NULL""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_deals_phone_exact_idx
        ON saas_crm_native_deals(tenant_id,regexp_replace(dialog_phone,'[^0-9]','','g'),id)
        WHERE archived_at IS NULL AND dialog_phone<>''""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_deals_company_idx
        ON saas_crm_native_deals(tenant_id,company_id,updated_at DESC) WHERE archived_at IS NULL""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_crm_native_deals_chat_unique
        ON saas_crm_native_deals(tenant_id,channel_id,conversation_id)
        WHERE archived_at IS NULL AND channel_id IS NOT NULL""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_crm_native_deals_tenant_id_idx
        ON saas_crm_native_deals(tenant_id,id)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_native_tasks (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        deal_id UUID NOT NULL,
        contact_id UUID NULL,
        channel_id UUID NULL,
        conversation_id TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL,
        due_at TIMESTAMPTZ NULL,
        responsible_id BIGINT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','completed')),
        created_by BIGINT NULL,
        idempotency_key TEXT NOT NULL DEFAULT '',
        archived_at TIMESTAMPTZ NULL,
        completed_at TIMESTAMPTZ NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        FOREIGN KEY (tenant_id,deal_id) REFERENCES saas_crm_native_deals(tenant_id,id),
        FOREIGN KEY (tenant_id,contact_id) REFERENCES saas_crm_native_contacts(tenant_id,id),
        FOREIGN KEY (tenant_id,responsible_id) REFERENCES saas_tenant_members(tenant_id,telegram_id),
        FOREIGN KEY (tenant_id,created_by) REFERENCES saas_tenant_members(tenant_id,telegram_id),
        CHECK (length(trim(text)) > 0),
        CHECK ((channel_id IS NULL AND conversation_id='') OR (channel_id IS NOT NULL AND conversation_id<>''))
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_native_task_dialog_routes (
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        task_id UUID NOT NULL REFERENCES saas_crm_native_tasks(id) ON DELETE CASCADE,
        contact_id UUID NOT NULL,
        phone TEXT NOT NULL,
        channel_id UUID NOT NULL,
        conversation_id TEXT NOT NULL,
        lead_id BIGINT NOT NULL,
        linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,task_id,contact_id,phone,channel_id,conversation_id),
        FOREIGN KEY (tenant_id,contact_id) REFERENCES saas_crm_native_contacts(tenant_id,id) ON DELETE CASCADE
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_composed_deal_routes (
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        deal_source TEXT NOT NULL CHECK (deal_source IN ('native','kommo','kommo_task')),
        deal_id TEXT NOT NULL, account_id TEXT NOT NULL, generation TEXT NOT NULL,
        contact_id UUID NOT NULL, phone TEXT NOT NULL, channel_id UUID NOT NULL,
        conversation_id TEXT NOT NULL, lead_id BIGINT NOT NULL,
        linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,deal_source,deal_id,account_id,generation,channel_id,conversation_id),
        FOREIGN KEY (tenant_id,contact_id) REFERENCES saas_crm_native_contacts(tenant_id,id) ON DELETE CASCADE
    )""")
    cur.execute("ALTER TABLE saas_crm_native_tasks ALTER COLUMN deal_id DROP NOT NULL")
    cur.execute("""ALTER TABLE saas_crm_native_tasks
        ADD COLUMN IF NOT EXISTS company_id UUID NULL,
        ADD COLUMN IF NOT EXISTS operator_company_ref JSONB NULL,
        ADD COLUMN IF NOT EXISTS origin JSONB NOT NULL DEFAULT '{}'::jsonb,
        ADD COLUMN IF NOT EXISTS creation_reason TEXT NOT NULL DEFAULT '',
        ADD COLUMN IF NOT EXISTS resolution TEXT NOT NULL DEFAULT '',
        ADD COLUMN IF NOT EXISTS priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low','normal','high','urgent')),
        ADD COLUMN IF NOT EXISTS creation_fingerprint TEXT,
        ADD COLUMN IF NOT EXISTS sales_handoff JSONB NULL,
        ADD COLUMN IF NOT EXISTS sales_route_key TEXT NULL,
        ADD COLUMN IF NOT EXISTS sales_evidence_key TEXT NULL,
        ADD COLUMN IF NOT EXISTS sales_rule_id UUID NULL,
        ADD COLUMN IF NOT EXISTS sales_outcome TEXT NULL CHECK
          (sales_outcome IN ('contacted','no_answer','interested','callback','demo','declined','deal_linked'))""")
    cur.execute("""DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='saas_crm_native_tasks'::regclass
          AND conname='saas_native_task_company_fk') THEN
        ALTER TABLE saas_crm_native_tasks ADD CONSTRAINT saas_native_task_company_fk
          FOREIGN KEY(tenant_id,company_id) REFERENCES saas_crm_native_companies(tenant_id,id);
      END IF;
    END $$""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_crm_native_tasks_sales_evidence_idx
      ON saas_crm_native_tasks(tenant_id,sales_evidence_key)
      WHERE sales_evidence_key IS NOT NULL""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_crm_native_tasks_sales_route_idx
      ON saas_crm_native_tasks(tenant_id,sales_route_key)
      WHERE archived_at IS NULL AND status='open' AND sales_route_key IS NOT NULL""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_tasks_sales_rule_idx
      ON saas_crm_native_tasks(tenant_id,sales_rule_id,created_at DESC,id)
      WHERE sales_rule_id IS NOT NULL""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_tasks_case_idx
      ON saas_crm_native_tasks(tenant_id,(origin->>'id'),created_at DESC)
      WHERE archived_at IS NULL AND origin->>'kind'='case'""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_tasks_route_idx
      ON saas_crm_native_tasks(tenant_id,channel_id,conversation_id)
      WHERE archived_at IS NULL AND channel_id IS NOT NULL""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_tasks_contact_idx
      ON saas_crm_native_tasks(tenant_id,contact_id,created_at DESC)
      WHERE archived_at IS NULL AND contact_id IS NOT NULL""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_tasks_company_idx
      ON saas_crm_native_tasks(tenant_id,company_id,created_at DESC)
      WHERE archived_at IS NULL AND company_id IS NOT NULL""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_crm_native_tasks_idempotency_idx
        ON saas_crm_native_tasks(tenant_id,idempotency_key) WHERE idempotency_key<>''""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_tasks_list_idx
        ON saas_crm_native_tasks(tenant_id,responsible_id,status,due_at) WHERE archived_at IS NULL""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_tasks_contact_idx
        ON saas_crm_native_tasks(tenant_id,contact_id,due_at) WHERE archived_at IS NULL""")
    # This is independent of the provider conversation ID: entering a client
    # number for a group cannot change the message recipient.
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_native_dialog_contacts (
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        provider TEXT NOT NULL CHECK(provider IN ('connect','kommo')),
        lead_id BIGINT NOT NULL,
        channel_id TEXT NOT NULL,
        conversation_id TEXT NOT NULL,
        contact_id UUID NOT NULL,
        customer_phone TEXT NOT NULL,
        created_by BIGINT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY(tenant_id,provider,lead_id,channel_id,conversation_id),
        FOREIGN KEY(tenant_id,contact_id) REFERENCES saas_crm_native_contacts(tenant_id,id) ON DELETE CASCADE,
        FOREIGN KEY(tenant_id,created_by) REFERENCES saas_tenant_members(tenant_id,telegram_id),
        CHECK(length(customer_phone) BETWEEN 8 AND 16)
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_dialog_contacts_phone_idx
        ON saas_crm_native_dialog_contacts(tenant_id,regexp_replace(customer_phone,'[^0-9]','','g'))""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_native_dialog_contacts_contact_idx
        ON saas_crm_native_dialog_contacts(tenant_id,contact_id)""")
