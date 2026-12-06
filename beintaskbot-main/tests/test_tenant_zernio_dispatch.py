"""PGlite outbox/Worker integration with fake HTTP only."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from uuid import uuid4

import pytest

from tenant_zernio_client import ZernioClient
import tenant_zernio_dispatch as worker
import tenant_zernio_outbox as outbox
from test_tenant_zernio_client import Response, Session
from test_tenant_zernio_outbox import ACCOUNT, CONVERSATION, NATIVE, allow, database, db, enable, staged


def receipt(**overrides):
    return {'success': True, 'data': {'conversationId': NATIVE, 'messageId': 'native-id-001', **overrides}}


def snapshot(_cur, claimed, _body, **overrides):
    return replace(worker.CurrentSendAccess(claimed, True, True,
        datetime.now(timezone.utc) - timedelta(seconds=5), 0), **overrides)


def setup(staged, *, image=None, ai=False):
    db, scope = staged
    with db.cursor() as cur:
        enable(cur, scope)
        row = outbox.enqueue(cur, *scope, CONVERSATION, uuid4(), 11, 2, authorize=allow,
                             text=None if image else 'synthetic test', image=image,
                             agent_ref=uuid4() if ai else None, agent_version=8 if ai else None)
        lease = outbox.claim(cur, *scope)
    db.commit()
    return db, scope, row['request_id'], lease['lease_token']


def run(pending, session, read_snapshot=snapshot, *, account=ACCOUNT):
    db, scope, request_id, token = pending

    async def transaction(fn):
        try:
            with db.cursor() as cur:
                result = fn(cur)
            db.commit()
            return result
        except BaseException:
            db.rollback()
            raise

    client = ZernioClient(session, 'fixture-secret-12345', account)
    return asyncio.run(worker.dispatch_lease(scope, request_id, token,
                      transaction=transaction, load_current=read_snapshot, client=client))


def test_single_post_after_committed_lease_and_native_receipt(staged):
    pending = setup(staged)
    db, scope, request_id, _ = pending

    class CommittedSession(Session):
        def request(self, *args, **kwargs):
            assert not db.transaction
            return super().request(*args, **kwargs)

    session = CommittedSession(Response(body=json.dumps(receipt()).encode()))
    assert run(pending, session) == {'state': 'accepted', 'provider_message_id': 'native-id-001'}
    args, kwargs = session.calls[0]
    assert args == ('POST', f'https://zernio.com/api/v1/inbox/conversations/{NATIVE}/messages')
    assert kwargs['headers']['Idempotency-Key'] == request_id
    assert kwargs['json'] == {'accountId': ACCOUNT, 'message': 'synthetic test'}
    with pytest.raises(outbox.OutboxError, match='lease_changed'):
        run(pending, session)
    with db.cursor() as cur:
        assert outbox.claim(cur, *scope) is None
    assert len(session.calls) == 1


@pytest.mark.parametrize('bad', ['acl', 'mode', 'generation', 'route', 'account', 'wrong_client',
                                 'no_history', 'expired', 'future', 'limit'])
def test_preflight_denies_stale_crm_or_no_provider_window(staged, bad):
    pending = setup(staged)

    def current(cur, command, body):
        opts = {
            'acl': {'may_reply': False}, 'mode': {'dm_enabled': False},
            'generation': {'command': replace(command, incarnation=str(uuid4()))},
            'route': {'command': replace(command, conversation='other')},
            'account': {'command': replace(command, account='other')},
            'no_history': {'outbound_since_inbound': None},
            'expired': {'latest_inbound_at': datetime.now(timezone.utc) - timedelta(hours=48)},
            'future': {'latest_inbound_at': datetime.now(timezone.utc) + timedelta(minutes=1)},
            'limit': {'outbound_since_inbound': 10},
        }
        return snapshot(cur, command, body, **opts[bad])

    session = Session()
    assert run(pending, session, current, account='foreign' if bad == 'wrong_client' else ACCOUNT) == {
        'state': 'cancelled', 'reason': 'preflight_denied'}
    assert not session.calls


def test_manual_dispatch_rejects_agent_before_reading_authority(staged):
    pending = setup(staged, ai=True)

    def unexpected(*_args):
        pytest.fail("Manual dispatcher must not resolve AI authority")

    session = Session()
    assert run(pending, session, unexpected) == {'state': 'cancelled', 'reason': 'preflight_denied'}
    assert session.calls == []


@pytest.mark.parametrize('provider_response,reason', [
    (TimeoutError(), 'unconfirmed_response'),
    (Response(status=500,body=b'{"code":"upstream_ambiguous"}'), 'unconfirmed_response'),
    (Response(status=429,body=b'{"code":"provider_rate_limit"}'), 'provider_restricted'),
    (Response(status=400,body=b'{"code":"PLATFORM_LIMITATION"}'), 'provider_restricted'),
    (Response(status=400,body=b'{"code":"platform_api_error"}'), 'unconfirmed_response'),
    (Response(status=422,body=b'{"code":"idempotency_conflict"}'), 'unconfirmed_response'),
    (Response(body=b'{"success":true,"data":{"conversationId":"unmatched","messageId":"valid-id"}}'), 'unconfirmed_response'),
    (Response(body=json.dumps(receipt(accountId='another-account')).encode()), 'unconfirmed_response'),
    (Response(body=b'{"success":true,"data":{"messageId":"bad id"}}'), 'unconfirmed_response'),
])
def test_only_verified_receipt_and_no_retry(staged, provider_response, reason):
    pending = setup(staged)
    db, scope, *_ = pending
    session = Session(provider_response)
    assert run(pending, session) == {'state': 'cancelled' if reason=='provider_restricted' else 'unknown', 'reason': reason}
    with pytest.raises(outbox.OutboxError, match='lease_changed'):
        run(pending, session)
    with db.cursor() as cur:
        assert outbox.claim(cur, *scope) is None
    assert len(session.calls) == 1


def test_missing_thread_echo_waits_for_exact_readback_without_resending(staged):
    pending = setup(staged)
    db, scope, request, _ = pending
    native = 'valid-native-id'
    session = Session(Response(body=json.dumps({'success': True, 'data': {'messageId': native}}).encode()))
    assert run(pending, session) == {'state': 'unknown', 'reason': 'unconfirmed_response'}

    def verify(_cur, observed_scope, account, remote, message):
        return (observed_scope, account, remote, message) == (scope, ACCOUNT, NATIVE, native)

    with db.cursor() as cur:
        row = outbox._row(cur, scope, request)
        assert row['state'] == 'unknown' and row['provider_message_id'] == native
        assert outbox.claim(cur, *scope) is None
        with pytest.raises(outbox.OutboxError, match='unverified_provider_receipt'):
            outbox.reconcile(cur, *scope, ACCOUNT, 'other-thread', native, verify_observation=verify)
        with pytest.raises(outbox.OutboxError, match='unverified_provider_receipt'):
            outbox.reconcile(cur, *scope, ACCOUNT, NATIVE, 'other-id', verify_observation=verify)
        assert outbox.reconcile(cur, *scope, ACCOUNT, NATIVE, native, verify_observation=verify)
        assert outbox._row(cur, scope, request)['state'] == 'accepted'
        assert not outbox.reconcile(cur, *scope, ACCOUNT, NATIVE, native, verify_observation=verify)
    assert [args[0] for args, _ in session.calls] == ["POST", "GET"]


@pytest.mark.parametrize('match', [False, True])
def test_bound_attachment_bytes(staged, match):
    image = b'\x89PNG\r\n\x1a\nSynthetic'
    pending = setup(staged, image={'attachment_id': str(uuid4()), 'mime': 'image/png',
                                   'size': len(image), 'digest': sha256(image).hexdigest()})
    session = Session(Response(body=json.dumps(receipt()).encode()))
    result = run(pending, session, lambda cur, cmd, body: snapshot(cur, cmd, body, image=image if match else image + b'x'))
    assert result['state'] == ('accepted' if match else 'cancelled')
    assert len(session.calls) == int(match)
    if match:
        assert 'data' in session.calls[0][1] and 'json' not in session.calls[0][1]


def test_suspended_worker_cannot_dispatch_old_permit(staged, monkeypatch):
    pending = setup(staged)
    clock = iter((0, 4))
    monkeypatch.setattr(worker, 'monotonic', lambda: next(clock))
    session = Session()
    assert run(pending, session) == {'state': 'cancelled', 'reason': 'dispatch_permit_expired'}
    assert session.calls == []
