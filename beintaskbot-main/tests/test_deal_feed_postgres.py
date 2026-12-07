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
    import pytest
    draft=create_deal(A,'','10','101',contact_id=CONTACT,actor_id=11,standard_form=True)
    assert (str(draft['contact_id']),draft['title'])==(CONTACT,'Synthetic task client')
    with pytest.raises(ValueError,match='contact_required'):
        create_deal(A,'','10','101',actor_id=11,standard_form=True)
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
