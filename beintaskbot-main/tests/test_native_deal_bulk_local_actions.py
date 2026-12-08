"""Local-only mutation contracts on isolated PostgreSQL/WASM plus HTTP boundaries."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from test_native_deal_stage_move_postgres import database, db, graph, scalar, stage_move, row
from test_tenant_support_inbox import A
from tenant_crm_native_access import CRMAccessError
from tenant_crm_scalar_store import legacy_superseded
import tenant_crm_native_deal_api as api
import tenant_crm_native_deals as deals
from tenant_crm_sync_outbox import enqueue_change


def change(fixture, responsible):
    revision = row(fixture)['updated_at'].isoformat()
    fixture['db'].commit()
    return deals.set_deal_responsible(A, fixture['deal'].internal_id, responsible,
        expected_updated_at=revision, actor_id=81)


def test_stage_and_assignee_local_only_preserve_fields_and_fence_old_exports(stage_move):
    f = stage_move
    db, ident = f['db'], f['deal'].internal_id
    before = row(f)
    db.commit()
    stage = deals.move_deal_stage(A, ident, 'foreign', pipeline_id='other', local_only=True,
                                  expected_updated_at=before['updated_at'], actor_id=81)
    assert stage['sync']['state'] == 'local_only'
    assert stage['feed_events'][0]['kind'] == 'stage_changed'
    assert stage['stage_id'] == 'foreign' and stage['pipeline_id'] == 'other'
    assert 'contact_id' not in stage and 'description' not in stage
    assignment = change(f, '81')
    assert assignment['responsible_id'] == 81
    assert assignment['sync']['state'] == 'local_only'
    assert assignment['feed_events'][0]['kind'] == 'responsible_changed'
    after = row(f)
    changed = {'stage_id', 'pipeline_id', 'responsible_id', 'updated_at', 'access_responsible_id'}
    assert {k:v for k,v in after.items() if k not in changed} == {k:v for k,v in before.items() if k not in changed}
    assert after['updated_at'] > before['updated_at']
    assert not db.execute('SELECT id FROM saas_crm_sync_outbox')
    assert not db.execute('SELECT id FROM saas_crm_scalar_outbox')
    with db.cursor() as cur:
        assert legacy_superseded(cur, {'tenant_id': A, 'entity_type': 'deal', 'internal_id': ident})
    noop = change(f, 81)
    assert noop['updated_at'] == assignment['updated_at'] and 'feed_events' not in noop
    assert len(db.execute("SELECT id FROM saas_tenant_audit_events WHERE action='deal_lifecycle_recorded' AND entity_id=%s",(ident,))) == 2


def test_assignee_requires_latest_scoped_record_and_active_same_tenant_member(stage_move):
    f = stage_move
    ident = f['deal'].internal_id
    before = row(f)
    f['db'].commit()
    with pytest.raises(CRMAccessError, match='deal_changed'):
        deals.set_deal_responsible(A, ident, 81, expected_updated_at='2020-01-01T00:00:00Z', actor_id=81)
    with pytest.raises(ValueError, match='responsible unavailable'):
        change(f, 22)  # Other tenant owner.
    f['db'].execute("UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid AND telegram_id=11", (A,))
    f['db'].commit()
    with pytest.raises(ValueError, match='responsible unavailable'):
        change(f, 11)
    assert row(f) == before
    f['db'].execute("UPDATE saas_crm_native_deals SET access_responsible_id=11 WHERE id=%s::uuid", (ident,))
    f['db'].commit()
    assert change(f, 81) is None


def test_local_move_refuses_provider_pipeline_and_reserved_stage(stage_move):
    f = stage_move
    db, ident = f['db'], f['deal'].internal_id
    before = row(f)
    db.execute("UPDATE saas_tenant_pipelines SET settings='{\"provider\":\"kommo\"}' WHERE tenant_id=%s::uuid AND pipeline_id='other'", (A,))
    db.execute("UPDATE saas_tenant_pipeline_stages SET name='Unsorted' WHERE tenant_id=%s::uuid AND pipeline_id='p' AND stage_id='next'", (A,))
    db.commit()
    for pipe, stage in [('other','foreign'), ('p','next')]:
        with pytest.raises(ValueError, match='stage outside deal pipeline'):
            deals.move_deal_stage(A, ident, stage, pipeline_id=pipe, local_only=True,
                                  expected_updated_at=before['updated_at'], actor_id=81)
    assert row(f) == before


@pytest.mark.parametrize('action', ['move_stage','set_responsible'])
def test_local_api_never_enqueues_legacy_even_on_noop(action):
    ident = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
    profile = {'tenant_id': A, 'telegram_id': 11, 'active': True, 'role': 'owner'}
    handler = api.handler(lambda _: profile, 'https://crm.test', MagicMock())
    target = {'pipeline_id':'p','stage_id':'s'} if action=='move_stage' else {'responsible_id':'11'}
    request = SimpleNamespace(method='POST',match_info={'id':ident},
        query={'expected_tenant_id':A,'expected_user_id':'11'},content_type='application/json',
        headers={'Origin':'https://crm.test'})
    boundary = 'move_deal_stage' if action=='move_stage' else 'set_deal_responsible'
    with patch.object(api,boundary,return_value={'id':ident}) as call, \
         patch('tenant_crm_sync_outbox.enqueue_change') as legacy:
        request.json = AsyncMock(return_value={'action':action,'expected_updated_at':'2026-12-08T10:00:00Z',
            'local_only':True,**target})
        assert asyncio.run(handler(request)).status == 200
        call.assert_called_once()
        assert ('local_only' in call.call_args.kwargs) == (action == 'move_stage')
        call.reset_mock()
        for patch_fields in ({'title':'spill'}, {'local_only':False}):
            request.json = AsyncMock(return_value={'action':action,'expected_updated_at':'2026-12-08T10:00:00Z',
                'local_only':True,**target,**patch_fields})
            assert asyncio.run(handler(request)).status == 400
        call.assert_not_called()
        legacy.assert_not_called()
