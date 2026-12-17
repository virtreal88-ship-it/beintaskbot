"""Actual PostgreSQL PWA routes + synthetic push provider; sends nothing external."""
import secrets
from uuid import uuid4

from cryptography.fernet import Fernet
from psycopg.types.json import Jsonb
import pytest

from test_tenant_mobile_a01_login import OWNER, worker
from tenant_crm_notice_store import plan_connect_message
from tenant_crm_notice_schema import ensure_schema
from tenant_mobile_a01_login import Denied, configured
import tenant_mobile_a01_push_binding as binding
import tenant_mobile_a01_push_notices as notices


def test_exact_native_incoming_notice_group_read_opt_in_and_revocation(worker,monkeypatch):
    from tenant_ai_agents_schema import ensure_schema as ensure_agents
    monkeypatch.setattr('tenant_ai_agents_schema._ready',False)
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv(binding.ENABLED_ENV,'true')
    monkeypatch.setenv(binding.KEY_ENV,Fernet.generate_key().decode('ascii'))
    monkeypatch.setattr('tenant_mobile_a01_push_runtime.usable',lambda:True)
    _app,connect,tenant,_=worker
    scope=configured()
    source,browser,installation,foreign_installation=(str(uuid4()) for _ in range(4))
    address='15550000123@s.whatsapp.net'
    native,device_token=(secrets.token_urlsafe(32) for _ in range(2))
    first,second=(str(uuid4()) for _ in range(2))
    with connect() as conn:
        ensure_agents(conn)
        ensure_schema(conn)
        with conn.cursor() as cur:
            binding.migrate(cur)
            notices.migrate(cur)
        conn.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s,'connect','connected')",(tenant,))
        conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
          VALUES(%s,%s,'Synthetic source','connected')""",(tenant,source))
        conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,display_name)
          VALUES(%s,%s,%s,2,'Synthetic Sender')""",(tenant,source,address))
        conn.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
                     VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser,tenant,OWNER))
        conn.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
                     VALUES(%s,%s,now()+interval '30 minutes')""",(scope.digest('session',native),browser))
        conn.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
                     VALUES(%s,'members',%s)""",(tenant,Jsonb({str(OWNER):{'notifications':{'incoming_message':{'push':True}}}})))
        for mid, external, body, kind, offset in ((first,'message-first','Synthetic one','text',2),
                                                   (second,'message-second','Provider file field','audio',1)):
            conn.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel,body,message_type,raw,created_at)
                           VALUES(%s,%s,2,%s,'incoming',%s,%s,%s,%s,now()-(%s*interval '1 second'))""",
                (mid,tenant,external,'connect:'+source,body,kind,
                 Jsonb({'channelId':source,'conversationId':address}),offset))
    secret=binding.bind(connect,scope,native,installation,device_token)['preview_token']
    with connect() as conn,conn.cursor() as cur:
        for external in ('message-first','message-second','message-second'):
            plan_connect_message(cur,tenant,source,address,2,external,{'channelId':source,'conversationId':address})
        cur.execute('SELECT count(*) AS n FROM saas_a01_push_wa_notices')
        assert cur.fetchone()['n']==2
    sent=[]
    def synthetic_send(registration,payload):
        assert registration==device_token
        sent.append(payload)
        assert set(payload)=={'data','android'} and set(payload['data'])=={'notice','native_preview'}
        assert 'collapse_key' not in payload['android']
        return 'accepted'
    assert notices.send_once(connect,scope,synthetic_send)
    assert notices.send_once(connect,scope,synthetic_send)
    assert not notices.send_once(connect,scope,synthetic_send)
    with connect() as conn:
        rows=conn.execute("SELECT handle,external_id FROM saas_a01_push_wa_notices").fetchall()
    h1,h2=({row['external_id']:row['handle'] for row in rows}[key] for key in ('message-first','message-second'))
    assert {payload['data']['notice'] for payload in sent}=={h1,h2}
    a=notices.preview_notice(connect,scope,secret,installation,h1)
    b=notices.preview_notice(connect,scope,secret,installation,h2)
    assert a['group']==b['group'] and a['sender']=='Synthetic Sender' and a['source']==b['source']=='whatsapp'
    assert a['text']=='Synthetic one' and a['kind']=='text' and b['kind']=='voice' and b['text']==''
    assert a['at']<b['at']
    assert notices.open_notice(connect,scope,native,installation,h2)=={'source':'whatsapp','dialog_id':'2'}
    with pytest.raises(Denied):
        notices.preview_notice(connect,scope,secret,foreign_installation,h2)
    # An actual first-message read does not eat the second notification.
    with connect() as conn:
        conn.execute("""INSERT INTO saas_operator_dialog_reads
                (tenant_id,telegram_id,provider,channel_id,conversation_id,lead_id,last_read_at,last_read_message_id)
                SELECT tenant_id,%s,'connect',%s,%s,2,created_at,id FROM saas_crm_messages WHERE id=%s""",
                  (OWNER,source,address,first))
    with pytest.raises(Denied):
        notices.preview_notice(connect,scope,secret,installation,h1)
    assert notices.preview_notice(connect,scope,secret,installation,h2)['kind']=='voice'
    # Delayed delivery after the user's push opt-out cannot expose preview.
    with connect() as conn:
        conn.execute("UPDATE saas_tenant_workflow_policies SET value='{}'::jsonb WHERE tenant_id=%s AND policy_key='members'",(tenant,))
    with pytest.raises(Denied):
        notices.preview_notice(connect,scope,secret,installation,h2)


def test_mounted_native_routes_and_worker_deliver_and_revoke_before_delayed_render(worker,monkeypatch):
    import asyncio
    from aiohttp.test_utils import TestClient, TestServer
    from tenant_ai_agents_schema import ensure_schema as ensure_agents
    from tenant_mobile_a01_login import PREFIX
    import tenant_mobile_a01_push_runtime as runtime

    app,connect,tenant,_=worker
    monkeypatch.setattr('tenant_ai_agents_schema._ready',False)
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv(binding.ENABLED_ENV,'true')
    monkeypatch.setenv(binding.KEY_ENV,Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv(runtime.PROJECT_KEY,runtime.PROJECT)
    monkeypatch.delenv(runtime.FILE_KEY,raising=False)
    monkeypatch.setenv(runtime.JSON_KEY,
        '{"type":"service_account","project_id":"beinone-android-pilot","private_key":"synthetic",'
        '"client_email":"fixture@beinone-android-pilot.iam.gserviceaccount.com",'
        '"token_uri":"https://oauth2.googleapis.com/token"}')
    scope=configured()
    browser,source,installation,msg=(str(uuid4()) for _ in range(4))
    native,device=(secrets.token_urlsafe(32) for _ in range(2))
    address='15550000124@s.whatsapp.net'
    with connect() as conn:
        ensure_agents(conn)
        conn.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status)
                        VALUES(%s,'connect','connected')""",(tenant,))
        conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
                        VALUES(%s,%s,'Fixture route','connected')""",(tenant,source))
        conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,display_name)
                        VALUES(%s,%s,%s,3,'Fixture test user')""",(tenant,source,address))
        conn.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
                        VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser,tenant,OWNER))
        conn.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
                        VALUES(%s,%s,now()+interval '30 minutes')""",(scope.digest('session',native),browser))
        conn.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
                        VALUES(%s,'members',%s)""",(tenant,Jsonb({str(OWNER):{'notifications':{'incoming_message':{'push':True}}}})))
    delivered=[]
    def provider(token,payload):
        assert token==device
        delivered.append(payload)
        return 'accepted'
    monkeypatch.setattr(runtime,'FcmTransport',lambda _info:provider)

    async def exercise():
        async with TestClient(TestServer(app)) as client:
            auth={'Authorization':'Bearer '+native}
            response=await client.put(PREFIX+'/push/device',json={'installation':installation,'token':device,'preview':True},headers=auth)
            assert response.status==200, await response.text()
            secret=(await response.json())['preview_token']
            with connect() as conn,conn.cursor() as cur:
                cur.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel,body,message_type,raw)
                               VALUES(%s,%s,3,'a01-worker-fixture','incoming',%s,'Fixture push text','text',%s)""",
                            (msg,tenant,'connect:'+source,Jsonb({'channelId':source,'conversationId':address})))
                plan_connect_message(cur,tenant,source,address,3,'a01-worker-fixture',{'channelId':source,'conversationId':address})
            for _ in range(100):
                if delivered:
                    break
                await asyncio.sleep(.075)
            assert len(delivered)==1
            handle=delivered[0]['data']['notice']
            route=PREFIX+'/push/notices/'+handle
            request={'installation':installation}
            preview=await client.post(route+'/preview',json=request,headers={'Authorization':'Bearer '+secret})
            assert preview.status==200, await preview.text()
            assert (await preview.json())['text']=='Fixture push text'
            target=await client.post(route,json=request,headers=auth)
            assert target.status==200 and (await target.json())['dialog_id']=='3'
            assert (await client.delete(PREFIX+'/session',headers=auth)).status==204
            preview=await client.post(route+'/preview',json=request,headers={'Authorization':'Bearer '+secret})
            assert preview.status==401
            assert len(delivered)==1
    asyncio.run(exercise())
