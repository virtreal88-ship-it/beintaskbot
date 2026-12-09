"""Proved detached task creation, no provider or production records."""
import json
from uuid import uuid4
import pytest

from test_kommo_board_provenance_postgres import A, B, board, cache, database, db, seed, source
from tenant_crm_native_access import CRMAccessError
from tenant_crm_native_tasks import NativeTaskAccessError, create_task
from tenant_kommo_local_deal import _offline_feed
from tenant_kommo_local_state import migrate, write
from tenant_native_task_links import linked_tasks
from tenant_task_flow import _profiles

DUE='2031-02-01T10:00:00+00:00'


@pytest.fixture
def retained(board, monkeypatch):
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','1')
    monkeypatch.setattr('tenant_crm_native_tasks._connect',lambda:board)
    monkeypatch.setattr('tenant_native_task_links._connect',lambda:board)
    board.execute("""UPDATE saas_tenants SET modules='{"tasks":true,"deals":true}' WHERE id=%s::uuid""",(A,))
    board.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions,active)
        VALUES(%s::uuid,77,'manager','Creator','["tasks:view","tasks:create","tasks:update","deals:view"]',TRUE),
              (%s::uuid,78,'admin','Preserved','["tasks","deals"]',TRUE),
              (%s::uuid,79,'admin','Inactive','["tasks","deals"]',FALSE),
              (%s::uuid,80,'operator','Reader','["deals:view"]',TRUE)""",(A,A,A,A))
    for ident,owner in ((10,77),(20,11)):
        board.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,owner_telegram_id) VALUES(%s::uuid,%s,%s)",(A,str(ident),owner))
        board.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s::uuid,%s,%s)",(A,str(ident),str(ident+1)))
    board.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s::uuid,'members',%s::jsonb)
        ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,json.dumps({
          '77':{'pipeline_ids':['10'],'access_scopes':{'tasks':{'view':'all','create':'all','update':'all'},'deals':{'view':'all'}}},
          '78':{'kommo_user_id':888}})))
    with board.cursor() as cur:
        migrate(cur)
    bases={}
    for ident,pipeline,assigned,fields in (
            (41,10,None,{}),(42,10,888,{'responsible_id':None}),(43,10,888,{}),
            (44,10,999,{}),(45,20,None,{}),(46,10,None,{'responsible_id':'79'}),
            (47,10,None,{'responsible_id':'78'})):
        raw={'id':ident,'name':'Synthetic old deal','pipeline_id':pipeline,'status_id':pipeline+1,'updated_at':100,'created_by':888}
        if assigned is not None:
            raw['responsible_user_id']=assigned
        raw,obs=seed(board,'leads',raw)
        board.execute("""UPDATE saas_crm_deals SET pipeline_id=%s,status_id=%s,name='Synthetic'
          WHERE tenant_id=%s::uuid AND kommo_lead_id=%s""",(pipeline,pipeline+1,A,ident))
        if fields:
            with board.cursor() as cur:
                write(cur,obs.binding,'leads',ident,{'deal_fields':fields})
        bases[ident]={'tenant_id':A,'kommo_lead_id':ident,'raw':raw,'pipeline_id':pipeline,'status_id':pipeline+1}
    board.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid",(A,))
    with board.cursor() as cur:
        owner,_=_profiles(cur,A,11)
        manager,_=_profiles(cur,A,77)
        reader,_=_profiles(cur,A,80)
        rev={ident:_offline_feed(cur,owner,row)['feed_task_create_revision'] for ident,row in bases.items()}
        assert 'feed_task_create_revision' not in _offline_feed(cur,manager,bases[45])
        assert 'feed_task_create_revision' not in _offline_feed(cur,reader,bases[41])
    board.commit()
    return board, rev, manager


def submit(ident, actor, revision, key=None):
    source={'source':'kommo','id':str(ident)}
    if revision is not None:
        source['offline_revision']=revision
    return create_task(A,None,'Synthetic follow-up task',0,actor_id=actor,created_by=actor,due_at=DUE,
                       idempotency_key=key or str(uuid4()),feed_deal=source)


def test_creator_fallback_preservation_replay_and_proof(retained):
    database, rev, manager=retained
    with pytest.raises(CRMAccessError,match='deal_unavailable'):
        submit(41,77,None)
    with pytest.raises(NativeTaskAccessError,match='deal_unavailable'):
        submit(41,77,'0'*64)
    with pytest.raises(CRMAccessError,match='deal_unavailable'):
        submit(45,77,rev[45])
    key=str(uuid4())
    result=submit(41,77,rev[41],key)
    assert result['responsible_id']==result['created_by']==77
    assert submit(41,77,rev[41],key)['id']==result['id']
    assert [item['id'] for item in linked_tasks(manager,{'kind':'kommo_deal','id':'41'})]==[str(result['id'])]
    assert submit(42,77,rev[42])['responsible_id']==77
    for ident in (43,47):
        with pytest.raises(NativeTaskAccessError,match='forbidden_assignment'):
            submit(ident,77,rev[ident])
        assert submit(ident,11,rev[ident])['responsible_id']==78
    for ident in (44,46):
        with pytest.raises(NativeTaskAccessError,match='deal_assignee_unavailable'):
            submit(ident,11,rev[ident])
    cache(database,'leads',{'id':41,'updated_at':302})
    database.commit()
    with pytest.raises(CRMAccessError):
        submit(41,77,rev[41])
    for table in ('saas_crm_sync_outbox','saas_crm_relation_outbox','saas_crm_scalar_outbox'):
        assert database.execute(f'SELECT count(*) AS n FROM {table}')==[{'n':0}]


def test_retained_task_respects_approval_rights_and_connection_fence(retained):
    database,rev,_=retained
    with pytest.raises((CRMAccessError,NativeTaskAccessError)):
        submit(41,80,rev[41])
    database.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'task_approval','{"creation_requires_admin":true,"self_created_exempt":false}')""",(A,))
    database.commit()
    with pytest.raises(NativeTaskAccessError,match='approval_required'):
        submit(41,77,rev[41])
    database.execute("UPDATE saas_tenant_integrations SET status='connected',account_domain='changed.invalid' WHERE tenant_id=%s::uuid",(A,))
    database.commit()
    with pytest.raises(CRMAccessError,match='deal_unavailable'):
        submit(41,11,rev[41])
