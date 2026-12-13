"""Run against disposable PGlite, never a company database."""
from datetime import datetime, timedelta, timezone

from test_tenant_zernio_projection import A, CA, ACCOUNT, database, db, deliver, event, fixture
from tenant_zernio_webhook import Receiver
from tenant_zernio_inbox import set_active, claim as claim_inbox
from tenant_zernio_projection import project_lease
from tenant_zernio_direct_work import migrate, observe
import tenant_zernio_automatic_queue as queue


def setup(cur):
    epoch = fixture(cur)
    migrate(cur)
    queue.provision(cur)
    set_active(cur, A, CA, epoch, active=True)
    cur.execute("UPDATE saas_zernio_tiktok_bindings SET activated_at=now()-interval '60 seconds'")
    return epoch, Receiver("opaque", b"fixture", A, CA, epoch, ACCOUNT)


def receive(cur, epoch, receiver, now, *, seq=1, enabled=None, before=None):
    incoming = event(seq=seq, native=f"message-{seq}", external=f"external-{seq}")
    incoming["message"]["attachments"] = []
    assert deliver(cur, epoch, incoming) == "accepted"
    [lease] = claim_inbox(cur, A, CA, epoch)
    checks = []

    def after(cur, event, observation):
        if before:
            before(cur)
        if observation.live_observation:
            observe(cur, receiver, event.item.conversation_id, event.item.platform_message_id)
        for _ in range(2):
            checks.append(queue.admit(cur, receiver, event, observation,
                enabled_since=enabled or now-timedelta(seconds=45), now=now))

    project_lease(cur, A, CA, epoch, lease["event_id"], lease["lease_token"], on_projected=after)
    return checks


def test_verified_turn_is_admitted_once_and_never_retried_after_unknown(db):
    with db.cursor() as cur:
        epoch, receiver = setup(cur)
        now = datetime.now(timezone.utc)
        assert receive(cur, epoch, receiver, now) == [True, False]
        row = queue.claim(cur, receiver, now=now, enabled_since=now-timedelta(minutes=1))
        assert row["state"] == "processing" and row["inbound_id"] == "message-1"
        assert queue.claim(cur, receiver, now=now, enabled_since=now-timedelta(minutes=1)) is None
        assert queue.claim(cur, receiver, now=now+timedelta(minutes=2), enabled_since=now-timedelta(minutes=1)) is None
        assert not queue.finish(cur, receiver, row["request_id"], row["lease_token"], state="sent")
        cur.execute("SELECT state,stop_reason FROM saas_zernio_tiktok_automatic_turns")
        assert cur.fetchone() == {"state": "unknown", "stop_reason": "processing_lease_expired"}


def test_does_not_queue_historical_or_already_claimed_messages(db):
    with db.cursor() as cur:
        epoch, receiver = setup(cur)
        now = datetime.now(timezone.utc)
        assert receive(cur, epoch, receiver, now, enabled=now) == [False, False]
        def staff_claim(cur):
            cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET state='accepted',operator_id=11
                        WHERE tenant_id=%s::uuid AND source_id=%s::uuid""", (A,CA))
        assert receive(cur, epoch, receiver, now+timedelta(seconds=1), seq=2, before=staff_claim) == [False, False]
        cur.execute("SELECT COUNT(*) AS n FROM saas_zernio_tiktok_automatic_turns")
        assert cur.fetchone()["n"] == 0

def test_exact_agent_settings_and_current_thread_are_required(db):
    import json
    from test_tenant_support_inbox import AGENT
    from tenant_zernio_automatic_authority import authorize
    from tenant_zernio_outbox import migrate as migrate_outbox
    with db.cursor() as cur:
        epoch, receiver = setup(cur)
        now = datetime.now(timezone.utc)
        since = now - timedelta(seconds=45)
        migrate_outbox(cur)
        cur.execute("""INSERT INTO saas_ai_agent_settings
            (tenant_id,enabled,auto_send_enabled,operating_mode,updated_at)
            VALUES(%s::uuid,true,true,'active',%s)
            ON CONFLICT(tenant_id) DO UPDATE SET enabled=true,auto_send_enabled=true,operating_mode='active',
                emergency_stop=false,updated_at=excluded.updated_at""", (A,since))
        cur.execute("""INSERT INTO saas_ai_agents
            (tenant_id,id,name,created_by,enabled,mode,role,scopes,model,delay_seconds,updated_at)
            VALUES(%s::uuid,%s::uuid,'Synthetic owner agent',11,true,'automatic','primary',%s::jsonb,
             'synthetic-model',0,%s)
            ON CONFLICT(tenant_id,id) DO UPDATE SET enabled=true,mode='automatic',role='primary',
             scopes=excluded.scopes,model=excluded.model,delay_seconds=0,updated_at=excluded.updated_at""",
            (A,AGENT,json.dumps([{"provider":"tiktok","channel_id":CA}]),since))
        assert receive(cur,epoch,receiver,now) == [True,False]
        job=queue.claim(cur,receiver,now=now,enabled_since=since)
        allowed,reason=authorize(cur,receiver,job,now=now,enabled_since=since)
        assert reason is None and allowed["agent"]["id"]==AGENT
        cur.execute("UPDATE saas_ai_agents SET mode='manual' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,AGENT))
        assert authorize(cur,receiver,job,now=now,enabled_since=since)==(None,"automatic_agent_not_unique")
        cur.execute("UPDATE saas_ai_agents SET mode='automatic' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,AGENT))
        cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET state='accepted',operator_id=11
           WHERE tenant_id=%s::uuid AND source_id=%s::uuid""",(A,CA))
        assert authorize(cur,receiver,job,now=now,enabled_since=since)==(None,"conversation_changed")


def test_existing_queue_migration_preserves_turn_and_records_one_trigger_event(db):
    with db.cursor() as cur:
        epoch, receiver = setup(cur)
        now = datetime.now(timezone.utc)
        receive(cur, epoch, receiver, now)
        cur.execute(f"ALTER TABLE {queue.TABLE} DROP COLUMN timeline_event")
        queue.provision(cur)
        queue.provision(cur)
        row = queue.claim(cur, receiver, now=now + timedelta(seconds=1),
                          enabled_since=now - timedelta(minutes=1))
        assert row["timeline_event"] is None
        event = {"trigger_name": "Synthetic handoff", "reason": "trigger_handoff"}
        assert queue.finish(cur, receiver, row["request_id"], row["lease_token"],
                            state="skipped", reason="trigger_handoff", timeline_event=event)
        assert not queue.finish(cur, receiver, row["request_id"], row["lease_token"],
                                state="skipped", timeline_event={"trigger_name": "Duplicate"})
        cur.execute(f"SELECT state, stop_reason, timeline_event FROM {queue.TABLE}")
        assert cur.fetchall() == [{"state": "skipped", "stop_reason": "trigger_handoff",
                                   "timeline_event": event}]
