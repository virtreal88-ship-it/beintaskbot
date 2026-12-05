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
              'agent_id':'agent','agent_version':2,'assignment_id':'assigned',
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
