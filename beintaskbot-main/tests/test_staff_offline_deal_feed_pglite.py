"""Scoped CRM-only feed writes on the isolated PostgreSQL/WASM fixture."""
import json
from uuid import uuid4

import pytest

from test_kommo_native_placement_postgres import A, B, db, database, board, offline, source
from tenant_crm_native_access import CRMAccessError
from tenant_kommo_local_state import read, write
from tenant_linear_policy import TenantLinearError
from tenant_task_flow import TaskFlowError
import tenant_kommo_deal_notes as notes
import tenant_support_deal_cases as cases


def actor(member_id, tenant=A):
    return {'tenant_id': tenant, 'telegram_id': member_id, 'active': True}


def no_provider(*_args):
    raise AssertionError('Offline feed must never call Kommo')


@pytest.fixture
def staff_feed(offline, monkeypatch):
    db, observation, raw, repo = offline
    monkeypatch.setattr(notes, '_connect', lambda: db)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    db.execute("""UPDATE saas_tenants SET modules=%s::jsonb WHERE id=%s::uuid""",
               (json.dumps({'deals': True, 'support': True}), A))
    db.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings) VALUES
      (%s::uuid,'20','Imported Sales','{"provider":"kommo"}'),
      (%s::uuid,'21','Private Sales','{"provider":"kommo"}')""", (A,A))
    db.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES
      (%s::uuid,'20','201','Assigned'),(%s::uuid,'21','211','Private')""", (A,A))
    for member in (77, 78, 79, 80):
        db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
          VALUES(%s::uuid,%s,'operator','Staff','[]')""", (A, member))
    edit={'deals':{'view':'all','update':'all'}}
    creation={'support':{'view':'none','create':'self'}}
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members',%s::jsonb)""", (A,json.dumps({
        '77': {'pipeline_ids':['20'],'access_scopes':edit},
        '78': {'pipeline_ids':['20'],'access_scopes':{'deals':{'view':'all','update':'none'},**creation}},
        '79': {'pipeline_ids':['21'],'access_scopes':{**edit,**creation}},
        '80': {'pipeline_ids':['20'],'access_scopes':edit},
    })))
    with db.cursor() as cur:
        state=read(cur,observation.binding,'leads',12)
        state.update(crm_notes={'old':{'id':'old','text':'Hidden older note','actor':'77'}},
                     crm_note_overrides={'private':{'id':'private','text':'Hidden owner feed'}})
        write(cur,observation.binding,'leads',12,state)
    db.commit()
    return db, observation


def test_staff_note_is_exact_author_only_and_never_reads_owner_history(staff_feed):
    db, observation = staff_feed
    staff=actor(77)
    info=notes.local_notes(staff,'12',None,no_provider,offline=True)
    assert info['notes']==[] and info['can_create'] is True and len(info['offline_revision'])==64
    db.commit()
    command={'action':'add_note','request_id':str(uuid4()),'text':'New staff note',
             'offline_revision':info['offline_revision']}
    fresh=notes.local_notes(staff,'12',command,no_provider,offline=True)
    assert fresh['note']['text']=='New staff note' and fresh['note']['editable'] is False
    assert notes.local_notes(staff,'12',command,no_provider,offline=True)==fresh
    assert notes.local_notes(staff,'12',None,no_provider,offline=True)['notes']==[fresh['note']]
    assert notes.local_notes(actor(80),'12',None,no_provider,offline=True)['notes']==[]
    assert notes.local_notes(actor(78),'12',None,no_provider,offline=True)['can_create'] is False
    with pytest.raises(TaskFlowError,match='task_forbidden'):
        notes.local_notes(actor(78),'12',command,no_provider,offline=True)
    db.rollback()
    for person, deal_id in ((actor(79),'12'), (actor(77),'13'), (actor(22,B),'12')):
        with pytest.raises(CRMAccessError,match='deal_unavailable'):
            notes.local_notes(person,deal_id,None,no_provider,offline=True)
        db.rollback()
    with db.cursor() as cur:
        state=read(cur,observation.binding,'leads',12)
        assert state['crm_note_overrides']=={'private':{'id':'private','text':'Hidden owner feed'}}
        assert state['crm_notes']['old']['text']=='Hidden older note'


def test_offline_case_requires_own_support_create_grant_not_note_update(staff_feed):
    db,_=staff_feed
    ref={'source':'kommo','id':'12'}
    with pytest.raises(TenantLinearError):
        cases.creation_scope(actor(77),ref)
    db.rollback()
    with pytest.raises(TenantLinearError):
        cases.creation_scope(actor(79),ref)
    db.rollback()
    support=actor(78)
    proof=cases.creation_scope(support,ref)
    assert proof['deal_scope']=={'deal_source':'kommo','deal_id':'12','actor_id':'78','tenant_id':A}
    db.commit()
    data={'from_deal':ref,'description':'Synthetic staff case','request_id':str(uuid4()),
          'offline_revision':proof['offline_revision']}
    receipt=cases.create(support,data)
    assert receipt['readable'] is False and 'ticket' not in receipt
    assert cases.create(support,data)==receipt
    db.commit()
    visible=cases.listing(actor(11),ref,offline=True)
    assert len(visible['tickets'])==1 and visible['tickets'][0]['description']==data['description']
    assert len(db.execute("SELECT id FROM saas_support_tickets WHERE deal_origin->>'id'='12'"))==1
    with pytest.raises(TenantLinearError):
        cases.listing(support,ref,offline=True)
    db.rollback()


def test_offline_note_and_case_reject_changed_generation_and_connected_path(staff_feed):
    db,_=staff_feed
    ref={'source':'kommo','id':'12'}
    note_info=notes.local_notes(actor(77),'12',None,no_provider,offline=True)
    db.commit()
    case_info=cases.creation_scope(actor(78),ref)
    db.commit()
    command={'action':'add_note','request_id':str(uuid4()),'text':'No write',
             'offline_revision':note_info['offline_revision']}
    data={'from_deal':ref,'description':'No write','request_id':str(uuid4()),'offline_revision':case_info['offline_revision']}
    db.execute("""UPDATE saas_crm_board_provenance SET account_id='other.kommo.com',
                connection_generation='new' WHERE tenant_id=%s AND resource='leads' AND external_id=12""",(A,))
    db.commit()
    with pytest.raises(TaskFlowError,match='board_connection_changed'):
        notes.local_notes(actor(77),'12',command,no_provider,offline=True)
    db.rollback()
    with pytest.raises(TenantLinearError) as denied:
        cases.create(actor(78),data)
    assert denied.value.status==409
    db.rollback()
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    db.commit()
    with pytest.raises(TaskFlowError,match='board_connection_changed'):
        notes.local_notes(actor(77),'12',command,no_provider,offline=True)
    db.rollback()
    with pytest.raises(TenantLinearError) as denied:
        cases.create(actor(78),data)
    assert denied.value.status==409
    db.rollback()
    assert not db.execute("SELECT id FROM saas_support_tickets WHERE deal_origin->>'id'='12'")

def test_connected_staff_notes_retain_existing_local_behavior(staff_feed):
    db,_=staff_feed
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    db.commit()
    staff=actor(77)
    info=notes.local_notes(staff,'12',None,no_provider)
    assert info['can_create'] is True
    assert {row['id'] for row in info['notes']}=={'old'}
    assert 'offline_revision' not in info
    db.commit()
    command={'action':'add_note','request_id':str(uuid4()),'text':'Connected CRM note'}
    stored=notes.local_notes(staff,'12',command,no_provider)['note']
    assert stored['text']==command['text'] and stored['editable'] is True
    assert 'offline_created' not in stored
    assert notes.local_notes(staff,'12',command,no_provider)['note']==stored
