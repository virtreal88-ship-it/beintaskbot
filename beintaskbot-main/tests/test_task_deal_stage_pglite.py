"""Task and linked internal deal stage transactions against isolated PostgreSQL."""
from uuid import uuid4

import pytest
from test_kommo_native_placement_postgres import A, B, db, database, board, offline, source
from tenant_crm_native_access import CRMAccessError
from tenant_crm_native_tasks import NativeTaskAccessError, set_task_state, update_task
import tenant_task_deal_stage as stages


@pytest.fixture
def linked(offline, monkeypatch):
    db, _, _, _=offline
    monkeypatch.setattr(stages,'_connect',lambda:db)
    deal,other,task=map(str,(uuid4(),uuid4(),uuid4()))
    db.execute("""UPDATE saas_tenants SET modules='{"tasks":true,"deals":true}'::jsonb
      WHERE id=%s::uuid""",(A,))
    for deal_id in (deal,other):
        db.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,responsible_id)
          VALUES(%s::uuid,%s::uuid,'Synthetic','local','one',11)""",(deal_id,A))
    db.execute("""INSERT INTO saas_crm_native_tasks(id,tenant_id,deal_id,text,responsible_id,created_by)
      VALUES(%s::uuid,%s::uuid,%s::uuid,'Initial text',11,11)""",(task,A,deal))
    db.commit()
    owner={'tenant_id':A,'telegram_id':11}
    return db,owner,task,deal,other


def test_native_detail_keeps_exact_authority_and_returns_filter_match(linked,monkeypatch):
    import tenant_task_flow as flow
    db,owner,task,deal,other=linked
    monkeypatch.setattr(flow,'_connect',lambda:db)
    def read(status,search='Initial text',profile=owner,task_id=task):
        page=flow.read(profile,source='native',task_id=task_id,status=status,search=search,include_filter_match=True)
        db.commit()
        return page
    matching=read('open')
    assert matching['matches_filters'] is True
    assert matching['task']['id']==task
    assert 'matches_filters' not in matching['task']
    for page in [read('completed'),read('open','definitely absent fixture')]:
        assert page['matches_filters'] is False
        assert page['task']==matching['task']
    basic=flow.read(owner,source='native',task_id=task)
    assert 'matches_filters' not in basic and basic['task']==matching['task']
    db.commit()
    with pytest.raises(flow.TaskFlowError) as filtered:
        flow.read(owner,source='native',task_id=task,status='completed')
    assert filtered.value.status==404
    db.rollback()
    with pytest.raises(flow.TaskFlowError) as missing:
        read('open',task_id=other)
    assert missing.value.status==404
    db.rollback()
    with pytest.raises(flow.TaskFlowError) as foreign:
        read('open',profile={'tenant_id':B,'telegram_id':22})
    assert foreign.value.status in (403,404)
    db.rollback()
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,93,'worker','Employee without task access','[]'::jsonb)""",(A,))
    db.commit()
    with pytest.raises(flow.TaskFlowError) as forbidden:
        read('open',profile={'tenant_id':A,'telegram_id':93})
    assert forbidden.value.status in (403,404)
    db.rollback()

def selected(info, **fields):
    return {**{k:info[k] for k in ('deal_id','pipeline_id')},
            'expected_updated_at':info['updated_at'].isoformat(),'stage_id':'two',**fields}


def state(linked):
    db,_,task,deal,_=linked
    row=db.execute("""SELECT t.status,t.text,t.updated_at,d.stage_id
       FROM saas_crm_native_tasks t JOIN saas_crm_native_deals d ON d.id=t.deal_id AND d.tenant_id=t.tenant_id
       WHERE t.id=%s::uuid AND d.id=%s::uuid""",(task,deal))[0]
    db.commit()
    return row


@pytest.mark.parametrize('action',['save','complete'])
def test_current_choices_and_atomic_stage_receipt(linked,action):
    db,owner,task,deal,_=linked
    initial=state(linked)
    info=stages.choices(owner,task);db.commit()
    assert info['deal_id']==deal and info['stage_name']=='Incoming' and info['can_move']
    assert [s['stage_id'] for s in info['stages']]==['one','two']
    version=initial['updated_at'].isoformat()
    def write(**kwargs):
        if action=='save':
            return update_task(A,task,'Changed text',11,actor_id=11,expected_updated_at=version,**kwargs)
        return set_task_state(A,task,'completed',actor_id=11,expected_updated_at=version,**kwargs)
    result=stages.apply(owner,task,selected(info),write)
    assert result['deal_stage_change']=={'deal_id':deal,'pipeline_id':'local','stage_id':'two'}
    latest=state(linked)
    assert latest['stage_id']=='two'
    assert (latest['status'],latest['text'])==(
        ('open','Changed text') if action=='save' else ('completed','Initial text'))


def test_reject_other_deal_stale_stage_and_invalid_target_without_mutation(linked):
    db,owner,task,deal,other=linked
    initial=state(linked)
    info=stages.choices(owner,task);db.commit()
    def no_write(**kwargs):
        raise AssertionError('must not start the task write')
    for extension,code in (({'deal_id':other},'task_deal_changed'),
                           ({'pipeline_id':'foreign'},'task_deal_changed'),
                           ({'stage_id':'unknown'},'task_deal_stage_unavailable'),
                           ({'expected_updated_at':'2020-01-01T00:00:00+00:00'},'deal_conflict')):
        with pytest.raises(CRMAccessError,match=code):
            stages.apply(owner,task,selected(info,**extension),no_write)
        db.rollback()
        assert state(linked)==initial
    with pytest.raises((NativeTaskAccessError,CRMAccessError)):
        stages.choices({'tenant_id':B,'telegram_id':22},task)
    db.rollback()


def test_rolls_back_task_when_stage_writer_fails(linked,monkeypatch):
    db,owner,task,deal,_=linked
    initial=state(linked)
    info=stages.choices(owner,task);db.commit()
    def fail_stage(*args,**kwargs):
        assert kwargs['local_only'] is True
        raise CRMAccessError('deal_unavailable',404)
    monkeypatch.setattr(stages,'move_deal_stage',fail_stage)
    def write(**kwargs):
        return set_task_state(A,task,'completed',actor_id=11,
            expected_updated_at=initial['updated_at'].isoformat(),**kwargs)
    with pytest.raises(CRMAccessError,match='deal_unavailable'):
        stages.apply(owner,task,selected(info),write)
    assert state(linked)==initial

@pytest.fixture
def linked_retained(offline,monkeypatch):
    from test_kommo_board_provenance_postgres import seed
    from test_tenant_support_inbox import PGliteStartupConnection
    import tenant_task_flow as flow
    import tenant_task_commands as commands
    from tenant_kommo_native_placement import move
    db,obs,_,repo=offline
    monkeypatch.setattr(flow,'_connect',lambda:db)
    monkeypatch.setattr(stages,'_connect',lambda:db)
    monkeypatch.setattr(commands,'_connect',lambda:PGliteStartupConnection(db))
    db.execute("UPDATE saas_tenants SET modules='{\"tasks\":true,\"deals\":true}'::jsonb WHERE id=%s::uuid",(A,))
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s::uuid",(A,))
    raw,_=seed(db,'tasks',{'id':41,'updated_at':110,'text':'Original task','created_by':121,
                           'entity_type':'leads','entity_id':12})
    db.execute("UPDATE saas_crm_tasks SET kommo_lead_id=12,text='Original task' WHERE tenant_id=%s::uuid AND kommo_task_id=41",(A,))
    db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid",(A,))
    db.commit()
    base=repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement_revision']
    move(A,11,{'lead_id':'12','pipeline_id':'local','stage_id':'one','revision':base})
    return db,{'tenant_id':A,'telegram_id':11},obs,repo,raw


def test_retained_task_can_save_and_complete_with_exact_stage(linked_retained):
    import asyncio
    import tenant_task_completion as completion
    import tenant_task_flow as flow
    from test_kommo_task_offline_pglite import body, detail
    from tenant_kommo_task_offline import update
    db,owner,observation,repo,raw=linked_retained
    async def no_provider(*args,**kwargs):
        raise AssertionError('must not contact Kommo')
    info=stages.retained_choices(owner,'41')
    assert info['deal_source']=='kommo' and info['deal_id']=='12' and info['stage_name']=='Incoming' and info['can_move']
    rev=info['updated_at']
    selection={'deal_source':'kommo','deal_id':'12','pipeline_id':'local','stage_id':'two','expected_updated_at':rev}
    saved=update(owner,body(detail(db),linked_deal_stage=selection))
    assert saved['task']['deal_stage_change']=={'deal_id':'12','pipeline_id':'local','stage_id':'two'}
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement']['stage_id']=='two'
    db.commit()
    row=detail(db)
    info=stages.retained_choices(owner,'41')
    command={'task_id':'41','request_id':str(uuid4()),'result_text':'Synthetic done',
             'retained_revision':row['offline_completion_revision'],
             'linked_deal_stage':{**selection,'stage_id':'one','expected_updated_at':info['updated_at']}}
    def finish(cmd):
        return asyncio.run(completion.complete_task(flow.current_profile(owner),cmd,no_provider))
    with pytest.raises(flow.TaskFlowError,match='deal_conflict'):
        finish({**command,'request_id':str(uuid4()),'linked_deal_stage':{**command['linked_deal_stage'],'expected_updated_at':rev}})
    assert detail(db)['status']=='open'
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement']['stage_id']=='two'
    db.commit()
    result=finish(command)
    assert result['completed'] and result['deal_stage_change']['stage_id']=='one'
    assert finish(command)==result
    assert detail(db)['status']=='completed'
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement']['stage_id']=='one'
    assert db.execute('SELECT raw,completed FROM saas_crm_tasks WHERE kommo_task_id=41')==[{'raw':raw,'completed':False}]
    assert db.execute("SELECT count(*)::int AS n FROM saas_tenant_audit_events WHERE action='kommo_deal_native_placement'")==[{'n':3}]

def test_stage_followup_and_conflicting_retry_do_not_duplicate(linked):
    db,owner,task,deal,_=linked
    db.execute("""UPDATE saas_tenant_pipeline_stages
      SET settings='{"native_task":{"enabled":true,"text":"Synthetic follow-up","responsible_id":11}}'::jsonb
      WHERE tenant_id=%s::uuid AND pipeline_id='local' AND stage_id='two'""",(A,))
    db.commit()
    info=stages.choices(owner,task);db.commit()
    initial=state(linked)
    def write(**kwargs):
        return set_task_state(A,task,'completed',actor_id=11,
            expected_updated_at=initial['updated_at'].isoformat(),**kwargs)
    stages.apply(owner,task,selected(info),write)
    with pytest.raises(CRMAccessError,match='deal_conflict'):
        stages.apply(owner,task,selected(info),write)
    assert db.execute("""SELECT count(*)::int AS n FROM saas_crm_native_tasks
      WHERE deal_id=%s::uuid AND text='Synthetic follow-up'""",(deal,))==[{'n':1}]
    assert state(linked)['status']=='completed'
