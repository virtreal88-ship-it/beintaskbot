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
