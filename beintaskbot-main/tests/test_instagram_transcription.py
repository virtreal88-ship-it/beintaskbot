"""Employee-initiated Direct ASR with the real budget/receipt tables and synthetic WAV."""
import asyncio
import io
import json
import subprocess
import wave
from uuid import uuid4
from unittest.mock import Mock

import pytest
from cryptography.fernet import Fernet

from tenant_linear_policy import TenantLinearError
from test_instagram_ai import A,db,database,workspace,direct
import tenant_chat_ai_settings as settings
import tenant_instagram_transcription as asr


@pytest.fixture
def clip(direct,workspace,monkeypatch):
    profile,route,page,cmd=direct
    import tenant_ai_spend_budget
    cipher=Fernet(Fernet.generate_key())
    monkeypatch.setattr(settings,'_connect',lambda:workspace)
    monkeypatch.setattr(settings,'_fernet',lambda:cipher)
    monkeypatch.setattr(asr,'_fernet',lambda:cipher)
    monkeypatch.setattr(asr,'_connect',lambda:workspace)
    monkeypatch.setattr(tenant_ai_spend_budget,'_connect',lambda:workspace)
    monkeypatch.setenv('AI_MEDIA_OPERATION_PRICES_MICROUSD','{"whisper-1":{"asr":30000}}')
    monkeypatch.setenv('AI_TENANT_SPEND_LIMITS_MICROUSD',json.dumps({A:60000}))
    company_key='synthetic-company-asr-key'
    settings.save(profile,{'api_key':company_key,'enabled':True,'consent':True,'audio_enabled':True,
                           'model':'gpt-4.1','transcription_model':'whisper-1','daily_limit':30})
    assert workspace.execute("SELECT status FROM saas_tenant_integrations WHERE tenant_id=%s AND provider='chat_ai'",(A,))[0]['status']=='configured'
    data={k:v for k,v in cmd.items() if k!='source_message_id'}
    data.update(message='audio-row',key='a'*32)
    dialog={**page['dialog'],'thread':cmd['thread']}
    proof=asr._route(profile,data,dialog)
    monkeypatch.setattr(asr,'target',lambda *args:('http://crm.test/v1/dialogs',{}))
    async def fetch(url,headers,args):
        assert args=={'known':cmd['thread'],'proof':'1'}
        return dialog
    monkeypatch.setattr(asr,'_fetch',fetch)
    audio=io.BytesIO()
    with wave.open(audio,'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000);wav.writeframes(b'\0\0'*16000)
    state={'kind':'audio','mime':'audio/wav','blob':audio.getvalue(),'reads':0}
    def resource(url,headers,params):
        assert params['peer']==proof['peer_id'] and params['generation']==proof['generation']
        assert params['thread']==data['thread'] and params['message']==data['message'] and params['key']==data['key']
        if params.get('verify')=='1':
            return {**{k:params[k] for k in ('thread','message','key')},'kind':state['kind']}
        state['reads']+=1
        return state['mime'],state['blob']
    monkeypatch.setattr('tenant_instagram_attachments._resource',resource)
    model=Mock(return_value=('Synthetic transcript',{}))
    monkeypatch.setattr(asr,'transcribe',model)
    return profile,proof,data,state,model,page


def test_http_post_reuses_exact_source_and_reconciles_cost(clip,workspace):
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    profile,proof,data,state,model,page=clip
    origin='https://crm.test'
    app=web.Application()
    app.router.add_post('/transcribe',asr.handler(lambda _:profile,origin))
    query={'expected_tenant_id':A,'expected_user_id':str(profile['telegram_id'])}
    async def exercise():
        async with TestClient(TestServer(app)) as client:
            denied=await client.post('/transcribe',json=data,params=query,headers={'Origin':'https://other.test'})
            assert denied.status==403
            for nonce in (data['request'],data['request'],str(uuid4())):
                response=await client.post('/transcribe',json={**data,'request':nonce},params=query,headers={'Origin':origin})
                assert response.status==200 and (await response.json())=={'state':'ready','transcript':'Synthetic transcript'}
    asyncio.run(exercise())
    model.assert_called_once()
    assert workspace.execute("SELECT provider,status,reserved_calls FROM saas_chat_ai_runs")==[
        {'provider':'instagram','status':'completed','reserved_calls':1}]
    assert workspace.execute("SELECT state,actual_microusd FROM saas_ai_spend_reservations")==[
        {'state':'settled','actual_microusd':30000}]
    state['kind']='photo'
    with pytest.raises(TenantLinearError):asr.execute(profile,proof,data)
    assert model.call_count==1


def test_history_exposes_asr_permission_and_survives_optional_ai_failure(clip,monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    import tenant_instagram_ai as draft
    import tenant_instagram_inbox as inbox
    profile,proof,data,_,provider,_=clip
    monkeypatch.setattr(inbox,'target',lambda *args:('http://crm.test/v1/dialogs',{}))
    async def history(request):return await inbox.handle(request,lambda _:profile,'https://crm.test')
    app=web.Application()
    app.router.add_get('/dialogs',history)
    query={'expected_tenant_id':A,'expected_user_id':str(profile['telegram_id']),'thread':data['thread'],
           'source_revision':data['source_revision'],'limit':'16'}
    def unavailable(*args):
        raise RuntimeError('synthetic optional failure')
    async def exercise():
        async with TestClient(TestServer(app)) as client:
            response=await client.get('/dialogs',params=query)
            first=await response.json()
            assert response.status==200 and first['can_transcribe'] and first['ai']['available']
            monkeypatch.setattr(asr,'can_transcribe',unavailable)
            monkeypatch.setattr(draft,'options',unavailable)
            response=await client.get('/dialogs',params=query,headers={'If-None-Match':response.headers['ETag']})
            fallback=await response.json()
            assert response.status==200 and not fallback['can_transcribe'] and not fallback['ai']['available']
            assert fallback['messages']==first['messages'] and fallback['can_reply'] and fallback['work']==first['work']
    asyncio.run(exercise())
    provider.assert_not_called()


def test_possible_provider_acceptance_does_not_retry(clip,workspace):
    profile,proof,data,state,model,_=clip
    model.side_effect=TimeoutError()
    with pytest.raises(TenantLinearError,match='unconfirmed'):asr.execute(profile,proof,data)
    with pytest.raises(TenantLinearError,match='unknown'):asr.execute(profile,proof,{**data,'request':str(uuid4())})
    assert model.call_count==1
    assert workspace.execute("SELECT state FROM saas_ai_spend_reservations")[0]['state']=='unknown'


@pytest.mark.parametrize('reason',['consent','audio','settings_consent_off','copilot','disconnected','key_scope','budget','owner','agent','format','damaged_mp4','changed_during_download'])
def test_authority_and_budget_precede_provider(clip,workspace,monkeypatch,reason):
    profile,proof,data,state,model,page=clip
    history={**page,'can_comment':True,'work':{'source_revision':data['source_revision'],'revision':1}}
    assert asr.can_transcribe(profile,history)
    if reason=='consent':
        workspace.execute("""UPDATE saas_tenant_integrations SET metadata=metadata || '{"consent":false}'::jsonb""")
    elif reason in {'audio','copilot','settings_consent_off'}:
        current=settings.read(profile)
        settings.save(profile,{'enabled':reason!='settings_consent_off','consent':reason!='settings_consent_off',
                               'audio_enabled':reason!='audio','copilot_enabled':reason!='copilot','daily_limit':30,
                               'model':'gpt-4.1','transcription_model':'whisper-1','expected_updated_at':current['updated_at']})
    elif reason=='disconnected':
        workspace.execute("""UPDATE saas_tenant_integrations SET status='disconnected' WHERE provider='chat_ai'""")
    elif reason=='key_scope':
        wrong=asr._fernet().encrypt(json.dumps({'tenant_id':str(uuid4()),'provider':'chat_ai','api_key':'wrong-company'}).encode())
        workspace.execute("UPDATE saas_tenant_integrations SET secrets=%s WHERE provider='chat_ai'",(wrong,))
    elif reason=='budget':monkeypatch.setenv('AI_TENANT_SPEND_LIMITS_MICROUSD',json.dumps({A:100}))
    elif reason=='owner':workspace.execute('UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=11',(A,))
    elif reason=='agent':workspace.execute('UPDATE saas_ai_agents SET enabled=false WHERE tenant_id=%s',(A,))
    elif reason=='format':state['kind']='video'
    elif reason=='damaged_mp4':state.update(mime='audio/mp4',blob=b'damaged mp4')
    else:
        read=asr._content
        def changed(*args,**kwargs):
            result=read(*args,**kwargs)
            if not kwargs['verify']:
                workspace.execute("UPDATE saas_instagram_dialog_work SET state='closed',revision=revision+1")
                workspace.commit()
            return result
        monkeypatch.setattr(asr,'_content',changed)
    workspace.commit()
    if reason in {'consent','settings_consent_off','audio','copilot','disconnected','owner','agent'}:
        assert not asr.can_transcribe(profile,history)
    with pytest.raises(TenantLinearError):asr.execute(profile,proof,data)
    model.assert_not_called()
    assert not workspace.execute("SELECT id FROM saas_ai_spend_reservations")


@pytest.mark.parametrize('mime',['audio/mp4','audio/x-m4a'])
def test_saved_company_key_and_model_receive_verified_mp4_audio(clip,tmp_path,mime):
    profile,proof,data,state,provider,page=clip
    output=tmp_path/'voice.m4a'
    subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-f','wav','-i','pipe:0','-c:a','aac',str(output)],
                   input=state['blob'],check=True,timeout=15)
    state.update(mime=mime,blob=output.read_bytes())
    assert asr.execute(profile,proof,data)['state']=='ready'
    provider.assert_called_once_with('synthetic-company-asr-key','whisper-1',state['blob'],'m4a','audio/mp4',with_usage=True)


def test_revoked_before_return_hides_completed_transcript(clip,workspace):
    profile,proof,data,state,model,_=clip
    def revoke(*args,**kwargs):
        workspace.execute("UPDATE saas_instagram_dialog_work SET state='closed',revision=revision+1")
        workspace.commit()
        return 'Synthetic private transcript',{}
    model.side_effect=revoke
    with pytest.raises(TenantLinearError):asr.execute(profile,proof,data)
    with pytest.raises(TenantLinearError):asr.execute(profile,proof,data)
    assert model.call_count==1
