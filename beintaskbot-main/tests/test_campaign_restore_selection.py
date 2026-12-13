"""Synthetic tenant fixtures only; no paid or live operations."""
import uuid
from test_knowledge_campaigns import campaign, row, PROFILE, A, B
from test_knowledge_candidates import ready
from test_tenant_support_inbox import database, db
import tenant_knowledge_campaigns as campaigns


def test_current_campaign_precedes_newer_stopped_history_and_exact_id_stays_exact(campaign):
    db,provider,data,active=campaign;stopped=str(uuid.uuid4())
    db.execute('''INSERT INTO saas_knowledge_campaigns
      (tenant_id,id,created_by,sources,analysis_agent_id,status,progress,version,max_calls,max_tokens,media_policy,reserved_kinds,created_at)
      SELECT tenant_id,%s::uuid,created_by,sources,analysis_agent_id,'stopped',progress,version,max_calls,max_tokens,media_policy,reserved_kinds,created_at+interval '1 hour'
      FROM saas_knowledge_campaigns WHERE tenant_id=%s::uuid AND id=%s::uuid''',(stopped,A,active));db.commit()
    before=[dict(row(db,key)) for key in (active,stopped)]
    assert campaigns.get(PROFILE)['campaign']['id']==active
    assert campaigns.get(PROFILE,stopped)['campaign']['id']==stopped
    assert campaigns.get({'tenant_id':B,'telegram_id':22},active)['campaign'] is None
    assert [dict(row(db,key)) for key in (active,stopped)]==before
    db.execute("UPDATE saas_knowledge_campaigns SET status='stopped' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,active));db.commit()
    assert campaigns.get(PROFILE)['campaign']['id']==stopped
    provider.assert_not_called()


def test_collection_api_requires_session_identity_and_returns_only_own_campaign(campaign, monkeypatch):
    import asyncio, json
    from unittest.mock import Mock
    from aiohttp.test_utils import make_mocked_request
    import tenant_knowledge_candidates_api as api
    db,provider,data,active=campaign
    handler=api.handler(lambda _: PROFILE,'https://fixture.test',Mock(),'campaigns')
    def call(query):return asyncio.run(handler(make_mocked_request('GET','/api/platform/ai/knowledge-candidates/campaigns'+query)))
    denied=call('');assert denied.status==409
    denied=call(f'?expected_tenant_id={B}&expected_user_id=11');assert denied.status==409
    response=call(f'?expected_tenant_id={A}&expected_user_id=11');assert response.status==200
    assert json.loads(response.text)['result']['campaign'] is None  # legacy history is hidden
    db.execute("UPDATE saas_knowledge_campaigns SET progress='{\"mode\":\"case_media\"}'::jsonb WHERE id=%s::uuid",(active,));db.commit()
    response=call(f'?expected_tenant_id={A}&expected_user_id=11');assert response.status==200
    assert json.loads(response.text)['result']['campaign']['id']==active
    provider.assert_not_called()


def test_retired_history_cannot_resume_or_dispatch_and_records_survive(campaign,monkeypatch):
    from test_knowledge_campaigns import add, approve_fixture
    from tenant_linear_policy import TenantLinearError
    import tenant_knowledge_campaign_worker as worker
    import pytest
    db,provider,data,active=campaign
    fragment=add(db,active)
    with pytest.raises(TenantLinearError) as prepare_error:
        campaigns.prepare(PROFILE,{**data,'request_id':str(uuid.uuid4())},case_only=True)
    assert prepare_error.value.status==410
    payload={'expected_version':1,'channel_ids':data['channel_ids'],'max_calls':data['max_calls'],
             'max_tokens':data['max_tokens'],'confirm_external_processing':True,
             'media_policy':row(db,active)['media_policy']}
    with pytest.raises(TenantLinearError) as start_error:
        campaigns.approve(PROFILE,active,payload,case_only=True)
    assert start_error.value.status==410
    with pytest.raises(TenantLinearError) as resume_error:
        campaigns.control(PROFILE,active,1,'resume',case_only=True)
    assert resume_error.value.status==410
    completed,scoped=str(uuid.uuid4()),str(uuid.uuid4())
    for reference,progress in [(completed,'{"phase":"completed"}'),(scoped,'{"mode":"case_media","case_id":"synthetic"}')]:
        db.execute('''INSERT INTO saas_knowledge_campaigns
          (tenant_id,id,created_by,sources,analysis_agent_id,status,progress,version,max_calls,max_tokens,media_policy,reserved_kinds)
          SELECT tenant_id,%s::uuid,created_by,sources,analysis_agent_id,'stopped',%s::jsonb,17,max_calls,max_tokens,media_policy,reserved_kinds
          FROM saas_knowledge_campaigns WHERE tenant_id=%s::uuid AND id=%s::uuid''',(reference,progress,A,active))
    db.commit()
    historical_before=row(db,completed)
    approve_fixture(db,active)
    monkeypatch.setattr(worker,'_connect',lambda:db)
    assert worker.tick(scoped_only=True) is False
    assert row(db,active)['status']=='stopped'
    assert db.execute('SELECT status FROM saas_knowledge_campaign_fragments WHERE id=%s::uuid',(fragment,))[0]['status']=='pending'
    assert campaigns.get(PROFILE,active)['campaign']['id']==active
    assert row(db,completed)==historical_before
    db.execute("UPDATE saas_knowledge_campaigns SET status='paused' WHERE id=%s::uuid",(scoped,));db.commit()
    scoped_before=row(db,scoped)
    assert worker.tick(scoped_only=True) is False
    assert row(db,scoped)==scoped_before and row(db,completed)==historical_before
    assert campaigns.get(PROFILE,case_only=True)['campaign']['id']==scoped
    provider.assert_not_called()


def test_retired_batch_post_and_history_preview_stop_before_database(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    import tenant_knowledge_candidates_api as api
    monkeypatch.setattr(api,'_origin',lambda *_:None)
    monkeypatch.setattr(api,'_expected',lambda *_:None)
    forbidden=Mock(side_effect=AssertionError('retired product action called'))
    monkeypatch.setattr(api.batches,'start',forbidden)
    monkeypatch.setattr(campaigns,'preview',forbidden)
    for method,resource in [('POST','batches'),('POST','collection'),('GET','campaign_preview')]:
        request=SimpleNamespace(method=method,query={},content_type='application/json',json=AsyncMock(return_value={}))
        response=asyncio.run(api.handler(lambda _:PROFILE,'https://fixture.test',Mock(),resource)(request))
        assert response.status==410
        assert response.headers['Cache-Control']=='no-store'
    forbidden.assert_not_called()
