"""Synthetic SQL and HTTP tests: no real gateway, customer messages or AI calls."""
import asyncio
import json
import logging
import uuid
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from test_tenant_support_inbox import database,db,A,B,CA,PROFILE
import tenant_external_dialog_documents as documents
import tenant_external_dialog_route as routes
from tenant_linear_policy import TenantLinearError
from tenant_crm_native_access import CRMAccessError

ACCOUNT=str(uuid.UUID(int=8801))
ROUTE={'provider':'tiktok','channel_id':ACCOUNT,'conversation_id':'synthetic-thread','lead_id':0}


@pytest.fixture
def external(db,monkeypatch):
    monkeypatch.setattr(documents,'_connect',lambda:db)
    import tenant_crm_native_companies as companies
    monkeypatch.setattr(companies,'_connect',lambda:db)
    monkeypatch.setenv('TIKTOK_PILOT_ENABLED','1');monkeypatch.setenv('TIKTOK_PILOT_TENANT_ID',A)
    monkeypatch.setenv('TIKTOK_PILOT_ACCOUNT_ID',ACCOUNT)
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name) VALUES(%s::uuid,'external','External')",(A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s::uuid,'external','new','New')",(A,));db.commit()
    return db,routes.attest(ROUTE,{'thread':ROUTE['conversation_id'],'peer':'synthetic-peer','generation':'a'*32,'confirmed_phone':'+994700000001','phone_origin':'tiktok_contact_card'})


def create(f,kind,fields,**extra):
    db,proof=f
    data={'action':'create','kind':kind,'fields':fields,'request_id':str(uuid.uuid4()),'expected_route_revision':proof['source_revision'],**extra}
    return documents.operate(PROFILE,proof,data),data


def test_zernio_deal_keeps_origin_without_creating_contact(external, monkeypatch):
    db, proof = external
    import tenant_zernio_task_origin
    proof = {**proof, 'confirmed_phone': ''}
    def authorize(cur, profile, origin, *, write=False):
        if origin['source_revision'] != proof['source_revision']:
            raise TenantLinearError('task_origin_unavailable', 404)
        return proof
    monkeypatch.setattr(tenant_zernio_task_origin, 'authorize', authorize)
    before = db.execute('SELECT id FROM saas_crm_native_contacts ORDER BY id')
    command = {'action':'create','kind':'deal','request_id':str(uuid.uuid4()),
               'expected_route_revision':proof['source_revision'],
               'fields':{'title':'Zernio deal','pipeline_id':'external','stage_id':'new'}}
    created = documents.operate(PROFILE, proof, command, zernio=True)
    replay = documents.operate(PROFILE, proof, command, zernio=True)
    assert replay['id'] == created['id'] and not replay['created']
    assert db.execute('SELECT id FROM saas_crm_native_contacts ORDER BY id') == before
    row = db.execute('SELECT contact_id,dialog_phone FROM saas_crm_native_deals WHERE id=%s', (created['id'],))[0]
    assert row == {'contact_id':None,'dialog_phone':''}
    result = documents.operate(PROFILE, proof, {'action':'list'}, zernio=True)
    assert [str(row['id']) for row in result['documents']['deals']] == [created['id']]
    with pytest.raises(TenantLinearError, match='task_origin_unavailable'):
        documents.operate(PROFILE, {**proof,'source_revision':'f'*64}, command, zernio=True)


def test_all_document_types_inherit_exact_route_without_connect_or_ai(external):
    db,proof=external
    before=db.execute('SELECT * FROM saas_crm_messages ORDER BY id');db.commit()
    company,_=create(external,'company',{'name':'Synthetic company'})
    contact,_=create(external,'contact',{'name':'Synthetic contact'})
    deal,_=create(external,'deal',{'title':'Synthetic deal','pipeline_id':'external','stage_id':'new'})
    task,_=create(external,'task',{'deal_id':deal['id'],'text':'Synthetic task','responsible_id':11})
    ticket,_=create(external,'ticket',{'title':'Synthetic case','description':'Synthetic issue'})
    result=documents.operate(PROFILE,proof,{'action':'list'})
    assert all(len(result['documents'][key])==1 for key in ('companies','contacts','deals','tasks','tickets'))
    assert db.execute('SELECT company_id::text AS company FROM saas_crm_native_contacts WHERE id=%s::uuid',(contact['id'],))[0]['company']==company['id']
    assert db.execute('SELECT contact_id::text AS contact,company_id::text AS company FROM saas_crm_native_deals WHERE id=%s::uuid',(deal['id'],))[0]=={'contact':contact['id'],'company':company['id']}
    case=db.execute('SELECT channel_id,conversation_id,external_route_id FROM saas_support_tickets WHERE id=%s::uuid',(ticket['id'],))[0]
    assert case['channel_id'] is None and case['conversation_id'] is None and case['external_route_id']
    assert not db.execute('SELECT 1 FROM saas_connect_channels WHERE connect_channel_id=%s::uuid',(ACCOUNT,))
    assert db.execute('SELECT * FROM saas_crm_messages ORDER BY id')==before
    assert not db.execute('SELECT * FROM saas_ai_agent_jobs')
    assert not db.execute('SELECT * FROM saas_ai_conversation_state')
    import tenant_support_inbox_store as inbox
    page=inbox.listing(PROFILE,search='Synthetic case')
    assert [(row['id'],row['channel_name']) for row in page['tickets']]==[(ticket['id'],'TikTok')]
    assert page['unresolved_count']>=1
    archived=inbox.detail(PROFILE,ticket['id'])['ticket']
    assert archived['original_description']=='Synthetic issue'
    assert archived['dialog_unavailable'] is True and 'external_dialog' not in archived
    assert db.execute('SELECT external_route_id FROM saas_support_tickets WHERE id=%s::uuid',(ticket['id'],))[0]['external_route_id']==case['external_route_id']
    assert len(documents.operate(PROFILE,proof,{'action':'list'})['documents']['tickets'])==1
    # A format used by Zernio is never labeled a retired browser link here.
    db.execute("UPDATE saas_external_dialog_routes SET thread_id=%s WHERE tenant_id=%s AND id=%s",
               ('zernio:'+str(uuid.uuid4())+':'+'a'*64,A,case['external_route_id']))
    db.commit()
    assert 'dialog_unavailable' not in inbox.detail(PROFILE,ticket['id'])['ticket']


@pytest.mark.parametrize('provider', ['tiktok', 'instagram'])
def test_social_case_detail_exposes_owner_delete_and_removes_case(external, provider):
    db, _ = external
    ticket, _ = create(external, 'ticket', {'title':'Social case','description':'Synthetic issue'})
    db.execute("""UPDATE saas_external_dialog_routes SET provider=%s WHERE tenant_id=%s
      AND id=(SELECT external_route_id FROM saas_support_tickets WHERE tenant_id=%s AND id=%s)""",
      (provider,A,A,ticket['id']))
    db.commit()
    import tenant_support_inbox_store as inbox
    result = inbox.detail(PROFILE,ticket['id'])
    assert result['ticket']['channel_name'] == {'tiktok':'TikTok','instagram':'Instagram'}[provider]
    assert result['capabilities'] == {'update':False,'delete':True}
    assert inbox.delete(PROFILE,ticket['id']) == {'id':ticket['id'],'deleted':True}
    assert not inbox.listing(PROFILE,search='Social case')['tickets']


def test_task_from_tiktok_dialog_is_visible_in_crm_after_reopen(external):
    from tenant_crm_native_tasks import create_task,NativeTaskAccessError
    db,proof=external
    origin={'kind':'dialog',**{k:ROUTE[k] for k in ('provider','channel_id','conversation_id')}}
    args=dict(created_by=11,actor_id=11,idempotency_key=str(uuid.uuid4()),origin=origin,connection=db)
    task=create_task(A,None,'Dialog task',11,route_proof=proof,**args)
    assert create_task(A,None,'Dialog task',11,route_proof=proof,**args)['id']==task['id']
    for _ in range(2):
        tasks=documents.operate(PROFILE,proof,{'action':'list'})['documents']['tasks']
        assert [str(t['id']) for t in tasks]==[str(task['id'])]
        card=documents.operate(PROFILE,proof,{'action':'read','kind':'task','id':str(task['id'])})
        assert card['document']['text']=='Dialog task'
    other=routes.attest(ROUTE,{'thread':ROUTE['conversation_id'],'peer':'synthetic-peer','generation':'b'*32})
    assert not documents.operate(PROFILE,other,{'action':'list'})['documents']['tasks']
    with pytest.raises(NativeTaskAccessError):
        create_task(A,None,'Dialog task',11,route_proof=other,**args)


def test_create_retry_and_request_conflict(external):
    db,proof=external
    first,data=create(external,'contact',{'name':'Retry'})
    retry=documents.operate(PROFILE,proof,data)
    assert retry['id']==first['id'] and not retry['created']
    with pytest.raises(TenantLinearError,match='request_id_conflict'):
        documents.operate(PROFILE,proof,{**data,'fields':{'name':'Changed'}})
    assert db.execute('SELECT count(*) AS n FROM saas_crm_native_contacts')[0]['n']==1


def test_relation_failure_rolls_back_native_create_and_request(external,monkeypatch):
    db,_=external
    def fail(*args,**kwargs):raise RuntimeError('synthetic relation failure')
    monkeypatch.setattr(documents,'_inherit',fail)
    with pytest.raises(RuntimeError):create(external,'contact',{'name':'Must rollback'})
    assert not db.execute('SELECT * FROM saas_crm_native_contacts')
    assert not db.execute('SELECT * FROM saas_external_dialog_documents')
    assert not db.execute('SELECT * FROM saas_external_document_requests')


@pytest.mark.parametrize('change',[{'channel_id':str(uuid.UUID(int=8802))},{'provider':'instagram'},{'conversation_id':'other-thread'},{'generation':'b'*32}])
def test_other_route_or_reconnect_cannot_read_old_documents(external,change):
    _,proof=external
    item,_=create(external,'contact',{'name':'Scoped'})
    if 'generation' in change:
        other=routes.attest(ROUTE,{'thread':ROUTE['conversation_id'],'peer':'synthetic-peer','generation':change['generation']})
    else:other={**proof,**change}
    with pytest.raises(TenantLinearError):documents.operate(PROFILE,other,{'action':'read','kind':'contact','id':item['id']})


def test_tenant_and_revocation_rechecked_from_database(external):
    db,proof=external
    with pytest.raises(TenantLinearError):documents.operate({'tenant_id':B,'telegram_id':22},proof,{'action':'list'})
    db.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid AND telegram_id=11',(A,));db.commit()
    with pytest.raises(TenantLinearError):documents.operate(PROFILE,proof,{'action':'list'})


def test_confirmed_number_only_and_no_whatsapp_identity_writes(external):
    db,proof=external
    jid='994700000001@s.whatsapp.net'
    db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,conversation_kind) VALUES(%s::uuid,%s::uuid,%s,9901,'contact')",(A,CA,jid));db.commit()
    assert len(documents.operate(PROFILE,proof,{'action':'list'})['whatsapp'])==1
    unknown=routes.attest(ROUTE,{'thread':ROUTE['conversation_id'],'peer':'synthetic-peer','generation':'a'*32,'confirmed_phone':'+994700000001','phone_origin':'message_text'})
    assert not unknown['confirmed_phone']
    assert not documents.operate(PROFILE,unknown,{'action':'list'})['whatsapp']
    assert not db.execute('SELECT * FROM saas_connect_direct_identities')


def test_contextual_read_does_not_expand_global_or_transitive_rights(external,monkeypatch):
    db,proof=external
    company,_=create(external,'company',{'name':'Related hidden company'})
    deal,_=create(external,'deal',{'title':'Visible root','pipeline_id':'external','stage_id':'new'})
    other=str(uuid.uuid4())
    db.execute("INSERT INTO saas_crm_native_companies(id,tenant_id,name,access_responsible_id) VALUES(%s::uuid,%s::uuid,'Unrelated',11)",(other,A))
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions) VALUES(%s::uuid,33,'admin','Synthetic admin','[\"dialogs\",\"deals\"]')",(A,))
    db.execute('UPDATE saas_crm_native_deals SET access_responsible_id=33 WHERE id=%s::uuid',(deal['id'],))
    matrix={'deals':{'view':'self'},'companies':{'view':'none'},'customers':{'view':'none'},'support':{'view':'none'},'tasks':{'view':'none'}}
    db.execute("INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s::uuid,'members',%s::jsonb)",(A,json.dumps({'33':{'access_scopes':matrix}})))
    from tenant_tiktok_source import policy_key
    db.execute('INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s::uuid,%s,%s::jsonb)',(A,policy_key(ACCOUNT),json.dumps({'employee_ids':[33]})));db.commit()
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    user={'tenant_id':A,'telegram_id':33}
    result=documents.operate(user,proof,{'action':'read','kind':'company','id':company['id'],'parent_document':{'kind':'deal','id':deal['id']}})
    assert str(result['document']['id'])==company['id'] and result['document']['actions']['update'] is False
    with pytest.raises((CRMAccessError,TenantLinearError)):
        documents.operate(user,proof,{'action':'read','kind':'company','id':other,'parent_document':{'kind':'company','id':company['id']}})
    from tenant_crm_native_companies import get_company
    with pytest.raises(CRMAccessError):get_company(A,company['id'],actor_id=33)


def test_http_checks_origin_context_and_calls_attested_route(external,monkeypatch):
    db,proof=external
    from tenant_dialog_internal_comments import provision_schema
    with db.cursor() as cur:provision_schema(cur)
    db.commit()
    import tenant_external_dialog_documents_api as api
    profile={**PROFILE,'role':'owner','active':True,'tenant_status':'active'}
    async def verify(p,data):assert data==ROUTE;return proof
    monkeypatch.setattr(api,'verify',verify)
    async def run():
        app=web.Application();app.router.add_post('/documents',api.handler(lambda _:profile,'https://crm.test',logging.getLogger(__name__)))
        payload={'route':ROUTE,'action':'list','expected_tenant_id':A,'expected_user_id':11}
        async with TestClient(TestServer(app)) as client:
            assert (await client.post('/documents',json=payload)).status==403
            assert (await client.post('/documents',json={**payload,'expected_tenant_id':B},headers={'Origin':'https://crm.test'})).status==409
            response=await client.post('/documents',json=payload,headers={'Origin':'https://crm.test'})
            assert response.status==200,await response.text()
            import tenant_zernio_task_origin
            def authorize(cur,profile,origin,*,write=False,internal_comment=False):
                assert write and origin['source_revision']==proof['source_revision']
                return {**proof,'confirmed_phone':'','can_comment':internal_comment}
            monkeypatch.setattr(tenant_zernio_task_origin,'authorize',authorize)
            zernio={**payload,'action':'zernio_create_deal','expected_route_revision':proof['source_revision'],
                    'request_id':str(uuid.uuid4()),
                    'fields':{'title':'Direct deal','pipeline_id':'external','stage_id':'new'}}
            headers={'Origin':'https://crm.test'}
            response=await client.post('/documents',json=zernio,headers=headers)
            assert response.status==200,await response.text()
            assert (await response.json())['result']['created'] is True
            response=await client.post('/documents',json={**zernio,'contact_id':str(uuid.uuid4())},headers=headers)
            assert response.status==400
            note={'route':ROUTE,'action':'zernio_comment','expected_tenant_id':A,'expected_user_id':11,
                  'expected_route_revision':proof['source_revision'],'request_id':str(uuid.uuid4()),
                  'fields':{'note':'Private API note'}}
            response=await client.post('/documents',json=note,headers=headers)
            assert response.status==200,await response.text()
            assert (await response.json())['result']['notes'][0]['note']=='Private API note'
    asyncio.run(run())


def test_proof_fails_closed_without_generation_and_exact_peer():
    with pytest.raises(TenantLinearError):routes.attest(ROUTE,{'thread':'wrong','peer':'peer','generation':'a'*32})
    with pytest.raises(TenantLinearError):routes.attest(ROUTE,{'thread':ROUTE['conversation_id'],'peer':'peer'})
    with pytest.raises(TenantLinearError):routes.route_key({**ROUTE,'provider':'unregistered'})


def test_stale_revision_and_unrelated_task_deal_do_not_create(external):
    db,proof=external
    with pytest.raises(TenantLinearError,match='external_route_changed'):
        create(external,'contact',{'name':'Stale'},expected_route_revision='old')
    with pytest.raises(TenantLinearError,match='task_deal_not_in_route'):
        create(external,'task',{'deal_id':str(uuid.uuid4()),'text':'Unrelated','responsible_id':11})
    assert not db.execute('SELECT * FROM saas_external_document_requests')
    assert not db.execute('SELECT * FROM saas_crm_native_contacts')


def test_source_policy_revocation_rechecked(external):
    db,proof=external
    from tenant_tiktok_source import policy_key
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions) VALUES(%s::uuid,33,'admin','Synthetic','[\"dialogs\"]')",(A,))
    db.execute('INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s::uuid,%s,%s::jsonb)',
      (A,policy_key(ACCOUNT),json.dumps({'employee_ids':[33]})));db.commit()
    user={'tenant_id':A,'telegram_id':33}
    assert documents.operate(user,proof,{'action':'list'})['documents']['deals']==[]
    db.execute("UPDATE saas_tenant_workflow_policies SET value='{}'::jsonb WHERE tenant_id=%s::uuid AND policy_key=%s",(A,policy_key(ACCOUNT)));db.commit()
    with pytest.raises(TenantLinearError):documents.operate(user,proof,{'action':'list'})


def test_notes_and_standalone_task_keep_exact_origin(external):
    from tenant_dialog_internal_comments import provision_schema
    db,proof=external
    with db.cursor() as cur:
        provision_schema(cur)
    db.commit()
    payload={'action':'comment','fields':{'note':'Staff only'},'request_id':str(uuid.uuid4()),
             'expected_route_revision':proof['source_revision']}
    assert len(documents.operate(PROFILE,proof,payload)['notes'])==1
    assert len(documents.operate(PROFILE,proof,payload)['notes'])==1
    other=routes.attest(ROUTE,{'thread':ROUTE['conversation_id'],'peer':'synthetic-peer','generation':'b'*32})
    assert documents.operate(PROFILE,other,{'action':'notes'})['notes']==[]
    with pytest.raises(TenantLinearError):
        documents.operate(PROFILE,other,payload)
    task,_=create(external,'task',{'text':'Standalone','responsible_id':11})
    stored=db.execute('SELECT deal_id,origin FROM saas_crm_native_tasks WHERE id=%s::uuid',(task['id'],))[0]
    assert stored['deal_id'] is None and stored['origin']['conversation_id']==ROUTE['conversation_id']


def test_zernio_internal_comment_is_private_and_source_bound(external,monkeypatch):
    from tenant_dialog_internal_comments import provision_schema
    import tenant_zernio_task_origin
    db,proof=external
    with db.cursor() as cur:provision_schema(cur)
    db.commit()
    monkeypatch.setattr(tenant_zernio_task_origin,'authorize',lambda cur,profile,origin,write=False,internal_comment=False:{**origin,'can_comment':internal_comment})
    before=db.execute('SELECT id FROM saas_crm_messages ORDER BY id')
    command={'action':'comment','request_id':str(uuid.uuid4()),'fields':{'note':'TikTok staff only'},
             'expected_route_revision':proof['source_revision']}
    result=documents.operate({**PROFILE,'display_name':'Operator'},proof,command,zernio=True)
    assert result['route_revision']==proof['source_revision']
    assert result['notes'][0]['note']=='TikTok staff only'
    assert result['notes'][0]['employee_name']
    assert documents.operate(PROFILE,proof,{'action':'notes'},zernio=True)['notes']==result['notes']
    assert db.execute('SELECT id FROM saas_crm_messages ORDER BY id')==before
    other=routes.attest(ROUTE,{'thread':ROUTE['conversation_id'],'peer':'synthetic-peer','generation':'b'*32})
    assert documents.operate(PROFILE,other,{'action':'notes'},zernio=True)['notes']==[]


def test_tiktok_created_task_and_deal_appear_as_generic_events(external,monkeypatch):
    import tenant_zernio_task_origin
    db,proof=external
    monkeypatch.setattr(tenant_zernio_task_origin,'authorize',lambda cur,profile,origin,write=False,internal_comment=False:{**proof,'can_comment':internal_comment})
    task=documents.operate(PROFILE,proof,{'action':'create','kind':'task','request_id':str(uuid.uuid4()),
        'expected_route_revision':proof['source_revision'],'fields':{'text':'Synthetic task','responsible_id':11}},zernio=True)
    deal=documents.operate(PROFILE,proof,{'action':'create','kind':'deal','request_id':str(uuid.uuid4()),
        'expected_route_revision':proof['source_revision'],
        'fields':{'title':'Synthetic deal','pipeline_id':'external','stage_id':'new'}},zernio=True)
    result=documents.operate(PROFILE,proof,{'action':'notes'},zernio=True)
    assert {event['kind'] for event in result['system_events']}=={'crm_task_created','crm_deal_created'}
    assert all(set(event)=={'id','kind','at'} for event in result['system_events'])
    assert task['id'] in repr(result['system_events']) and deal['id'] in repr(result['system_events'])


def test_confirmed_contact_requires_unique_full_phone(external):
    db,proof=external
    def insert():
        contact_id=str(uuid.uuid4())
        db.execute("""INSERT INTO saas_crm_native_contacts (tenant_id,id,display_name,phone,access_responsible_id)
            VALUES(%s::uuid,%s::uuid,'Sample',%s,11)""",(A,contact_id,proof['confirmed_phone']))
        db.commit()
        return contact_id
    contact=insert()
    listed=lambda p: documents.operate(PROFILE,p,{'action':'list'})['documents']['contacts']
    assert [str(r['id']) for r in listed(proof)]==[contact]
    assert listed({**proof,'confirmed_phone':''})==[]
    insert()
    assert listed(proof)==[]
