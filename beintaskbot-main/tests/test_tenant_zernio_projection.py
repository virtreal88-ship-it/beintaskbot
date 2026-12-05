"""Scoped Zernio projection on disposable PostgreSQL; all data is synthetic."""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import hmac
import json

import pytest
from test_tenant_support_inbox import A, B, CA, CB, database, db
import tenant_zernio_inbox as inbox
import tenant_zernio_projection as projection
from tenant_zernio_client import verify_webhook

ACCOUNT = "synthetic-account"
SECRET = b"synthetic-proof-" * 4


def fixture(cur):
    inbox.migrate(cur)
    projection.migrate(cur)
    return inbox.prepare_binding(cur,A,CA,ACCOUNT)


def event(kind="message.received", *, seq=1, external="same-external", native="same-native", thread="one", own=None):
    when=(datetime.now(timezone.utc)-timedelta(seconds=2)).isoformat(timespec="milliseconds")
    base={"id":f"e{seq}","event":kind,"timestamp":when,"account":{"accountId":ACCOUNT,"platform":"tiktok"}}
    if kind=="comment.received":
        author={"id":"native-author"}
        if own is not None:author["isOwnAccount"]=own
        base.update(post={"id":None,"platformPostId":"native-post"},comment={
            "id":native,"platformPostId":"native-post","postId":None,"platform":"tiktok","text":"Synthetic",
            "author":author,"createdAt":when,"isReply":False,"parentCommentId":None})
    else:
        base.update(conversation={"id":thread,"participantId":"native-contact"},message={
            "conversationId":thread,"platformMessageId":native,"id":external,"text":"Synthetic message",
            "sentAt":when,"direction":"incoming" if kind=="message.received" else "outgoing","platform":"tiktok",
            "sender":{"id":"native-contact"},"attachments":[{"type":"audio","url":"https://example.invalid/signed?token=private"}]})
    return base


def deliver(cur,epoch,value):
    raw=json.dumps(value).encode()
    sig=hmac.new(SECRET,raw,sha256).hexdigest()

    def verify(raw,sig):
        e=verify_webhook(raw,secret=SECRET,signature=sig,header_id=value["id"],header_event=value["event"],account_id=ACCOUNT)
        return inbox.Delivery(e.event_id,e.account_id,"tiktok",e.kind)

    return inbox.receive(cur,A,CA,epoch,raw,sig,verify=verify)


def consume(cur,epoch):
    return [projection.project_lease(cur,A,CA,epoch,job["event_id"],job["lease_token"])
            for job in inbox.claim(cur,A,CA,epoch)]


def test_exact_native_and_provider_ids_survive_replay_and_reconnect(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        one=event()
        assert deliver(cur,epoch,one)=="accepted"  # staged, never live
        inbox.set_active(cur,A,CA,epoch,active=True)
        [first]=consume(cur,epoch)
        assert first.inserted and not first.live_observation
        assert deliver(cur,epoch,one)=="duplicate"
        assert not consume(cur,epoch)
        new_epoch=inbox.prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=epoch)
        inbox.set_active(cur,A,CA,new_epoch,active=True)
        assert deliver(cur,new_epoch,one)=="accepted"
        [repeat]=consume(cur,new_epoch)
        assert not repeat.inserted and not repeat.live_observation
        assert projection.lookup_message(cur,A,CA,ACCOUNT,"one","same-native")["zernio_message_id"]=="same-external"
        assert projection.lookup_message(cur,B,CB,ACCOUNT,"one","same-native") is None
        cur.execute("SELECT attachments FROM saas_zernio_tiktok_messages WHERE tenant_id=%s::uuid",(A,))
        assert cur.fetchone()["attachments"]==[{"kind":"audio","mime":None,"remote_available":True}]


def test_conflicting_opaque_alias_cannot_move_a_message(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        inbox.set_active(cur,A,CA,epoch,active=True)
        deliver(cur,epoch,event())
        consume(cur,epoch)
        deliver(cur,epoch,event(seq=2,thread="other",native="new-native"))
        [job]=inbox.claim(cur,A,CA,epoch)
        cur.execute("SAVEPOINT projection")
        with pytest.raises(projection.ProjectionError,match="message_identity_conflict"):
            projection.project_lease(cur,A,CA,epoch,job["event_id"],job["lease_token"])
        cur.execute("ROLLBACK TO SAVEPOINT projection")
        assert projection.lookup_message(cur,A,CA,ACCOUNT,"other","new-native") is None
        assert projection.lookup_message(cur,A,CA,ACCOUNT,"one","same-native")
        cur.execute("SELECT state FROM saas_zernio_tiktok_inbox WHERE event_id='e2'")
        assert cur.fetchone()["state"]=="processing"


def test_comment_unknown_ownership_and_exact_post_scope(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        inbox.set_active(cur,A,CA,epoch,active=True)
        original=event("comment.received",native="12345")
        deliver(cur,epoch,original)
        [first]=consume(cur,epoch)
        assert first.inserted and not first.live_observation  # occurred before activation
        cur.execute("SELECT platform_post_id,platform_comment_id,own FROM saas_zernio_tiktok_comments")
        assert cur.fetchone()=={"platform_post_id":"native-post","platform_comment_id":"12345","own":None}
        original={**original,"id":"enrichment","comment":{**original["comment"],"author":{"id":"native-author","isOwnAccount":True}}}
        deliver(cur,epoch,original)
        [followup]=consume(cur,epoch)
        assert not followup.inserted and not followup.live_observation
        cur.execute("SELECT own FROM saas_zernio_tiktok_comments")
        assert cur.fetchone()["own"] is True


def test_tampered_inbox_cannot_project(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        inbox.set_active(cur,A,CA,epoch,active=True)
        deliver(cur,epoch,event())
        cur.execute("UPDATE saas_zernio_tiktok_inbox SET body_digest='invalid'")
        [job]=inbox.claim(cur,A,CA,epoch)
        with pytest.raises(projection.ProjectionError,match="inbox_body_changed"):
            projection.project_lease(cur,A,CA,epoch,job["event_id"],job["lease_token"])
        cur.execute("SELECT count(*) AS n FROM saas_zernio_tiktok_messages")
        assert cur.fetchone()["n"]==0



def test_live_is_exactly_once_and_requires_event_and_item_after_activation(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        inbox.set_active(cur,A,CA,epoch,active=True)
        cur.execute("UPDATE saas_zernio_tiktok_bindings SET activated_at=now()-interval '10 seconds'")
        one=event()
        deliver(cur,epoch,one)
        [first]=consume(cur,epoch)
        assert first.inserted and first.live_observation
        deliver(cur,epoch,{**one,"id":"other-delivery"})
        [replayed]=consume(cur,epoch)
        assert not replayed.live_observation
        old=event(seq=2,native="another-native",external="another-external")
        old["message"]["sentAt"]=(datetime.now(timezone.utc)-timedelta(seconds=45)).isoformat(timespec="milliseconds")
        deliver(cur,epoch,old)
        [backfilled]=consume(cur,epoch)
        assert backfilled.inserted and not backfilled.live_observation
