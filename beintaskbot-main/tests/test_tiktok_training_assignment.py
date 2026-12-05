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
