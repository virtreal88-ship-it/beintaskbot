"""Additive, isolated SaaS queue; never migrates the legacy hot_orders table."""
from threading import Lock
from tenant_platform import _ensure_schema
from tenant_hot_order_erp_schema import migrate as migrate_erp
from tenant_hot_order_notice_schema import migrate_hot_order_notices
from tenant_hot_order_completion_schema import migrate_hot_order_completion
from tenant_finance_schema import ensure_finance_schema
from tenant_hot_order_reward_schema import migrate_hot_order_rewards

_ready = False
_lock = Lock()


def ensure_hot_order_schema(conn) -> None:
    global _ready
    _ensure_schema(conn)
    if _ready:
        return
    with _lock:
        if _ready:
            return
        ensure_finance_schema(conn)
        with conn.cursor() as cur:
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('tenant-hot-order-schema',))
            cur.execute('''CREATE TABLE IF NOT EXISTS saas_hot_orders (
                tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
                id UUID NOT NULL,
                request_id UUID NOT NULL,
                fingerprint TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('open','claimed','cancelled')),
                service_id TEXT NOT NULL,
                client_name TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL,
                priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal','urgent')),
                created_by BIGINT NOT NULL,
                claimed_by BIGINT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                claimed_at TIMESTAMPTZ NULL,
                PRIMARY KEY (tenant_id,id),
                UNIQUE (tenant_id,created_by,request_id)
            )''')
            cur.execute('''CREATE INDEX IF NOT EXISTS saas_hot_orders_list_idx
                ON saas_hot_orders(tenant_id,status,service_id,created_at DESC,id)''')
            cur.execute('''CREATE INDEX IF NOT EXISTS saas_hot_orders_worker_idx
                ON saas_hot_orders(tenant_id,claimed_by,created_at DESC,id)''')
            cur.execute('ALTER TABLE saas_hot_orders ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ NULL')
            cur.execute("""CREATE TABLE IF NOT EXISTS saas_hot_order_list_preferences (
                tenant_id UUID NOT NULL, telegram_id BIGINT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active','all','open','claimed','submitted','completed','cancelled')),
                mine BOOLEAN NOT NULL DEFAULT FALSE, PRIMARY KEY(tenant_id,telegram_id),
                FOREIGN KEY (tenant_id,telegram_id) REFERENCES saas_tenant_members(tenant_id,telegram_id)
                    ON DELETE CASCADE
            )""")
            migrate_erp(cur)
            migrate_hot_order_notices(cur)
            migrate_hot_order_completion(cur)
            migrate_hot_order_rewards(cur)
            cur.execute('ALTER TABLE saas_hot_orders ADD COLUMN IF NOT EXISTS compensation_plan JSONB')
            cur.execute("""CREATE TABLE IF NOT EXISTS saas_hot_order_deal_links (
                tenant_id UUID NOT NULL,
                order_id UUID NOT NULL,
                source TEXT NOT NULL CHECK (source IN ('native','kommo')),
                deal_id TEXT NOT NULL,
                linked_by BIGINT NOT NULL,
                linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (tenant_id,order_id),
                FOREIGN KEY (tenant_id,order_id) REFERENCES saas_hot_orders(tenant_id,id) ON DELETE CASCADE
            )""")
            cur.execute("""CREATE INDEX IF NOT EXISTS saas_hot_order_deal_lookup
                ON saas_hot_order_deal_links(tenant_id,source,deal_id,order_id)""")
            cur.execute("""ALTER TABLE saas_hot_orders
                ADD COLUMN IF NOT EXISTS price_minor BIGINT CHECK (price_minor BETWEEN 0 AND 99999999999999),
                ADD COLUMN IF NOT EXISTS contact_id UUID,
                ADD COLUMN IF NOT EXISTS company_id UUID,
                ADD COLUMN IF NOT EXISTS due_date DATE,
                ADD COLUMN IF NOT EXISTS location JSONB,
                ADD COLUMN IF NOT EXISTS compensation_v2 BOOLEAN,
                ADD COLUMN IF NOT EXISTS delivery_reward_minor BIGINT CHECK (delivery_reward_minor BETWEEN 0 AND 99999999999),
                ADD COLUMN IF NOT EXISTS installation_paid_delivery_minor BIGINT CHECK (installation_paid_delivery_minor BETWEEN 0 AND 99999999999),
                ADD COLUMN IF NOT EXISTS responsible_id BIGINT,
                ADD COLUMN IF NOT EXISTS operator_company_ref JSONB,
                ADD COLUMN IF NOT EXISTS edit_request_id UUID,
                ADD COLUMN IF NOT EXISTS edit_fingerprint TEXT,
                ADD COLUMN IF NOT EXISTS installation_rates JSONB,
                ADD COLUMN IF NOT EXISTS installation_installer_id BIGINT,
                ADD COLUMN IF NOT EXISTS installation_reward_entry_id UUID,
                ADD COLUMN IF NOT EXISTS installation_result TEXT,
                ADD COLUMN IF NOT EXISTS installation_paid_minor BIGINT CHECK (installation_paid_minor BETWEEN 0 AND 99999999999),
                ADD COLUMN IF NOT EXISTS installation_paid_location JSONB,
                ADD COLUMN IF NOT EXISTS installation_approved_at TIMESTAMPTZ""")
            cur.execute('''CREATE TABLE IF NOT EXISTS saas_hot_order_location_history (
                tenant_id UUID NOT NULL, order_id UUID NOT NULL, location_id TEXT NOT NULL,
                PRIMARY KEY (tenant_id, location_id, order_id),
                FOREIGN KEY (tenant_id, order_id) REFERENCES saas_hot_orders(tenant_id,id) ON DELETE CASCADE)''')
            cur.execute('''CREATE INDEX IF NOT EXISTS saas_hot_orders_service_usage_idx
                ON saas_hot_orders(tenant_id, service_id)''')
            cur.execute('''CREATE INDEX IF NOT EXISTS saas_hot_orders_location_usage_idx
                ON saas_hot_orders(tenant_id, (location->>'id')) WHERE location IS NOT NULL''')
            cur.execute('''CREATE INDEX IF NOT EXISTS saas_hot_orders_paid_location_usage_idx
                ON saas_hot_orders(tenant_id, (installation_paid_location->>'id')) WHERE installation_paid_location IS NOT NULL''')
            cur.execute("""DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='saas_hot_order_installation_entry_fk'
                    AND conrelid='saas_hot_orders'::regclass) THEN
                    ALTER TABLE saas_hot_orders ADD CONSTRAINT saas_hot_order_installation_entry_fk
                    FOREIGN KEY (tenant_id,installation_reward_entry_id)
                    REFERENCES saas_finance_entries(tenant_id,id) ON DELETE RESTRICT;
                END IF;
            END $$""")
        conn.commit()
        _ready = True
