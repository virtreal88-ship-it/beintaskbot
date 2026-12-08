"""Verified retained Kommo archives; isolated PostgreSQL/WASM, no provider calls."""
from contextlib import nullcontext
from uuid import uuid4

import pytest

from test_kommo_task_offline_pglite import A, B, board, cache, database, db, profile, retained, source
import tenant_task_flow as flow
from tenant_crm_repository import CRMRepository
from tenant_kommo_local_state import read, write
from tenant_kommo_task_offline import lookup
from tenant_kommo_task_offline_archive import archive, archive_revision, migrate


@pytest.fixture
def archive_db(retained):
    db, raw, observation = retained
    with db.cursor() as cur:
        migrate(cur)
    db.commit()
    return db, raw, observation.binding, CRMRepository(lambda: nullcontext(db), lambda _: None)


def _request(db, actor=11, ident='41'):
    with db.cursor() as cur:
        current, _ = flow._profiles(cur,A,actor)
        ordinary=flow._rows(cur,current,'kommo',task_id=ident)
        if not ordinary:
            return None
        cur.execute("""SELECT kommo_task_id,kommo_lead_id,completed,raw FROM saas_crm_tasks
          WHERE tenant_id=%s::uuid AND kommo_task_id=%s""",(A,int(ident)))
        row=cur.fetchone()
        info=lookup(cur,current,[row],known_offline=True).get(ident)
        revision=archive_revision(cur,current,row,info)
        assert ordinary[0].get("offline_archive_revision")==revision
    db.commit()
    return {'task_id':ident,'expected_revision':revision} if revision else None


def test_archive_soft_only_idempotent_and_survives_import_generations(archive_db):
    db,raw,binding,repo=archive_db
    command=_request(db)
    assert command and repo.get_task(tenant_id=A,kommo_task_id=41)
    native=str(uuid4())
    db.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,created_by,responsible_id)
      VALUES (%s::uuid,%s::uuid,'Keep native',11,11)""",(A,native))
    cache(db,'tasks',raw,tenant=B)
    db.commit()
    result=archive(profile(),command)
    assert result=={'task_id':'41','archived':True,'local_only':True}
    db.commit()
    assert archive(profile(),command)==result
    db.commit()
    assert _request(db) is None
    assert repo.get_task(tenant_id=A,kommo_task_id=41) is None
    assert repo.get_task(tenant_id=B,kommo_task_id=41)
    assert [r['kommo_task_id'] for r in repo.list_tasks(tenant_id=A)]==[42]
    assert db.execute("SELECT raw FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=41",(A,))[0]['raw']==raw
    assert db.execute("SELECT archived_at FROM saas_crm_native_tasks WHERE tenant_id=%s::uuid AND id=%s::uuid",
                      (A,native))==[{'archived_at':None}]
    with db.cursor() as cur:
        assert read(cur,binding,'tasks',41)=={'preserve':'other metadata'}
    assert db.execute("""SELECT count(*) AS n FROM saas_tenant_audit_events
                         WHERE action='kommo_task_archived_local'""")==[{'n':1}]
    for table in ('saas_crm_sync_outbox','saas_crm_relation_outbox','saas_crm_scalar_outbox'):
        assert db.execute(f'SELECT count(*) AS n FROM {table}')==[{'n':0}]
    cache(db,'tasks',{**raw,'updated_at':101})
    db.execute("""UPDATE saas_crm_board_provenance SET connection_generation='kommo:new-connection'
      WHERE tenant_id=%s::uuid AND resource='tasks' AND external_id=41""",(A,))
    db.commit()
    assert repo.get_task(tenant_id=A,kommo_task_id=41) is None
    db.execute("""UPDATE saas_crm_board_provenance SET account_id='other.kommo.com'
      WHERE tenant_id=%s::uuid AND resource='tasks' AND external_id=41""",(A,))
    db.commit()
    assert repo.get_task(tenant_id=A,kommo_task_id=41)
    db.execute("""DELETE FROM saas_crm_board_provenance
      WHERE tenant_id=%s::uuid AND resource='tasks' AND external_id=41""",(A,))
    db.commit()
    assert repo.get_task(tenant_id=A,kommo_task_id=41) is None


def test_employee_must_hold_delete_and_exact_task_visibility(archive_db,monkeypatch):
    db,_,_,_=archive_db
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','1')
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,77,'operator','Allowed','[]'),(%s::uuid,78,'operator','Read only','[]'),
              (%s::uuid,79,'operator','Unrelated','[]'),(%s::uuid,80,'operator','Narrow unsupported','[]')""",
        (A,A,A,A))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members',
          '{"77":{"kommo_user_id":121,"access_scopes":{"tasks":{"view":"all","delete":"all"}}},
            "78":{"kommo_user_id":121,"access_scopes":{"tasks":{"view":"all","delete":"none"}}},
            "79":{"kommo_user_id":999,"access_scopes":{"tasks":{"view":"all","delete":"all"}}},
            "80":{"kommo_user_id":121,"access_scopes":{"tasks":{"view":"all","delete":"self"}}}}')
        ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,))
    db.commit()
    command=_request(db,77)
    assert command and not any(_request(db,actor) for actor in (78,79,80))
    for actor in (78,79,80):
        db.rollback()
        with pytest.raises(flow.TaskFlowError,match='task_forbidden'):
            archive(profile(actor,'operator'),command)
    db.rollback()
    assert archive(profile(77,'operator'),command)['archived']
    db.commit()
    db.execute('UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s::uuid AND telegram_id=77',(A,))
    db.commit()
    with pytest.raises(flow.TaskFlowError):
        archive(profile(77,'operator'),command)


def test_stale_revision_bad_proof_and_reconnect_fail_before_archive(archive_db):
    db,raw,binding,repo=archive_db
    command=_request(db)
    with db.cursor() as cur:
        write(cur,binding,'tasks',41,{'concurrent_change':True})
    db.commit()
    with pytest.raises(flow.TaskFlowError,match='board_conflict'):
        archive(profile(),command)
    db.rollback()
    assert repo.get_task(tenant_id=A,kommo_task_id=41)
    command=_request(db)
    cache(db,'tasks',{**raw,'updated_at':999})
    db.commit()
    with pytest.raises(flow.TaskFlowError,match='task_forbidden'):
        archive(profile(),command)
    db.rollback()
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s::uuid",(A,))
    db.commit()
    with pytest.raises(flow.TaskFlowError,match='board_source_sync_required'):
        archive(profile(),command)
    db.rollback()
    assert db.execute("SELECT count(*) AS n FROM saas_crm_kommo_task_archives")==[{'n':0}]


def test_manager_pipeline_needs_same_generation_and_visible_effective_pipeline(archive_db,monkeypatch):
    from test_kommo_board_provenance_postgres import seed

    db,_,binding,_=archive_db
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','1')
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s::uuid",(A,))
    seed(db,'leads',{'id':23,'pipeline_id':20,'status_id':201,'updated_at':102})
    seed(db,'tasks',{'id':41,'entity_type':'leads','entity_id':23,'text':'Scoped archive','updated_at':102})
    db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid",(A,))
    db.execute("UPDATE saas_crm_deals SET pipeline_id=20,status_id=201 WHERE tenant_id=%s::uuid AND kommo_lead_id=23",(A,))
    db.execute("UPDATE saas_crm_tasks SET kommo_lead_id=23 WHERE tenant_id=%s::uuid AND kommo_task_id=41",(A,))
    db.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
        VALUES (%s::uuid,'20','Allowed','{"provider":"kommo"}'),
               (%s::uuid,'21','Other','{"provider":"kommo"}')""",(A,A))
    db.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
        VALUES (%s::uuid,'20','201','Allowed'),(%s::uuid,'21','211','Other')""",(A,A))
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,77,'operator','Pipeline staff','[]')""",(A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES (%s::uuid,'members','{"77":{"pipeline_ids":["20"],
          "access_scopes":{"tasks":{"view":"all","delete":"all"}}}}')
        ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,))
    db.commit()
    command=_request(db,77)
    assert command
    with db.cursor() as cur:
        from tenant_kommo_task_offline_archive import _allowed
        current,_=flow._profiles(cur,A,77)
        cur.execute("SELECT kommo_lead_id,raw FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=41",(A,))
        frame=cur.fetchone()
        assert _allowed(cur,current,frame,binding)
        assert not _allowed(cur,current,{**frame,'raw':{**frame['raw'],'entity_id':24}},binding)
        assert not _allowed(cur,current,{**frame,'raw':{**frame['raw'],'entity_type':'contacts'}},binding)
        write(cur,binding,'leads',23,{'revision':'moved','pipeline_id':21,'status_id':211,'stage_name':'Other'})
    db.commit()
    assert _request(db,77) is None
    with pytest.raises(flow.TaskFlowError,match='task_forbidden'):
        archive(profile(77,'operator'),command)
    db.rollback()
    with db.cursor() as cur:
        write(cur,binding,'leads',23,{})
    db.execute("""UPDATE saas_crm_board_provenance SET connection_generation='kommo:different-generation'
        WHERE tenant_id=%s::uuid AND resource='leads' AND external_id=23""",(A,))
    db.commit()
    assert _request(db,77) is None
    with pytest.raises(flow.TaskFlowError,match='task_forbidden'):
        archive(profile(77,'operator'),command)
