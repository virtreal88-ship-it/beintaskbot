"""Customer-origin appeal matrix on an isolated native PostgreSQL database."""
from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import db
from test_support_customer_origin_pglite import (
    test_customer_case_http_uses_current_member_expected_identity_and_contact,
    test_customer_case_preserves_explicit_secondary_company_and_replays,
    test_customer_case_rejects_missing_unlinked_and_foreign_scope,
    test_existing_case_schema_adds_customer_origin_without_changing_cases,
)
