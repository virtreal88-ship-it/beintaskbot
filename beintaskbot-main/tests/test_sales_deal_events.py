"""Native lifecycle history with no inferred transitions or hidden identities."""
from uuid import uuid4

import pytest

import tenant_crm_native_deals as deals
import tenant_sales_deal_events as events
from tenant_crm_native_access import CRMAccessError
from test_internal_ai_tools import A,B,workspace,db,database
from test_sales_deal_candidates import deal,stage


def test_native_changes_write_typed_events_and_keep_other_deals_out(workspace,monkeypatch):
    monkeypatch.setattr(deals,'_connect',lambda:workspace)
    monkeypatch.setattr(deals,'_ensure_schema',lambda _:None)
    monkeypatch.setattr(events,'_connect',lambda:workspace)
    stage(workspace,A)
    stage(workspace,B)
    workspace.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id)
       VALUES(%s,'native:sales','demo')""",(A,))
    workspace.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s::uuid,33,'operator','Synthetic new assignee')",(A,))
    foreign=deal(workspace,'Foreign',tenant=B)
    legacy=deal(workspace,'No synthetic historical inference')
    workspace.commit()
    deal_id=str(uuid4())
    args={'deal_id':deal_id,'actor_id':11}
    first=deals.create_deal(A,'Client','native:sales','active',**args)
    assert first['responsible_id']==11, 'the creator is the default assignee'
    deals.create_deal(A,'Client','native:sales','active',**args)
    moved=deals.move_deal_stage(A,deal_id,'demo',actor_id=11,expected_updated_at=first['updated_at'])
    deals.move_deal_stage(A,deal_id,'demo',actor_id=11,expected_updated_at=moved['updated_at'])
    deals.assign_deal_responsible(A,deal_id,33)
    deals.assign_deal_responsible(A,deal_id,33)
    result=events.read(A,11,deal_id)['events']
    assert [x['kind'] for x in result]==['responsible_changed','stage_changed','created']
    assert result[1]['stage_before']=='active' and result[1]['stage']=='demo'
    assert set(result[0])=={'id','at','kind'}
    assert [x['kind'] for x in events.read(A,11,deal_id,before=result[1]['id'])['events']]==['created']
    assert not events.read(A,11,legacy)['events']
    assert not events.read(A,11,legacy,before=result[1]['id'])['events']
    with pytest.raises(CRMAccessError):
        events.read(A,11,foreign)
