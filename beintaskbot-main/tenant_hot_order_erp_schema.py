"""Additive, tenant-qualified sales draft and its durable request receipt."""


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_hot_order_erp (
        tenant_id UUID NOT NULL, order_id UUID NOT NULL,
        version INTEGER NOT NULL CHECK(version>0),
        connection_scope TEXT NOT NULL,
        branch_id UUID, customer_id UUID NOT NULL, stock_id UUID NOT NULL,
        customer_name TEXT NOT NULL DEFAULT '', stock_name TEXT NOT NULL DEFAULT '',
        lines JSONB NOT NULL CHECK(jsonb_typeof(lines)='array'),
        status TEXT NOT NULL DEFAULT 'local'
          CHECK(status IN ('local','sending','unknown','rejected','exported')),
        idempotency_key UUID NOT NULL, frozen_body JSONB,
        attempt_id UUID, attempted_at TIMESTAMPTZ, first_attempt_at TIMESTAMPTZ,
        had_uncertainty BOOLEAN NOT NULL DEFAULT FALSE,
        external_id UUID, external_number TEXT,
        provider_request_id TEXT, provider_error_code TEXT,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY(tenant_id,order_id),
        FOREIGN KEY(tenant_id,order_id) REFERENCES saas_hot_orders(tenant_id,id) ON DELETE CASCADE
    )""")
    cur.execute("ALTER TABLE saas_hot_order_erp ADD COLUMN IF NOT EXISTS first_attempt_at TIMESTAMPTZ")
    cur.execute("ALTER TABLE saas_hot_order_erp ALTER COLUMN branch_id DROP NOT NULL")
