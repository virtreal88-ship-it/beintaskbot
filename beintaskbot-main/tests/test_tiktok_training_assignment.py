import json
from dataclasses import replace
from uuid import uuid4

import pytest

from tenant_linear_policy import TenantLinearError
from tenant_tiktok_training_assignment import binding, manage, normalize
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
