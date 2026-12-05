import json
from dataclasses import replace
from uuid import uuid4

import pytest

from tenant_linear_policy import TenantLinearError
from tenant_tiktok_training_assignment import binding, browser_revision, manage, normalize, pin_click
from test_tenant_support_inbox import A, B, AGENT, db, database, seed_job

SOURCE='00000000-0000-4000-8000-000000000201'
GEN='a'*32
OWNER={'tenant_id':A,'telegram_id':11,'role':'owner','active':True}


def sample():
    return {'thread':'fixture','generation':GEN,'peer':'peer','work_revision':5,'accepted_us':1700000000123456}


def test_exact_assignment_proof_only_accepts_strict_typed_route():
    accepted=normalize(A,SOURCE,'fixture',11,sample())
    assert replace(accepted,work_revision=6).source_revision==accepted.source_revision
    assert replace(accepted,work_revision=6).work_stamp!=accepted.work_stamp
    assert replace(accepted,peer='other').source_revision!=accepted.source_revision
    for change in ({'thread':'other'},{'accepted_us':True},{'peer':'/'},{'generation':'abc'},{'work_revision':0},{'body':'unexpected'}):
        with pytest.raises(TenantLinearError):
            normalize(A,SOURCE,'fixture',11,{**sample(),**change})


def test_exact_owner_write_replay_and_relink_do_not_move_binding(db,monkeypatch):
    monkeypatch.setenv('TIKTOK_PILOT_ENABLED','1')
    monkeypatch.setenv('TIKTOK_PILOT_TENANT_ID',A)
    monkeypatch.setenv('TIKTOK_PILOT_ACCOUNT_ID',SOURCE)
    seed_job(db)
    accepted=normalize(A,SOURCE,'fixture',11,sample())
    data={'provider':'tiktok','channel_id':SOURCE,'conversation_id':'fixture'}
    with db.cursor() as cur:
        cur.execute("UPDATE saas_ai_agents SET scopes=%s::jsonb WHERE id=%s",
                    (json.dumps([{'provider':'tiktok','channel_id':SOURCE}]),AGENT))
        opts=manage(cur,OWNER,data,accepted)
        assert [row['id'] for row in opts['agents']]==[AGENT]
        assert opts['current_agent_id'] is None
        payload={**data,'route_revision':opts['route_revision'],'expected_revision':opts['revision'],
                 'request_id':str(uuid4()),'agent_id':AGENT}
        expected=manage(cur,OWNER,payload,accepted,write=True)
        assert expected['agent_id']==AGENT and not expected['automatic_replies_enabled']
        assert manage(cur,OWNER,payload,accepted,write=True)['replayed']
        assert binding(cur,replace(accepted,generation='b'*32))=={}
        for changed in (replace(accepted,generation='b'*32),replace(accepted,work_revision=6),
                        replace(accepted,actor='12'),replace(accepted,tenant=B)):
            with pytest.raises(TenantLinearError):
                manage(cur,OWNER,payload,changed,write=True)
        with pytest.raises(TenantLinearError):
            manage(cur,OWNER,{**payload,'agent_id':str(uuid4())},accepted,write=True)
        for_ui={**data,'lead_id':0,'source_revision':browser_revision(accepted)}
        click_id=str(uuid4())
        pinned=pin_click(cur,OWNER,for_ui,accepted,click_id,received_us=accepted.accepted_us+100)
        later=pin_click(cur,OWNER,for_ui,accepted,click_id,received_us=accepted.accepted_us+1000)
        assert later==pinned and pinned['cutoff_us']==accepted.accepted_us+100
        assert pinned['agent_id']==AGENT
        assert not ({'peer','body','messages'} & pinned.keys())
        with pytest.raises(TenantLinearError,match='training_tiktok_click_changed'):
            pin_click(cur,OWNER,for_ui,replace(accepted,work_revision=6),click_id,received_us=accepted.accepted_us+5000)


def test_operator_bridge_rejects_stale_browser_route_before_database(monkeypatch):
    import asyncio
    from tenant_tiktok_training_assignment import operator_manage
    accepted=normalize(A,SOURCE,'fixture',11,sample())
    reads=[]
    async def gateway(profile,source,thread):
        reads.append((profile,source,thread))
        return accepted
    monkeypatch.setattr('tenant_tiktok_api.fetch_training_assignment',gateway)
    async def inaccessible(*args,**kwargs):
        raise AssertionError('stale browser scope must not touch the database')
    monkeypatch.setattr('worker_crm_capacity.session_io.run',inaccessible)
    route={'provider':'tiktok','channel_id':SOURCE,'conversation_id':'fixture','lead_id':'0',
           'expected_route_revision':'stale'}
    with pytest.raises(TenantLinearError,match='external_route_changed'):
        asyncio.run(operator_manage(OWNER,route,write=True))
    assert reads==[(OWNER,SOURCE,'fixture')]
    with pytest.raises(TenantLinearError,match='invalid_external_route'):
        asyncio.run(operator_manage(OWNER,{**route,'lead_id':41}))
    assert reads==[(OWNER,SOURCE,'fixture')]


def test_capture_waits_without_widening_and_checks_live_native_identity(db,monkeypatch):
    import asyncio
    from datetime import datetime,timedelta,timezone
    from tenant_external_training_evidence import attached,route_authority,submit_tiktok
    from tenant_tiktok_training_capture import messages
    import tenant_tiktok_training_capture as capture

    monkeypatch.setenv('TIKTOK_PILOT_ENABLED','1')
    monkeypatch.setenv('TIKTOK_PILOT_TENANT_ID',A)
    monkeypatch.setenv('TIKTOK_PILOT_ACCOUNT_ID',SOURCE)
    monkeypatch.setattr('tenant_knowledge_candidates_store._connect',lambda:db)
    seed_job(db)
    accepted=normalize(A,SOURCE,'fixture',11,sample())
    now=datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(microseconds=accepted.accepted_us+10_000_000)
    micros=accepted.accepted_us+10_000_000
    later=now+timedelta(seconds=15)
    source_revision=browser_revision(accepted)
    route={'provider':'tiktok','lead_id':0,'channel_id':SOURCE,'conversation_id':'fixture','source_revision':source_revision}
    with db.cursor() as cur:
        cur.execute("UPDATE saas_ai_agents SET scopes=%s::jsonb WHERE id=%s",
                    (json.dumps([{'provider':'tiktok','channel_id':SOURCE}]),AGENT))
        opts=manage(cur,OWNER,route,accepted)
        manage(cur,OWNER,{**route,'route_revision':opts['route_revision'],'expected_revision':opts['revision'],
                          'agent_id':AGENT,'request_id':str(uuid4())},accepted,write=True)
    db.commit()
    gateway_reads=[]
    acceptance=[accepted]
    async def assigned(profile,source,thread,*,owner_only):
        assert not owner_only and source==SOURCE and thread=='fixture'
        return acceptance[0]
    monkeypatch.setattr('tenant_tiktok_api.fetch_training_assignment',assigned)
    def raw(cutoff):
        return {'thread':'fixture','generation':GEN,'peer':'peer','operator':'11','revision':5,
                'accepted_us':accepted.accepted_us,'cutoff_us':cutoff,
                'messages':[{'id':'secret provider id','body':'Synthetic question','role':'customer',
                             'ts':micros-9,'first_seen_us':micros-8},
                            {'id':'another','body':'Synthetic outgoing','role':'unverified',
                             'ts':micros-7,'first_seen_us':micros-6}]}
    async def read(profile,proof,cutoff):
        gateway_reads.append(cutoff)
        if len(gateway_reads)==1:
            raise TenantLinearError('training_tiktok_waiting_for_history',409)
        return raw(cutoff)
    monkeypatch.setattr(capture,'read_remote',read)
    called=[]
    def analyze(scoped,request):
        with db.cursor() as cur:
            route_authority(cur,scoped,request)
        evidence=attached(scoped)
        called.append(evidence.saved_manifest())
        assert dict(evidence.messages[1])['role']=='unverified'
        assert 'secret provider id' not in str(called[-1])
        assert evidence.anchor['agent_id']==AGENT and evidence.anchor['cutoff_us']==micros
        return {'request':{'id':request['request_id'],'status':'candidate_ready'},'candidates':[{}]}
    monkeypatch.setattr('tenant_knowledge_candidates_service.analyze',analyze)
    command={**route,'request_id':str(uuid4())}
    assert asyncio.run(submit_tiktok(OWNER,command,received_at=now))['request']['status']=='waiting_for_history'
    assert not called
    result=asyncio.run(submit_tiktok(OWNER,command,received_at=later))
    assert result['request']['status']=='candidate_ready' and result['candidate_count']==1
    assert gateway_reads==[micros,micros]
    acceptance[0]=replace(accepted,work_revision=6)
    with pytest.raises(TenantLinearError,match='training_tiktok_click_changed'):
        asyncio.run(submit_tiktok(OWNER,command,received_at=later))
    assert len(called)==1
    for bad in ({'peer':'another'},{'operator':'22'},{'cutoff_us':micros+1}):
        with pytest.raises(TenantLinearError):
            messages(accepted,micros,{**raw(micros),**bad})
    for bad in ({'role':'employee'},{'first_seen_us':micros+1},{'ts':accepted.accepted_us}):
        item=raw(micros)
        item['messages'][0].update(bad)
        with pytest.raises(TenantLinearError):
            messages(accepted,micros,item)
