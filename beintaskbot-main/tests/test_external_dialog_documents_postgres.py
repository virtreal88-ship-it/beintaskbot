"""Same external-route contracts against disposable native localhost PostgreSQL."""
from test_connect_channel_multiprocess import database
from test_instagram_crm_links import ig, test_synced_contact_and_deal_keep_local_edges_and_replay_once
from test_external_dialog_documents import (
    test_notes_and_standalone_task_keep_exact_origin,test_confirmed_contact_requires_unique_full_phone,
    db,external,test_all_document_types_inherit_exact_route_without_connect_or_ai,
    test_create_retry_and_request_conflict,
    test_relation_failure_rolls_back_native_create_and_request,
    test_other_route_or_reconnect_cannot_read_old_documents,
    test_tenant_and_revocation_rechecked_from_database,
    test_confirmed_number_only_and_no_whatsapp_identity_writes,
    test_contextual_read_does_not_expand_global_or_transitive_rights,
    test_http_checks_origin_context_and_calls_attested_route,
    test_stale_revision_and_unrelated_task_deal_do_not_create,
    test_source_policy_revocation_rechecked,test_task_from_tiktok_dialog_is_visible_in_crm_after_reopen,
)


def test_instagram_deal_create_serializes_with_open_drawer(ig, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from threading import Event
    import uuid
    import psycopg
    from psycopg.rows import dict_row
    import tenant_external_dialog_documents as documents
    from test_ai_scoped_documents_postgres import wait_blocked
    from test_tenant_support_inbox import PROFILE

    store,proof=ig
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    def connect():
        return psycopg.connect(store.dsn,row_factory=dict_row,options='-c lock_timeout=6000 -c statement_timeout=8000')

    opened=Queue()
    def connection():
        conn=connect()
        opened.put(conn.info.backend_pid)
        return conn

    original=documents._create
    ready,resume=Event(),Event()
    def pause_at_native_writer(*args):
        ready.set()
        assert resume.wait(8)
        return original(*args)

    monkeypatch.setattr(documents,'_connect',connection)
    monkeypatch.setattr(documents,'_create',pause_at_native_writer)
    cmd={'action':'create','kind':'deal','request_id':str(uuid.uuid4()),
         'expected_route_revision':proof['source_revision'],
         'fields':{'title':'Concurrent deal','pipeline_id':'external','stage_id':'new','responsible_id':11}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        saving=pool.submit(documents.operate,PROFILE,proof,cmd)
        saved_pid=opened.get(timeout=8)
        try:
            assert ready.wait(8)
            listing=pool.submit(documents.operate,PROFILE,proof,{'action':'list'})
            wait_blocked(connect,opened.get(timeout=8),saved_pid)
        finally:
            resume.set()
        created=saving.result(timeout=12)
        assert [str(row['id']) for row in listing.result(timeout=12)['documents']['deals']]==[created['id']]
    assert documents.operate(PROFILE,proof,cmd)=={'id':created['id'],'kind':'deal','created':False}
