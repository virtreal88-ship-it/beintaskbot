"""CRM-only overlay survives sync and cannot follow a reconnected account."""
from contextlib import nullcontext

from test_kommo_board_provenance_postgres import database, db, source, board, seed, A, revisions
from tenant_crm_repository import CRMRepository
from tenant_kommo_local_deal import revision
from tenant_kommo_local_state import migrate, write


def test_move_projection_filters_after_overlay_but_never_grants_source_access(board, monkeypatch):
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS', A)
    raw, observed = seed(board,'leads',{'id':12,'name':'synthetic','pipeline_id':20,'status_id':201,'updated_at':100})
    board.execute("UPDATE saas_crm_deals SET pipeline_id=20,status_id=201 WHERE tenant_id=%s::uuid",(A,))
    with board.cursor() as cur:
        migrate(cur)
        value = dict(pipeline_id=20,status_id=202,stage_name='Local',revision='version-one')
        write(cur,observed.binding,'leads',12,value)
    board.commit()
    repo=CRMRepository(lambda: nullcontext(board),lambda conn: None)
    allowed=[dict(pipeline_id=20,status_ids=[201,202])]
    args=dict(tenant_id=A,scope=allowed)
    rows,total=repo.list_deals(**args,status_ids=[202])
    assert total==1 and rows[0]['status_id']==202 and rows[0]['local_only']
    assert rows[0]['source_revision']==revision(revisions(board,'leads')['12'],value)
    assert rows[0]['raw']==raw
    assert repo.list_deals(tenant_id=A,scope=[dict(pipeline_id=20,status_ids=[202])])==([],0)
    assert repo.list_deals(**args,status_ids=[201])==([],0)
    changed={**raw,'updated_at':101}
    seed(board,'leads',changed)
    rows,total=repo.list_deals(**args,status_ids=[202])
    assert total==1 and rows[0]['raw']==changed
    board.execute("UPDATE saas_tenant_integrations SET connected_at=connected_at+interval '1 second' WHERE tenant_id=%s::uuid",(A,))
    board.commit()
    assert repo.list_deals(**args,status_ids=[202])==([],0)
    rows,total=repo.list_deals(**args,status_ids=[201])
    assert total==1 and rows[0]['status_id']==201 and not rows[0].get('local_only')


def test_move_command_never_writes_provider_and_rejects_stale_revision(board, monkeypatch):
    import uuid
    import pytest
    import tenant_kommo_local_deal as local
    from tenant_task_flow import TaskFlowError

    raw, obs = seed(board,'leads',{'id':12,'name':'synthetic','pipeline_id':20,'status_id':201,'updated_at':100})
    board.execute("UPDATE saas_crm_deals SET pipeline_id=20,status_id=201 WHERE tenant_id=%s::uuid",(A,))
    with board.cursor() as cur:
        migrate(cur)
    board.execute('DELETE FROM saas_crm_kommo_local_state WHERE tenant_id=%s::uuid',(A,))
    board.commit()
    commands={}
    profile={'tenant_id':A,'telegram_id':11,'active':True}
    class Store:
        def __init__(self, tenant, actor, req, fingerprint):
            self.conn=board
            self.req=req
            self.state=commands.get(req,{})
        def lock_deal(self, ident):
            assert ident==12
        def save(self, state):
            self.conn.commit()
            commands[self.req]=state
        def close(self):
            self.conn.rollback()
    monkeypatch.setattr(local,'TaskCommandStore',Store)
    monkeypatch.setattr(local,'_profiles',lambda *a:(profile,{}))
    monkeypatch.setattr(local,'stage_choices',lambda *a,**kw:[dict(pipeline_id=20,stage_id=i) for i in (201,202,203)])
    payload=dict(lead_id=12,expected_pipeline_id=20,expected_status_id=201,expected_updated_at=100,
                 stage_id=202,request_id=str(uuid.uuid4()),source_revision=revisions(board,'leads')['12'])
    outcome=local.move(profile,payload)
    assert outcome['local_only'] and outcome['status_id']==202
    assert local.move(profile,payload,verify_only=True)==outcome
    assert board.execute("SELECT status_id,raw FROM saas_crm_deals WHERE tenant_id=%s::uuid",(A,))==[dict(status_id=201,raw=raw)]
    assert board.execute("SELECT count(*)::int AS n FROM saas_tenant_audit_events WHERE tenant_id=%s::uuid AND action='kommo_deal_stage_local'",(A,))==[dict(n=1)]
    with pytest.raises(TaskFlowError,match='kommo_deal_changed'):
        local.move(profile,{**payload,'stage_id':203,'request_id':str(uuid.uuid4())})

