"""Native PostgreSQL concurrency and atomicity for occupied stage deletion."""
import psycopg
import pytest
from test_connect_channel_multiprocess import database
from test_native_deal_stage_delete import (
    A, board, columns, confirm, create_native_deal, db, native_rows, preview,
    source, stages,
    test_preview_is_read_only_and_confirmation_moves_to_first_remaining_stage,
    test_moves_confirmed_mixed_cohort_without_changing_original_kommo_or_other_overlays,
    test_failure_after_writes_rolls_back_stage_moves_and_audit,
    test_skip_hidden_destination_and_invalidate_preview_if_visibility_changes,
)


def test_second_database_connection_cannot_reuse_outdated_preview(stages):
    create_native_deal(stages)
    receipt=preview()
    with psycopg.connect(stages.dsn) as other:
        other.execute("""UPDATE saas_crm_native_deals SET title='Update from another transaction',
          updated_at=clock_timestamp() WHERE tenant_id=%s::uuid AND pipeline_id='own' AND stage_id='empty'""",(A,))
    with pytest.raises(columns.ColumnError,match='stage_delete_preview_changed'):
        confirm(receipt)
    assert native_rows(stages)[0]['stage_id']=='empty'
