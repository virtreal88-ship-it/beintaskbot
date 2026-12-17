"""Synthetic group transcript, source and roster authorization through native HTTP."""
import asyncio
import json
import secrets
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer

from test_tenant_mobile_a01_login import OWNER, OTHER, worker
from tenant_mobile_a01_login import PREFIX, configured

ADDRESS='1203631234567@g.us'


def test_group_physical_combined_media_cursor_and_roster_use_current_exact_scope(worker,monkeypatch):
    from tenant_dialog_group_work import migrate
    app,connect,tenant,foreign=worker
    first,second,bad,original,reply,old_photo,episode=(str(uuid4()) for _ in range(7))
    channels=(first,second,bad)
    leads={first:2,second:3,bad:4}
    gateway={src:str(uuid4()) for src in channels}
    accounts={src:f'155500000{i:02d}@s.whatsapp.net' for i,src in enumerate(channels)}
    tokens={label:secrets.token_urlsafe(32) for label in ('owner','other','foreign')}
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv('BEINONE_A01_GROUP_READ_ENABLED','true')
    monkeypatch.setenv('BEINONE_A01_DIALOG_MENU_ENABLED','true')
    scope=configured()

    def connect_route(_cur,t,lead,**_opts):
        src=next((src for src,item in leads.items() if lead==item),None)
        if t!=tenant or not src or src==bad:
            return None
        return {'provider':'connect','tenant_id':tenant,'channel_id':src,'conversation_id':ADDRESS,'api_key':'hidden',
                'native':{'gateway_id':gateway[src],'scope':{'tenant':tenant,'source':src,'generation':'g1','account':accounts[src]}}}

    monkeypatch.setattr('tenant_connect_transport.connect_route',connect_route)
    monkeypatch.setattr('tenant_chat_ai_schema._ready',False)
    monkeypatch.setattr('tenant_ai_agents_schema._ready',False)
    with connect() as conn:
        from tenant_chat_ai_schema import ensure_schema as ensure_chat
        from tenant_ai_agents_schema import ensure_schema as ensure_ai
        ensure_chat(conn);ensure_ai(conn)
        with conn.cursor() as cur:
            migrate(cur)
        for src,name in zip(channels,('Линия A','Линия B','Removed')):
            conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
              VALUES(%s,%s,%s,'connected')""",(tenant,src,name))
            conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name)
              VALUES(%s,%s,%s,%s,'Group fixture')""",(tenant,src,ADDRESS,leads[src]))
        conn.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
          VALUES(%s,'active',now(),true,1)""",(tenant,))
        conn.execute("""INSERT INTO saas_dialog_episodes(tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id,group_leader_channel_id)
          VALUES(%s,%s,%s,%s,2,%s,%s,%s)""",(tenant,episode,first,ADDRESS,OWNER,OWNER,first))
        conn.execute("""INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
          VALUES(%s,%s,%s,%s,'accepted',%s,7)""",(tenant,first,ADDRESS,episode,OWNER))
        conn.execute("""INSERT INTO saas_dialog_group_participants
          (tenant_id,id,episode_id,channel_id,conversation_id,actor_id,account_jid,generation,gateway_id)
          VALUES(%s,%s,%s,%s,%s,%s,%s,'g1',%s)""",(tenant,uuid4(),episode,first,ADDRESS,OWNER,accounts[first],gateway[first]))
        conn.execute("""INSERT INTO saas_connect_participant_display_names
          (tenant_id,connect_channel_id,conversation_id,participant_jid,display_name,updated_by)
          VALUES(%s,%s,%s,'15550000111@s.whatsapp.net','Participant fixture',%s)""",(tenant,first,ADDRESS,OWNER))
        def seed(src,ident,text,minutes,*,kind='text',provider=None,quote=None):
            facts={'conversationId':ADDRESS,'channelId':src,'participantJid':'15550000111@s.whatsapp.net','fromMe':False}
            if provider:facts['externalMessageId']=provider
            if quote:facts['quotedExternalMessageId']=quote
            conn.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,
              body,message_type,happened_at,author_name,raw) VALUES(%s,%s,%s,%s,%s,'incoming',%s,%s,
              now()-(%s*interval '1 minute'),'15550000111@s.whatsapp.net',%s::jsonb)""",
              (ident,tenant,leads[src],'connect:'+str(uuid4()),'connect:'+src,text,kind,minutes,json.dumps(facts)))
        seed(first,original,'Old original on A',45,provider='EXACT_ORIGINAL')
        seed(first,reply,'Reply shown',1,quote='EXACT_ORIGINAL')
        seed(second,old_photo,'Photo on B',2,kind='image')
        seed(first,str(uuid4()),'Proven duplicate',4,provider='DUPLICATE_MSG_123')
        seed(second,str(uuid4()),'Proven duplicate',4,provider='DUPLICATE_MSG_123')
        seed(bad,str(uuid4()),'Blocked source text',1)
        for minute in range(3,25):
            seed(first,str(uuid4()),'Filler on A',minute)
        conn.execute("""INSERT INTO saas_tenant_audit_events(id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
          VALUES(%s,%s,%s,'dialog_accept','dialog_episode',%s,%s::jsonb)""",
          (uuid4(),tenant,OWNER,episode,json.dumps({'operator_id':str(OWNER),'channel_id':first,'conversation_id':ADDRESS})))
        for label,token in tokens.items():
            browser=str(uuid4())
            conn.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
              VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser,foreign if label=='foreign' else tenant,OTHER if label=='other' else OWNER))
            conn.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
              VALUES(%s,%s,now()+interval '1 hour')""",(scope.digest('session',token),browser))

    roster_calls=[]
    async def roster(route):
        roster_calls.append(route['channel_id'])
        return {'status':'available','observed_at':'2026-12-17T12:00:00+00:00','total':2,'unresolved':1,
                'phones':['+15550000111']}
    monkeypatch.setattr('tenant_group_participants.fetch_cached',roster)
    downloads=[]
    async def download(item,**_kwargs):
        downloads.append(item['route']['channel_id'])
        return b'fixture-image','image/png'
    monkeypatch.setattr('tenant_connect_media.download_media',download)

    async def run():
        async with TestClient(TestServer(app)) as client:
            async def req(path,*,token='owner',expected=200,method='GET'):
                response=await client.request(method,PREFIX+'/dialogs/2/'+path,headers={'Authorization':'Bearer '+tokens[token]})
                assert response.status==expected,await response.text()
                return response
            listed=await client.get(PREFIX+'/dialogs',headers={'Authorization':'Bearer '+tokens['owner']})
            assert listed.status==200,await listed.text()
            assert any(dialog['id']=='2' and dialog.get('is_group') for dialog in (await listed.json())['dialogs'])
            for label,expected_group in [('owner',True),('other',False),('foreign',False)]:
                filtered=await client.get(PREFIX+'/dialogs',params={'lifecycle':'all','search':'Group fixture'},
                    headers={'Authorization':'Bearer '+tokens[label]})
                assert filtered.status==200,await filtered.text()
                body=await filtered.json()
                assert any(x.get('is_group') for x in body['dialogs']) is expected_group
                assert 'next_before' in body
                assert all(x.get('id')!='4' for x in body['dialogs'])
            phys=await (await req('history')).json()
            assert phys['draft_only'] and not phys['group_view'] and phys['group_history_available']
            assert all(m['source']['label']=='Линия A' for m in phys['messages'])
            assert phys['operator_events'][0]['kind']=='accept'
            combined=await (await req('group-history')).json()
            assert combined['group_view'] and len(combined['lines'])==2
            assert [m['id'] for m in combined['messages'] if m['kind']=='image']==[old_photo]
            assert 'Blocked source text' not in str(combined) and '15550000111' not in str(combined) and first not in str(combined)
            line = next(item['handle'] for item in combined['lines'] if item['label']=='Линия B')
            selected=await (await req('group-history?line='+line)).json()
            assert all(m['source']['label']=='Линия B' for m in selected['messages'])
            assert old_photo in {m['id'] for m in selected['messages']}
            assert sum(m['text']=='Proven duplicate' for m in combined['messages'])==1
            await req('group-history?line='+line+'&before='+combined['next_before'],expected=404)
            quote=next(m for m in combined['messages'] if m['id']==reply)
            jumped=await (await req('group-history/quoted/'+quote['quoted']['group_ref'])).json()
            assert jumped['anchor_message_id']==original
            assert (await (await req('group-history?before='+combined['next_before'])).json())['messages']
            old_second=gateway[second]
            gateway[second]=str(uuid4())
            await req('group-history?before='+combined['next_before'],expected=409)
            await req('group-history?line='+line,expected=409)
            gateway[second]=old_second
            await req('group-history',token='other',expected=404)
            await req('group-history',token='foreign',expected=404)
            await req('menu',expected=404)
            await req('menu/ai-journal',expected=404)
            await req('group-history/reply',method='POST',expected=404)
            await req('group-history/attachment',method='POST',expected=404)
            await req('group-history/media/'+old_photo,method='HEAD',expected=204)
            assert not downloads
            assert await (await req('group-history/media/'+old_photo)).read()==b'fixture-image' and downloads==[second]
            await req('media/'+old_photo,expected=404)
            listing=await (await req('group-roster?q=fixture')).json()
            assert listing['names']==['Participant fixture'] and listing['total']==2 and 'phones' not in listing
            assert roster_calls==[first]
            with connect() as conn:
                conn.execute("UPDATE saas_dialog_group_participants SET left_at=now() WHERE tenant_id=%s",(tenant,))
            await req('group-history?before='+combined['next_before'],expected=404)
            await req('group-roster',expected=404)
            assert roster_calls==[first]
    asyncio.run(run())
