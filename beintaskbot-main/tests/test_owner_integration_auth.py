import json
import os
import unittest
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import tenant_owner_integration_auth as auth


class PolicyTests(unittest.TestCase):
    def test_requires_two_separated_confirmed_refusals_and_deduplicates(self):
        start = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        state, item = auth.transition({}, True, start, owner=7, incident_factory=lambda: 'incident')
        self.assertIsNone(item)
        state, item = auth.transition(state, True, start + timedelta(seconds=54), owner=7)
        self.assertIsNone(item)
        self.assertEqual(state['failure_count'], 1)
        state, item = auth.transition(state, True, start + timedelta(seconds=60), owner=7,
                                      incident_factory=lambda: 'incident')
        self.assertEqual(item, {'kind': 'down', 'incident_id': 'incident', 'recipient_id': 7})
        state, item = auth.transition(state, True, start + timedelta(seconds=120), owner=7)
        self.assertIsNone(item)
        self.assertEqual(state['incident_id'], 'incident')

    def test_single_auth_failure_and_stale_or_out_of_order_samples_do_not_alert(self):
        start = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        state, item = auth.transition({}, True, start, owner=7)
        self.assertIsNone(item)
        state, item = auth.transition(state, True, start + timedelta(minutes=16), owner=7)
        self.assertIsNone(item)
        self.assertEqual(state['failure_count'], 1)
        unchanged, item = auth.transition(state, True, start + timedelta(minutes=15), owner=7)
        self.assertIsNone(item)
        self.assertEqual(unchanged, state)

    def test_recovery_requires_success_and_keeps_same_incident(self):
        start = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        state, _ = auth.transition({}, True, start, owner=7)
        state, down = auth.transition(state, True, start + timedelta(seconds=60), owner=7,
                                      incident_factory=lambda: 'incident')
        state, up = auth.transition(state, False, start + timedelta(seconds=90), owner=7)
        self.assertEqual(up, {'kind': 'up', 'incident_id': 'incident', 'recipient_id': 7})
        self.assertIsNone(state['incident_id'])

    def test_linear_key_hash_is_tenant_scoped_and_ambiguous_keys_fail_closed(self):
        while True:
            try:
                auth._EVENTS.get_nowait()
            except Exception:
                break
        auth._LINEAR_KEY_TENANTS.clear()
        with patch.object(auth, '_configured_tenant', return_value='tenant-a'):
            self.assertTrue(auth.register_linear_key('synthetic-linear-key', 'tenant-a'))
            self.assertTrue(auth.observe_linear_key('synthetic-linear-key', failed=True))
            auth.register_linear_key('synthetic-linear-key', 'tenant-b')
            self.assertFalse(auth.observe_linear_key('synthetic-linear-key', failed=True))
        while True:
            try:
                auth._EVENTS.get_nowait()
            except Exception:
                break

    def test_message_contains_only_provider_scope_time_and_diagnostic_link(self):
        item = {'tenant_id': str(uuid4()), 'provider': 'kommo', 'kind': 'down'}
        rendered = auth._message(item)
        self.assertIn('Kommo', rendered)
        self.assertIn('Время Баку:', rendered)
        self.assertIn('https://crm.pro.az/app', rendered)
        for private in ('secret-token', 'private-message', '994501234567', item['tenant_id']):
            self.assertNotIn(private, rendered)


@unittest.skipUnless(os.environ.get('TEST_POSTGRES_DSN'), 'Disposable PostgreSQL fixture only')
class PersistenceTests(unittest.TestCase):
    def test_notice_lifecycle_and_tenant_isolation(self):
        import psycopg
        from psycopg.rows import dict_row

        tenant, other = str(uuid4()), str(uuid4())
        with psycopg.connect(os.environ['TEST_POSTGRES_DSN'], row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute("""CREATE TEMP TABLE saas_tenants(
                  id UUID PRIMARY KEY,status TEXT,owner_telegram_id BIGINT) ON COMMIT PRESERVE ROWS""")
                cur.execute("""CREATE TEMP TABLE saas_tenant_members(
                  tenant_id UUID,telegram_id BIGINT,role TEXT,active BOOLEAN) ON COMMIT PRESERVE ROWS""")
                cur.execute("""CREATE TEMP TABLE saas_tenant_integrations(
                  tenant_id UUID,provider TEXT,status TEXT) ON COMMIT PRESERVE ROWS""")
                cur.execute("""CREATE TEMP TABLE saas_owner_integration_auth_state(
                  tenant_id UUID,provider TEXT,state JSONB NOT NULL DEFAULT '{}',updated_at TIMESTAMPTZ DEFAULT now(),
                  PRIMARY KEY(tenant_id,provider)) ON COMMIT PRESERVE ROWS""")
                cur.execute("""CREATE TEMP TABLE saas_owner_integration_auth_notices(
                  tenant_id UUID,provider TEXT,incident_id UUID,kind TEXT,recipient_id BIGINT,status TEXT DEFAULT 'pending',
                  message_id BIGINT,updated_at TIMESTAMPTZ DEFAULT now(),
                  PRIMARY KEY(tenant_id,provider,incident_id,kind)) ON COMMIT PRESERVE ROWS""")
                for current in (tenant, other):
                    cur.execute("INSERT INTO saas_tenants VALUES(%s::uuid,'active',7)", (current,))
                    cur.execute("INSERT INTO saas_tenant_members VALUES(%s::uuid,7,'owner',TRUE)", (current,))
                    cur.execute("INSERT INTO saas_tenant_integrations VALUES(%s::uuid,'linear','connected')", (current,))
            conn.commit()
            base = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
            with patch.object(auth, '_configured_tenant', return_value=tenant), patch.object(
                auth, '_db', side_effect=lambda: nullcontext(conn)
            ):
                self.assertTrue(auth._record_event(tenant, 'linear', True, base))
                self.assertFalse(auth._record_event(other, 'linear', True, base))
                self.assertTrue(auth._record_event(tenant, 'linear', True, base + timedelta(seconds=60)))
                with conn.cursor() as cur:
                    cur.execute("""SELECT incident_id,status FROM saas_owner_integration_auth_notices
                      WHERE tenant_id=%s::uuid AND provider='linear' AND kind='down'""", (tenant,))
                    down = cur.fetchone()
                    self.assertIsNotNone(down)
                    self.assertEqual(down['status'], 'pending')
                    cur.execute("""UPDATE saas_owner_integration_auth_notices SET status='delivered'
                      WHERE tenant_id=%s::uuid AND provider='linear' AND kind='down'""", (tenant,))
                self.assertTrue(auth._record_event(tenant, 'linear', False, base + timedelta(seconds=90)))
                with conn.cursor() as cur:
                    cur.execute("""SELECT kind,incident_id FROM saas_owner_integration_auth_notices
                      WHERE tenant_id=%s::uuid AND provider='linear' ORDER BY kind""", (tenant,))
                    rows = cur.fetchall()
                    self.assertEqual([row['kind'] for row in rows], ['down', 'up'])
                    self.assertEqual(str(rows[0]['incident_id']), str(rows[1]['incident_id']))
                    cur.execute("""SELECT count(*) AS n FROM saas_owner_integration_auth_state
                      WHERE tenant_id=%s::uuid""", (other,))
                    self.assertEqual(cur.fetchone()['n'], 0)


if __name__ == '__main__':
    unittest.main()
