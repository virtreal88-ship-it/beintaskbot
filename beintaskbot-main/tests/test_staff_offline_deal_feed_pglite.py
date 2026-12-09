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
    assert fresh['note']['text']=='New staff note' and fresh['note']['editable'] is True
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


def test_edit_own_offline_note_keeps_history_and_checks_author_and_revision(staff_feed):
    from tenant_deal_last_note import _latest_kommo

    db, observation = staff_feed
    staff = actor(77)
    info = notes.local_notes(staff,'12',None,no_provider,offline=True)
    db.commit()
    def add(text):
        return notes.local_notes(staff,'12',{'action':'add_note','request_id':str(uuid4()),
            'text':text,'offline_revision':info['offline_revision']},no_provider,offline=True)['note']
    older = add('Older note')
    latest = add('Latest note')
    def change(note, text, person=staff, **overrides):
        return notes.local_notes(person,'12',{'action':'edit_note','id':note['id'],
            'revision':note['revision'],'text':text,'offline_revision':info['offline_revision'],
            **overrides},no_provider,offline=True)['note']
    def state():
        with db.cursor() as cur:
            return read(cur,observation.binding,'leads',12)
    updated = change(older,'Older note corrected')
    assert updated['id']==older['id'] and updated['created_at']==older['created_at']
    assert updated['revision']!=older['revision'] and updated['editable'] is True
    assert _latest_kommo(state(),offline=True)=={'text':'Latest note'}
    db.commit()
    with pytest.raises(TaskFlowError,match='note_changed'):
        change(older,'Stale overwrite')
    db.rollback()
    with pytest.raises(TaskFlowError,match='note_unavailable'):
        change(latest,'Not the author',actor(80))
    db.rollback()
    with pytest.raises(TaskFlowError,match='task_forbidden'):
        change(latest,'No update permission',actor(78))
    db.rollback()
    with pytest.raises(TaskFlowError,match='board_connection_changed'):
        change(latest,'Wrong deal proof',offline_revision='0'*64)
    db.rollback()
    for hidden in ('old','private','99999'):
        with pytest.raises(TaskFlowError,match='note_unavailable'):
            change({'id':hidden,'revision':'synthetic'},'Cannot edit hidden notes')
        db.rollback()
    with pytest.raises(TaskFlowError,match='board_invalid_request'):
        change(latest,'Cannot delete',action='delete_note')
    db.rollback()
    corrected = change(latest,'Latest note corrected')
    reloaded = notes.local_notes(staff,'12',None,no_provider,offline=True)
    assert {item['id']:item for item in reloaded['notes']}=={older['id']:updated,latest['id']:corrected}
    saved = state()
    assert saved['crm_notes'][latest['id']]['actor']=='77'
    assert saved['crm_notes'][latest['id']]['created_at']==latest['created_at']
    assert _latest_kommo(saved,offline=True)=={'text':'Latest note corrected'}
    events=db.execute("SELECT actor_telegram_id,payload FROM saas_tenant_audit_events WHERE action='crm_deal_edit_note'")
    assert len(events)==2 and all(row['actor_telegram_id']==77 for row in events)
    assert {row['payload']['note_id'] for row in events}=={older['id'],latest['id']}


def test_delete_own_offline_note_requires_current_deal_author_and_note_revisions(staff_feed):
    from tenant_deal_last_note import _latest_kommo

    db, observation = staff_feed
    staff = actor(77)
    proof = notes.local_notes(staff,'12',None,no_provider,offline=True)['offline_revision']
    db.commit()
    def add(text):
        return notes.local_notes(staff,'12',{'action':'add_note','request_id':str(uuid4()),
            'offline_revision':proof,'text':text},no_provider,offline=True)['note']
    first = add('Keep this note')
    latest = add('Remove this note')
    delete = {'action':'delete_note','id':latest['id'],'revision':latest['revision'],'offline_revision':proof}
    for person, override, reason in (
        (actor(80), {}, 'note_unavailable'),
        (actor(78), {}, 'task_forbidden'),
        (staff, {'id':'old'}, 'note_unavailable'),
        (staff, {'id':'private'}, 'note_unavailable'),
        (staff, {'id':'9001'}, 'note_unavailable'),
        (staff, {'revision':'stale'}, 'note_changed'),
        (staff, {'offline_revision':'0'*64}, 'board_connection_changed'),
    ):
        with pytest.raises(TaskFlowError, match=reason):
            notes.local_notes(person,'12',{**delete,**override},no_provider,offline=True)
        db.rollback()
    for person, lead in ((staff,'13'), (actor(22,B),'12'), (actor(79),'12')):
        with pytest.raises(CRMAccessError,match='deal_unavailable'):
            notes.local_notes(person,lead,delete,no_provider,offline=True)
        db.rollback()
    assert notes.local_notes(staff,'12',delete,no_provider,offline=True)=={'deleted':latest['id']}
    assert notes.local_notes(staff,'12',None,no_provider,offline=True)['notes']==[first]
    db.commit()
    with pytest.raises(TaskFlowError,match='note_unavailable'):
        notes.local_notes(staff,'12',delete,no_provider,offline=True)
    db.rollback()
    with db.cursor() as cur:
        state=read(cur,observation.binding,'leads',12)
    deleted=state['crm_notes'][latest['id']]
    assert deleted['deleted'] is True and 'text' not in deleted and deleted['actor']=='77'
    assert state['crm_notes']['old']['text']=='Hidden older note'
    assert state['crm_note_overrides']['private']['text']=='Hidden owner feed'
    assert _latest_kommo(state,offline=True)=={'text':'Keep this note'}
    events=db.execute("SELECT actor_telegram_id,payload FROM saas_tenant_audit_events WHERE action='crm_deal_delete_note'")
    assert len(events)==1 and events[0]['actor_telegram_id']==77
    assert events[0]['payload']['note_id']==latest['id']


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



@pytest.mark.parametrize('placed',[False,True])
def test_retained_deal_manager_can_create_contact_note_and_case(staff_feed,monkeypatch,placed):
    from tenant_crm_native_contacts import create_contact
    import tenant_crm_native_contacts as contacts
    import tenant_platform_core
    from tenant_scoped_access_store import read_access_profile
    from tenant_kommo_deal_customer import update_offline_people
    from tenant_kommo_local_deal import locked_snapshot
    from tenant_kommo_deal_customer import offline_people

    db, observation=staff_feed
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:db)
    monkeypatch.setattr(contacts,'_connect',lambda:db)
    db.execute("UPDATE saas_tenant_members SET role='manager' WHERE tenant_id=%s AND telegram_id=77",(A,))
    db.execute("""UPDATE saas_crm_deals SET contact_name='Unlinked provider-only name',phone='+994500002299'
      WHERE tenant_id=%s AND kommo_lead_id=12""",(A,))
    db.execute("""UPDATE saas_tenant_workflow_policies
       SET value=jsonb_set(value,'{77,access_scopes}',%s::jsonb)
       WHERE tenant_id=%s AND policy_key='members'""",
       (json.dumps({'deals':{'view':'all','update':'all'},'customers':{'view':'all','create':'self'},
                    'support':{'create':'self','view':'none'}}),A))
    if placed:
        with db.cursor() as cur:
            overlay=read(cur,observation.binding,'leads',12)
            write(cur,observation.binding,'leads',12,{**overlay,'native_placement':{
                'pipeline_id':'local','stage_id':'one','revision':'synthetic-stage-version',
            }})
    db.commit()
    def current():
        with db.cursor() as cur:
            profile=read_access_profile(cur,A,77)
        db.commit()
        return profile
    def people(profile):
        with db.cursor() as cur:
            raw_row,proof,overlay=locked_snapshot(cur,observation.binding,12)
            model=offline_people(cur,profile,{**raw_row,'kommo_lead_id':12},observation.binding,proof,overlay)
        db.commit()
        return model
    def add_case(description,profile=None):
        profile=profile or current();ref={'source':'kommo','id':'12'}
        scope=cases.creation_scope(profile,ref);db.commit()
        return cases.create(profile,{'request_id':str(uuid4()),'from_deal':ref,'description':description,
          'offline_revision':scope['offline_revision']})
    profile=current()
    existing=people(profile)
    assert existing['contact'] is None and existing['can_link_contact']
    assert existing['can_assign_responsible'] is placed
    before=add_case('Before CRM contact',profile)
    assert before['readable'] is False and 'ticket' not in before

    with pytest.raises(CRMAccessError):
        create_contact(A,'No create permission','+994500002232',actor_id=80)
    db.rollback()
    contact_id=str(uuid4())
    created=create_contact(A,'New CRM customer','+994500002231',contact_id=contact_id,actor_id=77)
    assert str(created['id'])==contact_id
    assert str(create_contact(A,'New CRM customer','+994500002231',contact_id=contact_id,actor_id=77)['id'])==contact_id
    linked=update_offline_people(profile,{'lead_id':'12','expected_people_revision':existing['revision'],
      'offline_person':{'field':'contact_id','id':contact_id}})
    assert linked['contact']['id']==contact_id and people(current())==linked

    info=notes.local_notes(profile,'12',None,no_provider,offline=True);db.commit()
    command={'action':'add_note','request_id':str(uuid4()),'text':'CRM-only manager note','offline_revision':info['offline_revision']}
    saved=notes.local_notes(profile,'12',command,no_provider,offline=True)
    assert saved['note']['text']==command['text']
    assert notes.local_notes(profile,'12',command,no_provider,offline=True)==saved
    assert add_case('After CRM contact')['readable'] is False
    assert add_case('Without customer visibility',actor(78))['readable'] is False
    rows=db.execute("""SELECT description,customer_display_name,customer_phone FROM saas_support_tickets
      WHERE tenant_id=%s AND deal_origin->>'id'='12' ORDER BY description""",(A,))
    assert rows==[
      {'description':'After CRM contact','customer_display_name':'New CRM customer','customer_phone':'+994500002231'},
      {'description':'Before CRM contact','customer_display_name':'','customer_phone':''},
      {'description':'Without customer visibility','customer_display_name':'','customer_phone':''},
    ]
    assert db.execute("SELECT count(*) AS n FROM saas_crm_native_contacts WHERE tenant_id=%s AND id=%s",(A,contact_id))[0]['n']==1
    assert db.execute("SELECT count(*) AS n FROM saas_crm_scalar_outbox WHERE tenant_id=%s AND internal_id=%s",(A,contact_id))[0]['n']==0
