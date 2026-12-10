"""Append-only journal for unverified TikTok advertising evidence."""
import re
from uuid import UUID


def migrate(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS saas_tiktok_attribution_evidence (
            tenant_id UUID NOT NULL, source_id UUID NOT NULL, account_id TEXT NOT NULL,
            dialogue_id TEXT NOT NULL, revision BIGINT NOT NULL CHECK (revision > 0),
            request_id UUID NOT NULL, evidence_ref TEXT NOT NULL,
            actor_id BIGINT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, source_id, account_id, dialogue_id, revision),
            UNIQUE (tenant_id, request_id),
            FOREIGN KEY (tenant_id, source_id, account_id, dialogue_id)
                REFERENCES saas_zernio_tiktok_conversations
                (tenant_id, source_id, account_id, conversation_id) ON DELETE CASCADE
        )
    """)


def append_observation(cur, *, tenant_id, source_id, account_id, dialogue_id,
                       request_id, evidence_ref, expected_revision, actor_id):
    """Record a candidate in the caller's transaction after dialogue authorization.

    Revisions correct an evidence reference, not the attribution status.
    References must be opaque provider IDs. A future verifier owns promotion.
    """
    request_id = UUID(str(request_id))
    if not isinstance(evidence_ref, str) or not re.fullmatch(r'[A-Za-z0-9_:-]{1,160}', evidence_ref):
        raise ValueError('Invalid evidence reference')
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError('Invalid expected revision')
    if type(actor_id) is not int or actor_id <= 0:
        raise ValueError('Invalid actor')
    scope = (tenant_id, source_id, account_id, dialogue_id)
    cur.execute("""
        SELECT 1 FROM saas_zernio_tiktok_conversations
        WHERE tenant_id = %s AND source_id = %s AND account_id = %s AND conversation_id = %s
        FOR UPDATE
    """, scope)
    if cur.fetchone() is None:
        raise LookupError('Dialogue unavailable')

    cur.execute("""
        SELECT revision, evidence_ref, actor_id
        FROM saas_tiktok_attribution_evidence
        WHERE tenant_id = %s AND source_id = %s AND account_id = %s
          AND dialogue_id = %s AND request_id = %s
    """, (*scope, request_id))
    previous = cur.fetchone()
    if previous is not None:
        if (previous['revision'], previous['evidence_ref'], previous['actor_id']) != (
            expected_revision + 1, evidence_ref, actor_id
        ):
            raise ValueError('Conflicting evidence replay')
        return previous['revision']

    cur.execute("""
        SELECT revision, evidence_ref FROM saas_tiktok_attribution_evidence
        WHERE tenant_id = %s AND source_id = %s AND account_id = %s AND dialogue_id = %s
        ORDER BY revision DESC LIMIT 1
    """, scope)
    latest = cur.fetchone()
    if expected_revision != (latest['revision'] if latest else 0):
        raise ValueError('Stale evidence revision')
    if latest and latest['evidence_ref'] == evidence_ref:
        raise ValueError('Evidence reference unchanged')

    revision = expected_revision + 1
    cur.execute("""
        INSERT INTO saas_tiktok_attribution_evidence
            (tenant_id, source_id, account_id, dialogue_id, revision, request_id, evidence_ref, actor_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (tenant_id, request_id) DO NOTHING RETURNING revision
    """, (*scope, revision, request_id, evidence_ref, actor_id))
    if cur.fetchone() is None:
        raise ValueError('Evidence request already used')
    return revision


def history(cur, *, tenant_id, source_id, account_id, dialogue_id, before=None):
    """Read a bounded history after the caller authorizes the scoped dialogue."""
    cur.execute("""
        SELECT revision, evidence_ref, actor_id, created_at
        FROM saas_tiktok_attribution_evidence
        WHERE tenant_id = %s AND source_id = %s AND account_id = %s AND dialogue_id = %s
          AND (%s::bigint IS NULL OR revision < %s::bigint)
        ORDER BY revision DESC LIMIT 100
    """, (tenant_id, source_id, account_id, dialogue_id, before, before))
    return [{**row, 'status': 'unknown', 'ad_id': None} for row in cur.fetchall()]
