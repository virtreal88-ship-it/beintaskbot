"""Additive support inbox schema; installed in the AI Agents schema transaction."""

def create_schema(conn):
    from tenant_connect_transport import _schema
    _schema(conn)
    with conn.cursor() as cur:
        cur.execute('''CREATE TABLE IF NOT EXISTS saas_support_tickets(
          tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
          id UUID NOT NULL,channel_id UUID NOT NULL,conversation_id TEXT NOT NULL,
          source TEXT NOT NULL CHECK(source IN ('manual','ai_handoff')),
          reason TEXT NOT NULL DEFAULT '',title TEXT NOT NULL DEFAULT '',description TEXT NOT NULL DEFAULT '',
          summary TEXT NOT NULL DEFAULT '',suggestions TEXT NOT NULL DEFAULT '',next_steps TEXT NOT NULL DEFAULT '',
          risk_assessment TEXT NOT NULL DEFAULT '',reply_draft TEXT NOT NULL DEFAULT '',
          priority TEXT NOT NULL DEFAULT 'normal',
          priority_suggestion TEXT NOT NULL DEFAULT '',
          priority_reason TEXT NOT NULL DEFAULT '',response_due_at TIMESTAMPTZ NULL,
          response_due_manual BOOLEAN NOT NULL DEFAULT FALSE,
          summary_state TEXT NOT NULL DEFAULT 'pending' CHECK(summary_state IN ('pending','generating','completed','unavailable')),
          status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','waiting','in_progress','resolved')),
          assigned_to BIGINT NULL,created_by BIGINT NULL,
          created_at TIMESTAMPTZ NOT NULL DEFAULT now(),updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),resolved_at TIMESTAMPTZ NULL,
          PRIMARY KEY(tenant_id,id),
          FOREIGN KEY(tenant_id,channel_id,conversation_id)
            REFERENCES saas_connect_conversations(tenant_id,connect_channel_id,conversation_id) ON DELETE RESTRICT,
          FOREIGN KEY(tenant_id,assigned_to) REFERENCES saas_tenant_members(tenant_id,telegram_id) ON DELETE RESTRICT,
          FOREIGN KEY(tenant_id,created_by) REFERENCES saas_tenant_members(tenant_id,telegram_id) ON DELETE RESTRICT)''')
        from tenant_external_dialog_schema import support_origin
        support_origin(cur)
        # Responsibility is separate from the assigned executor. This is only
        # additive preparation; support authorization remains on its existing
        # policy until every case, consultation and background path is scoped.
        from tenant_scoped_access_schema import migrate_resource_ownership
        migrate_resource_ownership(cur, ('saas_support_tickets',))
        cur.execute('CREATE INDEX IF NOT EXISTS saas_support_queue_idx ON saas_support_tickets(tenant_id,status,assigned_to,created_at)')
        cur.execute('ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ NULL')
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS title TEXT NOT NULL DEFAULT ''")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS completion_outcome TEXT NOT NULL DEFAULT ''")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS completion_note TEXT NOT NULL DEFAULT ''")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS knowledge_candidate_requested BOOLEAN NOT NULL DEFAULT FALSE")
        # Existing rows keep their prior intended scope. The reader distinguishes
        # true episode membership from old attachment/share additions without
        # rewriting history; new cases choose an explicit scope on creation.
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS history_scope TEXT NOT NULL DEFAULT 'legacy'")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS summary_agent_binding TEXT NOT NULL DEFAULT ''")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS summary_scope_hash TEXT NOT NULL DEFAULT ''")
        create_episode_schema(conn)
        create_sla_schema(conn)
        cur.execute('ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS assigned_developer_channel_id UUID NULL')
        cur.execute('ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS assigned_developer_conversation_id TEXT NULL')
        cur.execute('''DO $$ BEGIN
          IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='saas_support_tickets'::regclass AND conname='saas_support_developer_route_fk') THEN
            ALTER TABLE saas_support_tickets ADD CONSTRAINT saas_support_developer_route_fk
              FOREIGN KEY(tenant_id,assigned_developer_channel_id,assigned_developer_conversation_id)
              REFERENCES saas_connect_conversations(tenant_id,connect_channel_id,conversation_id) ON DELETE RESTRICT;
          END IF;
          IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='saas_support_tickets'::regclass AND conname='saas_support_developer_pair_check') THEN
            ALTER TABLE saas_support_tickets ADD CONSTRAINT saas_support_developer_pair_check
              CHECK((assigned_developer_channel_id IS NULL)=(assigned_developer_conversation_id IS NULL));
          END IF;
        END $$''')
        cur.execute("""CREATE TABLE IF NOT EXISTS saas_support_developer_chats(
          tenant_id UUID NOT NULL,ticket_id UUID NOT NULL,id UUID NOT NULL,
          channel_id UUID NOT NULL,conversation_id TEXT NOT NULL,
          opened_by BIGINT NOT NULL,opened_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          closed_by BIGINT,closed_at TIMESTAMPTZ,
          PRIMARY KEY(tenant_id,ticket_id,id),
          FOREIGN KEY(tenant_id,ticket_id) REFERENCES saas_support_tickets(tenant_id,id) ON DELETE CASCADE,
          FOREIGN KEY(tenant_id,channel_id,conversation_id)
            REFERENCES saas_connect_conversations(tenant_id,connect_channel_id,conversation_id) ON DELETE RESTRICT)""")
        cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_support_developer_chat_open_idx
          ON saas_support_developer_chats(tenant_id,ticket_id) WHERE closed_at IS NULL""")
        cur.execute("""CREATE INDEX IF NOT EXISTS saas_support_developer_chat_route_idx
          ON saas_support_developer_chats(tenant_id,channel_id,conversation_id,opened_at)""")
        cur.execute("""CREATE TABLE IF NOT EXISTS saas_support_ticket_dialog_routes(
          tenant_id UUID NOT NULL,ticket_id UUID NOT NULL,channel_id UUID NOT NULL,conversation_id TEXT NOT NULL,
          linked_by BIGINT NOT NULL,linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          PRIMARY KEY(tenant_id,ticket_id,channel_id,conversation_id),
          FOREIGN KEY(tenant_id,ticket_id) REFERENCES saas_support_tickets(tenant_id,id) ON DELETE CASCADE,
          FOREIGN KEY(tenant_id,channel_id,conversation_id)
            REFERENCES saas_connect_conversations(tenant_id,connect_channel_id,conversation_id) ON DELETE RESTRICT,
          FOREIGN KEY(tenant_id,linked_by) REFERENCES saas_tenant_members(tenant_id,telegram_id) ON DELETE RESTRICT)""")
        cur.execute("""DO $$ BEGIN
          IF to_regclass('saas_public_case_shares') IS NOT NULL THEN
            ALTER TABLE saas_public_case_shares ALTER COLUMN group_channel_id DROP NOT NULL,
              ALTER COLUMN group_conversation_id DROP NOT NULL;
          END IF;
        END $$""")
        create_manual_cases_schema(conn)
        cur.execute('''CREATE TABLE IF NOT EXISTS saas_support_completions(
          tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
          request_id UUID NOT NULL,actor_id BIGINT NOT NULL,channel_id UUID NOT NULL,conversation_id TEXT NOT NULL,
          input_hash TEXT NOT NULL,ticket_id UUID NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          PRIMARY KEY(tenant_id,request_id),
          FOREIGN KEY(tenant_id,actor_id) REFERENCES saas_tenant_members(tenant_id,telegram_id) ON DELETE RESTRICT,
          FOREIGN KEY(tenant_id,ticket_id) REFERENCES saas_support_tickets(tenant_id,id) ON DELETE RESTRICT)''')
        cur.execute('''CREATE TABLE IF NOT EXISTS saas_support_events(
          tenant_id UUID NOT NULL,event_key TEXT NOT NULL,ticket_id UUID NOT NULL,
          PRIMARY KEY(tenant_id,event_key),
          FOREIGN KEY(tenant_id,ticket_id) REFERENCES saas_support_tickets(tenant_id,id) ON DELETE CASCADE)''')
        cur.execute('''CREATE TABLE IF NOT EXISTS saas_support_ticket_messages(
          tenant_id UUID NOT NULL,ticket_id UUID NOT NULL,message_id UUID NOT NULL,
          event_key TEXT NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          PRIMARY KEY(tenant_id,ticket_id,message_id),
          FOREIGN KEY(tenant_id,ticket_id) REFERENCES saas_support_tickets(tenant_id,id) ON DELETE CASCADE,
          FOREIGN KEY(message_id) REFERENCES saas_crm_messages(id) ON DELETE CASCADE)''')
        # Durable fan-out intent for newly-created AI cases. This belongs in
        # schema bootstrap, never in the webhook/case mutation transaction.
        cur.execute('''CREATE TABLE IF NOT EXISTS saas_ai_case_developer_dispatches(
          tenant_id UUID NOT NULL, id UUID NOT NULL, case_id UUID NOT NULL, agent_id UUID NOT NULL,
          event_key TEXT NOT NULL, destination_key TEXT NOT NULL, channel_id UUID NULL, conversation_id TEXT NULL,
          owner_id BIGINT NULL, request_id UUID NOT NULL, source_revision BIGINT NULL,
          source_assignment_id UUID NULL, state TEXT NOT NULL DEFAULT 'queued', reason TEXT NOT NULL DEFAULT '',
          consultation_id UUID NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          PRIMARY KEY(tenant_id,id), UNIQUE(tenant_id,event_key,destination_key), UNIQUE(tenant_id,request_id),
          FOREIGN KEY(tenant_id,case_id) REFERENCES saas_support_tickets(tenant_id,id) ON DELETE CASCADE,
          FOREIGN KEY(tenant_id,agent_id) REFERENCES saas_ai_agents(tenant_id,id) ON DELETE CASCADE,
          CHECK(state IN ('queued','preparing','sent','pending','unknown','blocked')) )''')
        cur.execute('ALTER TABLE saas_ai_case_developer_dispatches ADD COLUMN IF NOT EXISTS source_revision BIGINT NULL')
        cur.execute('ALTER TABLE saas_ai_case_developer_dispatches ADD COLUMN IF NOT EXISTS source_assignment_id UUID NULL')
        cur.execute('''CREATE INDEX IF NOT EXISTS saas_support_ticket_messages_order_idx
          ON saas_support_ticket_messages(tenant_id,ticket_id,created_at,message_id)''')

    create_customer_identity_schema(conn)
    create_customer_origin_schema(conn)


def create_customer_origin_schema(conn):
    create_customer_origin_columns(conn)
    create_customer_origin_index(conn)


def create_customer_origin_columns(conn):
    # Existing rows have two NULL links and already satisfy the previous
    # validated constraint. NOT VALID still protects new/updated rows while
    # avoiding a full-table scan under AccessExclusiveLock.
    with conn.cursor() as cur:
        cur.execute("""DO $$ BEGIN
          IF NOT EXISTS(SELECT 1 FROM information_schema.columns
            WHERE table_schema=current_schema() AND table_name='saas_support_tickets'
              AND column_name='customer_contact_id') THEN
            ALTER TABLE saas_support_tickets ADD COLUMN customer_contact_id UUID;
            ALTER TABLE saas_support_tickets ADD COLUMN customer_company_id UUID;
            ALTER TABLE saas_support_tickets DROP CONSTRAINT support_origin_with_deal_check;
            ALTER TABLE saas_support_tickets ADD CONSTRAINT support_origin_with_deal_check CHECK(
              (customer_contact_id IS NULL AND customer_company_id IS NULL AND (
                (deal_origin IS NULL AND external_route_id IS NULL AND channel_id IS NOT NULL AND conversation_id IS NOT NULL)
                OR (deal_origin IS NULL AND external_route_id IS NOT NULL AND channel_id IS NULL AND conversation_id IS NULL)
                OR (deal_origin IS NOT NULL AND jsonb_typeof(deal_origin)='object' AND
                  external_route_id IS NULL AND channel_id IS NULL AND conversation_id IS NULL)))
              OR (customer_contact_id IS NOT NULL AND customer_company_id IS NOT NULL AND
                  deal_origin IS NULL AND external_route_id IS NULL AND channel_id IS NULL AND conversation_id IS NULL)) NOT VALID;
          END IF;
        END $$""")


def create_customer_origin_index(conn):
    with conn.cursor() as cur:
        cur.execute("""CREATE INDEX IF NOT EXISTS saas_support_customer_origin_idx
          ON saas_support_tickets(tenant_id,customer_contact_id,created_at DESC,id DESC)
          WHERE deleted_at IS NULL AND customer_contact_id IS NOT NULL""")


def create_manual_cases_schema(conn):
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS employee_request TEXT NOT NULL DEFAULT ''")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS manual_input_hash TEXT NULL")
        # Preserve the existing route slot for automated handoffs and legacy cases.
        # Explicit employee requests are keyed by their durable support event instead.
        cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_support_dedup_route_idx
          ON saas_support_tickets(tenant_id,channel_id,conversation_id)
          WHERE status<>'resolved' AND completion_outcome<>'test_stopped' AND manual_input_hash IS NULL""")
        cur.execute('DROP INDEX IF EXISTS saas_support_open_route_idx')
        cur.execute("""CREATE INDEX IF NOT EXISTS saas_support_dialog_lookup_idx
          ON saas_support_tickets(tenant_id,channel_id,conversation_id,created_at DESC,id DESC)
          WHERE deleted_at IS NULL""")


def create_customer_identity_schema(conn):
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS customer_display_name TEXT NOT NULL DEFAULT ''")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS customer_phone TEXT NOT NULL DEFAULT ''")


def create_sla_schema(conn):
    """Only the additive support SLA shape; no compatibility or business DML."""
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS risk_assessment TEXT NOT NULL DEFAULT ''")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS reply_draft TEXT NOT NULL DEFAULT ''")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS priority TEXT NOT NULL DEFAULT 'normal'")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS priority_suggestion TEXT NOT NULL DEFAULT ''")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS priority_reason TEXT NOT NULL DEFAULT ''")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS response_due_at TIMESTAMPTZ NULL")
        cur.execute("ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS response_due_manual BOOLEAN NOT NULL DEFAULT FALSE")
        cur.execute('''DO $$ BEGIN
          IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='saas_support_tickets'::regclass AND conname='saas_support_priority_check') THEN
            ALTER TABLE saas_support_tickets ADD CONSTRAINT saas_support_priority_check CHECK(priority IN ('low','normal','high','urgent'));
          END IF;
          IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='saas_support_tickets'::regclass AND conname='saas_support_priority_suggestion_check') THEN
            ALTER TABLE saas_support_tickets ADD CONSTRAINT saas_support_priority_suggestion_check CHECK(priority_suggestion IN ('','low','normal','high','urgent'));
          END IF;
        END $$''')
        cur.execute('''CREATE TABLE IF NOT EXISTS saas_support_sla_policies(
          tenant_id UUID PRIMARY KEY REFERENCES saas_tenants(id) ON DELETE CASCADE,
          response_hours JSONB NOT NULL DEFAULT '{}'::jsonb,
          updated_by BIGINT NULL,updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          FOREIGN KEY(tenant_id,updated_by) REFERENCES saas_tenant_members(tenant_id,telegram_id) ON DELETE RESTRICT)''')
        cur.execute('CREATE INDEX IF NOT EXISTS saas_support_attention_idx ON saas_support_tickets(tenant_id,status,priority,response_due_at)')


def create_episode_schema(conn):
    """Additive, no backfill and no lifecycle transition of historical cases."""
    with conn.cursor() as cur:
        cur.execute('ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS dialog_episode_id UUID NULL')
        cur.execute('ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS history_started_at TIMESTAMPTZ NULL')
        cur.execute('ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS history_frozen_at TIMESTAMPTZ NULL')
        cur.execute('ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS original_description TEXT NULL')
