"""Isolated database checks for the detached command and filter before pagination."""
import asyncio
from uuid import uuid4
import pytest

import tenant_task_completion as completion
import tenant_task_commands as commands
import tenant_task_flow as flow

from test_tenant_support_inbox import PGliteStartupConnection
from test_kommo_board_provenance_postgres import seed
from test_kommo_task_offline_pglite import A, B, board, cache, database, db, detail, profile, retained, source


@pytest.fixture
def workspace(retained, monkeypatch):
    database, raw, obs = retained
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', '1')
    monkeypatch.setattr(commands, '_connect', lambda: PGliteStartupConnection(database))
    database.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,77,'operator','Editor','[]'),(%s::uuid,78,'operator','Reader','[]')""", (A,A))
    database.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members',
          '{"77":{"kommo_user_id":121,"access_scopes":{"tasks":{"view":"all","update":"all"}}},
            "78":{"kommo_user_id":121,"access_scopes":{"tasks":{"view":"all","update":"none"}}}}')
        ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""", (A,))
    database.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    seed(database,'leads',{'id':23,'pipeline_id':20,'status_id':201,'updated_at':102})
    raw,obs=seed(database,'tasks',{**raw,'entity_type':'leads','entity_id':23})
    database.execute("UPDATE saas_crm_tasks SET kommo_lead_id=23 WHERE tenant_id=%s::uuid AND kommo_task_id=41",(A,))
    database.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    cache(database,'tasks',raw,tenant=B)
    database.commit()
    return database, raw, obs


async def no_provider(*args, **kwargs):
    raise AssertionError('detached completion must never dispatch to the provider')


def finish(actor, command, reviewer=None):
    fresh=flow.current_profile(actor)
    return asyncio.run(completion.complete_task(fresh, command, no_provider, reviewer=reviewer))


def test_detached_editor_success_replay_scope_and_filters(workspace, monkeypatch):
    database, raw, obs = workspace
    editor, reader = profile(77,'operator'), profile(78,'operator')
    monkeypatch.setattr(completion.TenantPolicy,'requires_task_approval',lambda *_args, **_kwargs:False)
    row = detail(database,editor)
    assert row['offline_completion_revision']
    assert 'offline_completion_revision' not in detail(database,reader)
    command = {'task_id':'41','result_text':'Synthetic result','request_id':str(uuid4()),
               'retained_revision':row['offline_completion_revision']}
    with pytest.raises(flow.TaskFlowError,match='task_forbidden'):
        finish(reader,command)
    result = finish(editor,command)
    assert result == {'task_id':41,'local_only':True,'completed':True}
    assert finish(editor,command) == result
    assert detail(database,editor)['status'] == 'completed'
    assert detail(database,editor)['local_result_text'] == 'Synthetic result'
    with database.cursor() as cur:
        current,_=flow._profiles(cur,A,77)
        assert [row['id'] for row in flow._rows(cur,current,'kommo',status='completed',limit=1)] == ['41']
        assert not flow._rows(cur,current,'kommo',status='open',task_id='41',limit=1)
        feed=flow._rows(cur,current,'kommo',deal_filter='23',historical_binding=obs.binding,retained_deal_feed=True,limit=201)
        assert [(item['id'],item['status']) for item in feed]==[('41','completed')]
    database.commit()
    assert database.execute('SELECT completed FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=41',(B,)) == [{'completed':False}]
    assert database.execute('SELECT raw,completed FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=41',(A,)) == [{'raw':raw,'completed':False}]
    assert database.execute('SELECT value FROM saas_crm_kommo_local_state WHERE external_id=41')[0]['value']['preserve']=='other metadata'
    for table in ('saas_crm_sync_outbox', 'saas_crm_relation_outbox', 'saas_crm_scalar_outbox'):
        assert database.execute(f'SELECT count(*) AS n FROM {table}')==[{'n':0}]
    cache(database,'tasks',{**raw,'updated_at':900})
    database.commit()
    assert detail(database,editor)['status'] == 'open'


def test_staff_review_requires_current_rights_and_continues_locally(workspace, monkeypatch):
    database, _, _ = workspace
    editor=profile(77,'operator')
    monkeypatch.setattr(completion.TenantPolicy,'requires_task_approval',lambda *_args, **_kwargs:True)
    row=detail(database,editor)
    command={'task_id':41,'result_text':'Reviewed result','request_id':str(uuid4()),'retained_revision':row['offline_completion_revision']}
    queued=finish(editor,command)
    assert queued=={'local_only':True,'approval_pending':True,'request_id':command['request_id']}
    assert detail(database,editor)['status']=='open'
    assert finish(editor,command)==queued
    stored=database.execute("""SELECT state->'completion_input' AS body FROM saas_task_commands
      WHERE tenant_id=%s::uuid AND request_id=%s::uuid""",(A,command['request_id']))[0]['body']
    database.commit()
    database.execute("UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s::uuid AND telegram_id=77",(A,))
    database.commit()
    with pytest.raises(flow.TaskFlowError,match='task_forbidden'):
        finish(editor,stored,reviewer=profile())
    database.execute("UPDATE saas_tenant_members SET active=true WHERE tenant_id=%s::uuid AND telegram_id=77",(A,))
    database.commit()
    assert finish(editor,stored,reviewer=profile())['completed']
    assert detail(database,editor)['status']=='completed'
