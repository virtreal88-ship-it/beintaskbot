"""Zernio task origin checks use synthetic signed inbound and staff roster fixtures."""
import asyncio
import json
import logging
from uuid import uuid4

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from tenant_linear_policy import TenantLinearError
from tenant_native_task_context import normalize_origin
from tenant_zernio_staff_access import apply_work
from tenant_zernio_task_origin import authorize, inherit_company, matches, reserved_source
from test_tenant_zernio_direct_actions import ORIGIN, config
from test_tenant_zernio_staff_access import _actor, _auth, db, database, setup


def test_exact_generation_and_live_work_claim(setup):
    database, scope, _ = setup
    env = {**config(scope.incarnation), 'ZERNIO_TIKTOK_STAFF_READ_ENABLED':'1',
           'ZERNIO_TIKTOK_STAFF_WORK_ENABLED':'1'}
    with database.cursor() as cur:
        actor = _actor(cur,scope,31)
        origin = {'kind':'dialog','provider':'tiktok','channel_id':scope.source_id,
                  'conversation_id':'new','source_revision':actor.revision('new')}
        assert matches(origin) and normalize_origin(origin,None)==origin
        assert reserved_source(_auth(31),origin,env)
        assert authorize(cur,_auth(31),origin,env=env)['source_revision']==origin['source_revision']
        with pytest.raises(TenantLinearError):
            authorize(cur,_auth(31),origin,write=True,env=env)
        apply_work(cur,actor,'new',expected_revision=actor.revision('new'),
                   action='accept',expected_work_revision=1)
        result=authorize(cur,_auth(31),origin,write=True,env=env)
        assert result['conversation_id']=='new' and result['channel_id']==scope.source_id
        for requested in ({**origin,'channel_id':str(uuid4())},
                          {**origin,'conversation_id':'archived'},
                          {**origin,'source_revision':'f'*64}):
            with pytest.raises(TenantLinearError):
                authorize(cur,_auth(31),requested,write=True,env=env)
        for employee in (32,35):
            with pytest.raises(TenantLinearError):
                authorize(cur,_auth(employee),origin,write=True,env=env)
        with pytest.raises(TenantLinearError):
            authorize(cur,_auth(31),origin,write=True,
                      env={**env,'ZERNIO_TIKTOK_STAFF_WORK_ENABLED':'0'})
        apply_work(cur,actor,'new',expected_revision=actor.revision('new'),
                   action='close',expected_work_revision=2)
        with pytest.raises(TenantLinearError):
            authorize(cur,_auth(31),origin,write=True,env=env)


def test_existing_contact_task_resolves_only_authorized_current_tiktok_dialog(setup, monkeypatch):
    from tenant_crm_native_tasks import create_task
    from tenant_native_task_links import task_dialogs
    from tenant_zernio_contact import materialize_observed

    database, scope, _ = setup
    for name, value in config(scope.incarnation).items():
        monkeypatch.setenv(name, value)
    for module in ('tenant_crm_native_tasks','tenant_native_task_links'):
        monkeypatch.setattr(module+'._connect',lambda:database)
    with database.cursor() as cur:
        cur.execute("""UPDATE saas_tenants SET modules='{"tasks":true,"dialogs":true,"customers":true}'
            WHERE id=%s::uuid""", (scope.tenant_id,))
        contact = materialize_observed(cur,scope,'new','Synthetic TikTok contact')
        owner = _actor(cur,scope,11)
    database.commit()

    task = create_task(scope.tenant_id,None,'Existing contact-only task',11,actor_id=11,created_by=11,
                       customer_contact_id=contact,idempotency_key=str(uuid4()))
    profile = _auth(11)
    assert task_dialogs(profile,task['id']) == [{
        'provider':'tiktok','lead_id':0,'channel_id':scope.source_id,'conversation_id':'new',
        'source_revision':owner.revision('new'),'zernio':True,
    }]
    with pytest.raises(TenantLinearError):
        task_dialogs(_auth(9999),task['id'])

    def deny(*args, **kwargs):
        raise TenantLinearError('denied',403)

    monkeypatch.setattr('tenant_zernio_task_origin.authorize',deny)
    assert task_dialogs(profile,task['id']) == []


def test_creates_one_task_and_links_exact_chat_without_gateway(setup,monkeypatch):
    from tenant_crm_native_task_api import handler
    from tenant_crm_native_tasks import _row
    from tenant_external_dialog_schema import migrate
    from tenant_native_task_context import visible_context
    from tenant_native_task_links import linked_tasks
    from tenant_zernio_company import FLAG, checker, scoped_route
    from tenant_dialog_company_set import endpoint, migrate as migrate_companies
    from tenant_dialog_company_binding import COMPANIES

    database, scope, _ = setup
    env = {**config(scope.incarnation),FLAG:'1'}
    for name,value in env.items():
        monkeypatch.setenv(name,value)
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',scope.tenant_id)
    monkeypatch.setenv('BEINSYSTEMS_DIALOG_OPERATOR_CHOOSER_ENABLED','0')
    def forbidden(*_args,**_kwargs):
        raise AssertionError('Legacy Gateway must not be used for a Zernio task')
    monkeypatch.setattr('tenant_tiktok_api.gateway_target',forbidden)
    for module in ('tenant_crm_native_tasks','tenant_native_task_links','tenant_dialog_company_binding'):
        monkeypatch.setattr(module+'._connect',lambda:database)
    first,second=str(uuid4()),str(uuid4())
    with database.cursor() as cur:
        migrate(cur);migrate_companies(cur)
        cur.execute("""UPDATE saas_tenants SET modules='{"tasks":true,"dialogs":true,"customers":true}'
            WHERE id=%s::uuid""",(scope.tenant_id,))
        for company,name in ((first,'Synthetic first company'),(second,'Synthetic second company')):
            cur.execute(f"""INSERT INTO {COMPANIES}
                (id,tenant_id,name,access_responsible_id) VALUES(%s::uuid,%s::uuid,%s,11)""",
                (company,scope.tenant_id,name))
        owner=_actor(cur,scope,11)
        origin={'kind':'dialog','provider':'tiktok','channel_id':scope.source_id,
                'conversation_id':'new','source_revision':owner.revision('new')}
        apply_work(cur,owner,'new',expected_revision=owner.revision('new'),
                   action='accept',expected_work_revision=1)
    database.commit()
    fields=('provider','lead_id','channel_id','conversation_id')
    company_route=dict(zip(fields,scoped_route(scope,'new')))
    proof=checker(scope,'new',env)
    for company in (first,second):
        endpoint(_auth(11),**company_route,zernio_access=proof,action='add_crm_company',company_id=company)
    selection=endpoint(_auth(11),**company_route,zernio_access=proof,action='select_company',company_id=second)
    assert selection['company_set']['active_company_id']==second
    assert set(item['id'] for item in selection['company_set']['companies'])=={first,second}

    async def through_native_api():
        path='/api/platform/crm/native/tasks'
        profile=_auth(11,role='owner',company_owner_id=11,active=True,modules={'tasks':True},permissions=[])
        app=web.Application()
        app.router.add_post(path,handler(lambda _request:profile,ORIGIN,logging.getLogger(__name__)))
        headers={'Origin':ORIGIN}
        command={'request_id':str(uuid4()),'origin':origin,'text':'Synthetic Zernio task','responsible_id':'11'}
        async with TestClient(TestServer(app)) as client:
            assert (await client.post(path,json=command,headers=headers)).status==409
            command.update(expected_tenant_id=scope.tenant_id,expected_user_id='11')
            old={**command,'origin':{k:v for k,v in origin.items() if k!='source_revision'}}
            assert (await client.post(path,json=old,headers=headers)).status==409
            denied={**command,'origin':{**origin,'source_revision':'d'*64}}
            assert (await client.post(path,json=denied,headers=headers)).status==404
            assert (await client.post(path,json={**command,'company_id':first},headers=headers)).status==400
            created=await client.post(path,json=command,headers=headers)
            assert created.status==200, await created.text()
            changed=endpoint(_auth(11),**company_route,zernio_access=proof,action='select_company',company_id=first)
            assert changed['company_set']['active_company_id']==first
            replay=await client.post(path,json=command,headers=headers)
            assert replay.status==200, await replay.text()
            task_id=(await created.json())['task']['id']
            assert (await replay.json())['task']['id']==task_id
            return task_id
    task_id=asyncio.run(through_native_api())
    with database.cursor() as cur:
        task=_row(cur,scope.tenant_id,task_id)
        assert str(task['company_id'])==second and not task['operator_company_ref']
        cur.execute("""SELECT r.thread_id,r.source_revision FROM saas_external_dialog_documents d
           JOIN saas_external_dialog_routes r ON (r.tenant_id,r.id)=(d.tenant_id,d.route_id)
           WHERE d.tenant_id=%s::uuid AND d.kind='task' AND d.id=%s::uuid""",
           (scope.tenant_id,task['id']))
        assert cur.fetchall()==[{'thread_id':'new','source_revision':origin['source_revision']}]
        visible_context(cur,_auth(11),task)
        assert task['ordinary_dialog_read'] is True
        assert task['related_dialog']=={**{k:v for k,v in origin.items() if k!='kind'},'zernio':True}
        assert task['related_company']['id']==second
        cur.execute("SELECT COUNT(*) AS n FROM saas_crm_native_tasks WHERE tenant_id=%s::uuid",(scope.tenant_id,))
        assert cur.fetchone()['n']==1
    assert [row['id'] for row in linked_tasks(_auth(11),{'kind':'company','id':second})]==[task_id]
    assert linked_tasks(_auth(11),{'kind':'company','id':first})==[]
    assert [row['id'] for row in linked_tasks(_auth(11),origin)]==[task_id]


def test_revoked_or_missing_company_does_not_fall_back_to_another_company(setup,monkeypatch):
    from tenant_dialog_company_set import Company, _save, _save_choice, migrate, read_set
    from tenant_zernio_company import FLAG, scoped_route

    database,scope,_=setup
    env={**config(scope.incarnation),FLAG:'1','ZERNIO_TIKTOK_STAFF_READ_ENABLED':'1',
         'ZERNIO_TIKTOK_STAFF_WORK_ENABLED':'1'}
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',scope.tenant_id)
    monkeypatch.setenv('BEINSYSTEMS_DIALOG_OPERATOR_CHOOSER_ENABLED','0')
    first,second=str(uuid4()),str(uuid4())
    with database.cursor() as cur:
        migrate(cur)
        cur.execute("""UPDATE saas_tenants SET modules='{"tasks":true,"dialogs":true,"customers":true}'
            WHERE id=%s::uuid""",(scope.tenant_id,))
        cur.execute("""UPDATE saas_tenant_workflow_policies SET value=jsonb_set(value,
            '{31,access_scopes,companies}','{"view":"self"}',true)
            WHERE tenant_id=%s::uuid AND policy_key='members'""",(scope.tenant_id,))
        actor=_actor(cur,scope,31)
        origin={'kind':'dialog','provider':'tiktok','channel_id':scope.source_id,
                'conversation_id':'assigned','source_revision':actor.revision('assigned')}
        proof=authorize(cur,_auth(31),origin,write=True,env=env)
        empty={'company_id':None,'operator_company_ref':None}
        assert inherit_company(cur,scope.tenant_id,31,proof,empty.copy())==empty
        route=scoped_route(scope,'assigned')
        for company,name in ((first,'Synthetic first company'),(second,'Synthetic second company')):
            cur.execute("""INSERT INTO saas_crm_native_companies
               (id,tenant_id,name,access_responsible_id) VALUES(%s::uuid,%s::uuid,%s,31)""",
               (company,scope.tenant_id,name))
            _save(cur,scope.tenant_id,31,read_set(cur,scope.tenant_id,route,write=True),
                  Company(company,name),linked=True)
        current=read_set(cur,scope.tenant_id,route,write=True)
        _save_choice(cur,scope.tenant_id,current.subject,second)
        assert str(inherit_company(cur,scope.tenant_id,31,proof,empty.copy())['company_id'])==second
        cur.execute("UPDATE saas_crm_native_companies SET access_responsible_id=32 WHERE id=%s::uuid",(second,))
        assert inherit_company(cur,scope.tenant_id,31,proof,empty.copy())==empty


def test_operator_active_company_reuses_verified_identity_without_native_fk(setup,monkeypatch):
    from tenant_dialog_company_set import _save, migrate, operator_company, read_set
    from tenant_zernio_company import FLAG, scoped_route

    database,scope,_=setup
    env={**config(scope.incarnation),FLAG:'1'}
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',scope.tenant_id)
    monkeypatch.setenv('BEINSYSTEMS_DIALOG_OPERATOR_CHOOSER_ENABLED','true')
    instance, generation = str(uuid4()), 'synthetic-generation'
    with database.cursor() as cur:
        migrate(cur)
        cur.execute("""UPDATE saas_tenants SET modules='{"tasks":true,"dialogs":true,"customers":true}'
            WHERE id=%s::uuid""",(scope.tenant_id,))
        cur.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata)
           VALUES(%s::uuid,'beinsystems_operator','connected',%s::jsonb)""",
           (scope.tenant_id,json.dumps({'generation':generation,'connection_instance_id':instance})))
        owner = _actor(cur,scope,11)
        origin={'kind':'dialog','provider':'tiktok','channel_id':scope.source_id,
                'conversation_id':'new','source_revision':owner.revision('new')}
        apply_work(cur,owner,'new',expected_revision=owner.revision('new'),
                   action='accept',expected_work_revision=1)
        route=scoped_route(scope,'new')
        _save(cur,scope.tenant_id,11,read_set(cur,scope.tenant_id,route,write=True),
              operator_company(scope.tenant_id,'Synthetic Operator Account',generation,instance),linked=True)
        proof=authorize(cur,_auth(11),origin,write=True,env=env)
        empty={'company_id':None,'operator_company_ref':None}
        assert inherit_company(cur,scope.tenant_id,11,proof,empty.copy())=={
            'company_id':None,'operator_company_ref':{'account':'Synthetic Operator Account',
                'generation':generation,'instance_id':instance}}
        cur.execute("""UPDATE saas_tenant_integrations SET metadata=jsonb_set(metadata,'{generation}','"replacement"')
            WHERE tenant_id=%s::uuid AND provider='beinsystems_operator'""",(scope.tenant_id,))
        assert inherit_company(cur,scope.tenant_id,11,proof,empty.copy())==empty
