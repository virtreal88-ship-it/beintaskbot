"""Native WA mounted routes + durable PWA receipts. No external provider calls."""
import asyncio
import secrets
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer

from test_tenant_mobile_a01_login import OTHER, OWNER, worker
from tenant_mobile_a01_login import PREFIX, configured
from tenant_mobile_a01_work import WRITE_FLAG
import tenant_chat_send_service as sender
import tenant_chat_send_store as storage

ADDRESS='15550000002@s.whatsapp.net'
OWNER_ADDRESS='15550000003@s.whatsapp.net'


def test_a01_direct_whatsapp_uses_exact_pwa_actions_and_guarded_idempotent_replies(worker,monkeypatch):
    from tenant_ai_agents_schema import ensure_schema as ensure_agents
    from tenant_chat_ai_schema import ensure_schema as ensure_chat_ai

    monkeypatch.setattr('tenant_chat_ai_schema._ready',False)
    monkeypatch.setattr('tenant_ai_agents_schema._ready',False)
    app,connect,tenant,foreign=worker
    channel,foreign_source,assigned=str(uuid4()),str(uuid4()),str(uuid4())
    with connect() as conn:
        ensure_chat_ai(conn)
        ensure_agents(conn)
        conn.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s,'connect','connected')",(tenant,))
        conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
          VALUES(%s,%s,'Synthetic source','connected'),(%s,%s,'Other company','connected')""",
          (tenant,channel,foreign,foreign_source))
        conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id)
          VALUES(%s,%s,%s,2),(%s,%s,%s,3),(%s,%s,'120363000000001@g.us',4),
                (%s,%s,'15550000005@s.whatsapp.net',5)""",
          (tenant,channel,ADDRESS,tenant,channel,OWNER_ADDRESS,tenant,channel,foreign,foreign_source))
        conn.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
          VALUES(%s,'active',now(),true,1)""",(tenant,))
        conn.execute("""INSERT INTO saas_dialog_episodes(tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id)
          VALUES(%s,%s,%s,%s,3,%s,%s)""",(tenant,assigned,channel,OWNER_ADDRESS,OTHER,OTHER))
        conn.execute("""INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
          VALUES(%s,%s,%s,%s,'accepted',%s,1)""",(tenant,channel,OWNER_ADDRESS,assigned,OTHER))
        conn.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel,body)
          VALUES(%s,%s,2,'one-incoming','incoming',%s,'A synthetic WhatsApp message')""",(uuid4(),tenant,'connect:'+channel))

    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.delenv(WRITE_FLAG,raising=False)
    scope=configured()
    tokens={}
    with connect() as conn:
        for label,actor,company in [('owner',OWNER,tenant),('staff',OTHER,tenant),('other',OWNER,foreign)]:
            browser_id=str(uuid4())
            conn.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
              VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser_id,company,actor))
            token=secrets.token_urlsafe(32);tokens[label]=token
            conn.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
              VALUES(%s,%s,now()+interval '1 hour')""",(scope.digest('session',token),browser_id))
    monkeypatch.setattr(storage,'_connect',connect)
    monkeypatch.setattr(storage,'connect_route',
        lambda _cur,company,lead: {'tenant_id':tenant,'channel_id':channel,
            'conversation_id':{2:ADDRESS,3:OWNER_ADDRESS}[lead],'api_key':'fake-no-network'}
            if company==tenant and lead in (2,3) else None)
    dispatched=[]
    logged=[]
    def fake_provider(credentials,text,request_id,**kwargs):
        assert credentials['channel_id']==channel and credentials['conversation_id'] in (ADDRESS,OWNER_ADDRESS)
        assert credentials['api_key']=='fake-no-network'
        dispatched.append((credentials['conversation_id'],text,request_id))
        if text=='Ambiguous synthetic provider receipt':
            raise TimeoutError('Synthetic provider disconnected after request submission.')
        return 'unit-provider-'+request_id
    monkeypatch.setattr(sender,'send_connect',fake_provider)
    monkeypatch.setattr(sender,'record_connect_outbound',lambda *args,**kwargs:logged.append((args[1],args[3])))

    def payload(*,revision=0,episode=None,**body):
        return {'request_id':str(uuid4()),'episode':episode,'revision':revision,**body}

    async def exercise():
        async with TestClient(TestServer(app)) as client:
            async def call(method,lead,resource,actor='owner',body=None, status=200,opts=None):
                headers={'Authorization':'Bearer '+tokens[actor]} if actor else {}
                headers.update(opts or {})
                response=await client.request(method,f'{PREFIX}/dialogs/{lead}/{resource}',headers=headers,
                    **({'json':body} if body is not None else {}))
                assert response.status==status,await response.text()
                return await response.json()
            old=await call('GET',2,'history')
            assert old['draft_only'] and not old['work']['can_reply']
            await call('POST',2,'work',body=payload(action='accept'),status=404)
            await call('POST',2,'reply',body=payload(episode=assigned,text='Disabled'),status=404)
            monkeypatch.setenv(WRITE_FLAG,'true')
            for lead in (4,5):
                await call('GET',lead,'history',status=404)
            await call('GET',2,'history',actor='other',status=404)
            await call('POST',2,'work',actor=None,body=payload(action='accept'),status=401,
                opts={'Cookie':'untrusted=ignored'})
            await call('POST',2,'work',body=payload(action='accept'),status=403,
                opts={'Origin':'https://outside.invalid'})
            waiting=await call('GET',2,'history')
            assert not waiting['draft_only'] and waiting['work']['can_accept']
            assert not waiting['work']['can_reply'] and not waiting['work']['can_close']
            await call('POST',2,'reply',body=payload(episode=assigned,text='No preaccept send'),status=409)
            assert dispatched==[]
            accepted=payload(action='accept')
            first=await call('POST',2,'work',body=accepted)
            assert first==await call('POST',2,'work',body=accepted), 'same request has no duplicate episode'
            episode,rev=first['lifecycle']['id'],first['lifecycle']['revision']
            page=await call('GET',2,'history')
            assert page['work']['can_reply'] and page['work']['can_close'] and page['work']['episode']==episode
            await call('POST',2,'reply',actor='staff',body=payload(episode=episode,revision=rev,text='Forbidden'),status=404)
            await call('POST',2,'reply',body=payload(episode=episode,revision=rev-1,text='Stale'),status=409)
            await call('POST',2,'reply',body=payload(episode=episode,revision=rev,text='No quoted route yet',quote_message_id=str(uuid4())),status=400)
            message=payload(episode=episode,revision=rev,text='A synthetic outgoing reply')
            assert (await call('POST',2,'reply',body=message))['status']=='sent'
            assert (await call('POST',2,'reply',body=message))['status']=='sent'
            await call('POST',2,'reply',body={**message,'text':'Cannot change an existing idempotency key'},status=409)
            assert len(dispatched)==len(logged)==1
            with connect() as conn:
                assert conn.execute("SELECT count(*) AS n FROM saas_dialog_episode_sends WHERE tenant_id=%s AND episode_id=%s",(tenant,episode)).fetchone()['n']==1
            closing=payload(action='close',episode=episode,revision=rev)
            closed=await call('POST',2,'work',body=closing)
            assert closed==await call('POST',2,'work',body=closing)
            page=await call('GET',2,'history')
            assert page['work']['can_start'] and not page['work']['can_reply']
            await call('GET',2,'history',actor='staff',status=404)
            restarted=await call('POST',2,'work',body=payload(action='start',episode=episode,revision=closed['lifecycle']['revision']))
            assert restarted['lifecycle']['id']!=episode
            await call('POST',2,'reply',body=payload(episode=episode,revision=rev,text='Stale previous episode'),status=409)
            ambiguous=payload(episode=restarted['lifecycle']['id'],revision=restarted['lifecycle']['revision'],
                              text='Ambiguous synthetic provider receipt')
            assert (await call('POST',2,'reply',body=ambiguous))['status']=='unknown'
            assert (await call('POST',2,'reply',body=ambiguous))['status']=='unknown'
            assert len(dispatched)==2 and len(logged)==1
            owner=await call('GET',3,'history')
            assert owner['work']['can_takeover'] and not owner['work']['can_reply']
            assigned_page=await call('GET',3,'history',actor='staff')
            assert assigned_page['work']['can_reply'] and not assigned_page['work']['can_takeover']
            await call('POST',3,'work',actor='staff',body=payload(action='takeover',episode=assigned,revision=1),status=403)
            await call('POST',3,'reply',body=payload(episode=assigned,revision=1,text='Owner must take over first'),status=404)
            taken=await call('POST',3,'work',body=payload(action='takeover',episode=assigned,revision=1))
            assert taken['lifecycle']['id']==assigned and taken['lifecycle']['revision']==2
            assert (await call('GET',3,'history'))['work']['can_reply']
            await call('GET',3,'history',actor='staff',status=404)

            original=sender.mark_sending
            def revoke_after_claim(item,selected_route):
                result=original(item,selected_route)
                with connect() as conn:
                    conn.execute("DELETE FROM saas_a01_mobile_auth WHERE digest=%s",(scope.digest('session',tokens['owner']),))
                return result
            monkeypatch.setattr(sender,'mark_sending',revoke_after_claim)
            await call('POST',3,'reply',body=payload(episode=assigned,revision=2,text='Revocation race'),status=401)
            assert len(dispatched)==2, 'revoked bearer must not reach provider'
    asyncio.run(exercise())
