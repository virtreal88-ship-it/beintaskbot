"""Owner roster API on disposable SQL and synthetic loopback sessions only."""
import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from tenant_tiktok_source import policy_key
from tenant_zernio_inbox import prepare_binding, set_active
from tenant_zernio_roster_api import ENABLED, ENDPOINT, worker_routes
from tenant_zernio_trial_capability import configured_staff_capability
from test_tenant_support_inbox import database, db
from test_tenant_zernio_direct_actions import ORIGIN, config
from test_tenant_zernio_staff_access import setup
from test_tenant_zernio_projection import A, B, CA, CB, ACCOUNT


def test_owner_only_roster_update_revisions_audit_and_revocation(setup):
    db,receiver,_=setup
    env={**config(receiver.incarnation),ENABLED:"1"}
    state={"tenant_id":A,"telegram_id":11,"role":"owner","active":True}

    def member(_req,*,owner_only):
        assert owner_only is True
        return state.copy()

    base={"expected_tenant_id":A,"expected_user_id":"11","source_id":CA}
    headers={"Origin":ORIGIN}
    profile={"tenant_id":A,"telegram_id":31,"role":"operator","active":True}

    def staff_access():
        return configured_staff_capability(profile,env={**env,"ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1"},
                                           connection=lambda:db)

    def audit():
        return db.query("""SELECT entity_id,payload FROM saas_tenant_audit_events
            WHERE tenant_id=%s::uuid AND action='dialog_source_members_updated'""",(A,))

    unrelated=[("instagram_dialog_source_"+CA,{"employee_ids":[31],"revision":3,"assigned_direct_replies":True}),
               (policy_key(CB),{"employee_ids":[31],"revision":4})]
    for key,value in unrelated:
        db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
            VALUES(%s::uuid,%s,%s::jsonb,11)""",(A,key,json.dumps(value)))
    db.commit()

    async def scenario():
        assert worker_routes(member=member,canonical_origin=ORIGIN,env=config(receiver.incarnation))==()
        assert worker_routes(member=member,canonical_origin=ORIGIN,env={
            **env,"ZERNIO_TIKTOK_DIRECT_WORK_ENABLED":"0"})==()
        app=web.Application()
        for route in worker_routes(member=member,canonical_origin=ORIGIN,env=env,connection=lambda:db):
            app.router.add_route(*route)
        async with TestClient(TestServer(app)) as client:
            read=await client.get(ENDPOINT,params=base)
            assert read.status==200 and read.headers["Cache-Control"]=="private, no-store"
            source=(await read.json())["source"]
            assert (source["revision"],source["employee_ids"])==(1,[31,32,33,34,35,36,37])
            assert len(source["binding_revision"])==64
            assert receiver.account_id not in repr(source) and receiver.incarnation not in repr(source)
            assert await (await client.get(ENDPOINT,params=base)).json()=={"source":source}
            assert not audit()
            assert staff_access()["staff_read"] is True
            cmd={**base,"expected_revision":1,"expected_binding_revision":source["binding_revision"],
                 "employee_ids":[32,33,34,36]}
            assert (await client.post(ENDPOINT,json=cmd)).status==403
            assert (await client.post(ENDPOINT,json=cmd,headers={"Origin":"https://other.invalid"})).status==403
            assert (await client.get(ENDPOINT,params=base,headers={"Sec-Fetch-Site":"cross-site"})).status==403
            assert (await client.get(ENDPOINT,params=[*base.items(),("source_id",CB)])).status==400
            assert (await client.post(ENDPOINT,json={**cmd,"whatever":True},headers=headers)).status==400
            assert (await client.post(ENDPOINT,json={**cmd,"expected_revision":True},headers=headers)).status==400
            assert (await client.post(ENDPOINT,json={**cmd,"employee_ids":[31,31]},headers=headers)).status==400
            assert (await client.post(ENDPOINT,json={**cmd,"employee_ids":[9]*201},headers=headers)).status==400
            assert (await client.post(ENDPOINT,json={**cmd,"source_id":CB},headers=headers)).status==404
            assert (await client.post(ENDPOINT,json={**cmd,"expected_binding_revision":"f"*64},headers=headers)).status==409
            for refused in (11,22,35,37):
                result=await client.post(ENDPOINT,json={**cmd,"employee_ids":[refused]},headers=headers)
                assert result.status==403 and (await result.json())["error"]=="employee_unavailable"
            state.update(telegram_id=34,role="owner")
            assert (await client.get(ENDPOINT,params={**base,"expected_user_id":"34"})).status==404
            assert (await client.post(ENDPOINT,json={**cmd,"expected_user_id":"34"},headers=headers)).status==404
            state.update(telegram_id=11,role="owner",tenant_id=B)
            assert (await client.get(ENDPOINT,params={**base,"expected_tenant_id":B})).status==404
            state.update(tenant_id=A)
            assert not audit()

            updated=await client.post(ENDPOINT,json=cmd,headers=headers)
            assert updated.status==200
            data=(await updated.json())["source"]
            assert data["employee_ids"]==cmd["employee_ids"] and data["revision"]==2
            assert data["binding_revision"]==source["binding_revision"]
            assert staff_access() is None
            assert len(audit())==1
            assert audit()[0]["entity_id"]==CA and audit()[0]["payload"]["revision"]==2
            stale=await client.post(ENDPOINT,json=cmd,headers=headers)
            assert stale.status==409 and (await stale.json())["error"]=="roster_revision_changed"
            same=await client.post(ENDPOINT,json={**cmd,"expected_revision":2},headers=headers)
            assert same.status==200 and (await same.json())["source"]==data
            assert len(audit())==1
            for key,expected in unrelated:
                rows=db.query("""SELECT value FROM saas_tenant_workflow_policies
                    WHERE tenant_id=%s::uuid AND policy_key=%s""",(A,key))
                assert rows==[{"value":expected}]

    asyncio.run(scenario())


def test_read_preserves_absent_roster_and_reconnection_blocks_stale_update(setup):
    db,receiver,_=setup
    db.execute("DELETE FROM saas_tenant_workflow_policies WHERE tenant_id=%s::uuid AND policy_key=%s",
               (A,policy_key(CA)))
    db.commit()
    def member(_req,*,owner_only):
        assert owner_only
        return {"tenant_id":A,"telegram_id":11,"role":"owner","active":True}
    base={"expected_tenant_id":A,"expected_user_id":"11","source_id":CA}
    opts=dict(member=member,canonical_origin=ORIGIN,connection=lambda:db)

    def app(epoch):
        current=web.Application()
        env={**config(epoch),ENABLED:"1"}
        for route in worker_routes(env=env,**opts):
            current.router.add_route(*route)
        return current

    async def scenario():
        async with TestClient(TestServer(app(receiver.incarnation))) as old:
            initial=await old.get(ENDPOINT,params=base)
            assert initial.status==200
            source=(await initial.json())["source"]
            assert (source["revision"],source["employee_ids"])==(0,[])
            assert not db.query("SELECT 1 FROM saas_tenant_workflow_policies WHERE tenant_id=%s::uuid AND policy_key=%s",
                                (A,policy_key(CA)))
            with db.cursor() as cur:
                rotated=prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=receiver.incarnation)
                set_active(cur,A,CA,rotated,active=True)
            db.commit()
            assert (await old.get(ENDPOINT,params=base)).status==404
            cmd={**base,"employee_ids":[31],"expected_revision":0,"expected_binding_revision":source["binding_revision"]}
            assert (await old.post(ENDPOINT,json=cmd,headers={"Origin":ORIGIN})).status==404
            async with TestClient(TestServer(app(rotated))) as new:
                stale=await new.post(ENDPOINT,json=cmd,headers={"Origin":ORIGIN})
                assert stale.status==409 and (await stale.json())["error"]=="external_route_changed"
                current=(await (await new.get(ENDPOINT,params=base)).json())["source"]
                assert current["revision"]==0 and current["binding_revision"]!=source["binding_revision"]
                ok=await new.post(ENDPOINT,json={**cmd,"expected_binding_revision":current["binding_revision"]},
                                  headers={"Origin":ORIGIN})
                assert ok.status==200 and (await ok.json())["source"]["employee_ids"]==[31]

    asyncio.run(scenario())


def test_roster_capability_requires_real_exact_active_owner(setup,monkeypatch):
    from tenant_zernio_roster_api import configured_capability

    db,receiver,_=setup
    env={**config(receiver.incarnation),ENABLED:"1"}
    owner={"tenant_id":A,"telegram_id":11,"role":"owner","active":True}
    def show(profile,settings=env):
        return configured_capability(profile,env=settings,connection=lambda:db)
    assert show(owner)=={"source_id":CA}
    assert show(owner,{**env,ENABLED:"0"}) is None
    assert show({**owner,"telegram_id":34}) is None
    assert show({**owner,"role":"admin"}) is None
    assert show({**owner,"tenant_id":B}) is None
    assert show({**owner,"active":False}) is None
    with monkeypatch.context() as flags:
        flags.setenv("TENANT_SCOPED_ACCESS_ENABLED","0")
        assert show(owner) is None
    with db.cursor() as cur:
        set_active(cur,A,CA,receiver.incarnation,active=False)
    db.commit()
    assert show(owner) is None
