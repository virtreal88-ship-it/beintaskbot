"""Synthetic PGlite SQL only; no transport or public calls."""
import pytest
from uuid import uuid4
from test_tenant_support_inbox import A, CA, db, database
from tenant_zernio_inbox import migrate as migrate_inbox, prepare_binding, set_active
import tenant_zernio_outbox as ob

ACCOUNT='synthetic-zernio-account'
NATIVE='native-conversation-id'
CONVERSATION='existing-crm-tiktok-route'


def allow(*args):
    return True


@pytest.fixture
def staged(db):
    with db.cursor() as cur:
        migrate_inbox(cur)
        ob.migrate(cur)
        g=prepare_binding(cur,A,CA,ACCOUNT)
    db.commit()
    return db,(A,CA,g)


def enable(cur,scope):
    set_active(cur,*scope,active=True)
    ob.enable_after_cutover(cur,*scope,legacy_fence_receipt=uuid4(),archive_manifest_digest='a'*64,
                            verify_legacy_fence=allow)
    ob.bind_verified_route(cur,*scope,CONVERSATION,NATIVE,identity_receipt=uuid4(),verify_identity=allow)


def enqueue(cur,scope,req=None,**kw):
    return ob.enqueue(cur,*scope,CONVERSATION,req or uuid4(),11,2,authorize=allow,**({'text':'Test reply'}|kw))


def test_sender_disabled_until_archival_and_legacy_evidence(staged):
    db,scope=staged
    with db.cursor() as cur:
        with pytest.raises(ob.OutboxError,match='binding_changed'):
            enqueue(cur,scope)
        set_active(cur,*scope,active=True)
        with pytest.raises(ob.OutboxError,match='sender_disabled'):
            enqueue(cur,scope)
        with pytest.raises(ob.OutboxError,match='legacy_fence_unverified'):
            ob.enable_after_cutover(cur,*scope,legacy_fence_receipt=uuid4(),archive_manifest_digest='a'*64,
                                    verify_legacy_fence=lambda *args:False)
        enable(cur,scope)
        with pytest.raises(ob.OutboxError,match='unverified_conversation'):
            ob.bind_verified_route(cur,*scope,'different','wrong',identity_receipt=uuid4(),verify_identity=lambda *args:False)
        assert enqueue(cur,scope)['state']=='queued'


def test_exact_body_replay_unknown_only_reconciled_by_existing_provider_id(staged):
    db,scope=staged
    with db.cursor() as cur:
        enable(cur,scope)
        req=str(uuid4())
        assert enqueue(cur,scope,req)==enqueue(cur,scope,req)
        with pytest.raises(ob.OutboxError,match='request_conflict'):
            enqueue(cur,scope,req,text='Different text')
        lease=ob.claim(cur,*scope)
        calls=[]
        dispatch=ob.authorize_dispatch(cur,*scope,req,lease['lease_token'],
            authorize=lambda cur,cmd,body:calls.append((cmd,body)) is None)
        assert dispatch['idempotency_key']==req and dispatch['command'].provider_conversation==NATIVE
        assert dispatch['command'].account==ACCOUNT and calls[0][1]=={'text':'Test reply'}
        assert ob.claim(cur,*scope) is None
        with pytest.raises(ob.OutboxError,match='lease_changed'):
            ob.authorize_dispatch(cur,*scope,req,lease['lease_token'],authorize=allow)
        with pytest.raises(ob.OutboxError,match='unverified_provider_receipt'):
            ob.record_result(cur,*scope,req,lease['lease_token'],provider_message_id='provider-41',confirmed=True)
        assert ob.record_result(cur,*scope,req,lease['lease_token'],
            provider_message_id='provider-41',verify_receipt=allow)=='unknown'
        assert ob.claim(cur,*scope) is None and enqueue(cur,scope,req)['state']=='unknown'
        assert ob.reconcile(cur,*scope,ACCOUNT,NATIVE,'not-41',verify_observation=allow) is None
        assert ob.reconcile(cur,*scope,ACCOUNT,'foreign-route','provider-41',verify_observation=allow) is None
        with pytest.raises(ob.OutboxError,match='unverified_provider_receipt'):
            ob.reconcile(cur,*scope,ACCOUNT,NATIVE,'provider-41',verify_observation=lambda *args:False)
        assert ob.reconcile(cur,*scope,ACCOUNT,NATIVE,'provider-41',verify_observation=allow)['request_id']==req
        assert enqueue(cur,scope,req)['state']=='accepted'


def test_drain_stops_leased_work_recovery_is_terminal_and_generation_never_reuses_request(staged):
    db,scope=staged
    with db.cursor() as cur:
        enable(cur,scope)
        first=enqueue(cur,scope)['request_id']
        lease=ob.claim(cur,*scope)
        assert ob.authorize_dispatch(cur,*scope,first,lease['lease_token'],authorize=allow)
        second=enqueue(cur,scope)['request_id']
        assert ob.claim(cur,*scope) is None  # Serialize attempts to the same route.
        assert ob.stop(cur,*scope)==[{'request_id':first}]
        cur.execute("SELECT state FROM saas_zernio_tiktok_outbox WHERE request_id=%s::uuid",(second,))
        assert cur.fetchone()['state']=='cancelled'
        with pytest.raises(ob.OutboxError,match='sender_disabled'):
            ob.claim(cur,*scope)
        current=(*scope[:2],prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=scope[2]))
        with pytest.raises(ob.OutboxError,match='sender_draining'):
            enable(cur,current)
        cur.execute("UPDATE saas_zernio_tiktok_outbox SET dispatch_deadline=clock_timestamp()-interval '1 second' WHERE request_id=%s::uuid",(first,))
        assert ob.recover_uncertain(cur,*scope)==[{'request_id':first}]
        enable(cur,current)
        with pytest.raises(ob.OutboxError,match='binding_changed'):
            ob.claim(cur,*scope)
        with pytest.raises(ob.OutboxError,match='request_conflict'):
            enqueue(cur,current,first)
        assert ob.reconcile(cur,*current,ACCOUNT,NATIVE,'anything',verify_observation=allow) is None


def test_access_revocation_between_enqueue_and_dispatch_cancels(staged):
    db,scope=staged
    with db.cursor() as cur:
        enable(cur,scope)
        req=enqueue(cur,scope,text=None,image={'attachment_id':uuid4(),'mime':'image/png','size':300,'digest':'b'*64})['request_id']
        lease=ob.claim(cur,*scope)
        assert ob.authorize_dispatch(cur,*scope,req,lease['lease_token'],authorize=lambda *args:False) is None
        assert ob.claim(cur,*scope) is None
        cur.execute("SELECT state,body FROM saas_zernio_tiktok_outbox WHERE request_id=%s::uuid",(req,))
        assert cur.fetchone()=={'state':'cancelled','body':None}


def test_only_predispatch_lease_recovery_and_known_positive_receipt(staged):
    db,scope=staged
    with db.cursor() as cur:
        enable(cur,scope)
        req=enqueue(cur,scope)['request_id']
        old=ob.claim(cur,*scope)['lease_token']
        cur.execute("UPDATE saas_zernio_tiktok_outbox SET lease_until=now()-interval '1 second' WHERE request_id=%s::uuid",(req,))
        new=ob.claim(cur,*scope)['lease_token']
        assert old!=new
        with pytest.raises(ob.OutboxError,match='lease_changed'):
            ob.authorize_dispatch(cur,*scope,req,old,authorize=allow)
        assert ob.authorize_dispatch(cur,*scope,req,new,authorize=allow)
        assert ob.record_result(cur,*scope,req,new,provider_message_id='confirmed-exact',confirmed=True,
              verify_receipt=lambda cur,cmd,receipt: cmd.provider_conversation==NATIVE and receipt=='confirmed-exact')=='accepted'
        assert ob.claim(cur,*scope) is None
