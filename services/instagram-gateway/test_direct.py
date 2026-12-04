import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as Record
from unittest.mock import Mock

import pytest
from cryptography.fernet import Fernet
from account import Source
from direct import Direct


@pytest.fixture
def direct(tmp_path):
    source = Source(tmp_path/'data.sqlite',Fernet.generate_key(),'tenant','source')
    return Direct(Record(source=source),None)


def page():
    now = datetime.now(timezone.utc)
    peer = Record(pk='7',full_name='Jane',username='jane',profile_pic_url=None)
    msg = Record(id='10',thread_id=100,user_id='7',is_sent_by_viewer=False,
                 item_type='text',timestamp=now,is_shh_mode=False,text='hello')
    return Record(id='100',is_group=False,users=[peer],messages=[msg],pending=True,last_activity_at=now,last_seen_at={})


def test_page_and_checkpoint_commit_together(direct):
    row = page()
    inbox = direct.inbox
    inbox.save_page('requests',[row],'next','42')
    inbox.save_page('requests',[row],'next','42')
    assert len(inbox.dialogs(0,10)) == len(inbox.history('100',50)) == 1
    assert inbox.dialogs(0,10)[0]['pending'] == 1
    assert inbox.history('100',50)[0]['direction'] == 'incoming'
    inbox.read('employee-1','100','10')
    assert inbox.dialogs(0,10,'employee-1')[0]['unread']==0
    assert inbox.dialogs(0,10,'employee-2')[0]['unread']==1
    row.messages[0].thread_id = 200
    with pytest.raises(ValueError):
        inbox.save_page('requests',[row],'later','42')
    assert inbox.cursor('requests') == 'next'


@pytest.mark.parametrize('business', [False, True])
def test_independent_inbox_request_and_general_cursors(direct, business):
    row = page()
    provider = Mock()
    provider.account_info.return_value = Record(pk=42, is_business=business)
    calls = []

    def fetch(folder, cursor):
        calls.append((folder, cursor))
        return [row], None if cursor else folder + '-next'

    provider.direct_threads_chunk.side_effect = lambda cursor, box='inbox': fetch(box, cursor)
    provider.direct_pending_chunk.side_effect = lambda cursor: fetch('requests', cursor)
    direct.session = lambda: ('42', provider)
    for _ in range(7):
        direct.sync()

    folders = ['inbox', 'requests', 'general'] if business else ['inbox', 'requests']
    assert calls == [(folder, None) for folder in folders] + [(folder, folder + '-next') for folder in folders]
    assert len(direct.inbox.history('100', 50)) == 1
    provider.account_info.assert_called_once()


def test_send_lost_ack_cannot_reach_provider_twice(direct):
    direct.inbox.save_page('requests',[page()],None,'42')
    request = str(uuid.uuid4())
    client = Mock()
    calls = Mock(side_effect=TimeoutError)
    client.private.request = calls
    def ambiguous_send(text, thread_ids):
        for attempt in range(2):
            try:
                client.private.request('POST','https://example.invalid')
            except TimeoutError:
                continue
    client.direct_send.side_effect = ambiguous_send
    direct.session = lambda: ('42',client)
    assert direct.send(request,'3','100','one')['state'] == 'unknown'
    assert direct.send(request,'3','100','one')['state'] == 'unknown'
    assert calls.call_count == client.direct_send.call_count == 1
    with pytest.raises(ValueError):
        direct.send(request,'3','100','two')
    with pytest.raises(LookupError):
        direct.send(str(uuid.uuid4()),'3','999','one')


def test_echo_reuses_provider_message_key(direct):
    row = page()
    direct.inbox.save_page('inbox',[row],None,'42')
    msg = Record(**vars(row.messages[0]))
    msg.id, msg.user_id, msg.is_sent_by_viewer, msg.text = '11', '42', True, 'reply'
    client = Mock()
    client.direct_send.return_value = msg
    direct.session = lambda: ('42',client)
    request = str(uuid.uuid4())
    expected = {'state':'accepted','provider_id':'11'}
    assert direct.send(request,'3','100','reply') == expected
    assert direct.send(request,'3','100','reply') == expected
    client.direct_send.assert_called_once()
    row.messages.append(msg)
    direct.inbox.save_page('inbox',[row],None,'42')
    assert [(m['id'],m['direction']) for m in direct.inbox.history('100',20)] == [('10','incoming'),('11','outgoing')]


def test_new_snapshot_without_overlap_keeps_gap_until_archive_commits(direct):
    row = page()
    first = row.messages[0]
    direct.inbox.save_page('inbox',[row],None,'42')
    latest = Record(**vars(first))
    latest.id, latest.timestamp = '12', first.timestamp+timedelta(seconds=2)
    row.messages=[latest]
    direct.inbox.save_page(None,[row],None,'42')
    gap=direct.inbox.gap()
    assert gap['anchor']=='10'
    middle=Record(**vars(first))
    middle.id, middle.timestamp='11',first.timestamp+timedelta(seconds=1)
    row.messages=[latest,middle,first]
    direct.inbox.save_page(None,[row],None,'42')
    direct.inbox.advance_gap(gap,row.messages)
    assert direct.inbox.gap() is None
    assert [m['id'] for m in direct.inbox.history('100',20)]==['10','11','12']
