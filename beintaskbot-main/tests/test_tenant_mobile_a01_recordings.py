"""Playback of a synthetic already-consented PWA recording, never a call."""
import asyncio
import io
import json
import secrets
import wave
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer
from cryptography.fernet import Fernet

from test_tenant_mobile_a01_login import OWNER, worker
from tenant_mobile_a01_login import PREFIX, configured


def test_a01_recording_requires_real_consent_binding_and_exact_current_bearer(worker,monkeypatch):
    from tenant_browser_calls import migrate as browser_schema
    import tenant_call_recordings as storage

    app,connect,tenant,foreign=worker
    channel,call,recording,message,manual,manual_message,gateway,boot=[str(uuid4()) for _ in range(8)]
    address='15550000444@s.whatsapp.net'
    raw=io.BytesIO()
    with wave.open(raw,'wb') as wav:
        wav.setparams((1,2,16000,0,'NONE','not compressed'))
        wav.writeframes(b'\x00\x00'*16000)
    audio=raw.getvalue()
    key=Fernet(Fernet.generate_key())
    monkeypatch.setattr(storage,'_connect',connect)
    monkeypatch.setattr(storage,'_fernet',lambda:key)
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv('BEINONE_A01_DIALOG_MENU_ENABLED','true')
    monkeypatch.delenv('BEINONE_A01_CALL_RECORDINGS_ENABLED',raising=False)
    scope=configured()
    tokens={label:secrets.token_urlsafe(32) for label in ('owner','foreign')}
    with connect() as conn:
        with conn.cursor() as cur:
            browser_schema(cur)
            storage.migrate(cur)
        conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
          VALUES(%s,%s,'Fixture','connected')""",(tenant,channel))
        conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id)
          VALUES(%s,%s,%s,2),(%s,%s,'15550000445@s.whatsapp.net',3)""",(tenant,channel,address,tenant,channel))
        conn.execute("""INSERT INTO saas_browser_calls(id,tenant_id,gateway_id,boot_id,channel_id,
          conversation_id,lead_id,peer_jid,provider_id,actor_id,direction,state,consent,recording_id,recording_state)
          VALUES(%s,%s,%s,%s,%s,%s,2,%s,'synthetic-call',%s,'inbound','ended',true,%s,'ready')""",
                     (call,tenant,gateway,boot,channel,address,address,OWNER,recording))
        for ident,record,call_id in ((message,recording,call),(manual_message,manual,None)):
            conn.execute("""INSERT INTO saas_test_call_recordings(id,tenant_id,channel_id,conversation_id,lead_id,
              actor_id,call_digest,bundle_digest,duration_ms,complete,end_code,encrypted,happened_at,expires_at,browser_call_id)
              VALUES(%s,%s,%s,%s,2,%s,%s,'synthetic',1000,true,'ended',%s,now(),now()+interval '1 day',%s)""",
                         (record,tenant,channel,address,OWNER,record,key.encrypt(audio),call_id))
            conn.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,
              channel,body,message_type,raw) VALUES(%s,%s,2,%s,'system',%s,'','call_recording',%s::jsonb)""",
                         (ident,tenant,'internal:call-recording:'+record,'connect:'+channel,
                          json.dumps({'recording_id':record,'call_account_number':'15550000444','direction':'outbound'})))
        for label,token in tokens.items():
            browser=str(uuid4())
            conn.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
              VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser,foreign if label=='foreign' else tenant,OWNER))
            conn.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
              VALUES(%s,%s,now()+interval '1 hour')""",(scope.digest('session',token),browser))

    async def exercise():
        async with TestClient(TestServer(app)) as client:
            async def req(path,*,method='GET',token='owner',expected=200,headers=None):
                r=await client.request(method,PREFIX+path,headers={'Authorization':'Bearer '+tokens[token],**(headers or {})})
                assert r.status==expected,await r.text()
                return r
            first=await (await req('/dialogs/2/history')).json()
            assert first['dialog_menu_available'] and first['messages']==[]
            monkeypatch.setenv('BEINONE_A01_CALL_RECORDINGS_ENABLED','true')
            page=await (await req('/dialogs/2/history')).json()
            assert [m['id'] for m in page['messages']]==[message]
            m=page['messages'][0]
            assert m['media_available'] and m['call_recording']['direction']=='inbound'
            assert recording not in str(page) and '15550000444' not in str(page)
            path='/dialogs/2/media/'+message
            assert (await req(path,method='HEAD',expected=204)).headers['Cache-Control']=='no-store'
            ranged=await req(path,headers={'Range':'bytes=0-3'},expected=206)
            assert await ranged.read()==b'RIFF' and ranged.headers['Content-Type']=='audio/wav'
            await req('/dialogs/2/media/'+manual_message,expected=404)
            await req('/dialogs/3/media/'+message,expected=404)
            await req(path,token='foreign',expected=404)
            with connect() as conn:
                conn.execute("UPDATE saas_browser_calls SET consent=false WHERE tenant_id=%s::uuid AND id=%s::uuid",(tenant,call))
            await req(path,expected=404)
            with connect() as conn:
                conn.execute("UPDATE saas_browser_calls SET consent=true WHERE tenant_id=%s::uuid AND id=%s::uuid",(tenant,call))
                conn.execute("UPDATE saas_test_call_recordings SET expires_at=now()-interval '1 minute' WHERE id=%s::uuid",(recording,))
            await req(path,expected=410)
    asyncio.run(exercise())
