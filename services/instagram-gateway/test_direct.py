import time
import uuid
from unittest.mock import Mock
import pytest
from cryptography.fernet import Fernet
from account import Source
from direct import Direct
from gateway import Provider
from graph import GraphError


def page(ts=None):
    ts = ts or int(time.time())
    return {'id':'aWc6thread==', 'updated_time':ts,
            'participants':{'data':[{'id':'42','username':'owner'},{'id':'7','username':'client'}]},
            'messages':{'data':[{'id':'m_01', 'created_time':ts,
                                   'from':{'id':'7'},'to':{'data':[{'id':'42'}]},'message':'Hello'}]}}


@pytest.fixture
def direct(tmp_path):
    source = Source(tmp_path/'inbox.sqlite', Fernet.generate_key(), 'tenant', 'source')
    source.save('42', 'owner', {'graph_token':'fixture', 'refreshed_at':int(time.time())})
    provider = Provider(source, True)
    provider.client = Mock(return_value=Mock())
    return Direct(provider, None)


def test_async_inbox_and_cursor_commit_together(direct):
    client = direct.provider.client.return_value
    row = page()
    client.conversations.side_effect = [([row], 'page2'), ([row], None)]
    direct.sync()
    assert direct.inbox.cursor('graph_conversations') == 'page2'
    direct.sync()
    assert direct.inbox.cursor('graph_conversations') is None
    assert client.conversations.call_args_list[1].args == ('page2',)
    assert len(direct.inbox.history(row['id'], 50)) == 1
    direct.inbox.read('one',row['id'],'m_01')
    assert direct.inbox.dialogs(0,10,'one')[0]['unread'] == 0
    assert direct.inbox.dialogs(0,10,'two')[0]['unread'] == 1
    row['messages']['data'][0].pop('id')
    with pytest.raises(ValueError):
        direct.inbox.save_page('graph_conversations',[row],'wrong',{'42'})
    assert direct.inbox.cursor('graph_conversations') is None


def test_reply_to_scoped_peer_once_and_merge_echo(direct):
    row = page()
    inbox = direct.inbox
    inbox.save_page(None,[row],None,{'42'})
    request = str(uuid.uuid4())
    client = direct.provider.client.return_value
    client.reply.return_value = 'out-1'
    assert direct.send(request,'17',row['id'],'Reply')['state']=='accepted'
    assert direct.send(request,'17',row['id'],'Reply')['state']=='accepted'
    client.reply.assert_called_once_with('7','Reply')
    row['messages']['data'].append({'id':'out-1','created_time':row['updated_time'],
                                    'from':{'id':'42'},'message':'Reply'})
    inbox.save_page(None,[row],None,{'42'})
    assert [item['direction'] for item in inbox.history(row['id'],10)] == ['incoming','outgoing']


def test_staff_arrivals_exclude_history_echoes_conflicts_and_replays(direct,monkeypatch):
    inbox=direct.inbox
    now=int(time.time())
    monkeypatch.setattr(time,'time_ns',lambda:now*10**9)
    row=page(now-5)
    inbox.save_page(None,[row],None,{'42'})
    baseline=inbox.notification_page('',0,0)
    assert not baseline['events'] and baseline['after']==1
    monkeypatch.setattr(time,'time_ns',lambda:(now+2)*10**9)
    sample=row['messages']['data'][0]
    row['messages']['data'].extend([
        {**sample,'id':'fresh','created_time':now+1},
        {**sample,'id':'older-import','created_time':now-5},
        {**sample,'id':'echo','from':{'id':'42'},'created_time':now+1}])
    conflicting=page(now+1);conflicting['id']='different'
    inbox.save_page(None,[row,conflicting],None,{'42'})
    conflicting['participants']['data'][1]['id']='3'
    inbox.save_page(None,[conflicting,row],None,{'42'})
    def read(offset):
        return inbox.notification_page(baseline['generation'],offset,baseline['since'])
    items=read(baseline['after'])
    assert [e['mid'] for e in items['events']]==['fresh']
    assert set(items['events'][0])=={'thread','peer','mid','ts','seen'}
    assert read(items['after'])['events']==[]
    assert inbox.notification_page('x',0,baseline['since'])['events']==[]


@pytest.mark.parametrize('reason', ['lost_ack','old','foreign','permission'])
def test_reply_failure_cannot_send_again(direct, reason):
    row = page(int(time.time())-90000 if reason=='old' else None)
    if reason=='foreign':
        row['participants']['data'][0]['id']='999'
    direct.inbox.save_page(None,[row],None,{'42'})
    client = direct.provider.client.return_value
    client.reply.side_effect = GraphError(403,10) if reason=='permission' else TimeoutError()
    request = str(uuid.uuid4())
    expected = {'lost_ack':'unknown','old':'outside_window','foreign':'outside_window','permission':'rejected'}[reason]
    for _ in range(2):
        assert direct.send(request,'17',row['id'],'Reply')['state']==expected
    assert client.reply.call_count == (1 if reason in ('permission','lost_ack') else 0)

def test_same_second_arrival_stays_new_even_when_meta_id_sorts_earlier(direct,monkeypatch):
    row = page()
    inbox = direct.inbox
    monkeypatch.setattr(time,'time_ns',lambda:10_000)
    inbox.save_page(None,[row],None,{'42'})
    first = inbox.dialogs(0,1)[0]
    assert first['last_incoming']=='m_01' and first['incoming_first_seen_us']==10
    inbox.read('13',row['id'],'m_01')
    monkeypatch.setattr(time,'time_ns',lambda:20_000)
    row['messages']['data'].append({**row['messages']['data'][0],'id':'aaa'})
    inbox.save_page(None,[row],None,{'42'})
    monkeypatch.setattr(time,'time_ns',lambda:30_000)
    inbox.save_page(None,[row],None,{'42'})
    latest = inbox.dialogs(0,1)[0]
    assert latest['last_incoming']=='aaa' and latest['incoming_first_seen_us']==20
    assert inbox.dialogs(0,1,'13')[0]['unread']==1
    inbox.read('13',row['id'],'aaa')
    inbox.read('13',row['id'],'m_01')
    assert inbox.dialogs(0,1,'13')[0]['unread']==0


def test_attested_source_stays_stable_through_reconnect_and_rejects_conflicts(direct):
    row = page()
    thread = row['id']
    source = direct.provider.source
    inbox = direct.inbox
    inbox.save_page(None, [row], None, {'42'})
    identity = inbox.page_identity()
    proof = {'peer': '7', 'generation': identity['generation']}
    assert identity['account_id'] == '42' and len(identity['generation']) == 32
    source.disconnect()
    with pytest.raises(LookupError):
        inbox.page_identity()
    source.save('42','new_username',{'graph_token':'fixture','refreshed_at':int(time.time())})
    assert inbox.page_identity()['generation'] == proof['generation']
    assert inbox.dialogs(0,1,'13',thread=thread)[0]['last_incoming'] == 'm_01'
    with pytest.raises(LookupError):
        inbox.read('13',thread,'m_01',{**proof,'generation':'0'*32})
    assert inbox.dialogs(0,1,'13',thread=thread)[0]['unread'] == 1
    with pytest.raises(LookupError):
        direct.send(str(uuid.uuid4()),'13',thread,'Hi',{**proof,'peer':'8'})
    direct.provider.client.return_value.reply.assert_not_called()
    row['participants']['data'] = [{'id':'42'}]
    inbox.save_page(None,[row],None,{'42'})
    row['participants']['data'].append({'id':'9'})
    inbox.save_page(None,[row],None,{'42'})
    assert inbox.dialogs(0,1,'13',thread=thread) == []
    with pytest.raises(LookupError):
        inbox.history(thread,10)
    with pytest.raises(LookupError):
        direct.send(str(uuid.uuid4()),'13',thread,'Hi',proof)
    direct.provider.client.return_value.reply.assert_not_called()

def test_rate_limit_persists_across_requests(direct):
    from aiohttp import web
    row = page()
    direct.inbox.save_page(None, [row], None, {'42'})
    client = direct.provider.client.return_value
    client.reply.side_effect = GraphError(429, 4, 120)
    assert direct.send(str(uuid.uuid4()), '7', row['id'], 'Reply')['state'] == 'rejected'
    with pytest.raises(web.HTTPTooManyRequests):
        direct.send(str(uuid.uuid4()), '7', row['id'], 'Reply')
    assert direct.provider.source.status()['retry_at'] >= int(time.time()) + 119
    client.reply.assert_called_once()

def test_gateway_returns_exact_proof_and_refuses_stale_mutations(direct):
    import asyncio
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import create_app
    row = page()
    direct.inbox.save_page(None,[row],None,{'42'})
    path = '/v1/dialogs'
    headers = {'Authorization':'Bearer '+'t'*48,'X-Tenant-Id':'tenant',
               'X-Source-Id':'source','X-Operator-Id':'15'}
    async def run():
        app = create_app(direct.provider,'t'*48,'tenant','source')
        async with TestClient(TestServer(app)) as client:
            listing = await (await client.get(path,headers=headers)).json()
            assert listing['account_id']=='42' and listing['account_username']=='owner'
            proof = await (await client.get(path,params={'known':row['id'],'proof':'1'},headers=headers)).json()
            assert proof['thread']==row['id'] and proof['peer']=='7'
            assert proof['generation']==listing['generation'] and proof['last_incoming']=='m_01'
            assert 'preview' not in proof and 'messages' not in proof
            history = await (await client.get(path,params={'thread':row['id']},headers=headers)).json()
            assert history['dialog']['generation']==proof['generation']
            assert history['dialog']['incoming_at']==history['messages'][0]['ts']
            assert (await client.get(path,params={'known':'unknown','proof':'1'},headers=headers)).status==404
            data = {'thread':row['id'],'read_through':'m_01','proof':{'generation':'bad','peer':'7'}}
            assert (await client.post(path,json=data,headers=headers)).status==404
            data['proof']['generation'] = proof['generation']
            assert (await client.post(path,json=data,headers=headers)).status==200
    asyncio.run(run())


def test_exact_scope_reads_no_history_or_dialog_list(direct, monkeypatch):
    inbox=direct.inbox
    row=page()
    inbox.save_page(None,[row],None,{'42'})
    transcript=inbox.history_page(row['id'],'17',10)
    assert transcript['read_scope_snapshot'] is True
    assert [item['id'] for item in transcript['messages']]==['m_01']
    def unwanted(*args,**kwargs):
        pytest.fail('authorization must not query messages or list')
    monkeypatch.setattr(inbox,'history',unwanted)
    monkeypatch.setattr(inbox,'dialogs',unwanted)
    proof=inbox.read_scope(row['id'])
    assert proof['thread']==row['id'] and proof['peer']=='7'
    assert proof['generation']==transcript['dialog']['generation']
    assert 'messages' not in proof and 'preview' not in proof
    with pytest.raises(LookupError):
        inbox.read_scope('does-not-exist')

@pytest.mark.parametrize('change',['none','new-incoming','same-second-staff','prior-staff','edited','expired','pending','wrong-request','wrong-actor'])
def test_automatic_send_guard_binds_exact_fresh_incoming_and_single_receipt(direct,monkeypatch,change):
    import hashlib
    now=int(time.time())
    monkeypatch.setattr(time,'time_ns',lambda:(now+1)*10**9)
    thread=page(now-(301 if change=='expired' else 0))
    inbox=direct.inbox
    sender=thread['messages']['data'][0]
    inbox.save_page(None,[thread],None,{'42'})
    snapshot=inbox.dialogs(0,1,thread=thread['id'])[0]
    proof={'generation':inbox.page_identity()['generation'],'peer':'7'}
    expected={'mid':sender['id'],'ts':snapshot['incoming_at'],'seen':snapshot['incoming_first_seen_us'],
              'digest':hashlib.sha256(sender['message'].encode()).hexdigest(),'after':(now-400)*1_000_000}
    if change=='new-incoming':
        # Provider timestamp can tie, and opaque ID lexical order is not time order.
        monkeypatch.setattr(time,'time_ns',lambda:(now+2)*10**9)
        thread['messages']['data']=[{**sender,'id':'before-lexically'}]
        inbox.save_page(None,[thread],None,{'42'})
    elif change in ('same-second-staff','prior-staff'):
        thread['messages']['data']=[{**sender,'id':'staff','from':{'id':'42'},
                                      'created_time':now-(1 if change=='prior-staff' else 0)}]
        inbox.save_page(None,[thread],None,{'42'})
    elif change=='edited':
        sender['message']='Changed'
        inbox.save_page(None,[thread],None,{'42'})
    elif change=='pending':
        with inbox.source.connect() as db:
            db.execute("INSERT INTO direct_pending_messages(peer,mid,stamp,item) VALUES(?,?,?,?)",
                       ('7','webhook-known-but-not-projected',now*1000,'{}'))
    request=inbox.automatic_request(thread['id'],proof,expected)
    if change=='wrong-request':
        request=str(uuid.uuid4())
    actor='7' if change=='wrong-actor' else '0'
    def reserve():
        return inbox.reserve_send(request,actor,thread['id'],'Reply',proof,automatic_trigger=expected)
    if change in ('wrong-request','wrong-actor'):
        with pytest.raises(ValueError,match='invalid_automatic_send'):
            reserve()
    elif change=='none':
        assert reserve()==(True,{'recipient':'7'})
        # Crash/unknown acknowledgement is terminal and never retries delivery.
        assert reserve()==(False,{'state':'unknown','provider_id':None})
    else:
        assert reserve()==(False,{'state':'stale_trigger'})


def test_automatic_route_uses_private_versioned_protocol_and_sends_only_once(direct,monkeypatch):
    import asyncio
    import hashlib
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import create_app
    now=int(time.time())
    thread=page(now)
    inbox=direct.inbox
    inbox.save_page(None,[thread],None,{'42'})
    snapshot=inbox.dialogs(0,1,thread=thread['id'])[0]
    proof={'generation':inbox.page_identity()['generation'],'peer':'7'}
    expected={'mid':'m_01','ts':snapshot['incoming_at'],'seen':snapshot['incoming_first_seen_us'],
              'digest':hashlib.sha256(b'Hello').hexdigest(),'after':(now-400)*1_000_000}
    packet={'request':inbox.automatic_request(thread['id'],proof,expected),'thread':thread['id'],
            'text':'Synthetic response','proof':proof,'incoming':expected}
    transport=direct.provider.client.return_value
    transport.reply.return_value='out-1'
    auth={'Authorization':'Bearer '+'t'*48,'X-Tenant-Id':'tenant','X-Source-Id':'source','X-Operator-Id':'0'}

    async def exercise():
        app=create_app(direct.provider,'t'*48,'tenant','source')
        async with TestClient(TestServer(app)) as client:
            path='/v1/dialogs?automatic=2'
            notices='/v1/dialogs?notice_generation=&notice_after=0&notice_since=0'
            assert (await client.post('/v1/dialogs?automatic=1',headers=auth,json=packet)).status==404
            assert (await (await client.get(notices,headers=auth)).json())['automatic_protocol']==2
            monkeypatch.setenv('STAGING_MODE','true')
            assert (await client.post(path,headers=auth,json=packet)).status==404
            assert 'automatic_protocol' not in (await (await client.get(notices,headers=auth)).json())
            monkeypatch.delenv('STAGING_MODE')
            assert (await client.post(path,headers={**auth,'X-Operator-Id':'15'},json=packet)).status==404
            assert (await client.post(path,headers={**auth,'X-Tenant-Id':'other'},json=packet)).status==403
            assert (await client.post('/v1/dialogs',headers=auth,json=packet)).status==400
            for _ in range(2):
                response=await client.post(path,headers=auth,json=packet)
                assert response.status==200 and (await response.json())['state']=='accepted'
            transport.reply.assert_called_once_with('7','Synthetic response')
    monkeypatch.delenv('STAGING_MODE',raising=False)
    asyncio.run(exercise())


def test_gateway_dispatch_cancel_does_not_free_send_lock(direct,monkeypatch):
    import asyncio
    import threading
    from aiohttp import web
    started,finish=threading.Event(),threading.Event()
    def send(*args,**kwargs):
        started.set()
        assert finish.wait(2)
        return {'state':'accepted'}
    monkeypatch.setattr(direct,'send',send)
    async def exercise():
        direct.lock=asyncio.Lock()
        task=asyncio.create_task(direct._locked_send())
        assert await asyncio.to_thread(started.wait,2)
        task.cancel()
        with pytest.raises(web.HTTPTooManyRequests):
            await direct._locked_send()
        assert direct.lock.locked()
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not direct.lock.locked()
    asyncio.run(exercise())

def test_exact_private_notice_projection_checks_read_peer_message_and_generation(direct,monkeypatch):
    inbox=direct.inbox
    now=int(time.time())
    monkeypatch.setattr(time,'time_ns',lambda:(now+2)*10**9)
    row=page(now)
    first=row['messages']['data'][0]
    row['messages']['data'].append({**first,'id':'m_02','created_time':now+1,'message':'Second notice'})
    inbox.save_page(None,[row],None,{'42'})
    current=inbox.page_identity()['generation']
    first_data=inbox.notice_preview('7',row['id'],'m_01',current,'7')
    second_data=inbox.notice_preview('7',row['id'],'m_02',current,'7')
    assert first_data['text']=='Hello' and second_data['text']=='Second notice'
    assert first_data['ts']<second_data['ts']
    assert set(first_data)=={'source','thread','mid','generation','peer','sender','text','kind','ts'}
    inbox.read('7',row['id'],'m_01',{'generation':current,'peer':'7'})
    with pytest.raises(LookupError):
        inbox.notice_preview('7',row['id'],'m_01',current,'7')
    assert inbox.notice_preview('8',row['id'],'m_01',current,'7')['text']=='Hello'
    assert inbox.notice_preview('7',row['id'],'m_02',current,'7')['text']=='Second notice'
    for msg, generation, peer in (('wrong',current,'7'),('m_02','0'*32,'7'),('m_02',current,'8')):
        with pytest.raises(LookupError):
            inbox.notice_preview('7',row['id'],msg,generation,peer)


def test_push_notice_http_is_private_actor_scoped_and_read_only(direct):
    import asyncio
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import create_app
    row=page()
    direct.inbox.save_page(None,[row],None,{'42'})
    generation=direct.inbox.page_identity()['generation']
    headers={'Authorization':'Bearer '+'t'*48,'X-Tenant-Id':'tenant',
             'X-Source-Id':'source','X-Operator-Id':'17'}
    params={'notice_thread':row['id'],'notice_message':'m_01','notice_generation':generation,'notice_peer':'7'}
    async def exercise():
        async with TestClient(TestServer(create_app(direct.provider,'t'*48,'tenant','source'))) as client:
            assert (await client.get('/v1/dialogs',params=params)).status in (401,403)
            assert (await client.get('/v1/dialogs',params=params,headers={**headers,'X-Tenant-Id':'other'})).status==403
            assert (await client.get('/v1/dialogs',params=params,headers={**headers,'X-Operator-Id':'0'})).status==403
            result=await client.get('/v1/dialogs',params=params,headers=headers)
            assert result.status==200 and result.headers['Cache-Control']=='no-store'
            assert (await result.json())['text']=='Hello'
            # GET did not mark the conversation read.
            again=await client.get('/v1/dialogs',params=params,headers=headers)
            assert again.status==200
            result=await client.post('/v1/dialogs',headers=headers,json={'thread':row['id'],'read_through':'m_01',
                       'proof':{'generation':generation,'peer':'7'}})
            assert result.status==200
            assert (await client.get('/v1/dialogs',params=params,headers=headers)).status==404
    asyncio.run(exercise())
