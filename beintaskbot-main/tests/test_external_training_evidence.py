import asyncio
from copy import deepcopy

import pytest

from tenant_external_training_evidence import ExternalEvidence, instagram_snapshot, verify_saved_manifest
from tenant_knowledge_candidates_store import digest
from tenant_linear_policy import TenantLinearError


A='00000000-0000-4000-8000-000000000001'
SOURCE='00000000-0000-4000-8000-000000000002'
CAPTURE={
    'anchor':{'tenant':A,'actor':13,'provider':'instagram','channel_id':SOURCE,
              'conversation_id':'exact-thread','source_revision':'a'*64,
              'acceptance_id':'accept','accepted_us':100,'work_revision':15,
              'agent_id':'agent','agent_name':'Synthetic agent','agent_version':2,'assignment_id':'assigned',
              'assignment_revision':4,'cutoff_us':200},
    'messages':[
        {'id':'remote-in','direction':'incoming','ts':110,'first_seen_us':120,
         'body':'My mail is personal@example.test','role':'customer'},
        {'id':'remote-out','direction':'outgoing','ts':130,'first_seen_us':140,
         'body':'Do not promote this unverified text','role':'unverified'},
    ],
}


@pytest.fixture
def capture(monkeypatch):
    import tenant_instagram_training_capture as mod
    current=deepcopy(CAPTURE)
    async def ok(profile, data, *, cutoff=None):
        return {**current,'digest':digest(current['messages'])}
    monkeypatch.setattr(mod,'capture',ok)
    return current


def snapshot():
    return asyncio.run(instagram_snapshot({},{}))


def test_external_manifest_is_provider_qualified_and_contains_no_raw_chat(capture):
    item=snapshot()
    saved=item.saved_manifest()
    assert 'personal@example.test' not in str(saved) and 'remote-in' not in str(saved)
    assert '[EMAIL]' in item.messages[0]['text']
    assert [m['role'] for m in item.messages]==['customer','unverified']
    assert [x['provider'] for x in saved['refs']]==['instagram','instagram']
    assert verify_saved_manifest(saved,snapshot()).refs==item.refs
    capture['anchor']['source_revision']='b'*64
    assert snapshot().refs[0]['id']!=item.refs[0]['id']
    with pytest.raises(TenantLinearError):
        verify_saved_manifest(saved,snapshot())


@pytest.mark.parametrize('part',['body','role','cutoff','assignment'])
def test_manifest_fails_on_any_drift(capture,part):
    saved=snapshot().saved_manifest()
    if part=='body':capture['messages'][0]['body']='Changed'
    if part=='role':capture['messages'][1]['role']='operator'
    if part=='cutoff':capture['anchor']['cutoff_us']+=1
    if part=='assignment':capture['anchor']['assignment_revision']+=1
    with pytest.raises(TenantLinearError,match='training_window_changed'):
        verify_saved_manifest(saved,snapshot())


def test_unsealed_input_no_customer_and_oversize_fail_closed(capture):
    with pytest.raises(TenantLinearError):
        ExternalEvidence(None,{},(),(),'').saved_manifest()
    incoming=capture['messages'].pop(0)
    with pytest.raises(TenantLinearError):
        snapshot()
    capture['messages'].insert(0,{**incoming,'body':'X'*13000})
    with pytest.raises(TenantLinearError) as error:
        snapshot()
    assert error.value.status==413


@pytest.mark.parametrize('change',[False,True])
def test_sealed_instagram_uses_existing_ledger_and_never_creates_crm_messages(ready,monkeypatch,change):
    import json
    from uuid import uuid4
    import tenant_instagram_training_capture as ig
    import tenant_external_training_evidence as ext
    import tenant_knowledge_candidates_service as service
    import tenant_knowledge_candidates_store as store
    import tenant_ai_agent_run_store as runs
    from tenant_external_training_evidence import _seal_instagram,scope_submission
    from test_knowledge_candidates import model_card
    from test_tenant_support_inbox import A as TENANT,AGENT,PROFILE

    db,generate,_=ready
    monkeypatch.setenv('INSTAGRAM_INBOX_ENABLED','1')
    monkeypatch.setenv('INSTAGRAM_TENANT_ID',TENANT)
    monkeypatch.setenv('INSTAGRAM_SOURCE_ID',SOURCE)
    captured=deepcopy(CAPTURE)
    captured['anchor'].update(tenant=TENANT,actor=11,agent_id=AGENT,agent_version=1)
    actual_version=db.execute("SELECT version FROM saas_ai_agents WHERE id=%s",(AGENT,))[0]['version']
    captured['anchor']['agent_version']=actual_version
    captured['proof']={'peer_id':'synthetic-peer','generation':'a'*32}
    captured['digest']=digest(captured['messages'])
    db.commit()
    current=dict(captured['anchor'])
    monkeypatch.setattr(ig,'validate_anchor',lambda *args:dict(current))
    reserve=pytest.importorskip('tenant_ai_spend_budget')
    charged=[]
    monkeypatch.setattr(reserve,'reserve',lambda cur,tenant,key,op,model,*a,**kw:charged.append((tenant,key,op,model)))
    monkeypatch.setattr(reserve,'settle',lambda *a,**kw:None)
    monkeypatch.setattr(runs,'knowledge_context',lambda *a,**kw:[])
    def result(*args,**kwargs):
        if change:
            current['assignment_revision']+=1
        card=model_card(('m1','m2'),confirmed=False)
        card['operator_actions']=['Do not promote this unverified text']
        return (json.dumps({'suitable':True,'reason':'Reusable guidance','cards':[card]}),
                {'input_tokens':40,'output_tokens':20,'total_tokens':60})
    generate.side_effect=result
    source=scope_submission(PROFILE,_seal_instagram(captured))
    cmd={'request_id':str(uuid4()),'provider':'instagram','channel_id':SOURCE,
         'conversation_id':'exact-thread'}
    counts=db.execute("SELECT count(*) AS n FROM saas_crm_messages");db.commit()
    with pytest.raises(TenantLinearError):
        service.prepare(PROFILE,cmd)
    if change:
        with pytest.raises(TenantLinearError,match='training_window_changed'):
            service.analyze(source,cmd)
        assert db.execute("SELECT status FROM saas_knowledge_extractions WHERE id=%s",(cmd['request_id'],))[0]['status']=='failed'
        assert db.execute("SELECT id FROM saas_knowledge_candidates")==[]
    else:
        reply=service.analyze(source,cmd)
        assert reply['request']['route']['provider']=='instagram'
        assert 'external_training_manifest' not in reply['request']['route']
        assert len(reply['candidates'])==1
        card=reply['candidates'][0]
        assert card['operator_actions']==[] and card['training_target']['agent_id']==AGENT
        assert card['source_customer_proven'] is True
        assert service.analyze(source,cmd)['request']['id']==reply['request']['id']
        with pytest.raises(TenantLinearError):
            store.request_detail(PROFILE,cmd['request_id'])
        with pytest.raises(TenantLinearError):
            store.detail(PROFILE,card['id'])

        async def verify(_profile, _route):
            return {'source_revision':captured['anchor']['source_revision']}
        async def fetch(_profile,_data,*,cutoff=None,names=()):
            assert cutoff is not None
            return _seal_instagram(captured)
        monkeypatch.setattr('tenant_external_dialog_route.verify',verify)
        monkeypatch.setattr(ext,'instagram_snapshot',fetch)
        monkeypatch.setattr(ext,'require_reviewer_route',lambda *a:None)
        reviewer=asyncio.run(ext.read_for_candidate(PROFILE,card['id']))
        assert ext.is_review(reviewer)
        details=store.detail(reviewer,card['id'])
        assert details['candidate']['boundary_summary']['message_count']==2
        assert details['evidence'][0]['provider']=='instagram'
        with pytest.raises(TenantLinearError):
            store.mutate(reviewer,card['id'],{'expected_version':card['version'],'agent_ids':[str(uuid4())]},'publish_guidance')
        current['assignment_revision']+=1
        with pytest.raises(TenantLinearError):
            store.mutate(reviewer,card['id'],{'expected_version':card['version'],'agent_ids':[AGENT]},'publish_guidance')
        current['assignment_revision']-=1
        published=store.mutate(reviewer,card['id'],{'expected_version':card['version'],'agent_ids':[AGENT]},'publish_guidance')
        assert published['candidate']['status']=='knowledge_published'
    assert generate.call_count==1 and len(charged)==1
    assert db.execute("SELECT count(*) AS n FROM saas_crm_messages")==counts
    assert db.execute("SELECT provider FROM saas_tenant_webhook_events WHERE event_type='knowledge_extraction'") == [{'provider':'instagram'}]
    knowledge=db.execute("SELECT agent_id::text FROM saas_ai_knowledge_sources")
    assert knowledge==([] if change else [{'agent_id':AGENT}])
    persisted=db.execute("SELECT route,source_refs FROM saas_knowledge_extractions WHERE id=%s",(cmd['request_id'],))
    assert 'personal@example.test' not in str(persisted) and 'remote-in' not in str(persisted)


from test_knowledge_candidates import ready,db,database


def test_instagram_http_submit_reuses_cutoff_and_owner_get_revalidates(ready,monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone
    from logging import getLogger
    from uuid import uuid4
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    import tenant_external_training_evidence as ext
    import tenant_instagram_training_capture as ig
    from tenant_knowledge_candidates_api import handler
    from test_knowledge_candidates import model_card
    from test_tenant_support_inbox import A as tenant,AGENT,PROFILE

    db,generate,_=ready
    for key,value in {'INSTAGRAM_INBOX_ENABLED':'1','INSTAGRAM_TENANT_ID':tenant,'INSTAGRAM_SOURCE_ID':SOURCE}.items():
        monkeypatch.setenv(key,value)
    base='https://operator.test'
    captured=deepcopy(CAPTURE)
    captured['proof']={'peer_id':'synthetic-peer','generation':'a'*32}
    captured['anchor'].update(tenant=tenant,actor=11,agent_id=AGENT,
        agent_version=db.execute("SELECT version FROM saas_ai_agents WHERE id=%s",(AGENT,))[0]['version'])
    captured['digest']=digest(captured['messages'])
    db.commit()
    cutoffs=[]
    current={}
    stale=False
    epoch=datetime(1970,1,1,tzinfo=timezone.utc)
    async def fetch(profile,route,*,cutoff=None,names=()):
        assert profile['telegram_id']==11 and route['conversation_id']=='exact-thread'
        assert epoch<cutoff<=datetime.now(timezone.utc)+timedelta(seconds=1)
        cutoffs.append(cutoff)
        item=deepcopy(captured)
        item['anchor']['cutoff_us']=(cutoff-epoch)//timedelta(microseconds=1)
        if stale:
            item['anchor']['assignment_revision']+=1
        current.update(item['anchor'])
        return ext._seal_instagram(item)
    async def verify(_profile,_route): return {'source_revision':'a'*64}
    monkeypatch.setattr(ext,'instagram_snapshot',fetch)
    monkeypatch.setattr(ig,'validate_anchor',lambda *args:dict(current))
    monkeypatch.setattr('tenant_external_dialog_route.verify',verify)
    monkeypatch.setattr(ext,'require_reviewer_route',lambda *a:None)
    monkeypatch.setattr('tenant_ai_spend_budget.reserve',lambda *a,**kw:None)
    monkeypatch.setattr('tenant_ai_spend_budget.settle',lambda *a,**kw:None)
    generate.return_value=(json.dumps({'suitable':True,'reason':'Approved training available',
        'cards':[model_card(('m1','m2'),confirmed=False)]}),{'input_tokens':40,'output_tokens':20,'total_tokens':60})
    cmd={'provider':'instagram','channel_id':SOURCE,'conversation_id':'exact-thread','source_revision':'a'*64,
         'request_id':str(uuid4()),'lead_id':0,'expected_tenant_id':tenant,'expected_user_id':11}
    expected='?expected_tenant_id='+tenant+'&expected_user_id=11'
    app=web.Application()
    member=lambda _:PROFILE
    log=getLogger('test.training')
    app.router.add_post('/submit',handler(member,base,log,'operator_episode_submit'))
    app.router.add_get('/cases',handler(member,base,log))
    app.router.add_get('/cases/{candidate_id}',handler(member,base,log,'candidate'))
    app.router.add_post('/cases/{candidate_id}/publish',handler(member,base,log,'publish_guidance'))
    async def sequence():
        nonlocal stale
        async with TestClient(TestServer(app)) as client:
            bad=await client.post('/submit',json=cmd,headers={'Origin':'https://other.test'})
            assert bad.status==403 and not cutoffs
            bad=await client.post('/submit',json={**cmd,'capture_until':'forged'},headers={'Origin':base})
            assert bad.status==400 and not cutoffs
            sent=await client.post('/submit',json=cmd,headers={'Origin':base})
            result=await sent.json()
            assert sent.status==200,result
            receipt=result['result']
            assert receipt['request']['execution_status']=='completed' and receipt['candidate_count']==1
            assert 'exact-thread' not in str(receipt)
            await asyncio.sleep(.01)
            retry=await client.post('/submit',json=cmd,headers={'Origin':base})
            assert retry.status==200 and (await retry.json())['result']['already_submitted'] is True
            assert len(cutoffs)==2 and cutoffs[0]==cutoffs[1] and generate.call_count==1
            rows=(await (await client.get('/cases'+expected)).json())['result']['candidates']
            assert len(rows)==1 and rows[0]['external_training_review'] is True
            assert 'Нет связи' not in str(rows) and 'exact-thread' not in str(rows)
            url='/cases/'+rows[0]['id']
            response=await client.get(url+expected)
            detail=(await response.json())['result']
            assert detail['candidate']['training_target']['agent_id']==AGENT
            assert all(row['provider']=='instagram' for row in detail['evidence'])
            body={'expected_version':detail['candidate']['version'],'agent_ids':[AGENT],
                  'expected_tenant_id':tenant,'expected_user_id':11}
            stale=True
            assert (await client.get(url+expected)).status==409
            assert (await client.post(url+'/publish',json=body,headers={'Origin':base})).status==409
            stale=False
            published=await client.post(url+'/publish',json=body,headers={'Origin':base})
            assert published.status==200, await published.text()
            assert (await published.json())['result']['candidate']['status']=='knowledge_published'
    asyncio.run(sequence())
    assert generate.call_count==1
    assert db.execute("SELECT agent_id::text FROM saas_ai_knowledge_sources")==[{'agent_id':AGENT}]
