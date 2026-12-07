"""External source identity and document relations, never a message store."""
def migrate(cur):
    cur.execute('''CREATE TABLE IF NOT EXISTS saas_external_dialog_routes(
      tenant_id UUID NOT NULL REFERENCES saas_tenants(id),id UUID NOT NULL,
      provider TEXT NOT NULL,account_id UUID NOT NULL,thread_id TEXT NOT NULL,
      peer_id TEXT NOT NULL,source_revision TEXT NOT NULL,confirmed_phone TEXT NOT NULL DEFAULT '',
      PRIMARY KEY(tenant_id,id),UNIQUE(tenant_id,provider,account_id,thread_id,source_revision))''')
    cur.execute('''CREATE TABLE IF NOT EXISTS saas_external_dialog_documents(
      tenant_id UUID NOT NULL,route_id UUID NOT NULL,kind TEXT NOT NULL,id UUID NOT NULL,
      created_by BIGINT NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY(tenant_id,route_id,kind,id),
      FOREIGN KEY(tenant_id,route_id) REFERENCES saas_external_dialog_routes(tenant_id,id),
      FOREIGN KEY(tenant_id,created_by) REFERENCES saas_tenant_members(tenant_id,telegram_id))''')
    cur.execute('''CREATE TABLE IF NOT EXISTS saas_external_document_edges(
      tenant_id UUID NOT NULL,route_id UUID NOT NULL,
      left_kind TEXT NOT NULL,left_id UUID NOT NULL,right_kind TEXT NOT NULL,right_id UUID NOT NULL,
      PRIMARY KEY(tenant_id,route_id,left_kind,left_id,right_kind,right_id),
      FOREIGN KEY(tenant_id,route_id,left_kind,left_id) REFERENCES saas_external_dialog_documents(tenant_id,route_id,kind,id),
      FOREIGN KEY(tenant_id,route_id,right_kind,right_id) REFERENCES saas_external_dialog_documents(tenant_id,route_id,kind,id))''')
    cur.execute('''CREATE TABLE IF NOT EXISTS saas_external_document_requests(
      tenant_id UUID NOT NULL,actor_id BIGINT NOT NULL,request_id UUID NOT NULL,
      route_id UUID NOT NULL,input_hash TEXT NOT NULL,kind TEXT NOT NULL,document_id UUID NOT NULL,
      PRIMARY KEY(tenant_id,actor_id,request_id),
      FOREIGN KEY(tenant_id,route_id) REFERENCES saas_external_dialog_routes(tenant_id,id))''')
    cur.execute('''CREATE TABLE IF NOT EXISTS saas_external_dialog_phones(
      tenant_id UUID NOT NULL,route_id UUID NOT NULL,phone TEXT NOT NULL DEFAULT '',
      origin TEXT NOT NULL CHECK(origin IN ('staff','customer_message')),source_message TEXT,
      revision BIGINT NOT NULL DEFAULT 1,updated_by BIGINT,
      PRIMARY KEY(tenant_id,route_id),
      FOREIGN KEY(tenant_id,route_id) REFERENCES saas_external_dialog_routes(tenant_id,id))''')


def support_origin(cur):
    migrate(cur)
    cur.execute('ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS external_route_id UUID NULL')
    cur.execute('ALTER TABLE saas_support_tickets ADD COLUMN IF NOT EXISTS deal_origin JSONB NULL')
    cur.execute('ALTER TABLE saas_support_tickets ALTER COLUMN channel_id DROP NOT NULL')
    cur.execute('ALTER TABLE saas_support_tickets ALTER COLUMN conversation_id DROP NOT NULL')
    cur.execute('''DO $$ BEGIN
      IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='saas_support_tickets'::regclass AND conname='support_external_origin_fk') THEN
        ALTER TABLE saas_support_tickets ADD CONSTRAINT support_external_origin_fk
          FOREIGN KEY(tenant_id,external_route_id) REFERENCES saas_external_dialog_routes(tenant_id,id);
      END IF;
      IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='saas_support_tickets'::regclass
        AND conname='support_origin_with_deal_check') THEN
        ALTER TABLE saas_support_tickets DROP CONSTRAINT IF EXISTS support_origin_check;
        ALTER TABLE saas_support_tickets ADD CONSTRAINT support_origin_with_deal_check CHECK(
          (deal_origin IS NULL AND (
            (external_route_id IS NULL AND channel_id IS NOT NULL AND conversation_id IS NOT NULL)
            OR (external_route_id IS NOT NULL AND channel_id IS NULL AND conversation_id IS NULL)))
          OR (deal_origin IS NOT NULL AND jsonb_typeof(deal_origin)='object' AND
            external_route_id IS NULL AND channel_id IS NULL AND conversation_id IS NULL));
      END IF;
    END $$''')
