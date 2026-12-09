import asyncio
import json
import uuid
from datetime import datetime

from aiohttp.test_utils import TestClient, TestServer

from test_task_read_save_flow_postgres import A, B, CONTACT, DEALS, DUE, _app, _get, _identity, _post, task_flow, staff, db, database


def test_inline_native_deal_task_inherits_and_persists_exact_relation(task_flow,monkeypatch):
    import tenant_native_task_links
    f=task_flow
    monkeypatch.setattr(tenant_native_task_links,'_connect',f['factory'])
    cookie=f['session'].issue(A,11)
    from tenant_crm_native_deals import create_deal
    draft=create_deal(A,'','10','101',contact_id=CONTACT,actor_id=11,standard_form=True)
    assert (str(draft['contact_id']),draft['title'])==(CONTACT,'Synthetic task client')
    unlinked=create_deal(A,'','10','101',actor_id=11,standard_form=True)
    assert unlinked['contact_id'] is None and unlinked['title']
    command={'from_deal':{'source':'native','id':DEALS[0]},'text':'Inline fixture task','due_at':DUE,
             'request_id':str(uuid.uuid4()),**_identity()}
    async def scenario():
        async with TestClient(TestServer(_app(f))) as http:
            status, receipt=await _post(http,cookie,command)
            assert status==200,receipt
            task=receipt['task']
            assert (task['responsible_id'],task['contact_id'],task['deal_id'],task['priority'])==(82,CONTACT,DEALS[0],'normal')
            assert receipt['linked_deal']==command['from_deal']
            status,second=await _post(http,cookie,command)
            assert status==200 and second['task']['id']==task['id']
            for deal,expected in ((DEALS[0],True),(DEALS[1],False)):
                status,data=await _get(http,cookie,path='/api/platform/crm/native/tasks',flow=False,
                    extra={**_identity(),'linked_from':json.dumps({'kind':'deal','id':deal})})
                assert status==200,data
                assert any(row['id']==task['id'] for row in data['tasks']) is expected
            status,_=await _post(http,cookie,{**command,'from_deal':{'source':'native','id':DEALS[3]},'request_id':str(uuid.uuid4())})
            assert status in (403,404)
    asyncio.run(scenario())
    assert not f['provider'].calls


def test_kommo_feed_task_notes_and_events_are_local_and_account_bound(task_flow,monkeypatch):
    f=task_flow
    import tenant_kommo_deal_notes as kn
    import tenant_native_task_links as links
    from tenant_crm_relation_identity import current_binding
    from tenant_kommo_board_provenance import migrate,record
    from tenant_kommo_local_state import migrate as local_migrate,write
    from tenant_crm_import_provenance import observe_page
    from tenant_task_flow import _profiles
    for module in (kn,links):
        monkeypatch.setattr(module,'_connect',f['factory'])
    with f['factory']() as conn,conn.cursor() as cur:
        migrate(cur);local_migrate(cur)
        binding=current_binding(cur,A)
        connected=datetime.fromisoformat(binding.connection_generation.split(':',1)[1])
        raw={'id':101,'account_id':100,'updated_at':100,'pipeline_id':10,'status_id':101,'responsible_user_id':999}
        cur.execute("UPDATE saas_crm_deals SET raw=%s::jsonb WHERE tenant_id=%s::uuid AND kommo_lead_id=101",(json.dumps(raw),A))
        seen=observe_page(A,'leads',{'provider':'kommo','account_domain':binding.account_id,'connected_at':connected},{'_embedded':{'leads':[raw]}})
        record(cur,A,'leads',[{'raw':raw}],seen.observation)
        write(cur,binding,'leads',101,{'deal_fields':{'responsible_id':'82','contact_id':CONTACT}})
        profile,_=_profiles(cur,A,11)
    from tenant_kommo_local_deal import project_linked_contacts
    import tenant_platform_core
    monkeypatch.setattr(tenant_platform_core,'_connect',f['factory'])
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    row={'kommo_lead_id':101,'raw':raw,'contact_name':'Provider label'}
    decorated=project_linked_contacts(profile,[row])[0]
    assert (decorated['linked_contact_id'],decorated['contact_name'])==(CONTACT,'Synthetic task client')
    stale={**row,'raw':{**raw,'updated_at':99}}
    assert project_linked_contacts(profile,[stale])==[stale]
    async def scenario():
        cookie=f['session'].issue(A,11)
        command={'from_deal':{'source':'kommo','id':'101'},'text':'Exact Kommo feed task','due_at':DUE,
                 'request_id':str(uuid.uuid4()),**_identity()}
        async with TestClient(TestServer(_app(f))) as http:
            status,receipt=await _post(http,cookie,command)
            assert status==200,receipt
            task=receipt['task']
            assert (task['responsible_id'],task['contact_id'],task['priority'])==(82,CONTACT,'normal')
            status,second=await _post(http,cookie,command)
            assert status==200 and second['task']['id']==task['id'],second
            assert [row['id'] for row in links.linked_tasks(profile,{'kind':'kommo_deal','id':'101'})]==[task['id']]
            status,info=await _get(http,cookie,extra={'task_id':task['id']})
            assert status==200 and info['task']['related_kommo_deal_id']=='101',info
    asyncio.run(scenario())
    def no_provider(*args,**kwargs):
        raise AssertionError('local note must not call Kommo')
    note=kn.local_notes(profile,'101',{'action':'add_note','request_id':str(uuid.uuid4()),'text':'Note'},no_provider)['note']
    assert kn.local_notes(profile,'101',None,no_provider)['notes']==[note]
    edited=kn.local_notes(profile,'101',{'action':'edit_note','id':note['id'],'revision':note['revision'],'text':'Edited'},no_provider)['note']
    assert kn.local_notes(profile,'101',None,no_provider)['notes']==[edited]
    assert kn.local_notes(profile,'101',{'action':'delete_note','id':note['id'],'revision':edited['revision']},no_provider)['deleted']==note['id']
    result=kn.local_notes(profile,'101',None,no_provider)
    assert not result['notes'] and {event['kind'] for event in result['events']}=={'note_created','note_edited','note_deleted'}
    assert not f['provider'].calls

def test_retained_kommo_feed_assigns_only_unassigned_tasks_to_creator(task_flow,monkeypatch):
    from test_tenant_support_inbox import Cursor
    from tenant_crm_import_provenance import observe_page
    from tenant_crm_relation_identity import current_binding
    from tenant_kommo_board_provenance import migrate,record
    from tenant_kommo_local_deal import _offline_feed
    from tenant_kommo_local_state import migrate as local_migrate,write
    from tenant_task_flow import _profiles
    import tenant_native_task_links as links

    f=task_flow
    monkeypatch.setattr(links,'_connect',f['factory'])
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','1')
    if not hasattr(Cursor,'executemany'):
        monkeypatch.setattr(Cursor,'executemany',lambda self,sql,rows:[self.execute(sql,row) for row in rows],raising=False)
    values={
        101:(10,101,None,{}), # An imported author is not a deal assignee.
        103:(10,101,777,{'responsible_id':None}),
        104:(10,101,None,{'responsible_id':'88'}),
        105:(10,101,999,{}),
        106:(20,201,None,{}),
        107:(10,101,777,{}),
        108:(10,101,None,{'responsible_id':'85'}),
    }
    bases={}
    with f['factory']() as conn,conn.cursor() as cur:
        migrate(cur);local_migrate(cur)
        binding=current_binding(cur,A)
        connected=datetime.fromisoformat(binding.connection_generation.split(':',1)[1])
        cur.execute("""UPDATE saas_tenant_workflow_policies SET value=%s::jsonb
          WHERE tenant_id=%s::uuid AND policy_key='members'""",(json.dumps({
            '82':{'pipeline_ids':['10'],'access_scopes':{'deals':{'view':'all'},'tasks':{'view':'all','create':'all','update':'all'}}},
            '88':{'kommo_user_id':777},
          }),A))
        cur.execute('''UPDATE saas_tenant_members SET permissions='["tasks:view","tasks:create","tasks:update","deals:view"]'
          WHERE tenant_id=%s::uuid AND telegram_id=82''',(A,))
        for ident,(pipeline,stage,assignee,fields) in values.items():
            raw={'id':ident,'account_id':100,'updated_at':100,'pipeline_id':pipeline,'status_id':stage,'created_by':777}
            if assignee is not None:
                raw['responsible_user_id']=assignee
            cur.execute("""INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,raw,pipeline_id,status_id,name)
              VALUES(%s::uuid,%s,%s::jsonb,%s,%s,'Synthetic retained deal')
              ON CONFLICT(tenant_id,kommo_lead_id) DO UPDATE SET raw=EXCLUDED.raw""",(A,ident,json.dumps(raw),pipeline,stage))
            observation=observe_page(A,'leads',{'provider':'kommo','account_domain':binding.account_id,'connected_at':connected},
                                     {'_embedded':{'leads':[raw]}}).observation
            record(cur,A,'leads',[{'raw':raw}],observation)
            if fields:
                write(cur,binding,'leads',ident,{'deal_fields':fields})
            bases[ident]={'tenant_id':A,'kommo_lead_id':ident,'raw':raw,'pipeline_id':pipeline,'status_id':stage}
        cur.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid",(A,))
        manager,_=_profiles(cur,A,82)
        owner,_=_profiles(cur,A,11)
        revisions={ident:_offline_feed(cur,owner,base)['feed_task_create_revision'] for ident,base in bases.items()}
        assert 'feed_task_create_revision' not in _offline_feed(cur,manager,bases[106])

    def command(ident, actor, *, revision=True):
        return {'from_deal':{'source':'kommo','id':str(ident)},'text':'Synthetic task from retained deal','due_at':DUE,
                'request_id':str(uuid.uuid4()),**({'offline_revision':revisions[ident]} if revision else {}),**_identity(A,actor)}

    async def scenario():
        async with TestClient(TestServer(_app(f))) as http:
            manager_cookie=f['session'].issue(A,82)
            owner_cookie=f['session'].issue(A,11)
            missing=command(101,82)
            for draft in ({**missing,'offline_revision':'0'*64},command(101,82,revision=False),command(106,82)):
                status,reply=await _post(http,manager_cookie,draft)
                assert status in (403,404,409),reply
            status,first=await _post(http,manager_cookie,missing)
            assert status==200,first
            assert (first['task']['responsible_id'],first['task']['created_by'])==(82,82)
            assert first['linked_deal']==missing['from_deal']
            status,replay=await _post(http,manager_cookie,missing)
            assert status==200 and replay['task']['id']==first['task']['id'],replay
            assert [task['id'] for task in links.linked_tasks(manager,{'kind':'kommo_deal','id':'101'})]==[first['task']['id']]
            status,detail=await _get(http,manager_cookie,actor=82,extra={'task_id':first['task']['id']})
            assert status==200 and detail['task']['related_kommo_deal_id']=='101',detail

            status,cleared=await _post(http,manager_cookie,command(103,82))
            assert status==200 and cleared['task']['responsible_id']==82,cleared
            for ident in (104,107):
                status,denied=await _post(http,manager_cookie,command(ident,82))
                assert status==403 and denied['error']=='forbidden_assignment',denied
                status,preserved=await _post(http,owner_cookie,command(ident,11))
                assert status==200 and preserved['task']['responsible_id']==88,preserved
            for ident in (105,108):
                status,denied=await _post(http,owner_cookie,command(ident,11))
                assert status==409 and denied['error']=='deal_assignee_unavailable',denied
            with f['factory']() as conn:
                conn.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
                  VALUES(%s::uuid,'task_approval','{"creation_requires_admin":true,"self_created_exempt":false}',11)
                  ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,))
            status,approval=await _post(http,manager_cookie,command(101,82))
            assert status==403 and approval['error']=='approval_required',approval
            with f['factory']() as conn:
                conn.execute("""UPDATE saas_tenant_integrations SET status='connected',account_domain='other.invalid'
                 WHERE tenant_id=%s::uuid""",(A,))
            status,old_account=await _post(http,owner_cookie,command(101,11))
            assert status in (403,404,409),old_account

    asyncio.run(scenario())
    assert not f['provider'].calls
