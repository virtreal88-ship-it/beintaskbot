from uuid import uuid4

import pytest

import tenant_tiktok_attribution_journal as journal
from test_tenant_zernio_projection import A, B, CA, ACCOUNT, db, database, fixture


def test_replay_correction_and_tenant_scope(db):
    scope = dict(tenant_id=A, source_id=CA, account_id=ACCOUNT, dialogue_id='thread')
    with db.cursor() as cur:
        fixture(cur)
        cur.execute("""
            INSERT INTO saas_zernio_tiktok_conversations
                (tenant_id, source_id, account_id, conversation_id, first_seen_at, last_message_at)
            VALUES (%s, %s, %s, %s, now(), now())
        """, (A, CA, ACCOUNT, 'thread'))
        journal.migrate(cur)
        journal.migrate(cur)
        first = dict(request_id=uuid4(), evidence_ref='record-1', expected_revision=0, actor_id=11)
        assert journal.append_observation(cur, **scope, **first) == 1
        assert journal.append_observation(cur, **scope, **first) == 1
        with pytest.raises(ValueError, match='Conflicting'):
            journal.append_observation(cur, **scope, **(first | {'evidence_ref': 'altered'}))
        with pytest.raises(ValueError, match='Stale'):
            journal.append_observation(cur, **scope, **(first | {'request_id': uuid4()}))
        assert journal.append_observation(
            cur, **scope, request_id=uuid4(), evidence_ref='record-2', expected_revision=1, actor_id=11
        ) == 2
        records = journal.history(cur, **scope)
        assert [(r['revision'], r['evidence_ref'], r['status'], r['ad_id']) for r in records] == [
            (2, 'record-2', 'unknown', None), (1, 'record-1', 'unknown', None)
        ]
        assert len(journal.history(cur, **scope, before=2)) == 1
        other_scope = scope | {'tenant_id': B}
        assert journal.history(cur, **other_scope) == []
        with pytest.raises(LookupError):
            journal.append_observation(cur, **other_scope, **first)
