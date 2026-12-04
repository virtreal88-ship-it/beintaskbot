import asyncio
import time
from contextlib import closing
from unittest.mock import Mock
from uuid import uuid4

import pytest
from aiohttp.test_utils import TestClient, TestServer
from cryptography.fernet import Fernet

import direct_events
import retained_voice
from account import Source
from direct import Direct
from gateway import Provider, create_app
from test_direct import page

TOKEN = 'g' * 48
WAV = b'RIFF' + b'\0'*4 + b'WAVEfixture-voice-content'


@pytest.fixture
def account(tmp_path):
    path = tmp_path/'instagram.sqlite'
    key = Fernet.generate_key()
    source = Source(path,key,'tenant','source')
    source.save('42','owner',{'graph_token':'fixture','refreshed_at':int(time.time())})
    provider = Provider(source,True)
    provider.client = Mock(return_value=Mock())
    direct = Direct(provider,None)
    row = page()
    direct.inbox.save_page(None,[row],None,{'42'})
    proof = {'generation':direct.inbox.page_identity()['generation'],'peer':'7'}
    return direct,path,key,row['id'],proof


def send(direct,thread,proof,mid='out-audio',request=None):
    client = direct.provider.client.return_value
    client.send_message.return_value = mid
    client.upload.return_value = '91'
    request = request or str(uuid4())
    receipt = direct.send(request,'15',thread,proof=proof,file=('voice.wav','audio/wav',WAV))
    return request,receipt


def card(inbox,thread,mid='out-audio'):
    return next(m for m in inbox.history(thread,20) if m['id']==mid)


def count(source):
    with closing(source.connect()) as db:
        return db.execute('SELECT COUNT(*) FROM retained_voice').fetchone()[0]


def test_accepted_audio_survives_restart_empty_official_history_and_requires_private_scope(account):
    direct,path,key,thread,proof = account
    req,expected = send(direct,thread,proof)
    assert expected == {'state':'accepted','provider_id':'out-audio'}
    assert send(direct,thread,proof,request=req)[1]==expected
    direct.provider.client.return_value.send_message.assert_called_once()
    with closing(direct.provider.source.connect()) as db:
        copy = db.execute('SELECT * FROM retained_voice').fetchone()
        assert copy['request']==req and copy['actor']=='15' and copy['peer']==proof['peer']
        assert 86300 < copy['expires']-time.time() <= 86400
        assert WAV not in copy['encrypted'] and len(copy['encrypted'])==len(WAV)+28
    source = Source(path,key,'tenant','source')
    restarted = Direct(Provider(source,True),None)
    row = page()
    row['messages']['data'] = [{'id':'out-audio','from':{'id':'42'},'created_time':row['updated_time'],
                                'attachments':{'data':[]}}]
    restarted.inbox.save_page(None,[row],None,{'42'})
    item, = card(restarted.inbox,thread)['attachments']
    assert item == {'key':copy['key'],'kind':'audio','name':'voice.wav','size':len(WAV),'available':True}
    headers = {'Authorization':'Bearer '+TOKEN,'X-Tenant-Id':'tenant','X-Source-Id':'source','X-Operator-Id':'18'}
    params = {'thread':thread,**proof,'key':item['key'],'message':'out-audio'}
    async def check():
        async with TestClient(TestServer(create_app(restarted.provider,TOKEN,'tenant','source'))) as client:
            async def read(**extra):
                return await client.get('/v1/attachment',headers=headers,params={**params,**extra})
            response = await read()
            assert response.status==200 and response.content_type=='audio/wav' and await response.read()==WAV
            assert (await (await read(verify='1')).json())['kind']=='audio'
            for change in ({'message':'m_01'},{'thread':'other'},{'key':'c'*32},{'generation':'0'*32},{'peer':'99'}):
                assert (await read(**change)).status==404
            for change in ({'X-Tenant-Id':'other'},{'X-Source-Id':'other'},{'Authorization':'Bearer wrong'}):
                assert (await client.get('/v1/attachment',params=params,headers={**headers,**change})).status in (401,403,404)
    asyncio.run(check())


@pytest.mark.parametrize('reason',['expired','unsent','revoked','conflicted','receipt_changed','ambiguous_receipt'])
def test_expired_deleted_unproven_and_revoked_copies_are_inaccessible_and_removed(account,reason):
    direct,_,_,thread,proof = account
    source = direct.provider.source
    send(direct,thread,proof)
    item, = card(direct.inbox,thread)['attachments']
    if reason=='revoked':
        source.disconnect()
        source.save('42','owner',{'graph_token':'new','refreshed_at':int(time.time())})
    else:
        with closing(source.connect()) as db, db:
            if reason=='expired':
                db.execute('UPDATE retained_voice SET expires=unixepoch()-1')
            elif reason=='unsent':
                event={'sender':{'id':'42'},'recipient':{'id':'7'},'timestamp':int(time.time()*1000),
                       'message':{'mid':'out-audio','is_deleted':True}}
                direct_events.ingest(db,[{'id':'42','messaging':[event]}],{'42'})
            elif reason=='conflicted':
                db.execute('INSERT INTO conflicting_threads VALUES(?)',(thread,))
            elif reason=='receipt_changed':
                db.execute("UPDATE sends SET state='unknown'")
            else:
                db.execute("INSERT INTO sends SELECT ?,actor,thread,fingerprint,state,provider_id FROM sends",(str(uuid4()),))
    with pytest.raises(LookupError):
        retained_voice.get(direct.inbox,thread,'out-audio',item['key'],proof)
    if reason in {'expired','ambiguous_receipt'}:
        retained_voice.prune(source)
    assert count(source)==0


def test_quota_evicts_oldest_ciphertext_and_tampered_context_is_rejected(account,monkeypatch):
    direct,_,_,thread,proof = account
    source = direct.provider.source
    monkeypatch.setattr(retained_voice,'MAX_BYTES',len(WAV)+28)
    send(direct,thread,proof)
    old, = card(direct.inbox,thread)['attachments']
    send(direct,thread,proof,mid='second')
    item, = card(direct.inbox,thread,'second')['attachments']
    assert count(source)==1
    with pytest.raises(LookupError):
        retained_voice.get(direct.inbox,thread,'out-audio',old['key'],proof)
    assert retained_voice.get(direct.inbox,thread,'second',item['key'],proof)==(WAV,'audio/wav')
    with closing(source.connect()) as db, db:
        db.execute("UPDATE retained_voice SET name='altered'")
    with pytest.raises(LookupError):
        retained_voice.get(direct.inbox,thread,'second',item['key'],proof)


def test_unknown_send_and_failed_retention_do_not_retry_provider(account,monkeypatch):
    direct,_,_,thread,proof = account
    client = direct.provider.client.return_value
    client.send_message.side_effect = TimeoutError()
    req,receipt = send(direct,thread,proof)
    assert receipt['state']=='unknown' and send(direct,thread,proof,request=req)[1]['state']=='unknown'
    assert count(direct.provider.source)==0 and client.send_message.call_count==1
    monkeypatch.setattr(retained_voice,'remember',Mock(side_effect=OSError('volume full')))
    client.send_message.side_effect = None
    req,receipt = send(direct,thread,proof)
    assert receipt['state']=='accepted' and send(direct,thread,proof,request=req)[1]==receipt
    assert count(direct.provider.source)==0 and client.send_message.call_count==2


def test_provider_disabled_and_other_message_types_do_not_retain_or_deliver_audio(account):
    direct,_,_,thread,proof = account
    source = direct.provider.source
    client = direct.provider.client.return_value
    client.upload.return_value='55'
    client.send_message.return_value='picture'
    direct.send(str(uuid4()),'15',thread,proof=proof,file=('x.png','image/png',b'\x89PNG\r\n\x1a\nfixture'))
    assert count(source)==0
    send(direct,thread,proof)
    item, = card(direct.inbox,thread)['attachments']
    direct.provider.enabled=False
    async def check():
        headers={'Authorization':'Bearer '+TOKEN,'X-Tenant-Id':'tenant','X-Source-Id':'source','X-Operator-Id':'18'}
        async with TestClient(TestServer(create_app(direct.provider,TOKEN,'tenant','source'))) as http:
            response = await http.get('/v1/attachment',headers=headers,
                params={'thread':thread,**proof,'key':item['key'],'message':'out-audio'})
            assert response.status==404 and WAV not in await response.read()
    asyncio.run(check())
    assert count(source)==0


def test_revocation_during_decryption_blocks_audio_response(account,monkeypatch):
    direct,_,_,thread,proof = account
    source = direct.provider.source
    send(direct,thread,proof)
    item, = card(direct.inbox,thread)['attachments']
    read = retained_voice.get
    def revoke_after_read(*args):
        data = read(*args)
        source.disconnect()
        return data
    monkeypatch.setattr(retained_voice,'get',revoke_after_read)
    async def check():
        headers={'Authorization':'Bearer '+TOKEN,'X-Tenant-Id':'tenant','X-Source-Id':'source','X-Operator-Id':'18'}
        async with TestClient(TestServer(create_app(direct.provider,TOKEN,'tenant','source'))) as client:
            response = await client.get('/v1/attachment',headers=headers,
                params={'thread':thread,**proof,'key':item['key'],'message':'out-audio'})
            assert response.status==404 and WAV not in await response.read()
    asyncio.run(check())
