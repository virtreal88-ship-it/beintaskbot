"""Real multipart/bootstrap/Postgres, bounded AAC conversion, mocked WhatsApp only."""
import asyncio
import base64
import json
import secrets
import shutil
import subprocess
from uuid import uuid4

from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
import pytest

from test_tenant_mobile_a01_login import OWNER, worker
from tenant_mobile_a01_login import PREFIX, configured
from tenant_mobile_a01_work import WRITE_FLAG

ADDRESS = '15550000023@s.whatsapp.net'
PHOTO = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN0sAAAAASUVORK5CYII=')


def test_upload_uses_existing_direct_authority_receipts_and_android_aac(worker,monkeypatch,tmp_path):
    from tenant_ai_agents_schema import ensure_schema as ensure_ai
    from tenant_chat_ai_schema import ensure_schema as ensure_chat
    import tenant_chat_send_store as send_store
    import tenant_customer_media_service as media
    import tenant_customer_voice_service as voice

    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Existing server ffmpeg/ffprobe are required for the synthetic Android AAC conversion test.')
    wav = tmp_path/'synthetic-android-recording.m4a'
    subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-f','lavfi','-i','sine=frequency=600:duration=1',
                    '-ac','1','-ar','44100','-c:a','aac',str(wav)],check=True,timeout=20)
    aac = wav.read_bytes()

    app,connect,tenant,foreign = worker
    channel,episode = str(uuid4()),str(uuid4())
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv(WRITE_FLAG,'true')
    monkeypatch.setenv('CUSTOMER_MEDIA_ENABLED','true')
    monkeypatch.setenv('CUSTOMER_VOICE_ENABLED','true')
    monkeypatch.delenv('BEINONE_A01_UPLOAD_ENABLED',raising=False)
    monkeypatch.setattr('tenant_chat_ai_schema._ready',False)
    monkeypatch.setattr('tenant_ai_agents_schema._ready',False)
    scope = configured()
    tokens = {k:secrets.token_urlsafe(32) for k in ('main','race','foreign')}
    binding = {'provider':'connect','tenant_id':tenant,'channel_id':channel,'conversation_id':ADDRESS,
               'api_key':'synthetic-key-hidden','native':{'gateway_id':'fixture','scope':{
                   'tenant':tenant,'source':channel,'generation':1,'account':'synthetic'}}}
    with connect() as conn:
        ensure_ai(conn); ensure_chat(conn)
        from tenant_whatsapp_native_inbox import migrate as migrate_inbox
        from tenant_whatsapp_native_consumer import migrate as migrate_consumer
        with conn.cursor() as cur:
            migrate_inbox(cur)
            migrate_consumer(cur)
        conn.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s,'connect','connected')",(tenant,))
        conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
          VALUES(%s,%s,'Synthetic','connected')""",(tenant,channel))
        conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id)
          VALUES(%s,%s,%s,2)""",(tenant,channel,ADDRESS))
        conn.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
          VALUES(%s,'active',now(),true,1)""",(tenant,))
        conn.execute("""INSERT INTO saas_dialog_episodes(tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id)
          VALUES(%s,%s,%s,%s,2,%s,%s)""",(tenant,episode,channel,ADDRESS,OWNER,OWNER))
        conn.execute("""INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
          VALUES(%s,%s,%s,%s,'accepted',%s,7)""",(tenant,channel,ADDRESS,episode,OWNER))
        for label,token in tokens.items():
            browser = str(uuid4())
            conn.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
              VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser,foreign if label=='foreign' else tenant,OWNER))
            conn.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
              VALUES(%s,%s,now()+interval '1 hour')""",(scope.digest('session',token),browser))

    monkeypatch.setattr(send_store,'_connect',connect)
    monkeypatch.setattr(send_store,'connect_route',lambda _c,t,l: binding if (t,l)==(tenant,2) else None)
    monkeypatch.setattr(media,'_connect',connect)
    monkeypatch.setattr(voice,'_connect',connect)
    submits, journal, lookups = [], {}, []

    def provider(route,request_id,*,kind,mime,content,**metadata):
        assert route['channel_id']==channel and route['conversation_id']==ADDRESS and route['author_id']==OWNER
        submits.append((request_id,kind))
        if kind=='image':
            assert mime=='image/png' and content==PHOTO and metadata['caption']=='Synthetic caption'
        else:
            assert kind=='voice' and mime=='audio/ogg' and content.startswith(b'OggS') and b'OpusHead' in content
            assert 0<len(content)<len(aac)
        journal[request_id] = {'id':str(uuid4()),'externalMessageId':'TEST'+request_id.replace('-',''),
            'operationId':request_id,'channelId':channel,'conversationId':ADDRESS,'clientMessageId':request_id,
            'authorId':str(OWNER),'crmConversationId':'2','inputHash':route.get('input_hash',''),
            'type':route.get('media_type','audio'),'status':'sent','providerAccepted':True,'delivered':False,'retrySafe':False}
        if kind=='voice':
            raise TimeoutError('Synthetic lost voice reply after submission')
        return journal[request_id]

    def lookup(route,request_id):
        assert route['conversation_id']==ADDRESS
        lookups.append(request_id)
        return journal[request_id]
    monkeypatch.setattr('tenant_whatsapp_native_transport.media_receipt',provider)
    monkeypatch.setattr('tenant_whatsapp_native_transport.lookup',lookup)

    async def exercise():
        async with TestClient(TestServer(app)) as client:
            async def req(method,name,*,command=None,kind='image/png',content=PHOTO,token='main',expected=200,headers=None):
                multipart = None
                if command is not None:
                    multipart = FormData()
                    multipart.add_field('command',json.dumps(command),content_type='application/json')
                    multipart.add_field('file',content,filename='test.m4a' if kind.startswith('audio/') else 'photo.png',content_type=kind)
                auth={'Authorization':'Bearer '+tokens[token],**(headers or {})}
                response=await client.request(method,PREFIX+'/dialogs/2/'+name,headers=auth,data=multipart)
                assert response.status==expected,await response.text()
                return await response.json()
            mk = lambda **kw:{'request_id':str(uuid4()),'episode':episode,'revision':7,**kw}
            attach=mk(text='Synthetic caption')
            history=await req('GET','history')
            assert not history['work']['can_voice'] and not history['work']['can_attach']
            await req('POST','attachment',command=attach,expected=404)
            monkeypatch.setenv('BEINONE_A01_UPLOAD_ENABLED','true')
            history=await req('GET','history')
            assert history['work']['can_voice'] and history['work']['can_attach']
            await req('POST','attachment',command={**attach,'revision':6},expected=409)
            await req('POST','attachment',command=attach,expected=403,headers={'Origin':'https://elsewhere.invalid'})
            await req('POST','attachment',command=attach,kind='text/html',expected=400)
            await req('POST','attachment',command=attach,content=b'Not PNG',expected=400)
            await req('POST','attachment',command=attach,content=PHOTO+b'0'*(5*1024*1024),expected=413)
            await req('POST','attachment',command=attach,token='foreign',expected=404)
            await req('POST','voice',command=mk(),kind='audio/mp4',content=b'Not audio',expected=400)
            assert not submits
            pic=await req('POST','attachment',command=attach)
            assert pic['status']=='sent' and pic['provider_accepted'] and not pic['retry_safe']
            assert (await req('POST','attachment',command=attach))['status']=='sent'
            assert 'externalMessageId' not in str(pic) and 'synthetic-key' not in str(pic)
            audio=mk()
            assert (await req('POST','voice',command=audio,kind='audio/mp4',content=aac))['status']=='unknown'
            assert (await req('POST','voice',command=audio,kind='audio/mp4',content=aac))['status']=='unknown'
            assert (await req('GET','voice/status?request_id='+audio['request_id']))['status']=='sent'
            assert submits==[(attach['request_id'],'image'),(audio['request_id'],'voice')]
            standin = binding['native']['scope']
            old_generation = standin['generation']
            prior_lookups = len(lookups)
            standin['generation'] = 2
            await req('GET','voice/status?request_id='+audio['request_id'],expected=409)
            assert len(lookups)==prior_lookups
            standin['generation'] = old_generation
            with connect() as conn:
                out=conn.execute("""SELECT message_type,body FROM saas_crm_messages WHERE tenant_id=%s::uuid
                  AND direction='outgoing' ORDER BY message_type""",(tenant,)).fetchall()
                assert out==[{'message_type':'audio','body':''},{'message_type':'image','body':'Synthetic caption'}]
            original=media.mark_sending
            def revoke_after_mark(item,route):
                result=original(item,route)
                with connect() as conn:
                    conn.execute('DELETE FROM saas_a01_mobile_auth WHERE digest=%s',(scope.digest('session',tokens['race']),))
                return result
            monkeypatch.setattr(media,'mark_sending',revoke_after_mark)
            await req('POST','attachment',command=mk(text='Do not send'),token='race',expected=401)
            assert len(submits)==2
    asyncio.run(exercise())
