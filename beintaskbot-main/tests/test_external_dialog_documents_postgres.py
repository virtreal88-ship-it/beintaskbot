"""Same external-route contracts against disposable native localhost PostgreSQL."""
from test_connect_channel_multiprocess import database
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
