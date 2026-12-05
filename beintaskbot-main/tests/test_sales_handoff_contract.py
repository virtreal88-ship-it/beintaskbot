from copy import deepcopy

import pytest

from tenant_ai_agents_policy import trigger
from tenant_linear_policy import TenantLinearError
from tenant_sales_handoff import is_sales_rule


def sample(mode='fixed', members=None):
    return {'name':'Callback','trigger_type':'phrase','actions':['crm_create_task'],
            'condition':{'semantic':{'intake':'manager_request','text':'Customer asks for a call'},
                         'native_task_text':'Contact customer','crm_task_due_hours':8,
                         'sales_handoff':{'mode':mode,'manager_ids':[7] if members is None else members}}}


@pytest.mark.parametrize(('mode','ids'), [('fixed',[7]),('choose',[7,12]),('round_robin',[12,7]),('least_load',[7,12])])
def test_sales_rule_preserves_explicit_pool_and_defaults_off(mode,ids):
    rule=trigger(sample(mode,ids),creating=True)
    assert rule['condition']['sales_handoff']=={'mode':mode,'manager_ids':ids}
    assert not rule['enabled']
    assert is_sales_rule(rule)


@pytest.mark.parametrize(('path','value'), [
    (('sales_handoff','manager_ids'),[]),
    (('sales_handoff','manager_ids'),[7,7]),
    (('sales_handoff','manager_ids'),[True]),
    (('sales_handoff','manager_ids'),[2**63]),
    (('sales_handoff','manager_ids'),[7,8]),
    (('sales_handoff','mode'),'random'),
    (('semantic','intake'),'technical_issue'),
    (('semantic','intake'),'employee_request'),
    (('native_responsible_id',),22),
    (('crm_task_due_hours',),0),
    (('phrase',),'ignore existing reply logic'),
])
def test_sales_rule_rejects_malformed_or_conflicting_contract(path,value):
    raw=sample()
    slot=raw['condition']
    if len(path)==2:
        slot=slot[path[0]]
    slot[path[-1]]=value
    assert not is_sales_rule(raw)
    with pytest.raises(TenantLinearError):
        trigger(raw,creating=True)


def test_sales_marker_cannot_smuggle_other_crm_effects():
    raw=sample()
    good=trigger(raw,creating=True)
    for action in ('crm_create_deal','crm_transfer_dialog','handoff_after_reply'):
        other=deepcopy(good)
        other['actions'] += [action]
        assert not is_sales_rule(other)
        with pytest.raises(TenantLinearError):
            trigger(other,creating=True)


def test_legacy_manager_rule_unchanged_and_not_a_new_sales_rule():
    raw=sample()
    raw['condition'].pop('sales_handoff')
    raw['condition']['native_responsible_id']=7
    old=trigger(raw,creating=True)
    assert old['condition']['native_responsible_id']==7
    assert 'sales_handoff' not in old['condition']
    assert not is_sales_rule(old)


def test_distribution_uses_configured_order_and_skips_ineligible():
    from tenant_sales_handoff import choose_manager
    assert choose_manager({'mode':'fixed','manager_ids':[8]}, {8,9})==8
    assert choose_manager({'mode':'round_robin','manager_ids':[1,2,3]}, {1,3}, previous=1)==3
    assert choose_manager({'mode':'round_robin','manager_ids':[1,2,3]}, {1,3}, previous=3)==1
    assert choose_manager({'mode':'least_load','manager_ids':[2,1,3]}, {1,2,3}, open_counts={2:2,1:0,3:0})==1
    assert choose_manager({'mode':'choose','manager_ids':[1,2]}, {1,2}, chosen=2)==2
    with pytest.raises(TenantLinearError,match='sales_manager_selection_required'):
        choose_manager({'mode':'choose','manager_ids':[1,2]}, {1,2})
    with pytest.raises(TenantLinearError,match='sales_manager_selection_changed'):
        choose_manager({'mode':'choose','manager_ids':[1,2]}, {1}, chosen=2)
    with pytest.raises(TenantLinearError,match='sales_manager_unavailable'):
        choose_manager({'mode':'fixed','manager_ids':[8]}, {7})
