"""Offline PostgreSQL authority + mocked bounded media transport. No customer traffic."""
import asyncio
import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch
import pytest
from cryptography.fernet import Fernet
from test_tenant_support_inbox import database, db, A, B, CA, CB, PROFILE
import tenant_chat_attachment_store as store
import tenant_chat_attachment_api as api
import tenant_connect_media as media
import tenant_operator_dialogs as dialogs
from tenant_linear_policy import TenantLinearError

MID = str(uuid.UUID(int=901))


@pytest.fixture(autouse=True)
def clear_attachment_api_memory():
    media._media_budgets.clear()
    media._media_flights.clear()
    media._media_active=0
    media._media_auto_active=0
    media._media_video_active=0
    api.MEDIA_CACHE.clear()
    api.MEDIA_CACHE_BYTES = 0
    api.MEDIA_INFLIGHT.clear()
    api.VIDEO_INFLIGHT.clear()
    api.LARGE_VIDEO_CACHE.clear()
    api.REQUESTS.clear()

@pytest.fixture
def media_db(db, monkeypatch):
    monkeypatch.setattr(store, '_connect', lambda: db)
    cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr('tenant_connect_transport._fernet', lambda: cipher)
    db.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets) VALUES(%s::uuid,'connect','connected',%s)",
               (A, cipher.encrypt(b'{"api_key":"test-key"}')))
    db.execute("UPDATE saas_crm_messages SET external_id=%s,message_type='audio',raw=%s::jsonb WHERE tenant_id=%s::uuid",
               ('connect:'+MID, json.dumps({'conversationId':'client'}), A))
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,permissions) VALUES(%s::uuid,33,'worker',%s::jsonb)", (A,json.dumps(["dialogs"])))
    db.commit()
    return db


def test_operator_connect_media_needs_no_kommo_crm_or_ai(media_db):
    person = {'tenant_id':A,'telegram_id':33}
    for _ in range(2):
        result=store.load(person,41,'connect:'+MID)
        assert result['route']['channel_id']==CA and result['provider']=='connect'
    assert media_db.execute('SELECT count(*) AS n FROM saas_ai_agent_jobs')[0]['n']==0
    assert media_db.execute('SELECT count(*) AS n FROM saas_crm_deals')[0]['n']==0
    assert media_db.execute('SELECT count(*) AS n FROM saas_support_tickets')[0]['n']==0


def test_case_media_request_is_bound_to_exact_channel_and_conversation(media_db):
    person={'tenant_id':A,'telegram_id':33}
    with pytest.raises(TenantLinearError) as wrong_channel:
        store.load(person,41,'connect:'+MID,channel_id=CB,conversation_id='client')
    assert wrong_channel.value.status==404
    with pytest.raises(TenantLinearError) as wrong_conversation:
        store.load(person,41,'connect:'+MID,channel_id=CA,conversation_id='other')
    assert wrong_conversation.value.status==404
    with pytest.raises(TenantLinearError) as incomplete_scope:
        store.load(person,41,'connect:'+MID,channel_id=CA)
    assert incomplete_scope.value.status==404


@pytest.mark.parametrize('tenant_status',['active','onboarding','ready_for_integration'])
@pytest.mark.parametrize('case',['tenant','channel','conversation','lead','message','permission','inactive','disconnected','disabled'])
def test_fresh_scope_and_rights(media_db,case,tenant_status):
    media_db.execute("UPDATE saas_tenants SET status=%s WHERE id=%s::uuid",(tenant_status,A))
    person={'tenant_id':A,'telegram_id':33};lead=41;message='connect:'+MID
    if case=='tenant':person={'tenant_id':B,'telegram_id':22}
    elif case=='channel':media_db.execute('UPDATE saas_crm_messages SET channel=%s WHERE tenant_id=%s::uuid',('connect:'+CB,A))
    elif case=='conversation':media_db.execute("UPDATE saas_crm_messages SET raw=%s::jsonb WHERE tenant_id=%s::uuid",(json.dumps({"conversationId":"other"}),A))
    elif case=='lead':lead=42
    elif case=='message':message='connect:'+str(uuid.uuid4())
    elif case=='permission':media_db.execute("UPDATE saas_tenant_members SET permissions='[]'::jsonb WHERE tenant_id=%s::uuid AND telegram_id=33",(A,))
    elif case=='inactive':media_db.execute("UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid AND telegram_id=33",(A,))
    elif case=='disconnected':media_db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid",(A,))
    else:media_db.execute("UPDATE saas_connect_channels SET active=FALSE WHERE tenant_id=%s::uuid",(A,))
    media_db.commit()
    with pytest.raises(TenantLinearError):store.load(person,lead,message)


def test_group_media_preserves_route_and_saved_transcript(media_db):
    media_db.execute("UPDATE saas_connect_conversations SET conversation_id='g@g.us' WHERE tenant_id=%s::uuid",(A,))
    media_db.execute("UPDATE saas_crm_messages SET raw=%s::jsonb WHERE tenant_id=%s::uuid",(json.dumps({'conversationId':'g@g.us'}),A));media_db.commit()
    assert store.load(PROFILE,41,'connect:'+MID)['route']['conversation_id']=='g@g.us'
    result=dialogs._message({'channel':'connect:'+CA,'direction':'incoming','message_type':'audio','body':'Salam! Привет!',
                             'media_url':'https://private-provider/secret','raw':{'participantJid':'person@s.whatsapp.net','durationSeconds':65,'voice_transcription':{'status':'completed'}}},group=True)
    assert result['author_type']=='participant' and result['has_transcription'] is True and result['body']=='Salam! Привет!'
    assert result['media_url']=='' and result['duration_seconds']==65 and 'raw' not in result
    assert 'has_transcription' not in dialogs._message({'channel':'connect:'+CA,'message_type':'audio','body':'','raw':{'voice_transcription':{'status':'failed'}}})


def test_voice_uses_the_same_protected_preview_and_transcript_contract(media_db):
    media_db.execute("UPDATE saas_crm_messages SET message_type='voice' WHERE tenant_id=%s::uuid",(A,));media_db.commit()
    result=store.load({'tenant_id':A,'telegram_id':33},41,'connect:'+MID,channel_id=CA,conversation_id='client')
    assert result['row']['message_type']=='voice' and result['route']['channel_id']==CA
    public=dialogs._message({'channel':'connect:'+CA,'direction':'incoming','message_type':'voice','body':'Hazır transkript',
        'raw':{'voice_transcription':{'status':'completed'},'durationSeconds':12}})
    assert public['has_transcription'] is True and public['duration_seconds']==12


def run(coroutine):return asyncio.run(coroutine)


def item():return {'provider':'connect','route':{'channel_id':CA,'conversation_id':'g@g.us','api_key':'test-key'},'message_id':MID,'row':{'message_type':'image'}}


def transport(monkeypatch,*,status=200,headers=None,chunks=None):
    response=MagicMock();response.status=status
    response.headers={'X-Connect-Channel-Id':CA,'X-Connect-Message-Id':MID,'Content-Type':'image/png',**(headers or {})}
    async def stream(_size):
        for chunk in chunks if chunks is not None else [b'picture']:yield chunk
    response.content.iter_chunked=stream
    request=MagicMock();request.__aenter__=AsyncMock(return_value=response);request.__aexit__=AsyncMock(return_value=False)
    session=MagicMock();session.get.return_value=request
    factory=MagicMock();factory.return_value.__aenter__=AsyncMock(return_value=session);factory.return_value.__aexit__=AsyncMock(return_value=False)
    monkeypatch.setattr(media.aiohttp,'ClientSession',factory)
    monkeypatch.setattr(media.aiohttp,'TCPConnector',Mock());monkeypatch.setattr(media,'PublicResolver',Mock())
    return factory,session


def test_scoped_url_timeout_and_no_redirects(monkeypatch):
    factory,session=transport(monkeypatch)
    assert run(media.download_media(item()))==(b'picture','image/png')
    url=session.get.call_args.args[0];options=session.get.call_args.kwargs
    assert '/media?conversationId=g%40g.us' in url and MID in url and CA in url
    assert options['allow_redirects'] is False and options['headers']['x-api-key']=='test-key'
    assert factory.call_args.kwargs['timeout'].total==30
    assert factory.call_args.kwargs['auto_decompress'] is False


def test_final_preview_limits_are_exact_and_keep_audio_unchanged():
    assert media.media_limit('image') == 20*1024*1024
    assert media.media_limit('audio') == media.media_limit('voice') == 10*1024*1024
    assert media.media_limit('video') == 100*1024*1024
    assert media.media_limit('document') == 5*1024*1024


def test_retained_dialog_media_uses_saved_provider_route_without_changing_ui_route(monkeypatch):
    _,session=transport(monkeypatch)
    value=item();canonical='994700000008@s.whatsapp.net';source='800000000008@lid'
    value['route']['conversation_id']=canonical
    value['row']['raw']={'conversationId':canonical,'_crm_provider_conversation_id':source}
    assert run(media.download_media(value))==(b'picture','image/png')
    assert 'conversationId=800000000008%40lid' in session.get.call_args.args[0]
    assert value['route']['conversation_id']==canonical


def test_media_rejects_unrelated_or_group_provider_override(monkeypatch):
    _,session=transport(monkeypatch)
    for raw in ({'conversationId':'unrelated','_crm_provider_conversation_id':'800000000008@lid'},
                {'conversationId':'g@g.us','_crm_provider_conversation_id':'123456@g.us'}):
        value=item();value['row']['raw']=raw
        run(media.download_media(value))
        assert 'conversationId=g%40g.us' in session.get.call_args.args[0]


def test_connect_duration_limit_remains_distinct_from_size_limit(monkeypatch):
    transport(monkeypatch,status=413,headers={'X-Connect-Media-Error':'media_duration_limit'})
    with pytest.raises(TenantLinearError) as error:run(media.download_media(item()))
    assert error.value.status == 413 and error.value.code == 'media_duration_limit'


@pytest.mark.parametrize('status',[404,410,413,415,429,500,302])
def test_safe_unavailable_and_provider_errors(monkeypatch,status):
    transport(monkeypatch,status=status)
    with pytest.raises(TenantLinearError) as error:run(media.download_media(item()))
    assert 'test-key' not in str(error.value)
    assert error.value.status==(404 if status in (404,410) else 502 if status in (500,302) else status)


@pytest.mark.parametrize('status',[401,403])
def test_connect_media_denial_is_distinct_and_redacted(monkeypatch,status):
    transport(monkeypatch,status=status)
    with pytest.raises(TenantLinearError) as error:run(media.download_media(item()))
    assert error.value.status==502 and error.value.code=='connect_access_denied'
    assert 'test-key' not in str(error.value)


@pytest.mark.parametrize('headers,chunks',[
    ({'Content-Type':'text/html'},None),({'Content-Type':'image/svg+xml'},None),
    ({'X-Connect-Channel-Id':CB},None),({'X-Connect-Message-Id':str(uuid.uuid4())},None),
    ({'Content-Encoding':'gzip'},None),({'Content-Length':str(20*1024*1024+1)},None),
    ({'Content-Length':'20'},[b'short']),({},[b'x'*(20*1024*1024+1)]),({},[])])
def test_mime_size_identity_and_truncation(monkeypatch,headers,chunks):
    transport(monkeypatch,headers=headers,chunks=chunks)
    with pytest.raises(TenantLinearError):run(media.download_media(item()))


@pytest.mark.parametrize('kind',['audio','voice'])
def test_audio_preview(monkeypatch,kind):
    transport(monkeypatch,headers={'Content-Type':'audio/ogg'},chunks=[b'OggSopus'])
    audio=item();audio['row']['message_type']=kind
    assert run(media.download_media(audio))==(b'OggSopus','audio/ogg')


@pytest.mark.parametrize('mime',['video/mp4','video/webm'])
def test_video_preview_accepts_100mib_and_rejects_one_byte_above(monkeypatch,mime):
    video=item();video['row']['message_type']='video'
    at_limit=b'\0'*(100*1024*1024)
    transport(monkeypatch,headers={'Content-Type':mime,'Content-Length':str(len(at_limit))},chunks=[at_limit])
    assert run(media.download_media(video))==(at_limit,mime)
    transport(monkeypatch,headers={'Content-Type':mime,'Content-Length':str(len(at_limit)+1)},chunks=[])
    with pytest.raises(TenantLinearError) as error:run(media.download_media(video))
    assert error.value.status==413


@pytest.mark.parametrize('mime',[
    'application/pdf', 'application/msword', 'application/vnd.ms-excel',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'text/plain', 'text/csv',
])
def test_attachment_preview_delivers_original_document_formats_without_expanding_ai_allowlist(monkeypatch,mime):
    _factory,session=transport(monkeypatch,headers={'Content-Type':mime},chunks=[b'original'])
    document=item();document['row']['message_type']='document'
    assert run(media.download_media(document,preview_documents=True))==(b'original',mime)
    assert mime in session.get.call_args.kwargs['headers']['Accept']


def test_ai_document_allowlist_does_not_expand_with_preview_formats(monkeypatch):
    transport(monkeypatch,headers={'Content-Type':'application/vnd.ms-excel'},chunks=[b'original'])
    document=item();document['row']['message_type']='document'
    with pytest.raises(TenantLinearError) as error:
        run(media.download_media(document))
    assert error.value.status==415


def test_attachment_api_serves_office_file_as_download_with_original_filename(monkeypatch):
    current=item();current['row']['message_type']='document'
    current['row']['raw']={'message':{'documentMessage':{'fileName':'maintenance.xlsx'}}}
    monkeypatch.setattr(api,'load',Mock(return_value=current))
    fetched=AsyncMock(return_value=(b'original-xlsx','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))
    monkeypatch.setattr(media,'download_media',fetched)
    handle=api.handler(lambda _:PROFILE,AsyncMock(),Mock())
    request=SimpleNamespace(query={'lead_id':'41','message_id':'connect:'+MID,'expected_tenant_id':A,'expected_user_id':'11'},headers={})
    response=run(handle(request))
    assert response.status==200 and response.body==b'original-xlsx'
    assert response.content_type=='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    assert response.headers['Content-Disposition']=='attachment; filename="maintenance.xlsx"; filename*=UTF-8\'\'maintenance.xlsx'
    fetched.assert_awaited_once_with(current,preview_documents=True)


@pytest.mark.parametrize('kind,mime',[('image','image/png'),('audio','audio/ogg'),('voice','audio/ogg'),('video','video/mp4')])
def test_visible_media_uses_shared_transport_admission(monkeypatch,kind,mime):
    from tenant_media_evidence import media_version
    current=item()
    current['row']['message_type']=kind
    monkeypatch.setattr(api,'load',Mock(return_value=current))
    fetched=AsyncMock(return_value=(b'preview',mime))
    monkeypatch.setattr(media,'download_media',fetched)
    handle=api.handler(lambda _:PROFILE,AsyncMock(),Mock())
    request=SimpleNamespace(query={'lead_id':'41','message_id':'connect:'+MID,'expected_tenant_id':A,
      'expected_user_id':'11','auto_preview':'1','expected_media_version':media_version({})},headers={})
    response=run(handle(request))
    assert response.status==200 and response.body==b'preview'
    fetched.assert_awaited_once_with(current,preview_documents=True,automatic_photo=True)


def test_dialog_document_uses_scoped_automatic_preview(monkeypatch):
    from tenant_media_evidence import media_version
    current=item();current['row']['message_type']='document'
    monkeypatch.setattr(api,'load',Mock(return_value=current))
    fetched=AsyncMock(return_value=(b'doc','application/pdf'));monkeypatch.setattr(media,'download_media',fetched)
    handle=api.handler(lambda _:PROFILE,AsyncMock(),Mock())
    response=run(handle(SimpleNamespace(query={'lead_id':'41','message_id':'connect:'+MID,
      'expected_tenant_id':A,'expected_user_id':'11',
      'auto_preview':'1','expected_media_version':media_version({})},headers={})))
    assert response.status==200
    fetched.assert_awaited_once_with(current,preview_documents=True,automatic_photo=True)



def test_case_document_auto_preview_rechecks_case_permission(monkeypatch):
    from tenant_media_evidence import media_version
    import tenant_support_case_context
    current=item()
    current['row'].update(message_type='document',id='synthetic-message')
    monkeypatch.setattr(api,'load',Mock(return_value=current))
    permit=Mock()
    monkeypatch.setattr(tenant_support_case_context,'require_card_message',permit)
    fetched=AsyncMock(return_value=(b'synthetic-document','application/pdf'))
    monkeypatch.setattr(media,'download_media',fetched)
    query={'lead_id':'41','message_id':'connect:'+MID,'expected_tenant_id':A,'expected_user_id':'11',
           'auto_preview':'1','expected_media_version':media_version({}),'support_ticket_id':'ticket'}
    handle=api.handler(lambda _:PROFILE,AsyncMock(),Mock())
    response=run(handle(SimpleNamespace(query=query,headers={})))
    assert response.status==200 and permit.call_count==2
    fetched.assert_awaited_once_with(current,preview_documents=True,automatic_photo=True)
    permit.side_effect=TenantLinearError('Wrong period',403)
    assert run(handle(SimpleNamespace(query=query,headers={}))).status==403
    fetched.assert_awaited_once()


def test_images_and_audio_share_existing_eight_per_tenant_automatic_budget():
    for n in range(8):api.admit({'tenant_id':A,'telegram_id':str(n)},automatic_photo=True)
    with pytest.raises(TenantLinearError) as error:api.admit({'tenant_id':A,'telegram_id':'other'},automatic_photo=True)
    assert error.value.status==429
    api.admit({'tenant_id':A,'telegram_id':'foreground'})
    api.admit({'tenant_id':B,'telegram_id':'other-tenant'},automatic_photo=True)


@pytest.mark.parametrize('kind,mime',[('audio','audio/ogg'),('voice','audio/ogg'),('video','video/mp4')])
def test_automatic_media_cache_probe_is_read_only_then_original_is_reused(monkeypatch,kind,mime):
    from tenant_media_evidence import media_version
    current=item();current['row']['message_type']=kind
    loader=Mock(return_value=current);monkeypatch.setattr(api,'load',loader)
    original=b'synthetic media'
    fetched=AsyncMock(return_value=(original,mime));monkeypatch.setattr(media,'download_media',fetched)
    provider=AsyncMock();handle=api.handler(lambda _:PROFILE,provider,Mock())
    query={'lead_id':'41','message_id':'connect:'+MID,'expected_tenant_id':A,'expected_user_id':'11',
           'expected_media_version':media_version({})}
    assert run(handle(SimpleNamespace(query={**query,'cache_only':'1'},headers={}))).status==204
    fetched.assert_not_awaited();assert not api.MEDIA_INFLIGHT
    assert run(handle(SimpleNamespace(query={**query,'auto_preview':'1'},headers={}))).body==original
    assert run(handle(SimpleNamespace(query={**query,'cache_only':'1'},headers={}))).body==original
    fetched.assert_awaited_once_with(current,preview_documents=True,automatic_photo=True)
    assert loader.call_count==5;provider.assert_not_awaited()
    stale=run(handle(SimpleNamespace(query={**query,'expected_media_version':'stale','cache_only':'1'},headers={})))
    assert stale.status==409 and fetched.await_count==1
    seek=run(handle(SimpleNamespace(query=query,headers={'Range':'bytes=2-7'})))
    assert seek.status==206 and seek.body==original[2:8] and fetched.await_count==1


def test_preview_api_rechecks_authority_without_kommo_or_ai(monkeypatch):
    current=item();loader=Mock(return_value=current);monkeypatch.setattr(api,'load',loader)
    monkeypatch.setattr(media,'download_media',AsyncMock(return_value=(b'picture','image/png')))
    provider=AsyncMock();handle=api.handler(lambda _:PROFILE,provider,Mock())
    request=SimpleNamespace(query={'lead_id':'41','message_id':'connect:'+MID,'expected_tenant_id':A,'expected_user_id':'11'})
    api.REQUESTS.clear()
    assert run(handle(request)).status==200
    provider.assert_not_called();assert loader.call_count==2
    loader.side_effect=[current,TenantLinearError('denied',403)]
    assert run(handle(request)).status==403
    api.REQUESTS.clear()


def test_cold_large_video_stream_keeps_light_media_and_history_responsive(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from tenant_media_evidence import media_version

    async def scenario():
        content = b'v' * (99 * 1024 * 1024)
        ready, release = asyncio.Event(), asyncio.Event()
        kinds = {'video': 'video', 'photo': 'image', 'voice': 'audio'}
        def load(_session, _lead, reference, **_scope):
            if reference == 'denied':
                raise TenantLinearError('Denied', 403)
            value = item()
            value['row']['message_type'] = kinds[reference]
            value['message_id'] = reference
            return value
        async def fetch(item, **_options):
            if item['message_id'] == 'video':
                ready.set()
                await release.wait()
                return content, 'video/mp4'
            return b'light', {'photo': 'image/png', 'voice': 'audio/ogg'}[item['message_id']]
        provider = AsyncMock(side_effect=fetch)
        monkeypatch.setattr(api, 'load', load)
        monkeypatch.setattr(media, 'download_media', provider)
        app = web.Application()
        app.router.add_get('/attachment', api.handler(lambda _: PROFILE, AsyncMock(), Mock()))
        async def history(_request):
            return web.json_response({'messages': ['ordinary chat']})
        app.router.add_get('/history', history)
        def params(reference, phase='auto_preview'):
            return {'expected_tenant_id': A, 'expected_user_id': '11', 'lead_id': '41',
                    'expected_media_version': media_version({}), 'message_id': reference, phase: '1'}
        async with TestClient(TestServer(app)) as client:
            cold = await client.get('/attachment', params=params('video', 'cache_only'))
            assert cold.status == 204 and provider.await_count == 0
            waiting = asyncio.create_task(client.get('/attachment', params=params('video')))
            try:
                await asyncio.wait_for(ready.wait(), 1)
                for reference in ('photo', 'voice'):
                    async with client.get('/attachment', params=params(reference), timeout=2) as ordinary:
                        assert ordinary.status == 200 and await ordinary.read() == b'light'
                async with client.get('/history', timeout=2) as chat:
                    assert (await chat.json())['messages'] == ['ordinary chat']
                assert not waiting.done() and len(api.VIDEO_INFLIGHT) == 1
            finally:
                release.set()
            async with await waiting as video:
                assert video.status == 200 and video.content_length == len(content)
                total = sum([len(chunk) async for chunk in video.content.iter_chunked(65536)])
                assert total == len(content)
            async with client.get('/attachment', params=params('video', 'cache_only'),
                                  headers={'Range': 'bytes=10-19'}) as resumed:
                assert resumed.status == 206 and await resumed.read() == b'v' * 10
            async with client.get('/attachment', params=params('denied', 'cache_only')) as denied:
                assert denied.status == 403
            assert provider.await_count == 3 and len(api.LARGE_VIDEO_CACHE) == 1
            assert len(api.MEDIA_CACHE) == 2
    run(scenario())


def test_per_actor_and_tenant_rate_limits():
    api.REQUESTS.clear()
    for _ in range(20):api.admit(PROFILE)
    with pytest.raises(TenantLinearError):api.admit(PROFILE)
    api.admit({'tenant_id':B,'telegram_id':11})
    for actor in (12,13):
        for _ in range(20):api.admit({'tenant_id':A,'telegram_id':actor})
    with pytest.raises(TenantLinearError):api.admit({'tenant_id':A,'telegram_id':14})
    api.REQUESTS.clear()


def test_local_rate_limit_retry_after_uses_actual_window(monkeypatch):
    import time
    api.REQUESTS.clear();api.REQUESTS[(A,'11')]=(20,time.monotonic()+31)
    with pytest.raises(TenantLinearError) as error:api.admit(PROFILE)
    assert error.value.status==429 and 1<=error.value.retry_after<=31
    api.REQUESTS.clear()


@pytest.mark.parametrize('url',['http://connect.test','https://127.0.0.1','https://[::1]','https://user:password@connect.test','https://connect.test/path','https://connect.test?secret=1'])
def test_unsafe_configured_origin_never_opens_network(monkeypatch,url):
    monkeypatch.setattr(media,'CONNECT_URL',url)
    factory,_=transport(monkeypatch)
    with pytest.raises(TenantLinearError):run(media.download_media(item()))
    factory.assert_not_called()


def test_dns_rebinding_private_answer_is_rejected():
    async def check():
        resolver=media.PublicResolver()
        try:
            with patch.object(media.aiohttp.resolver.DefaultResolver,'resolve',AsyncMock(return_value=[{'host':'127.0.0.1'}])):
                with pytest.raises(ValueError):await resolver.resolve('connect.test',443)
        finally:await resolver.close()
    run(check())


def test_transport_timeout_has_safe_error(monkeypatch):
    _,session=transport(monkeypatch)
    session.get.side_effect=TimeoutError('private-provider-key')
    with pytest.raises(TenantLinearError) as error:run(media.download_media(item()))
    assert error.value.status==502 and 'private-provider-key' not in str(error.value)


def test_upstream_429_retry_after_is_preserved(monkeypatch):
    transport(monkeypatch,status=429,headers={'Retry-After':'17'})
    with pytest.raises(TenantLinearError) as error:run(media.download_media(item()))
    assert error.value.status==429 and error.value.retry_after==17
    assert media.retry_after_seconds('99999')==3600
    assert media.retry_after_seconds('invalid')==60


def test_attachment_api_returns_remaining_retry_after(monkeypatch):
    current=item();monkeypatch.setattr(api,'load',Mock(return_value=current))
    limited=TenantLinearError('Try later',429);limited.retry_after=23
    monkeypatch.setattr(media,'download_media',AsyncMock(side_effect=limited))
    handle=api.handler(lambda _:PROFILE,AsyncMock(),Mock())
    request=SimpleNamespace(query={'lead_id':'41','message_id':'connect:'+MID,'expected_tenant_id':A,'expected_user_id':'11'})
    api.REQUESTS.clear();response=run(handle(request))
    assert response.status==429 and response.headers['Retry-After']=='23'
    api.REQUESTS.clear()


@pytest.mark.parametrize('status',['active','onboarding','ready_for_integration','suspended','archived'])
@pytest.mark.parametrize('kind',['image','audio','voice'])
def test_connect_preview_lifecycle_matches_read_only_dialogs(media_db,status,kind):
    media_db.execute("UPDATE saas_tenants SET status=%s WHERE id=%s::uuid",(status,A))
    media_db.execute("UPDATE saas_crm_messages SET message_type=%s WHERE tenant_id=%s::uuid",(kind,A));media_db.commit()
    person={'tenant_id':A,'telegram_id':33}
    if status in {'active','onboarding','ready_for_integration'}:
        assert store.load(person,41,'connect:'+MID)['route']['channel_id']==CA
    else:
        with pytest.raises(TenantLinearError) as error:store.load(person,41,'connect:'+MID)
        assert error.value.status==403
    assert media_db.execute('SELECT count(*) AS n FROM saas_ai_agent_jobs')[0]['n']==0


def test_onboarding_does_not_expand_legacy_attachment_access(media_db):
    media_db.execute("UPDATE saas_tenants SET status='onboarding' WHERE id=%s::uuid",(A,));media_db.commit()
    with pytest.raises(TenantLinearError) as error:store.load(PROFILE,41,'kommo-file')
    assert error.value.status==403


@pytest.mark.parametrize('kind', ['voice', 'audio'])
def test_opus_alias_is_canonicalized_only_for_real_ogg_opus(monkeypatch, kind):
    from pathlib import Path
    data=(Path(__file__).parent/'fixtures/connect-voice-tone.ogg').read_bytes()
    transport(monkeypatch,headers={'Content-Type':'audio/opus'},chunks=[data[:32],data[32:]])
    value=item();value['row']['message_type']=kind
    downloaded,mime=run(media.download_media(value))
    assert (downloaded,mime)==(data,'audio/ogg')
    from tenant_connect_voice import validate_audio,FORMATS
    assert validate_audio(downloaded,FORMATS[mime],mime)[1:] == ('ogg','audio/ogg')


@pytest.mark.parametrize('mime', ['audio/opus','audio/x-m4a','audio/m4a','application/octet-stream',''])
def test_audio_alias_does_not_admit_unknown_or_spoofed_bytes(monkeypatch,mime):
    transport(monkeypatch,headers={'Content-Type':mime},chunks=[b'<html>not audio</html>'])
    value=item();value['row']['message_type']='voice'
    with pytest.raises(TenantLinearError) as error:run(media.download_media(value))
    assert error.value.status==415


@pytest.mark.parametrize('mime', ['audio/x-m4a','audio/m4a'])
def test_m4a_alias_keeps_canonical_container_and_rejects_unknown_brand(mime):
    assert media.canonical_audio_mime(b'\x00\x00\x00\x18ftypM4A '+b'\x00'*4,mime)=='audio/mp4'
    with pytest.raises(TenantLinearError):media.canonical_audio_mime(b'\x00\x00\x00\x18ftypBAD!'+b'\x00'*4,mime)


@pytest.mark.parametrize('kind',['audio','voice'])
@pytest.mark.parametrize('mime_in',['audio/opus','audio/x-m4a','audio/m4a'])
def test_protected_alias_download_real_decode_reaches_mock_asr(monkeypatch,tmp_path,kind,mime_in):
    from pathlib import Path
    import tenant_knowledge_media as core
    import tenant_chat_ai_provider as provider
    data=(Path(__file__).parent/'fixtures/connect-voice-tone.ogg').read_bytes()
    if mime_in != 'audio/opus':
        import subprocess
        target=tmp_path/'tone.m4a'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(Path(__file__).parent/'fixtures/connect-voice-tone.ogg'),str(target)],check=True,capture_output=True)
        data=target.read_bytes()
    transport(monkeypatch,headers={'Content-Type':mime_in},chunks=[data])
    current=item();current['row']['message_type']=kind
    ref={'id':'ref','external_id':'connect:'+MID,'channel_id':CA,'lead_id':41,'media_kind':kind}
    message={'ref':'ref','text':''}
    request={'tenant':'unit','model':'mock-model','key':'mock-key',
        'config':{'audio_enabled':True,'transcription_model':'mock-asr'},
        'route':{'channel_id':CA,'conversation_id':'g@g.us','allow_external_media':True,'allow_paid_asr':True},
        'refs':[ref],'messages':[message]}
    asr=Mock(return_value=('Synthetic tone transcript',{'total_tokens':2}))
    monkeypatch.setattr(provider,'transcribe',asr)
    monkeypatch.setattr('tenant_media_evidence.reusable',lambda *_:None)
    def transcribe_once(_profile,request,model,audio,invoke,**kw):
        request['asr_attempted']=True
        text,usage=invoke(request['key'],model,*audio,with_usage=True)
        return text,usage,True
    execution=SimpleNamespace(load=lambda *_:current,check=Mock(),transcribe_once=transcribe_once)
    images,receipts=core.collect({},request,execution=execution)
    assert images==[] and receipts[0]['status']=='processed'
    assert receipts[0]['transcript']=='Synthetic tone transcript'
    assert 'Synthetic tone transcript' in message['text']
    asr.assert_called_once()
    assert asr.call_args.args[2:]==(data,'ogg' if mime_in=='audio/opus' else 'm4a','audio/ogg' if mime_in=='audio/opus' else 'audio/mp4')
    # A failed *paid* boundary must no longer carry ambiguous validation stage.
    asr.reset_mock();asr.side_effect=ValueError('synthetic provider failure')
    _,failed=core.collect({},request,execution=execution)
    assert failed[0]['status']=='error' and failed[0]['failure_stage']=='audio_transcription'
    asr.assert_called_once()
