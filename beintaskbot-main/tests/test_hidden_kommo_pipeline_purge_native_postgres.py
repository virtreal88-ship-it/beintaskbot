"""Exact integrated purge and real lock behavior on disposable localhost PG."""
import psycopg
import pytest
from psycopg.errors import LockNotAvailable
from psycopg.rows import dict_row

from test_connect_channel_multiprocess import database
from test_hidden_kommo_pipeline_purge_apply_pglite import (
    A, board, chat, cohort, db, source, test_integrated_completed_then_pipeline_requires_private_receipt,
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
