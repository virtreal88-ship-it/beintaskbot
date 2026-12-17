"""Mounted A01 CRM route on disposable PostgreSQL; no providers contacted."""
import asyncio
import json
import secrets
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer

from tenant_ai_agents_schema import ensure_schema
from tenant_mobile_a01_crm import BIND_FLAG, READ_FLAG
from tenant_mobile_a01_login import ORIGIN, PREFIX, configured
from test_tenant_mobile_a01_login import OTHER, OWNER, worker  # noqa: F401

ADDRESS = '12025550127@s.whatsapp.net'
SECOND = '12025550128@s.whatsapp.net'
OTHER_COMPANY = '12025550129@s.whatsapp.net'


def test_a01_crm_proves_exact_acl_and_native_binding_reuses_existing_writer(worker, monkeypatch):
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED', 'true')
    monkeypatch.delenv(READ_FLAG, raising=False)
    monkeypatch.delenv(BIND_FLAG, raising=False)
    monkeypatch.setattr('tenant_ai_agents_schema._ready', False)
    app, connect, tenant, foreign = worker
    scope = configured()
    channel, foreign_channel, selected, sibling, deal, task, appeal, company = [str(uuid4()) for _ in range(8)]
    tokens, sessions = {}, {}
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID', tenant)
    with connect() as conn:
        ensure_schema(conn)
        conn.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s,'connect','connected')", (tenant,))
        conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
            VALUES(%s,%s,'Test direct','connected'),(%s,%s,'Test foreign','connected')""", (tenant, channel, foreign, foreign_channel))
        conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name)
         VALUES(%s,%s,%s,27,'Synthetic customer'),(%s,%s,%s,28,'Second'),
               (%s,%s,'120363000000001@g.us',29,'Group'),(%s,%s,%s,30,'Foreign')""",
            (tenant, channel, ADDRESS, tenant, channel, SECOND, tenant, channel, foreign, foreign_channel, OTHER_COMPANY))
        conn.execute("""INSERT INTO saas_crm_native_companies(id,tenant_id,name,responsible_id,access_responsible_id)
             VALUES(%s,%s,'Company hidden until explicit binding',%s,%s)""", (company, tenant, OWNER, OWNER))
        conn.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone,company_id,access_responsible_id)
             VALUES(%s,%s,'Matched existing customer','+12025550127',%s,%s),
                   (%s,%s,'Other company contact','+12025550125',%s,%s)""",
            (selected, tenant, company, OWNER, sibling, tenant, company, OWNER))
        conn.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name) VALUES(%s,'orders-test','Test pipeline')", (tenant,))
        conn.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
             VALUES(%s,'orders-test','new','Test stage')""", (tenant,))
        conn.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,channel_id,
            conversation_id,responsible_id,access_responsible_id) VALUES(%s,%s,'Existing deal','orders-test','new',%s,%s,%s,%s)""",
            (deal, tenant, channel, ADDRESS, OWNER, OWNER))
        conn.execute("""INSERT INTO saas_crm_native_tasks(id,tenant_id,deal_id,text,responsible_id,created_by,access_responsible_id)
          VALUES(%s,%s,%s,'Existing task',%s,%s,%s)""", (task, tenant, deal, OWNER, OWNER, OWNER))
        conn.execute("""INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source,title,description,created_by)
          VALUES(%s,%s,%s,%s,'manual','Existing appeal','Invisible internal description',%s)""",
            (tenant, appeal, channel, ADDRESS, OWNER))
        for label, who, where in [('owner', OWNER, tenant), ('staff', OTHER, tenant), ('foreign', OWNER, foreign),
                                  ('same-actor-other-session', OWNER, tenant)]:
            sid, token = str(uuid4()), secrets.token_urlsafe(32)
            sessions[label], tokens[label] = sid, token
            conn.execute("INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at) VALUES(%s,%s,%s,now()+interval '1 hour')",
                         (sid, where, who))
            conn.execute("INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at) VALUES(%s,%s,now()+interval '1 hour')",
                         (scope.digest('session', token), sid))

    async def run():
        async with TestClient(TestServer(app)) as client:
            async def call(method='GET', *, side='owner', lead=27, status=200, body=None, origin=None, query=''):
                headers = {'Authorization': 'Bearer '+tokens[side]} if side else {}
                if origin:
                    headers['Origin'] = origin
                res = await client.request(method, f'{PREFIX}/dialogs/{lead}/crm{query}', headers=headers,
                                           **({'json': body} if body is not None else {}))
                assert res.status == status, await res.text()
                assert res.headers.get('Cache-Control') == 'no-store'
                return await res.json()

            await call(status=404)
            monkeypatch.setenv(READ_FLAG, 'true')
            await call(side=None, status=401)
            await call(lead=29, status=404)
            await call(lead=30, status=404)
            await call(side='foreign', status=404)
            await call(query='?tenant_id='+foreign, status=400)
            result = await call()
            assert result['schema'] == 1 and not result['contact_bound']
            assert [row['title'] for row in result['sections']['contacts']] == ['Matched existing customer']
            assert [row['title'] for row in result['sections']['deals']] == ['Existing deal']
            assert [row['title'] for row in result['sections']['tasks']] == ['Existing task']
            assert [row['title'] for row in result['sections']['appeals']] == ['Existing appeal']
            assert not result['sections']['companies']
            plain = json.dumps(result)
            assert all(value not in plain for value in
                       (ADDRESS, channel, tenant, company, sibling, selected, deal, task, appeal, 'Invisible internal description'))
            assert 'attach' not in result['sections']['contacts'][0]
            await call('POST', body={'choice': 'A'*90}, status=404)

            monkeypatch.setenv(BIND_FLAG, 'true')
            choice = (await call())['sections']['contacts'][0]['attach']
            await call('POST', lead=28, body={'choice': choice}, status=409)
            await call('POST', side='same-actor-other-session', body={'choice': choice}, status=404)
            await call('POST', body={'choice': choice}, status=403, origin='https://fixture-foreign.invalid')
            await call('POST', body={'choice': choice, 'contact_id': sibling}, status=400)
            await call('POST', body={'choice': 'A'*90}, status=404)
            with connect() as conn:
                assert not conn.execute('SELECT contact_id FROM saas_crm_native_dialog_contacts WHERE tenant_id=%s',(tenant,)).fetchall()
            saved = await call('POST', body={'choice': choice})
            assert saved['contact_bound'] and saved['sections']['contacts'][0]['selected']
            assert 'attach' not in saved['sections']['contacts'][0]
            assert saved == await call('POST', body={'choice': choice})
            # Company reads are independent of contact/company membership; only
            # the explicit PWA binding is projected, using a separate view grant.
            with connect() as conn:
                conn.execute('''INSERT INTO saas_beinsystems_operator_dialog_company_bindings
                    (tenant_id,channel_id,conversation_id,company_id,created_by,updated_by)
                    VALUES(%s,%s,%s,%s,%s,%s)''',(tenant,channel,ADDRESS,company,OWNER,OWNER))
            associated=await call()
            assert [row['title'] for row in associated['sections']['companies']]==['Company hidden until explicit binding']
            assert company not in json.dumps(associated)
            staff=await call(side='staff')
            assert not staff['sections']['contacts'] and not staff['sections']['companies']
            assert not staff['sections']['deals'] and not staff['sections']['tasks'] and not staff['sections']['appeals']
            with connect() as conn:
                assert str(conn.execute('SELECT contact_id FROM saas_crm_native_dialog_contacts WHERE tenant_id=%s',(tenant,)).fetchone()['contact_id']) == selected
                assert conn.execute('SELECT count(*) AS count FROM saas_crm_native_contacts WHERE tenant_id=%s',(tenant,)).fetchone()['count'] == 2
                conn.execute('UPDATE saas_tenant_browser_sessions SET revoked_at=now() WHERE id=%s',(sessions['owner'],))
            await call(status=403)
    asyncio.run(run())
