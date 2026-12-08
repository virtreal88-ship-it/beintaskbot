"""Exact integrated purge and real lock behavior on disposable localhost PG."""
import psycopg
import pytest
from psycopg.errors import LockNotAvailable
from psycopg.rows import dict_row

from test_connect_channel_multiprocess import database
from test_hidden_kommo_pipeline_purge_apply_pglite import (
    A, board, chat, cohort, db, source, _prepare_exact_message_fixture,
    test_exact_hidden_purge_removes_messages_and_prevents_same_account_replay,
    test_exact_message_scope_fails_closed_without_removing_other_history,
    test_exact_purge_rejects_denormalized_observation_mismatch,
    test_exact_pipeline_blocks_unverified_native_task_origin_without_deleting,
    test_integrated_completed_then_pipeline_requires_private_receipt,
    test_receipt_verified_overlap_and_same_message_rows, test_rejects_stale_preview_before_mutating,
)
import tenant_hidden_kommo_pipeline_purge as purge


def test_real_pg_tenant_and_dependency_locks_abort_under_concurrency(cohort):
    db,_=cohort
    with psycopg.connect(db.dsn,row_factory=dict_row) as holder, psycopg.connect(db.dsn,row_factory=dict_row) as writer:
        writer.execute("SET LOCAL lock_timeout='125ms'")
        holder.execute("SELECT id FROM saas_tenants WHERE id=%s::uuid FOR UPDATE",(A,))
        with pytest.raises(LockNotAvailable):
            purge._snapshot_locks(writer,A)
        holder.rollback()
        writer.rollback()
        writer.execute("SET LOCAL lock_timeout='125ms'")
        holder.execute("UPDATE saas_crm_tasks SET text=text WHERE tenant_id=%s::uuid AND kommo_task_id=90",(A,))
        with pytest.raises(LockNotAvailable):
            purge._snapshot_locks(writer,A)
        holder.rollback()
        writer.rollback()
        writer.execute("SET LOCAL lock_timeout='125ms'")
        purge._snapshot_locks(writer,A)
        writer.rollback()
        assert writer.execute("SELECT count(*) n FROM saas_crm_tasks WHERE tenant_id=%s::uuid",(A,)).fetchone()['n']==2

def test_real_pg_message_purge_and_writer_fence_do_not_interleave(cohort):
    from tenant_kommo_message_purge_marker import filter_batch
    from tenant_crm_sync_store import connection_id
    board,_=cohort
    _prepare_exact_message_fixture(board)
    with psycopg.connect(board.dsn,row_factory=dict_row) as holder, psycopg.connect(board.dsn,row_factory=dict_row) as writer:
        writer.execute("SET LOCAL lock_timeout='125ms'")
        holder.execute("UPDATE saas_crm_messages SET raw=raw WHERE tenant_id=%s::uuid AND kommo_lead_id=78",(A,))
        with pytest.raises(LockNotAvailable):
            purge._snapshot_locks(writer,A,exact_messages=True)
        holder.rollback()
        writer.rollback()
        writer.execute("SET LOCAL lock_timeout='125ms'")
        holder.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,status,origin)
            VALUES(%s::uuid,gen_random_uuid(),'Synthetic native task',11,'open','{"kind":"kommo_deal","id":"78"}')""",(A,))
        with pytest.raises(LockNotAvailable):
            purge._snapshot_locks(writer,A,exact_messages=True)
        holder.rollback()
        writer.rollback()
        with writer.cursor() as cur:
            expected=connection_id(cur,A)
        writer.execute("SET LOCAL lock_timeout='125ms'")
        purge._snapshot_locks(holder,A,exact_messages=True)
        with writer.cursor() as cur, pytest.raises(LockNotAvailable):
            filter_batch(cur,A,expected,[])
        holder.rollback()
        writer.rollback()
        assert writer.execute("SELECT count(*) n FROM saas_crm_messages WHERE tenant_id=%s::uuid AND kommo_lead_id=78",(A,)).fetchone()['n']==1
