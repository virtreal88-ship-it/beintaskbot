"""Read the existing TikTok projection without inferring a paid source."""

def observed_dialogue(cur, *, tenant_id, source_id, account_id, dialogue_id):
    """Return the scoped dialogue and stable inbound identifiers for evidence review.

    The caller must authorize the CRM dialogue with the existing Zernio policy.
    An inbound message alone has no verified link to an advertisement.
    """
    cur.execute("""
        SELECT c.conversation_id AS dialogue_id, m.platform_message_id,
               m.zernio_message_id, m.first_event_id
        FROM saas_zernio_tiktok_conversations AS c
        LEFT JOIN LATERAL (
            SELECT platform_message_id, zernio_message_id, first_event_id
            FROM saas_zernio_tiktok_messages
            WHERE tenant_id = c.tenant_id AND source_id = c.source_id
              AND account_id = c.account_id AND conversation_id = c.conversation_id
              AND direction = 'incoming'
            ORDER BY sent_at, platform_message_id
            LIMIT 1
        ) AS m ON TRUE
        WHERE c.tenant_id = %s AND c.source_id = %s
          AND c.account_id = %s AND c.conversation_id = %s
    """, (tenant_id, source_id, account_id, dialogue_id))
    row = cur.fetchone()
    return {**row, 'status': 'unknown', 'ad_id': None} if row else None
