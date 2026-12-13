import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tenant_zernio_reply_context import combine, greeting_evidence, provider_page


NOW = datetime(2026, 1, 9, tzinfo=timezone.utc)
ACTIVATED = NOW - timedelta(hours=1)
START = NOW - timedelta(seconds=10)


def row(ident, text, seconds, *, outgoing=False, **overrides):
    return dict(id=ident, accountId='account', conversationId='thread', platform='tiktok',
                sentAt=(START+timedelta(seconds=seconds)).isoformat(), message=text, attachments=[],
                direction='outgoing' if outgoing else 'incoming',
                senderId='business' if outgoing else 'customer', **overrides)


def local(ident, text, seconds, *, outgoing=False, alias=None):
    return dict(platform_message_id=ident,zernio_message_id=alias,body=text,attachments=[],
                direction='outgoing' if outgoing else 'incoming',sent_at=START+timedelta(seconds=seconds))


@pytest.mark.parametrize('automatic', [True, False])
@pytest.mark.parametrize('mirrored', [True, False])
def test_initial_greeting_and_continuation(automatic, mirrored):
    def read(local_rows, provider_rows):
        messages = combine((ACTIVATED,'customer',local_rows), {'messages':provider_rows},
                           'account','thread','current',automatic=automatic,now=NOW)
        assert messages is not None
        return messages, greeting_evidence([
            {'speaker':'operator' if m['outgoing'] else 'customer'} for m in messages
        ])['greeting_context']

    first, burst = read([local('current','Hello',0,alias='row-1')],[row('row-1','Hello',0)])
    assert [m['body'] for m in first] == ['Hello']
    assert burst['start_index'] == 0 and burst['client_messages'] == 1

    canonical = [local('current','Yes, it is available.',0,alias='row-3')]
    if mirrored:
        canonical.append(local('known-reply','Do you have a printer?',-3,outgoing=True,alias='provider-reply'))
    provider = [row('row-3','Yes, it is available.',0),row('provider-reply','Do you have a printer?',-3,outgoing=True),
                row('row-1','Hello',-5)]
    continued, burst = read(canonical, provider)
    assert [m['body'] for m in continued] == ['Hello','Do you have a printer?','Yes, it is available.']
    assert burst['start_index'] == 2 and burst['client_messages'] == 1


@pytest.mark.parametrize('issue', ['account','thread','sender','stale_inbound','answered','missing','edited','duplicate'])
def test_auto_refuses_unproven_context(issue):
    anchor = row('wire-id','Need a quote',0)
    past = row('past','Hello',-2)
    if issue == 'account': past['accountId']='other'
    if issue == 'thread': past['conversationId']='other'
    if issue == 'sender': past['senderId']='other'
    if issue == 'stale_inbound': past['sentAt']=(START+timedelta(seconds=1)).isoformat()
    if issue == 'answered': past=row('already-replied','I can help',1,outgoing=True)
    if issue == 'edited': anchor['message']='Different request'
    if issue == 'duplicate': past=anchor.copy()
    page = {'messages':[past] if issue=='missing' else [anchor,past]}
    history = (ACTIVATED,'customer',[local('native','Need a quote',0,alias='wire-id')])
    assert combine(history,page,'account','thread','native',automatic=True,now=NOW) is None


def test_skips_old_binding_and_empty_provider_is_not_first_contact():
    history = (ACTIVATED,'customer',[local('native','Hello',0,alias='wire-id')])
    page = {'messages':[row('wire-id','Hello',0),row('old','Previous account message',-3700)]}
    result = combine(history,page,'account','thread','native',automatic=True,now=NOW)
    assert len(result) == 1
    assert combine(history,{'messages':[]},'account','thread','native',automatic=True,now=NOW) is None


def test_provider_fetch_only_exact_account_and_bounded_thread():
    read = AsyncMock(return_value={'messages':[]})
    client = SimpleNamespace(account_id='account',list_messages=read)
    assert asyncio.run(provider_page(client,'other','thread')) is None
    read.assert_not_called()
    assert asyncio.run(provider_page(client,'account','thread')) == {'messages':[]}
    read.assert_awaited_once_with('thread',limit=16)
    read.side_effect = TimeoutError
    assert asyncio.run(provider_page(client,'account','thread')) is None


@pytest.mark.parametrize("automatic", [True, False])
def test_previous_closed_dialog_is_not_model_context(automatic):
    closed = START - timedelta(seconds=4)
    history = (ACTIVATED, 'customer', [
        local('current', 'Need help', 0, alias='latest'),
        local('local-stale', 'Old local reply', -6, outgoing=True),
        local('hello', 'Hello', -3, alias='wire-hello'),
    ], closed)
    page = {'messages': [
        row('latest', 'Need help', 0),
        row('old', 'Old provider reply', -5, outgoing=True),
        row('wire-hello', 'Hello', -3),
        row('at-close', 'This is not new', -4),
    ]}
    messages = combine(history, page, 'account', 'thread', 'current', automatic=automatic, now=NOW)
    assert [item['body'] for item in messages] == ['Hello', 'Need help']
    assert combine(history, page, 'account', 'thread', 'local-stale', automatic=automatic, now=NOW) is None
