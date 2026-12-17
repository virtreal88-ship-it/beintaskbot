"""Run against the disposable repository PostgreSQL fixture, never production."""
import json
from dataclasses import replace
from uuid import UUID

import pytest

from tenant_linear_policy import TenantLinearError
from tenant_scoped_access_schema import migrate_scoped_access_schema
from tenant_tiktok_source import policy_key, save_external_source_members
from tenant_zernio_direct_work import migrate as migrate_work, observe
from tenant_zernio_inbox import prepare_binding, set_active
from tenant_zernio_staff_access import principal, route_work
from tenant_zernio_webhook import Receiver
from test_tenant_support_inbox import database, db
from test_tenant_zernio_projection import A, B, CA, CB, ACCOUNT, consume, deliver, event, fixture


def _auth(actor, tenant=A, **untrusted):
    return {"tenant_id": tenant, "telegram_id": actor, **untrusted}


def _save_scopes(cur, mapping):
    values = {str(actor): {"access_scopes": {"dialogs": policy}} for actor, policy in mapping.items()}
    cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
        VALUES(%s::uuid,'members',%s::jsonb,11)
        ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,json.dumps(values)))


def _actor(cur, receiver, actor, **extras):
    return principal(cur, _auth(actor, **extras), CA, ACCOUNT, receiver.incarnation, receiver=receiver)


def _work(cur, subject, thread, action=None, **route):
    return route_work(cur, subject, thread, action=action,
                      expected_revision=route.get("revision", subject.revision(thread)),
                      expected_work_revision=route.get("work_revision", 2 if action == "close" else 1))


def _deny(call):
    with pytest.raises(TenantLinearError, match="dialog_unavailable") as error:
        call()
    assert error.value.status == 404


@pytest.fixture
def setup(db, monkeypatch):
    monkeypatch.setenv("TENANT_SCOPED_ACCESS_ENABLED", "1")
    monkeypatch.delenv("TIKTOK_PILOT_ENABLED", raising=False)
    sales, tech = (str(UUID(int=i)) for i in (12101, 12102))
    with db.cursor() as cur:
        migrate_scoped_access_schema(cur)
        epoch = fixture(cur)
        migrate_work(cur)
        set_active(cur, A, CA, epoch, active=True)
        cur.execute("UPDATE saas_zernio_tiktok_bindings SET activated_at=now()-interval '10 seconds'")
        for dep, name in [(sales, "Sales"), (tech, "Technical")]:
            cur.execute("INSERT INTO saas_tenant_departments(tenant_id,id,name) VALUES(%s::uuid,%s::uuid,%s)",(A,dep,name))
        for who, role, dep in [(31,"operator",sales),(32,"operator",sales),(33,"operator",tech),
                               (34,"admin",sales),(35,"operator",sales),(36,"operator",sales),(37,"operator",None)]:
            cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,department_id,permissions)
                VALUES(%s::uuid,%s,%s,%s::uuid,'[]'::jsonb)""",(A,who,role,dep))
        _save_scopes(cur, {31:{"view":"self","update":"self"},32:{"view":"department","update":"department"},
            33:{"view":"department","update":"department"},34:{"view":"all","update":"all"},
            36:{"view":"self","update":"none"},37:{"view":"department","update":"department"}})
        save_external_source_members(cur, A, 11, policy_key(CA), [31,32,33,34,35,36,37], 0)
        for seq, name in enumerate(("new","assigned","closed","historical"),1):
            assert deliver(cur,epoch,event(seq=seq,thread=name,native=f"native-{seq}",external=f"outside-{seq}"))=="accepted"
        assert len(consume(cur,epoch)) == 4
        receiver = Receiver("a"*64,b"b"*64,A,CA,epoch,ACCOUNT)
        for seq, name in enumerate(("new","assigned","closed"),1):
            assert observe(cur,receiver,name,f"native-{seq}")["state"]=="waiting"
        cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET state='accepted',operator_id=31,revision=2
            WHERE conversation_id='assigned'""")
        cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET state='closed',operator_id=31,
            ended_at=now(),revision=3 WHERE conversation_id='closed'""")
    db.commit()
    return db, receiver, tech


def test_scoped_queue_and_accepted_claim(setup):
    db, receiver, _ = setup
    with db.cursor() as cur:
        me, colleague, another, admin, read_only = [_actor(cur, receiver, i) for i in (31,32,33,34,36)]
        for subject in (me,colleague,another,admin,read_only):
            assert _work(cur,subject,"new")["state"]=="waiting"
            _deny(lambda:_work(cur,subject,"historical"))
        assert _work(cur, me, "new", "accept")["state"]=="waiting"
        _deny(lambda:_work(cur,read_only,"new","accept"))
        for thread in ("assigned","closed"):
            for subject in (me,colleague,admin):
                assert _work(cur,subject,thread)["operator_id"]==31
            for subject in (another,read_only):
                _deny(lambda:_work(cur,subject,thread))
            for subject in (colleague,admin):
                _deny(lambda:_work(cur,subject,thread,"close"))
        assert _work(cur,me,"assigned","close")["revision"]==2
        with pytest.raises(TenantLinearError, match="work_revision_changed") as stale:
            _work(cur,me,"assigned","close",work_revision=1)
        assert stale.value.status==409
        _deny(lambda:_work(cur,me,"closed","close"))
        _deny(lambda:_work(cur,me,"assigned","send"))
        _deny(lambda:_work(cur,me,"assigned","close",revision=me.revision("new")))


def test_same_account_source_tenant_and_generation(setup):
    db, receiver, _ = setup
    with db.cursor() as cur:
        for user, source, account, epoch in (
            (_auth(22,B),CA,ACCOUNT,receiver.incarnation),
            (_auth(31),CB,ACCOUNT,receiver.incarnation),
            (_auth(31),CA,"wrong-account",receiver.incarnation),
            (_auth(31),CA,ACCOUNT,A),
            (_auth(True),CA,ACCOUNT,receiver.incarnation),
        ):
            _deny(lambda:principal(cur,user,source,account,epoch,receiver=receiver))
        next_epoch=prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=receiver.incarnation)
        set_active(cur,A,CA,next_epoch,active=True)
        _deny(lambda:_actor(cur,receiver,31))
        next_subject=_actor(cur,replace(receiver,incarnation=next_epoch),31)
        _deny(lambda:_work(cur,next_subject,"assigned"))
        _deny(lambda:_work(cur,next_subject,"new","accept"))


def test_owner_compatibility_no_grants_from_session_and_revocation(setup):
    db, receiver, tech = setup
    with db.cursor() as cur:
        owner=_actor(cur,receiver,11,role="operator")
        assert owner.owner and _work(cur,owner,"historical") is None
        assert _work(cur,owner,"assigned")["state"]=="accepted"
        _deny(lambda:_work(cur,owner,"assigned","close"))
        _deny(lambda:_actor(cur,receiver,35,role="owner",permissions=["dialogs"]))
        _deny(lambda:_actor(cur,receiver,37))
        cur.execute("UPDATE saas_tenant_members SET department_id=%s::uuid WHERE tenant_id=%s::uuid AND telegram_id=31",(tech,A))
        _deny(lambda:_work(cur,_actor(cur,receiver,32),"assigned"))
        assert _work(cur,_actor(cur,receiver,33),"assigned")["state"]=="accepted"
        keep=[32,33,34,35,36,37]
        save_external_source_members(cur, A, 11, policy_key(CA), keep, 1)
        _deny(lambda:_actor(cur,receiver,31))
        _deny(lambda:_work(cur,_actor(cur,receiver,33),"assigned"))
        cur.execute("UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid AND telegram_id=34",(A,))
        _deny(lambda:_actor(cur,receiver,34))


def test_replaced_claim_and_permission_revocation(setup):
    db, receiver, _ = setup
    with db.cursor() as cur:
        cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET operator_id=36,revision=3
            WHERE conversation_id='assigned'""")
        prior, current = [_actor(cur, receiver, actor) for actor in (31, 36)]
        _deny(lambda:_work(cur,prior,"assigned"))
        _deny(lambda:_work(cur,prior,"assigned","close",work_revision=3))
        assert _work(cur,current,"assigned")["operator_id"]==36
        _deny(lambda:_work(cur,current,"assigned","close",work_revision=3))
        _save_scopes(cur,{36:{"view":"self","update":"self"}})
        assert _work(cur,_actor(cur,receiver,36),"assigned","close",work_revision=3)["revision"]==3
        _save_scopes(cur,{36:{"view":"none","update":"all"}})
        _deny(lambda:_actor(cur,receiver,36))


def test_exact_prepage_visibility_and_detail_witness(setup):
    from tenant_zernio_dialog_read import staff_history, staff_list_dialogs

    db, receiver, _ = setup
    with db.cursor() as cur:
        # Give a restricted viewer a long hidden prefix. Even a one-row page
        # must contain that viewer's real first item, not an empty page/ cursor.
        for n in range(10,14):
            thread=f"hidden-{n}"
            assert deliver(cur,receiver.incarnation,event(seq=n,thread=thread,native=f"m{n}",external=f"x{n}"))=="accepted"
            assert len(consume(cur,receiver.incarnation))==1
            assert observe(cur,receiver,thread,f"m{n}")
            cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET state='accepted',operator_id=33,revision=2
                        WHERE conversation_id=%s""",(thread,))
        restricted=_auth(36)
        page=staff_list_dialogs(cur,restricted,receiver,limit=1)
        assert [r["thread"] for r in page["dialogs"]]==["new"]
        assert page["next_before"] is None
        assert page["dialogs"][0]["preview"]=="Synthetic message"
        detail=staff_history(cur,restricted,receiver,"new",
                             expected_revision=page["dialogs"][0]["journal_source_revision"])
        assert [r["message"] for r in detail["messages"]]==["native-1"]
        assert detail["work_state"]=="waiting" and not detail["work_actions"] and detail["can_reply"] is False
        _deny(lambda:staff_history(cur,restricted,receiver,"new"))
        _deny(lambda:staff_history(cur,restricted,receiver,"historical",
                                  expected_revision=_actor(cur,receiver,36).revision("historical")))
        _deny(lambda:staff_history(cur,restricted,receiver,"hidden-13",
                                  expected_revision=_actor(cur,receiver,36).revision("hidden-13")))
        admin_new=staff_list_dialogs(cur,_auth(34),receiver,queue="new",limit=1)
        assert [r["thread"] for r in admin_new["dialogs"]]==["new"]
        assert admin_new["next_before"] is None
        assert [r["thread"] for r in staff_list_dialogs(cur,restricted,receiver,queue="new")["dialogs"]]==["new"]
        admin_page=staff_list_dialogs(cur,_auth(34),receiver,limit=1)
        assert admin_page["next_before"]
        assert staff_list_dialogs(cur,_auth(34),receiver,limit=1,before=admin_page["next_before"])["dialogs"]
        with pytest.raises(TenantLinearError,match="external_route_changed"):
            staff_list_dialogs(cur,restricted,receiver,limit=1,before=admin_page["next_before"])
        # New denial must hold even with a previously authorized cursor.
        save_external_source_members(cur,A,11,policy_key(CA),[31,32,33,34,35,37],1)
        _deny(lambda:staff_history(cur,restricted,receiver,"new",
                                   expected_revision=detail["journal_source_revision"]))


def test_reconnect_messages_and_colliding_event_ids_never_become_visible(setup):
    from tenant_zernio_dialog_read import history, staff_history, staff_list_dialogs

    db, receiver, _ = setup
    epoch = receiver.incarnation
    with db.cursor() as cur:
        old = event(seq=40,thread="new",native="pre-reconnect",external="old-ext")
        old["message"]["text"]="OLD EPOCH SECRET"
        assert deliver(cur,epoch,old)=="accepted"
        assert len(consume(cur,epoch))==1

        epoch2=prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=epoch)
        set_active(cur,A,CA,epoch2,active=True)
        cur.execute("UPDATE saas_zernio_tiktok_bindings SET activated_at=now()-interval '10 seconds'")
        receiver2=replace(receiver,incarnation=epoch2)
        # A reused signed ID is not first-epoch proof even when a spoofed
        # transition timestamp would independently put both observations in-window.
        assert deliver(cur,epoch2,old)=="accepted"
        [replayed]=consume(cur,epoch2)
        assert not replayed.inserted
        for num in range(41,45):
            fresh=event(seq=num,thread="new",native=f"fresh-{num}",external=f"new-ext-{num}")
            fresh["metadata"]={"quotedMessageId":"pre-reconnect"}
            fresh["message"]["text"]=f"CURRENT {num}"
            assert deliver(cur,epoch2,fresh)=="accepted"
            [project]=consume(cur,epoch2)
            assert project.inserted
            assert observe(cur,receiver2,"new",f"fresh-{num}")
        cur.execute("""UPDATE saas_zernio_tiktok_inbox SET state='dead'
            WHERE incarnation=%s::uuid AND event_id='e44'""",(epoch2,))
        cur.execute("""UPDATE saas_zernio_tiktok_inbox SET live_arrival=false
            WHERE incarnation=%s::uuid AND event_id='e43'""",(epoch2,))
        cur.execute("""UPDATE saas_zernio_tiktok_conversations SET last_message_at=now()+interval '3 hours'
            WHERE conversation_id='new'""")
        listing=staff_list_dialogs(cur,_auth(31),receiver2)
        assert len(listing["dialogs"])==1
        only=listing["dialogs"][0]
        assert only["preview"] in ("CURRENT 41","CURRENT 42")
        rev=only["journal_source_revision"]
        newest=staff_history(cur,_auth(31),receiver2,"new",expected_revision=rev,limit=1)
        assert newest["earlier_available"] and newest["next_before"]
        older=staff_history(cur,_auth(31),receiver2,"new",expected_revision=rev,
                           before=newest["next_before"],limit=1)
        assert {part["messages"][0]["message"] for part in (older,newest)}=={"fresh-41","fresh-42"}
        assert all(part["messages"][0]["quoted_id"] is None for part in (older,newest))
        tail=staff_history(cur,_auth(31),receiver2,"new",expected_revision=rev,after=older["next_after"])
        assert tail["messages"]==newest["messages"] and not tail["more_after"]
        _deny(lambda:staff_history(cur,_auth(31),receiver2,"new",
                                   expected_revision=_actor(cur,receiver2,31).revision("assigned")))
        owner=history(cur,_auth(11),CA,ACCOUNT,epoch2,"new",fresh_scope=receiver2)
        assert "pre-reconnect" in {r["message"] for r in owner["messages"]}


def test_staff_http_factory_is_opt_in_and_never_mutates(setup):
    import asyncio

    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer

    from tenant_zernio_dialog_api import staff_worker_route, STAFF_ENABLED, STAFF_ENDPOINT
    from test_tenant_zernio_direct_actions import config, ORIGIN

    db, receiver, _ = setup
    env=config(receiver.incarnation)
    state={"profile":_auth(31)}
    def auth(_request,*,owner_only):
        assert owner_only is False
        return state.get("profile")

    async def scenario():
        assert staff_worker_route(member=auth,canonical_origin=ORIGIN,env=env) is None
        assert staff_worker_route(member=auth,canonical_origin=ORIGIN,env={
            **env,STAFF_ENABLED:"1","ZERNIO_TIKTOK_DIRECT_WORK_ENABLED":"0"}) is None
        app=web.Application()
        app.router.add_route(*staff_worker_route(member=auth,canonical_origin=ORIGIN,
                                                 env={**env,STAFF_ENABLED:"1"},connection=lambda:db))
        props={"expected_tenant_id":A,"expected_user_id":"31","channel_id":CA}
        async with TestClient(TestServer(app)) as client:
            assert (await client.post(STAFF_ENDPOINT)).status==405
            assert (await client.get(STAFF_ENDPOINT,params=props,headers={"Sec-Fetch-Site":"cross-site"})).status==403
            listed=await client.get(STAFF_ENDPOINT,params=props)
            assert listed.status==200
            assert listed.headers["Cache-Control"]=="private, no-store"
            threads=(await listed.json())["dialogs"]
            exact=next(r["journal_source_revision"] for r in threads if r["thread"]=="new")
            detail=await client.get(STAFF_ENDPOINT,params={**props,"thread":"new","expected_revision":exact})
            assert detail.status==200 and (await detail.json())["work_actions"]==[]
            assert (await client.get(STAFF_ENDPOINT,params={**props,"thread":"new"})).status==404
            assert (await client.get(STAFF_ENDPOINT,params={**props,"channel_id":CB})).status==404
            state["profile"]=_auth(35,role="owner",permissions=["dialogs"])
            assert (await client.get(STAFF_ENDPOINT,params={**props,"expected_user_id":"35"})).status==404
            state["profile"]=_auth(22,tenant=B)
            assert (await client.get(STAFF_ENDPOINT,params=props)).status==404
            state["profile"]=None
            assert (await client.get(STAFF_ENDPOINT,params=props)).status==404

    asyncio.run(scenario())


def test_staff_capability_rechecks_current_source_roster_and_never_grants_actions(setup):
    from tenant_zernio_dialog_api import STAFF_ENABLED
    from tenant_zernio_trial_capability import configured_capability, configured_staff_capability, staff_candidate
    from test_tenant_zernio_direct_actions import config

    db, receiver, _ = setup
    env=config(receiver.incarnation)
    member={**_auth(31), "role":"operator", "active":True}
    assert staff_candidate(member,env) is None
    env[STAFF_ENABLED]="1"
    expose=lambda who:configured_staff_capability(who,env=env,connection=lambda:db)
    assert expose(member)=={"source_id":CA,"dialogs":True,"comments":False,"staff_read":True}
    assert configured_capability(member,env=env,connection=lambda:db) is None
    assert expose({**member,"active":False}) is None
    assert expose({**member,"tenant_id":B}) is None
    assert expose({**member,"telegram_id":35}) is None
    assert expose({**member,"telegram_id":11,"role":"owner"}) is None
    with db.cursor() as cur:
        save_external_source_members(cur,A,11,policy_key(CA),[32,33,34,35,36,37],1)
    db.commit()
    assert expose(member) is None
    with db.cursor() as cur:
        save_external_source_members(cur,A,11,policy_key(CA),[31,32],2)
        set_active(cur,A,CA,receiver.incarnation,active=False)
    db.commit()
    assert expose(member) is None


def test_staff_claim_close_current_revision_and_revoke(setup):
    from tenant_zernio_dialog_read import staff_history
    from tenant_zernio_staff_access import apply_work

    db, receiver, _ = setup
    with db.cursor() as cur:
        staff = _actor(cur, receiver, 31)
        readonly = _actor(cur, receiver, 36)
        colleague = _actor(cur, receiver, 34)
        thread = "new"
        revision = staff.revision(thread)

        def act(actor, action, rev, source_revision=revision):
            return apply_work(cur, actor, thread, expected_revision=source_revision,
                              action=action, expected_work_revision=rev)

        def read(actor, *, show_actions=True):
            return staff_history(cur, _auth(actor), receiver, thread,
                                 expected_revision=revision, offer_work=show_actions)

        assert read(31, show_actions=False)["work_actions"] == []
        assert read(31)["work_actions"] == ["accept"]
        assert read(36)["work_actions"] == []
        _deny(lambda: act(readonly, "accept", 1))
        _deny(lambda: act(staff, "accept", 1, staff.revision("assigned")))
        assert act(staff, "accept", 1) == {
            "work": {"state": "accepted", "revision": 2},
            "work_state": "accepted", "work_actions": ["close"],
        }
        # A different eligible employee can see the claimed chat but cannot take it or close it.
        assert read(34)["work_actions"] == []
        _deny(lambda: act(colleague, "accept", 1))
        _deny(lambda: act(colleague, "close", 2))
        with pytest.raises(TenantLinearError, match="work_revision_changed") as stale:
            act(staff, "close", 1)
        assert stale.value.status == 409
        assert act(staff, "close", 2)["work"] == {"state": "closed", "revision": 3}
        _deny(lambda: act(staff, "start", 3))
        save_external_source_members(cur, A, 11, policy_key(CA), [32,33,34,35,36,37], 1)
        _deny(lambda: read(31))
        _deny(lambda: _actor(cur, receiver, 31))


def test_new_company_badge_projects_authorized_current_routes_only(setup, monkeypatch):
    from tenant_scoped_access_store import read_access_profile
    from tenant_zernio_company import scoped_route
    from tenant_zernio_company_priority import enrich_authorized_result
    from tenant_zernio_dialog_read import staff_history, staff_list_dialogs
    from tenant_dialog_company_identity import route_subject
    from tenant_dialog_company_set import migrate as migrate_company_set

    db, receiver, _ = setup
    young, old, native, archived = (str(UUID(int=i)) for i in (12501, 12502, 12503, 12504))
    monkeypatch.setattr('tenant_zernio_company_priority.dialogue_chooser_enabled', lambda _: False)
    with db.cursor() as cur:
        migrate_company_set(cur)
        cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
            VALUES(%s::uuid,'new_company_priority','{"enabled":true,"days":30,"queues":[]}'::jsonb,11)""", (A,))
        cur.execute("""INSERT INTO saas_crm_native_companies(tenant_id,id,name,work_started_on)
            VALUES (%s::uuid,%s::uuid,'PRIVATE NEW COMPANY',(now() AT TIME ZONE 'UTC')::date-1),
                   (%s::uuid,%s::uuid,'PRIVATE OLD COMPANY',(now() AT TIME ZONE 'UTC')::date-45)""",
            (A, young, A, old))
        cur.execute("""INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,company_id)
            VALUES (%s::uuid,%s::uuid,'Contact',%s::uuid),
                   (%s::uuid,%s::uuid,'Archived contact',%s::uuid)""", (A, native, young, A, archived, young))
        cur.execute("UPDATE saas_crm_native_contacts SET archived_at=now() WHERE tenant_id=%s AND id=%s",(A,archived))
        def contact_edge(scope, thread, contact=native):
            _, _, channel, ident = scoped_route(scope, thread)
            cur.execute("""INSERT INTO saas_crm_native_contact_conversations
                (tenant_id,provider,channel_id,conversation_id,contact_id)
                VALUES (%s::uuid,'tiktok',%s::uuid,%s,%s::uuid)""", (A, channel, ident, contact))

        contact_edge(receiver, "assigned")
        contact_edge(receiver, "closed", archived)
        contact_edge(replace(receiver,incarnation=B), "new")
        profile = read_access_profile(cur,A,31)
        page = staff_list_dialogs(cur,profile,receiver)
        enrich_authorized_result(cur,profile,receiver,page,detail=False)
        rows = {r['thread']: r for r in page['dialogs']}
        assert set(rows) == {"new", "assigned", "closed"}
        assert 'new_companies' not in rows['new']
        assert 'new_companies' not in rows['closed']
        badge, = rows['assigned']['new_companies']
        assert badge['name'] == '' and badge['id'] == 'new-company-status'
        assert 'PRIVATE NEW COMPANY' not in json.dumps(page, default=str)
        filtered=staff_list_dialogs(cur,profile,receiver,company_age='new')
        assert [row['thread'] for row in filtered['dialogs']]==['assigned']
        assert staff_list_dialogs(cur,profile,receiver,queue='new',company_age='new')['dialogs']==[]
        assert not staff_list_dialogs(cur,profile,receiver,company_age='old')['dialogs']
        old_cursor=staff_list_dialogs(cur,profile,receiver,limit=1)['next_before']
        with pytest.raises(TenantLinearError) as changed:
            staff_list_dialogs(cur,profile,receiver,company_age='new',before=old_cursor)
        assert changed.value.status==409
        detail = staff_history(cur,profile,receiver,'assigned',
                               expected_revision=rows['assigned']['journal_source_revision'])
        enrich_authorized_result(cur,profile,receiver,detail,detail=True)
        assert detail['new_companies'] == [badge]
        # An explicitly selected old company beats the linked contact's newer company.
        route = route_subject(scoped_route(receiver,'assigned'))
        cur.execute("""INSERT INTO saas_dialog_company_memberships
            (tenant_id,subject,company_id,origin,linked,revision,updated_by)
            VALUES (%s::uuid,%s,%s::uuid,%s,true,gen_random_uuid(),11)""", (A,route,old,route))
        cur.execute("""INSERT INTO saas_dialog_company_active(tenant_id,subject,company_id,selected_at)
            VALUES (%s::uuid,%s,%s::uuid,now())""",(A,route,old))
        current = staff_list_dialogs(cur,profile,receiver)
        enrich_authorized_result(cur,profile,receiver,current,detail=False)
        assert all('new_companies' not in row for row in current['dialogs'])
        assert not staff_list_dialogs(cur,profile,receiver,company_age='new')['dialogs']
        assert [row['thread'] for row in staff_list_dialogs(cur,profile,receiver,company_age='old')['dialogs']]==['assigned']


def test_unread_filter_keeps_same_staff_permissions_and_binds_cursor(setup):
    from tenant_zernio_dialog_read import list_dialogs, staff_list_dialogs
    from tenant_zernio_unread import provision
    db, receiver, _=setup
    with db.cursor() as cur:
        provision(cur)
        cur.execute("""INSERT INTO saas_zernio_tiktok_dialog_reads
          (tenant_id,source_id,account_id,incarnation,conversation_id,actor,observed_at,message_id)
          VALUES(%s,%s,%s,%s,'assigned',31,now()+interval '1 hour','future-test')""",
            (A,CA,ACCOUNT,receiver.incarnation))
        p1=staff_list_dialogs(cur,_auth(31),receiver,limit=1,unread_only=True)
        assert p1['next_before'] is not None
        p2=staff_list_dialogs(cur,_auth(31),receiver,limit=1,before=p1['next_before'],unread_only=True)
        assert {r['thread'] for r in p1['dialogs']+p2['dialogs']}=={'new','closed'}
        assert all(r['unread_count']==1 for r in p1['dialogs']+p2['dialogs'])
        with pytest.raises(TenantLinearError,match='external_route_changed'):
            staff_list_dialogs(cur,_auth(31),receiver,limit=1,before=p1['next_before'])
        assert {r['thread'] for r in staff_list_dialogs(cur,_auth(32),receiver,unread_only=True)['dialogs']}=={'new','assigned','closed'}
        owner=list_dialogs(cur,_auth(11),CA,ACCOUNT,receiver.incarnation,fresh_scope=receiver,unread_only=True)
        assert 'assigned' in {r['thread'] for r in owner['dialogs']}
