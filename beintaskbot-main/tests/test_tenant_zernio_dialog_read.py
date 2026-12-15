"""Synthetic Zernio shadow pages against the shared disposable PostgreSQL harness."""
from unittest.mock import patch
from uuid import uuid4

import pytest
from test_tenant_zernio_projection import ACCOUNT,A,B,CA,CB,consume,deliver,event,fixture,db
from test_tenant_support_inbox import database
from tenant_linear_policy import TenantLinearError
import tenant_zernio_dialog_read as reader
import tenant_zernio_inbox as inbox

OWNER={"tenant_id":A,"telegram_id":11,"role":"owner","active":True}
STAFF={"tenant_id":A,"telegram_id":12,"role":"employee","active":True}


@pytest.fixture
def shadow(db,monkeypatch):
    monkeypatch.setenv("TIKTOK_PILOT_ENABLED","1")
    monkeypatch.setenv("TIKTOK_STAFF_ENABLED","1")
    monkeypatch.setenv("TIKTOK_PILOT_TENANT_ID",A)
    monkeypatch.setenv("TIKTOK_PILOT_ACCOUNT_ID",CA)
    with db.cursor() as cur:
        epoch=fixture(cur)
        inbox.set_active(cur,A,CA,epoch,active=True)
        when="2026-12-05T12:10:00+00:00"
        for i in (1,2,3,4):
            value=event(seq=i,external=f"opaque-{i}",native=f"native-{i}",thread="one" if i<4 else "two")
            value["message"]["sentAt"]=when
            deliver(cur,epoch,value)
        consume(cur,epoch)
    with patch("tenant_scoped_access_store.read_access_profile",
               side_effect=lambda _cur,_tenant,actor,**kw: OWNER if actor==11 else STAFF):
        yield db,epoch


def test_ties_keyset_revisions_and_no_fabricated_state(shadow):
    db,epoch=shadow
    with db.cursor() as cur:
        page=reader.list_dialogs(cur,OWNER,CA,ACCOUNT,epoch,limit=1)
        assert [r["thread"] for r in page["dialogs"]]==["two"]
        assert [r["thread"] for r in reader.list_dialogs(cur,OWNER,CA,ACCOUNT,epoch,
            before=page["next_before"])["dialogs"]]==["one"]
        page=reader.history(cur,OWNER,CA,ACCOUNT,epoch,"one",limit=1)
        assert page["messages"][0]["message"]=="native-3"
        assert page["earlier_available"] and page["history_complete"] is False
        older=reader.history(cur,OWNER,CA,ACCOUNT,epoch,"one",before=page["next_before"])
        assert [r["message"] for r in older["messages"]]==["native-1","native-2"]
        tail=reader.history(cur,OWNER,CA,ACCOUNT,epoch,"one",after=older["next_after"])
        assert tail["messages"]==page["messages"]
        assert tail["read_only"] and not tail["can_reply"]
        assert not {"unseen","unread","read_through","outgoing_delivery","work"} & tail.keys()
        assert not {"delivery","status","new_incoming","sequence"} & tail["messages"][0].keys()
        assert "https://" not in repr(tail)


def test_revocation_reconnect_and_cross_route_do_not_return_rows(shadow):
    db,epoch=shadow
    with db.cursor() as cur:
        page=reader.history(cur,OWNER,CA,ACCOUNT,epoch,"one")
        with pytest.raises(TenantLinearError) as e:
            reader.history(cur,OWNER,CA,ACCOUNT,epoch,"two",after=page["next_after"])
        assert e.value.status==409
        for profile,source,account,inc in (({**OWNER,"tenant_id":B},CB,ACCOUNT,epoch),
             (OWNER,CA,"other",epoch),(OWNER,CA,ACCOUNT,str(uuid4()))):
            with pytest.raises(TenantLinearError) as e:
                reader.history(cur,profile,source,account,inc,"one")
            assert e.value.status==404
        with patch("tenant_scoped_access_store.read_access_profile",return_value={**OWNER,"active":False}):
            with pytest.raises(TenantLinearError):
                reader.history(cur,OWNER,CA,ACCOUNT,epoch,"one")
        inbox.set_active(cur,A,CA,epoch,active=False)
        with pytest.raises(TenantLinearError):
            reader.history(cur,OWNER,CA,ACCOUNT,epoch,"one")
        new=inbox.prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=epoch)
        inbox.set_active(cur,A,CA,new,active=True)
        with pytest.raises(TenantLinearError) as e:
            reader.history(cur,OWNER,CA,ACCOUNT,new,"one",expected_revision=page["journal_source_revision"])
        assert e.value.status==409
        assert len(reader.history(cur,OWNER,CA,ACCOUNT,new,"one")["messages"])==3


def test_staff_default_closed_and_exact_acl_for_detail(shadow):
    db,epoch=shadow
    with db.cursor() as cur, patch("tenant_tiktok_source.source_access",return_value=True):
        with pytest.raises(TenantLinearError):
            reader.list_dialogs(cur,STAFF,CA,ACCOUNT,epoch)
        with pytest.raises(TenantLinearError):
            reader.history(cur,STAFF,CA,ACCOUNT,epoch,"one")
        with pytest.raises(TenantLinearError):
            reader.history(cur,STAFF,CA,ACCOUNT,epoch,"two",authorize_thread=lambda *_args:False)
        page=reader.history(cur,STAFF,CA,ACCOUNT,epoch,"one",authorize_thread=lambda c,p,s,a,t,r:
            c is cur and p==STAFF and (s,a,t)==(CA,ACCOUNT,"one") and len(r)==64)
        assert len(page["messages"])==3


def test_contact_filter_requires_the_exact_current_incarnation(shadow):
    from hashlib import sha256
    db,epoch=shadow
    contact=str(uuid4())
    db.execute("INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name) VALUES(%s,%s,'Linked client')",(contact,A))
    for incarnation, thread in [(epoch, 'one'), (str(uuid4()), 'two')]:
        key=f"zernio:{incarnation}:{sha256(thread.encode()).hexdigest()}"
        db.execute("""INSERT INTO saas_crm_native_contact_conversations
            (tenant_id,provider,channel_id,conversation_id,contact_id)
            VALUES(%s,'tiktok',%s,%s,%s)""", (A,CA,key,contact))
    db.commit()
    with db.cursor() as cur:
        found=reader.list_dialogs(cur,OWNER,CA,ACCOUNT,epoch,contact_id=contact)
        assert [r['thread'] for r in found['dialogs']]==['one']
        assert not reader.list_dialogs(cur,OWNER,CA,ACCOUNT,epoch,contact_id=str(uuid4()))['dialogs']


def test_contact_can_continue_past_one_hundred_tiktok_dialogues(shadow):
    from hashlib import sha256
    db, epoch = shadow
    contact = str(uuid4())
    db.execute("INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name) VALUES(%s,%s,'Linked client')",(contact,A))
    for seq in range(10, 112):
        thread = f'linked-{seq}'
        value = event(seq=seq, external=f'ext-more-{seq}', native=f'msg-more-{seq}', thread=thread)
        value["message"]["sentAt"] = "2026-12-05T12:10:00+00:00"
        with db.cursor() as cur:
            deliver(cur,epoch,value)
        key=f"zernio:{epoch}:{sha256(thread.encode()).hexdigest()}"
        db.execute("""INSERT INTO saas_crm_native_contact_conversations
            (tenant_id,provider,channel_id,conversation_id,contact_id) VALUES(%s,'tiktok',%s,%s,%s)""", (A,CA,key,contact))
    with db.cursor() as cur:
        for _ in range(8):
            consume(cur,epoch)
        first = reader.list_dialogs(cur,OWNER,CA,ACCOUNT,epoch,contact_id=contact,limit=100)
        assert len(first['dialogs']) == 100
        assert first['next_before']
        last = reader.list_dialogs(cur,OWNER,CA,ACCOUNT,epoch,contact_id=contact,limit=100,before=first['next_before'])
        assert len(last['dialogs']) == 2 and not last['next_before']
        assert {r['thread'] for r in first['dialogs']+last['dialogs']} == {f'linked-{seq}' for seq in range(10,112)}



def test_company_status_cursor_never_loses_matches_beyond_nonmatching_page(monkeypatch):
    from types import SimpleNamespace

    source=SimpleNamespace()
    batch=[{'conversation_id':str(n)} for n in range(101)]
    seen=[]
    def classify(_cur,_profile,_receiver,threads):
        seen.append(threads)
        return {thread:'new' for thread in threads if thread=='100'}
    monkeypatch.setattr('tenant_zernio_company_priority.classify_authorized_threads',classify)
    rows,cursor=reader._bounded_status_page(None,OWNER,source,batch,100,10,'new')
    assert not rows and cursor==batch[99] and len(seen[0])==100
    rows,cursor=reader._bounded_status_page(None,OWNER,source,batch[100:],100,10,'new')
    assert rows==[batch[100]] and cursor is None
    monkeypatch.setattr('tenant_zernio_company_priority.classify_authorized_threads',
                        lambda _c,_p,_r,threads:{t:'old' for t in threads})
    rows,cursor=reader._bounded_status_page(None,OWNER,source,batch,100,10,'old')
    assert rows==batch[:10] and cursor==batch[9]
