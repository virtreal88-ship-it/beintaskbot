"""Run remaining-task purge through the real disposable PostgreSQL fixture."""
from test_connect_channel_multiprocess import database
from test_completed_task_purge_pglite import (
    board, db, fixture, source,
    test_post_pipeline_purge_proves_prior_batch_and_preserves_native_deal,
)
