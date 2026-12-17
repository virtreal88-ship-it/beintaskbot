"""Synthetic confirmed removal preserves history and cannot cross actors or routes."""
import asyncio
import secrets
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer

from test_tenant_mobile_a01_login import OWNER, OTHER, worker
from tenant_mobile_a01_login import PREFIX, configured


def test_confirmed_a01_removal_uses_pwa_tombstone_and_preserves_crm_history(worker,monkeypatch):
    app,connect,tenant,foreign=worker
    from tenant_ai_agents_schema import ensure_schema as ensure_ai
    from tenant_chat_ai_schema import ensure_schema as ensure_chat
    import tenant_operator_dialog_removal as pwa
    channel=str(uuid4())
    address='15550000777@s.whatsapp.net'
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv('BEINONE_A01_DIALOG_MENU_ENABLED','true')
    monkeypatch.setattr('tenant_chat_ai_schema._ready',False)
    monkeypatch.setattr('tenant_ai_agents_schema._ready',False)
    monkeypatch.setattr(pwa,'_connect',connect)
    scope=configured()
    tokens={n:secrets.token_urlsafe(32) for n in ('owner','other','foreign','revoked')}
    with connect() as conn:
        ensure_chat(conn);ensure_ai(conn)
        conn.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status) VALUES(%s,%s,'Fixture','connected')",
                     (tenant,channel))
        conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name)
          VALUES(%s,%s,%s,2,'Fixture'),(%s,%s,'15550000778@s.whatsapp.net',3,'Other')""",
                     (tenant,channel,address,tenant,channel))
        for role,token in tokens.items():
            browser=str(uuid4())
            conn.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
              VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser,foreign if role=='foreign' else tenant,
                                                           OTHER if role=='other' else OWNER))
            conn.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
              VALUES(%s,%s,now()+interval '1 hour')""",(scope.digest('session',token),browser))
        conn.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
          VALUES(%s,%s,2,'inbound','connect:'||%s,'incoming','Synthetic text saved')""",(uuid4(),tenant,channel))

    async def exercise():
        async with TestClient(TestServer(app)) as client:
            async def request(method,path,*,token='owner',data=None,expected=200):
                r=await client.request(method,PREFIX+path,headers={'Authorization':'Bearer '+tokens[token]},
                                       **({'json':data} if data is not None else {}))
                assert r.status==expected,await r.text()
                return await r.json()
            async def listing():
                return {item['id'] for item in (await request('GET','/dialogs'))['dialogs']}
            assert '2' in await listing()
            keys=await request('GET','/dialogs/2/menu')
            assert keys['can_remove_dialog'] and keys['can_view_ai_journal']
            assert 'Переписка сохранится' in keys['removal_confirmation']['ru']
            command={'request_id':str(uuid4()),'confirmed':True,'permit':keys['removal_permit']}
            staff=await request('GET','/dialogs/2/menu',token='other')
            assert staff=={'can_remove_dialog':False,'can_view_ai_journal':False}
            await request('GET','/dialogs/2/menu/ai-journal',token='other',expected=404)
            await request('POST','/dialogs/2/remove',token='other',data=command,expected=404)
            await request('POST','/dialogs/3/remove',data=command,expected=404)
            await request('POST','/dialogs/2/remove',data={**command,'confirmed':False},expected=400)
            old=await request('GET','/dialogs/2/menu',token='revoked')
            real_remove=pwa.remove
            def revoke_after_a01_prepare(*args,**kwargs):
                with connect() as conn:
                    conn.execute('DELETE FROM saas_a01_mobile_auth WHERE digest=%s',(scope.digest('session',tokens['revoked']),))
                return real_remove(*args,**kwargs)
            with monkeypatch.context() as patch:
                patch.setattr(pwa,'remove',revoke_after_a01_prepare)
                await request('POST','/dialogs/2/remove',token='revoked',data={**command,'permit':old['removal_permit']},expected=401)
            assert '2' in await listing()
            result=await request('POST','/dialogs/2/remove',data=command)
            assert result=={'removed':True,'dialog_id':'2','request_id':command['request_id'],'history_preserved':True}
            assert await request('POST','/dialogs/2/remove',data=command)==result
            assert '2' not in await listing()
            assert (await request('GET','/dialogs/2/history'))['messages'][0]['text']=='Synthetic text saved'
            with connect() as conn:
                row=conn.execute("""SELECT count(*) AS n FROM saas_operator_dialog_removals WHERE tenant_id=%s AND lead_id=2""",(tenant,)).fetchone()
                assert row['n']==1
                conn.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
                  VALUES(%s,%s,2,'new-inbound','connect:'||%s,'incoming','Only new message returns card')""",(uuid4(),tenant,channel))
            assert '2' in await listing()
    asyncio.run(exercise())
