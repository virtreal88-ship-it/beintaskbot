"""Deal tab regressions on disposable PostgreSQL with real separate connections."""
import asyncio
import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
from psycopg.rows import dict_row
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from tenant_crm_relation_identity import current_binding
from tenant_deal_dialogs import linked_dialogs
from tenant_kommo_board_provenance import digest
from tenant_linear_policy import TenantLinearError
from test_connect_channel_multiprocess import database
from worker_crm_capacity import db_scope


OWNER = 910001
EMPLOYEE = 910002
KOMMO = '991042'
PHONE = '12025550123'
RELATED_CHAT = PHONE + '@s.whatsapp.net'
DIRECT_CHAT = '12025550124@s.whatsapp.net'
FOR_DEAL = '/api/platform/ai/dialogs/for-deal'
LOGGER = logging.getLogger(__name__)


@pytest.fixture
def workspace(database, monkeypatch):
    from tenant_connect_transport import _schema
    from tenant_kommo_board_provenance import migrate
    monkeypatch.setenv('DATABASE_URL', database.dsn)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    monkeypatch.setenv('DEAL_DIALOG_LINKS_ENABLED', 'false')
    tenant, channel = (str(uuid.uuid4()) for _ in range(2))
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID', tenant)
    with database as db:
        _schema(db)
        with db.cursor() as cur:
            migrate(cur)
            cur.execute("""INSERT INTO saas_tenants(id,slug,name,status,owner_telegram_id)
                VALUES(%s,%s,'Isolated deal tab','active',%s)""",
                (tenant, 'deal-tab-' + tenant, OWNER))
            cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
                VALUES(%s,%s,'owner','Test owner','[]'),(%s,%s,'manager','Test employee','[]')""",
                (tenant, OWNER, tenant, EMPLOYEE))
            cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
                VALUES(%s,'members',%s::jsonb)""", (tenant, json.dumps({str(EMPLOYEE): {
                'access_scopes': {'dialogs': {'view': 'self'}, 'deals': {'view': 'self'},
                                  'customers': {'view': 'self'}}}})))
            cur.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,account_domain,connected_at)
                VALUES(%s,'kommo','connected','fixture.kommo.com','2026-11-25T12:00:00Z')""", (tenant,))
            cur.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name) VALUES(%s,%s,'WhatsApp')",
                        (tenant, channel))
            for dialog in (DIRECT_CHAT, RELATED_CHAT):
                cur.execute("""INSERT INTO saas_connect_conversations
                    (tenant_id,connect_channel_id,conversation_id,contact_name,conversation_kind,last_message_at)
                    VALUES(%s,%s,%s,'Synthetic client','contact',now()) RETURNING lead_id""",
                    (tenant, channel, dialog))
                lead = cur.fetchone()['lead_id']
                cur.execute("""INSERT INTO saas_connect_direct_identities
                    (tenant_id,connect_channel_id,identity_key,canonical_conversation_id)
                    VALUES(%s,%s,%s,%s)""", (tenant, channel, dialog, dialog))
            related = {'provider': 'connect', 'lead_id': lead, 'channel_id': channel, 'conversation_id': RELATED_CHAT}
            raw = {'id': int(KOMMO)}
            cur.execute("""INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,name,phone,raw)
                VALUES(%s,%s,'Synthetic Kommo deal',%s,%s::jsonb)""", (tenant, int(KOMMO), PHONE, json.dumps(raw)))
            cur.execute("""INSERT INTO saas_crm_messages
                (id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
                VALUES(%s,%s,%s,%s,'kommo','incoming','Synthetic chat')""",
                (str(uuid.uuid4()), tenant, int(KOMMO), 'msg-' + tenant))
            binding = current_binding(cur, tenant, lock=False)
            cur.execute("""INSERT INTO saas_crm_board_provenance
                (tenant_id,resource,external_id,account_id,connection_generation,raw_digest,source_revision)
                VALUES(%s,'leads',%s,%s,%s,%s,'verified')""",
                (tenant, int(KOMMO), binding.account_id, binding.connection_generation, digest(raw)))
    return {'dsn': database.dsn, 'tenant': tenant, 'owner': {'tenant_id': tenant, 'telegram_id': OWNER},
            'employee': {'tenant_id': tenant, 'telegram_id': EMPLOYEE}, 'related': related}


def test_kommo_deal_tab_never_waits_on_its_own_transaction(workspace):
    f = workspace

    def read():
        token = db_scope.set(('deal-tab-regression', 3500))
        try:
            return linked_dialogs(f['owner'], 'kommo', KOMMO)
        finally:
            db_scope.reset(token)

    with psycopg.connect(f['dsn'], autocommit=True, row_factory=dict_row) as observer, ThreadPoolExecutor(1) as pool:
        pending = pool.submit(read)
        deadline = time.monotonic() + 4
        while not pending.done() and time.monotonic() < deadline:
            blocked = observer.execute("""SELECT w.pid AS waiter, h.pid AS holder, h.state
                FROM pg_stat_activity w JOIN pg_stat_activity h ON h.pid=ANY(pg_blocking_pids(w.pid))
                WHERE w.application_name='deal-tab-regression' AND h.application_name=w.application_name""").fetchall()
            assert blocked == [], f'Deal tab waits on another connection in the same request: {blocked}'
            time.sleep(.01)
        response = pending.result(timeout=4)
        assert not observer.execute("SELECT 1 FROM pg_stat_activity WHERE application_name='deal-tab-regression'").fetchall()
    assert response.get('source_errors', {}) == {}
    assert {(row['provider'], row['relation']) for row in response['dialogs']} == {
        ('kommo', 'direct'), ('connect', 'contact')}


def _app():
    from tenant_account_store import create_session, session_is_active
    from tenant_auth_api import AuthApiContext, handlers
    from tenant_browser_session import COOKIE_NAME, TTL_SECONDS, TenantBrowserSession
    from tenant_integration_store import list_integrations
    from tenant_member_store import member, tenants_for_user
    from tenant_operator_api import handler
    from tenant_platform_core import TenantPlatformError

    session = TenantBrowserSession(lambda: 'disposable-test-cookie-key', member,
        lambda _tenant, _actor: False, TenantPlatformError,
        create_session=create_session, session_active=session_is_active)
    auth = handlers(AuthApiContext(member=session.profile,
        telegram_identity=lambda payload: payload.get('id'), issue_session=session.issue,
        tenants_for_user=tenants_for_user, create_tenant=None, list_integrations=list_integrations,
        list_members=None, capabilities=lambda _: {'can_view_employees': False},
        disable_browser_push=None, role_permissions={}, platform_error=TenantPlatformError,
        origin='', cookie_name=COOKIE_NAME, cookie_ttl=TTL_SECONDS, base_dir='', logger=LOGGER))
    app = web.Application()
    for name, path in [('dialogs', '/api/platform/ai/dialogs'), ('deal_dialogs', FOR_DEAL),
                       ('crm_relations', '/api/platform/ai/dialogs/crm-relations')]:
        app.router.add_get(path, handler(session.profile, '', LOGGER, name))
    app.router.add_post('/api/platform/login', auth['login'])
    app.router.add_get('/api/platform/me', auth['me'])
    return app


async def _login(client, f, actor=OWNER):
    response = await client.post('/api/platform/login', json={'telegram': {'id': actor},
                                 'tenant_id': f['tenant']})
    assert response.status == 200, await response.text()
    cookie = response.cookies['csa_tenant_session']
    return {'Cookie': f'{cookie.key}={cookie.value}'}


def _query(f, **fields):
    return {'expected_tenant_id': f['tenant'], 'expected_user_id': OWNER, **fields}


async def _result(response, status=200):
    payload = await response.json()
    assert response.status == status, payload
    assert payload['success'] is (status == 200)
    return payload.get('result')


async def _wait_for_query(observer, condition):
    def queries():
        return observer.execute("""SELECT pid, query, pg_blocking_pids(pid) AS blockers
            FROM pg_stat_activity WHERE application_name='crm-deal-dialog'""").fetchall()
    async with asyncio.timeout(2):
        while True:
            if any(condition(row) for row in await asyncio.to_thread(queries)):
                return
            await asyncio.sleep(.01)


async def _wait_closed(observer):
    def running():
        return observer.execute(
            "SELECT 1 FROM pg_stat_activity WHERE application_name='crm-deal-dialog'").fetchone()
    async with asyncio.timeout(2):
        while await asyncio.to_thread(running):
            await asyncio.sleep(.01)


@pytest.mark.asyncio
async def test_deal_tab_flow_and_lock_timeout_preserve_direct_chat(workspace):
    f = workspace
    async with TestClient(TestServer(_app())) as client:
        owner = await _login(client, f)
        listed = await _result(await client.get('/api/platform/ai/dialogs', headers=owner))
        assert RELATED_CHAT in {row['conversation_id'] for row in listed['dialogs']}
        crm = await _result(await client.get('/api/platform/ai/dialogs/crm-relations',
            params=_query(f, **f['related']), headers=owner))
        assert KOMMO in {str(row['id']) for row in crm['deals'] if row['source'] == 'Kommo'}
        query = _query(f, source='kommo', deal_id=KOMMO)
        for _ in range(2):
            deals = await _result(await client.get(FOR_DEAL, params=query, headers=owner))
            assert {(row['provider'], row['relation']) for row in deals['dialogs']} == {
                ('kommo', 'direct'), ('connect', 'contact')}

        with psycopg.connect(f['dsn'], row_factory=dict_row, autocommit=True) as observer:
            with psycopg.connect(f['dsn']) as blocker:
                pid = blocker.info.backend_pid
                blocker.execute('LOCK TABLE saas_crm_native_dialog_contacts IN ACCESS EXCLUSIVE MODE')
                start = time.monotonic()
                pending = asyncio.create_task(client.get(FOR_DEAL, params=query, headers=owner))
                try:
                    await _wait_for_query(observer, lambda row: pid in row['blockers'])
                    # The session INSERT needs the FK's key-share lock on the
                    # tenant while the deal request is in the optional query.
                    refreshed = await asyncio.wait_for(_login(client, f), 2)
                    assert (await client.get('/api/platform/me', headers=refreshed)).status == 200
                    direct = await _result(await asyncio.wait_for(pending, 2))
                    assert time.monotonic() - start < 2.5
                    assert [(row['provider'], row['relation']) for row in direct['dialogs']] == [('kommo', 'direct')]
                    assert 'CRM' in direct['source_errors']
                    await _wait_closed(observer)
                finally:
                    if not pending.done():
                        pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)

            with psycopg.connect(f['dsn']) as blocker:
                blocker.execute('SELECT id FROM saas_tenants WHERE id=%s FOR UPDATE', (f['tenant'],))
                failure = await asyncio.wait_for(client.get(FOR_DEAL, params=query, headers=owner), 2.5)
                await _result(failure, status=503)
                await _wait_closed(observer)

        recovered = await _result(await client.get(FOR_DEAL, params=query, headers=owner))
        assert len(recovered['dialogs']) == 2 and 'source_errors' not in recovered


@pytest.mark.asyncio
async def test_statement_deadline_and_client_abort_close_the_deal_transaction(workspace, monkeypatch):
    import tenant_dialog_crm_relations as relations

    f = workspace
    original = relations.related_dialogs_for_deal

    def slow(cur, *args, **kwargs):
        cur.execute('SELECT pg_sleep(4)')
        return original(cur, *args, **kwargs)

    monkeypatch.setattr(relations, 'related_dialogs_for_deal', slow)
    async with TestClient(TestServer(_app())) as client:
        owner = await _login(client, f)
        query = _query(f, source='kommo', deal_id=KOMMO)
        start = time.monotonic()
        response = await _result(await client.get(FOR_DEAL, params=query, headers=owner))
        assert time.monotonic() - start < 2.5
        assert len(response['dialogs']) == 1 and 'CRM' in response['source_errors']

        def blocked_until_cancel(cur, *args, **kwargs):
            cur.execute("SET LOCAL statement_timeout='4s'")
            return slow(cur, *args, **kwargs)

        monkeypatch.setattr(relations, 'related_dialogs_for_deal', blocked_until_cancel)
        with psycopg.connect(f['dsn'], row_factory=dict_row, autocommit=True) as observer:
            pending = asyncio.create_task(client.get(FOR_DEAL, params=query, headers=owner))
            try:
                await _wait_for_query(observer, lambda row: 'pg_sleep(4)' in row['query'])
                refreshed = await asyncio.wait_for(_login(client, f), 1)
                assert (await client.get('/api/platform/me', headers=refreshed)).status == 200
                assert not pending.done(), 'A fresh login finished while the deal backend was busy'
                pending.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await pending
                await _wait_closed(observer)
            finally:
                if not pending.done():
                    pending.cancel()
                    await asyncio.gather(pending, return_exceptions=True)
        monkeypatch.setattr(relations, 'related_dialogs_for_deal', original)
        assert len((await _result(await client.get(FOR_DEAL, params=query, headers=owner)))['dialogs']) == 2


def test_native_and_restricted_employee(workspace, monkeypatch):
    import tenant_crm_native_deals
    import tenant_deal_dialogs
    import tenant_dialog_crm_relations
    from tenant_platform_core import _connect

    f = workspace
    native = str(uuid.uuid4())
    with psycopg.connect(f['dsn']) as writer:
        writer.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name) VALUES(%s,'fixture','Test')",
                       (f['tenant'],))
        writer.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
            VALUES(%s,'fixture','open','Open')""", (f['tenant'],))
        writer.execute("""INSERT INTO saas_crm_native_deals
            (id,tenant_id,pipeline_id,stage_id,title,channel_id,conversation_id,dialog_phone,access_responsible_id)
            VALUES(%s,%s,'fixture','open','Synthetic native deal',%s,%s,%s,%s)""",
            (native, f['tenant'], f['related']['channel_id'], DIRECT_CHAT, '+' + PHONE, OWNER))
    connections = []

    def connect():
        conn = _connect()
        connections.append(conn)
        return conn

    for module in (tenant_deal_dialogs, tenant_crm_native_deals, tenant_dialog_crm_relations):
        monkeypatch.setattr(module, '_connect', connect)
    response = linked_dialogs(f['owner'], 'native', native)
    assert len(connections) == 1 and connections[0].closed
    assert {(row['conversation_id'], row['relation']) for row in response['dialogs']} == {
        (DIRECT_CHAT, 'direct'), (RELATED_CHAT, 'contact')}
    with pytest.raises(TenantLinearError) as denied:
        linked_dialogs(f['employee'], 'native', native)
    assert denied.value.status == 404
    with psycopg.connect(f['dsn']) as writer:
        writer.execute('UPDATE saas_crm_native_deals SET access_responsible_id=%s WHERE id=%s',
                       (EMPLOYEE, native))
    assert linked_dialogs(f['employee'], 'native', native) == {'dialogs': []}
    with pytest.raises(TenantLinearError) as denied:
        linked_dialogs(f['employee'], 'kommo', KOMMO)
    assert denied.value.status == 404


def test_kommo_read_rejects_a_new_preferred_connection(workspace, monkeypatch):
    import tenant_dialog_crm_relations as relations

    f = workspace
    with psycopg.connect(f['dsn']) as writer:
        writer.execute("UPDATE saas_tenant_integrations SET provider='kommo_manual' WHERE tenant_id=%s",
                       (f['tenant'],))
        writer.execute("""UPDATE saas_crm_board_provenance
            SET connection_generation=replace(connection_generation, 'kommo:', 'kommo_manual:')
            WHERE tenant_id=%s""", (f['tenant'],))
    original = relations.related_dialogs_for_deal

    def change_connection(cur, *args, **kwargs):
        rows = original(cur, *args, **kwargs)
        with psycopg.connect(f['dsn'], options='-c lock_timeout=750') as writer:
            writer.execute("""INSERT INTO saas_tenant_integrations
              (tenant_id,provider,status,account_domain,connected_at)
              VALUES(%s,'kommo','connected','new-fixture.kommo.com',now())""", (f['tenant'],))
        return rows

    monkeypatch.setattr(relations, 'related_dialogs_for_deal', change_connection)
    assert linked_dialogs(f['owner'], 'kommo', KOMMO) == {'dialogs': []}
