"""A01 rich commands through real PostgreSQL and mocked provider boundaries."""
import asyncio
import json
import secrets
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer

from test_tenant_mobile_a01_login import OWNER, worker
from tenant_mobile_a01_login import PREFIX, configured
from tenant_mobile_a01_work import WRITE_FLAG
from tenant_platform import TenantPlatformError

ADDRESS = '15550000011@s.whatsapp.net'


def test_quotes_and_reactions_recheck_exact_target_and_never_resend(worker, monkeypatch):
    import tenant_chat_send_service as sender
    import tenant_chat_send_store as storage
    import tenant_whatsapp_native_reactions as reactions

    app, connect, tenant, foreign = worker
    channel, episode, message, other = [str(uuid4()) for _ in range(4)]
    raw = {'externalMessageId':'EXACT_PROVIDER_ID_123','conversationId':ADDRESS,
           'channelId':channel,'fromMe':False}
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv(WRITE_FLAG,'true')
    monkeypatch.setenv('BEINONE_A01_RICH_REPLY_ENABLED','true')
    monkeypatch.setattr('tenant_chat_ai_schema._ready',False)
    monkeypatch.setattr('tenant_ai_agents_schema._ready',False)
    scope = configured()
    tokens = {label:secrets.token_urlsafe(32) for label in ('main','other','race')}
    binding = {'provider':'connect','tenant_id':tenant,'channel_id':channel,'conversation_id':ADDRESS,
               'api_key':'synthetic','native':{'gateway_id':'synthetic','scope':{
                   'tenant':tenant,'source':channel,'generation':1,'account':'synthetic'}}}
    with connect() as conn:
        from tenant_chat_ai_schema import ensure_schema as chat_schema
        from tenant_ai_agents_schema import ensure_schema as ai_schema
        chat_schema(conn)
        ai_schema(conn)
        with conn.cursor() as cur:
            reactions.migrate(cur)
        conn.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s,'connect','connected')",(tenant,))
        conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
          VALUES(%s,%s,'Synthetic','connected')""",(tenant,channel))
        conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id)
          VALUES(%s,%s,%s,2),(%s,%s,%s,3)""",(tenant,channel,ADDRESS,tenant,channel,'15550000012@s.whatsapp.net'))
        conn.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
          VALUES(%s,'active',now(),true,1)""",(tenant,))
        conn.execute("""INSERT INTO saas_dialog_episodes(tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id)
          VALUES(%s,%s,%s,%s,2,%s,%s)""",(tenant,episode,channel,ADDRESS,OWNER,OWNER))
        conn.execute("""INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
          VALUES(%s,%s,%s,%s,'accepted',%s,7)""",(tenant,channel,ADDRESS,episode,OWNER))
        for lead, ident in ((2,message),(3,other)):
            conn.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel,body,raw)
              VALUES(%s,%s,%s,%s,'incoming',%s,'Synthetic original',%s::jsonb)""",
                         (ident,tenant,lead,ident,'connect:'+channel,json.dumps(raw)))
        for label,token in tokens.items():
            browser = str(uuid4())
            conn.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
              VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser,foreign if label=='other' else tenant,OWNER))
            conn.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
              VALUES(%s,%s,now()+interval '1 hour')""",(scope.digest('session',token),browser))

    monkeypatch.setattr(storage,'_connect',connect)
    monkeypatch.setattr(storage,'connect_route',lambda _c,t,l: binding if (t,l)==(tenant,2) else None)
    quoted_posts, reaction_posts = [], []
    quotes = {}

    def send_connect(credentials, text, request_id, **kwargs):
        assert credentials['conversation_id']==ADDRESS
        assert kwargs['quoted_message_id']==raw['externalMessageId']
        quoted_posts.append(request_id)
        quotes[request_id] = str(uuid4())
        # Simulate losing the transport response after submission.
        raise TimeoutError('Synthetic lost quote receipt')

    def quote_lookup(credentials, message_id, request_id, quoted_id):
        assert credentials['conversation_id']==ADDRESS
        assert quoted_id==raw['externalMessageId']
        return {'message_id':quotes[request_id],'provider_accepted':True,'delivery_state':'sent',
                'provider_message_id':'SYNTHETIC_QUOTED_MESSAGE'}

    monkeypatch.setattr(sender,'send_connect',send_connect)
    monkeypatch.setattr(sender,'quoted_delivery_status',quote_lookup)
    monkeypatch.setattr('tenant_connect_transport.quoted_delivery_status',quote_lookup)
    monkeypatch.setattr(sender,'record_connect_outbound',lambda *a,**k:None)

    # The existing PWA provider-selector is covered by its own suite. Here it
    # returns a synthetic native binding; actual A01 bearer/target guards,
    # receipt reservation and exact dispatch paths still run against PostgreSQL.
    monkeypatch.setattr(reactions,'_connect',connect)
    monkeypatch.setattr(reactions,'_authorize',lambda *_:
                        (binding,{'id':raw['externalMessageId'],'from_me':False}))
    def reaction_submit(route, request_id, *, kind, text, reaction):
        assert kind=='reaction' and route['conversation_id']==ADDRESS and reaction['id']==raw['externalMessageId']
        reaction_posts.append((request_id,text))
        if text=='😂':
            raise TenantPlatformError('Synthetic lost reaction receipt')
        return {'external_message_id':'SYNTHETIC_REACTION'}
    monkeypatch.setattr('tenant_whatsapp_native_transport.submit',reaction_submit)
    monkeypatch.setattr('tenant_whatsapp_native_transport.lookup',lambda *a,**kw:
                        {'providerAccepted':True,'externalMessageId':'SYNTHETIC_REACTION'})

    async def exercise():
        async with TestClient(TestServer(app)) as client:
            async def request(method, name, data=None, *, token='main', expected=200):
                response = await client.request(method,PREFIX+'/dialogs/2/'+name,
                    headers={'Authorization':'Bearer '+tokens[token]}, **({'json':data} if data is not None else {}))
                assert response.status==expected, await response.text()
                return await response.json()
            def data(**fields):
                return {'request_id':str(uuid4()), 'episode':episode, 'revision':7, **fields}

            history = await request('GET','history')
            assert history['messages'][0]['quote_available']
            draft = await request('GET',f'draft-quote?message_id={message}&episode={episode}')
            assert draft=={'id':message,'text':'Synthetic original','kind':'text'}
            await request('POST','reply',data(text='synthetic',quote_message_id=other),expected=404)
            await request('POST','reply',data(text='synthetic',quote_message_id=message,revision=6),expected=409)
            await request('POST','reply',data(text='synthetic',quote_message_id=message),token='other',expected=404)
            quoted = data(text='synthetic',quote_message_id=message)
            assert (await request('POST','reply',quoted))['status']=='unknown'
            assert (await request('GET','reply/status?request_id='+quoted['request_id']))['status']=='sent'
            assert (await request('POST','reply',quoted))['status']=='sent'
            assert len(quoted_posts)==1

            react = data(emoji='😂',message_id=message)
            await request('POST','reaction',data(emoji='😂',message_id=other),expected=404)
            await request('POST','reaction',data(emoji='😂',message_id=message,revision=6),expected=409)
            assert (await request('POST','reaction',react))['state']=='unknown'
            assert (await request('GET','reaction/status?request_id='+react['request_id']))['state']=='accepted'
            assert (await request('POST','reaction',react))['state']=='accepted'
            assert (await request('POST','reaction',data(emoji='',message_id=message)))['state']=='accepted'
            assert [r[1] for r in reaction_posts]==['😂','']
            await request('POST','reaction',data(emoji='X',message_id=message),expected=400)
            await request('GET','reaction/status?request_id='+react['request_id'],token='other',expected=404)

            original_claim = sender.mark_sending
            def tombstone_after_claim(item, selected):
                result = original_claim(item, selected)
                with connect() as conn:
                    conn.execute("""UPDATE saas_crm_messages
                      SET raw=raw||'{"message_deleted":true}'::jsonb WHERE id=%s::uuid""",(message,))
                return result
            monkeypatch.setattr(sender,'mark_sending',tombstone_after_claim)
            await request('POST','reply',data(text='must not send',quote_message_id=message),expected=404)
            assert len(quoted_posts)==1
            await request('POST','reaction',data(emoji='😂',message_id=message),expected=404)
            await request('GET',f'draft-quote?message_id={message}&episode={episode}',expected=404)
            assert len(reaction_posts)==2

            with connect() as conn:
                conn.execute("""UPDATE saas_crm_messages SET raw=raw-'message_deleted' WHERE id=%s::uuid""",(message,))
            original_reserve = reactions.reserve
            def revoke_after_reserve(*args,**kwargs):
                result = original_reserve(*args,**kwargs)
                with connect() as conn:
                    conn.execute("DELETE FROM saas_a01_mobile_auth WHERE digest=%s",(scope.digest('session',tokens['race']),))
                return result
            monkeypatch.setattr(reactions,'reserve',revoke_after_reserve)
            await request('POST','reaction',data(emoji='🙏',message_id=message),token='race',expected=401)
            assert len(reaction_posts)==2, 'revoked bearer did not reach provider'
    asyncio.run(exercise())
