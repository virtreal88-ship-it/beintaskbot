"""Zernio company picker delegates to CRM only after exact live scope proof."""
import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from tenant_zernio_company import ENDPOINT, FLAG, checker, scoped_route, worker_routes
from tenant_zernio_staff_access import apply_work
from tenant_zernio_webhook import configured_receiver
from test_tenant_zernio_direct_actions import ORIGIN, config
from test_tenant_zernio_staff_access import _actor, _auth, db, database, setup


def test_company_route_is_incarnation_bound_and_write_requires_claim(setup,monkeypatch):
    database, scope, _=setup
    env={**config(scope.incarnation),"ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1",
         "ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1",FLAG:"1"}
    scope=configured_receiver(env)
    thread="new"
    exact=scoped_route(scope,thread)
    assert scoped_route(replace(scope,incarnation=str(uuid4())),thread)!=exact
    proof=checker(scope,thread,env)
    with database.cursor() as cur:
        actor=_actor(cur,scope,31)
        assert proof(cur,_auth(31),exact,write=False)
        assert not proof(cur,_auth(31),exact,write=True)
        assert not proof(cur,_auth(31),("tiktok",0,scope.source_id,thread),write=False)
        apply_work(cur,actor,thread,expected_revision=actor.revision(thread),action="accept",expected_work_revision=1)
        assert proof(cur,_auth(31),exact,write=True)
        assert not proof(cur,_auth(32),exact,write=True)
        assert not proof(cur,_auth(35),exact,write=True)
    database.commit()

    calls=[]
    def crm(profile,*,zernio_access,**values):
        route=tuple(values[k] for k in ("provider","lead_id","channel_id","conversation_id"))
        with database.cursor() as cur:
            assert zernio_access(cur,profile,route,write="action" in values)
        calls.append(values)
        return {"company_set":{"companies":[],"can_manage":True}}
    monkeypatch.setattr("tenant_dialog_company_set.endpoint",crm)
    async def exercise():
        app=web.Application()
        member=lambda *_args,**_kwargs:_auth(31)
        assert not worker_routes(member=member,canonical_origin=ORIGIN,env={**env,FLAG:"0"})
        for api in worker_routes(member=member,canonical_origin=ORIGIN,env=env):
            app.router.add_route(*api)
        params={"expected_tenant_id":scope.tenant_id,"expected_user_id":"31","provider":"tiktok","lead_id":"0",
                "channel_id":scope.source_id,"conversation_id":thread,"company_set":"1"}
        async with TestClient(TestServer(app)) as client:
            assert (await client.get(ENDPOINT,params=params)).status==200
            write={**params,"company_set":True,"action":"add_crm_company","company_id":str(uuid4())}
            assert (await client.post(ENDPOINT,json=write)).status==403
            assert (await client.post(ENDPOINT,json={**write,"channel_id":str(uuid4())},headers={"Origin":ORIGIN})).status==404
            assert (await client.post(ENDPOINT,json=write,headers={"Origin":ORIGIN})).status==200
            assert len(calls)==2 and all(c["conversation_id"]==exact[3] for c in calls)
    asyncio.run(exercise())


def test_company_selection_reuses_native_catalogue_and_never_legacy_ids(setup,monkeypatch):
    import tenant_dialog_company_binding as binding
    from tenant_beinsystems_operator import OperatorError
    from tenant_crm_native_schema import migrate_native_contacts
    from tenant_dialog_company_set import endpoint, migrate
    database, scope, _=setup
    env={**config(scope.incarnation),"ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1",
         "ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1",FLAG:"1"}
    scope=configured_receiver(env)
    monkeypatch.setenv("BEINSYSTEMS_OPERATOR_TENANT_ID",scope.tenant_id)
    monkeypatch.setenv("BEINSYSTEMS_DIALOG_OPERATOR_CHOOSER_ENABLED","0")
    monkeypatch.setattr(binding,"_connect",lambda:database)
    company=str(uuid4())
    with database.cursor() as cur:
        migrate_native_contacts(cur);migrate(cur)
        cur.execute("""INSERT INTO saas_crm_native_companies
           (id,tenant_id,name,access_responsible_id) VALUES(%s::uuid,%s::uuid,'Synthetic company',31)""",
           (company,scope.tenant_id))
        cur.execute("""UPDATE saas_tenant_workflow_policies SET value=jsonb_set(value,
            '{31,access_scopes,companies}','{"view":"self","update":"self"}',true)
            WHERE tenant_id=%s::uuid AND policy_key='members'""",(scope.tenant_id,))
        staff=_actor(cur,scope,31)
        apply_work(cur,staff,"new",expected_revision=staff.revision("new"),action="accept",expected_work_revision=1)
    database.commit()
    fields=("provider","lead_id","channel_id","conversation_id")
    current=dict(zip(fields,scoped_route(scope,"new")))
    verify=checker(scope,"new",env)
    listed=endpoint(_auth(31),**current,zernio_access=verify)
    assert listed["company_set"]["can_manage"] is True
    result=endpoint(_auth(31),**current,zernio_access=verify,action="add_crm_company",company_id=company)
    assert result["company_set"]["active_company_id"]==company
    assert [c["name"] for c in result["company_set"]["companies"]]==["Synthetic company"]
    with pytest.raises(OperatorError):
        endpoint(_auth(31),**{**current,"conversation_id":"new"},zernio_access=verify)
    with pytest.raises(OperatorError):
        endpoint(_auth(32),**current,zernio_access=verify,action="select_company",company_id=company)
