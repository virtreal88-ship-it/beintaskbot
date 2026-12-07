from contextlib import nullcontext
from unittest.mock import Mock

import pytest

import tenant_task_operator_company as company
from tenant_task_operator_kommo import migrate
from tenant_beinsystems_operator import OperatorError
from test_kommo_board_provenance_postgres import A, B, board, database, db, source, seed

TASK='aaaaaaaa-0000-4000-8000-000000000123'
INSTANCE='aaaaaaaa-0000-4000-8000-000000000124'
PROFILE={'tenant_id':A,'telegram_id':11}
CREDENTIALS={'generation':'operator-1','connection_instance_id':INSTANCE,
             'token':'test','base_url':'https://synthetic.invalid'}


@pytest.fixture
def setup(board,monkeypatch):
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    monkeypatch.setenv('BEINSYSTEMS_DIALOG_OPERATOR_CHOOSER_ENABLED','true')
    monkeypatch.setattr(company.operator,'_connect',lambda: board)
    monkeypatch.setattr(company,'current_operator_company',
        lambda cur,tenant,profile,value:value if value.get('generation')=='operator-1' else None)
    with board.cursor() as cur:
        migrate(cur)
    board.execute('DELETE FROM saas_operator_kommo_task_accounts')
    board.execute('INSERT INTO saas_crm_native_tasks(id,tenant_id,text,responsible_id,created_by) VALUES(%s::uuid,%s::uuid,%s,11,11) ON CONFLICT DO NOTHING',(TASK,A,'synthetic'))
    board.commit()

    def remote(profile,route,term, *, authorize, **_):
        with board.cursor() as cur:
            authorize(cur,profile,route)
        board.commit()
        return A,11,'active',CREDENTIALS,[term]

    def fence(cur,profile,route,*_,authorize):
        authorize(cur,profile,route)
    monkeypatch.setattr(company.chooser,'_read_live',remote)
    monkeypatch.setattr(company.chooser,'_fenced_local',fence)
    monkeypatch.setattr(company.chooser,'_assert_fresh',lambda *_:None)
    return board


@pytest.mark.parametrize('resource,task',[('native',TASK),('kommo','12')])
def test_company_bound_to_exact_task_and_persists_without_provider_write(setup,resource,task):
    if resource=='kommo':
        seed(setup,'tasks',{'id':12,'text':'synthetic'})
    route=company._target(resource,task)
    assert company.binding(PROFILE,route)['company_id'] is None
    assert company.select(PROFILE,route,term='synthetic')['accounts']==[{'account':'synthetic'}]
    binding=company.select(PROFILE,route,term='synthetic',choice=True)['binding']
    assert binding['company_name']=='synthetic'
    assert company.binding(PROFILE,route)==binding
    with pytest.raises(OperatorError) as conflict:
        company.select(PROFILE,route,term='wrong',choice=True,expected=None)
    assert conflict.value.status==409
    assert company.unlink(PROFILE,route,binding['company_id'])['binding']['company_id'] is None
    assert company.binding(PROFILE,route)['company_id'] is None


def test_kommo_rebind_never_reuses_another_generations_company(setup):
    seed(setup,'tasks',{'id':12,'text':'synthetic'})
    route=('kommo','12')
    saved=company.select(PROFILE,route,term='synthetic',choice=True)['binding']
    assert saved['company_id']
    setup.execute("UPDATE saas_tenant_integrations SET connected_at=connected_at+interval '1 second' WHERE tenant_id=%s::uuid AND provider='kommo'",(A,))
    setup.commit()
    with pytest.raises(OperatorError) as blocked:
        company.binding(PROFILE,route)
    assert blocked.value.status==404


def test_company_details_never_return_after_scope_changes(monkeypatch):
    state=(A,'acct','operator-1',INSTANCE,('kommo','v1'))
    snapshots=Mock(side_effect=[state,state,(*state[:4],('kommo','v2'))])
    monkeypatch.setattr(company,'_snapshot',snapshots)
    monkeypatch.setattr(company.operator,'_credentials',lambda _:CREDENTIALS)
    monkeypatch.setattr(company.operator,'_record_operator_read',lambda *_: None)
    monkeypatch.setattr(company,'profile_fields',lambda *a,**k:{'balance':123})
    with pytest.raises(OperatorError) as error:
        company.read(PROFILE,('kommo','12'),TASK,'company_profile')
    assert error.value.status==409

