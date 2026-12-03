import pytest

from tenant_ai_tools_catalog import catalog, normalize_policy


def test_catalog_is_distinct_and_denied_until_adapter_exists():
    tools = catalog()
    assert len({tool['id'] for tool in tools}) == len(tools)
    assert len({tool['model_name'] for tool in tools}) == len(tools)
    assert all(tool['available'] is False and tool['default_mode'] == 'denied' for tool in tools)
    assert all(tool['description'] and tool['permission'] for tool in tools)
    assert all(tool['input_schema']['additionalProperties'] is False and tool['result'] for tool in tools)
    assert all(mode == 'denied' for mode in normalize_policy({}).values())


def test_explicit_modes_and_unknown_grants():
    policy = normalize_policy({'task.create': 'approval', 'task.find': 'automatic'})
    assert policy['task.create'] == 'approval'
    assert policy['task.find'] == 'automatic'
    assert policy['deal.create'] == 'denied'
    for invalid in ({'task.create': True}, {'task.create': 'allowed'}, {'unknown': 'automatic'}, None):
        with pytest.raises(ValueError):
            normalize_policy(invalid)


def test_catalog_returns_independent_metadata():
    first = catalog()
    first[0]['input_schema']['required'].append('unexpected')
    assert 'unexpected' not in catalog()[0]['input_schema']['required']
