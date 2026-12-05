"""Bounded deal matching for sales tasks. Callers supply only re-authorized server identities."""

from tenant_crm_native_access import scoped_sql


LIMIT = 50


def find(cur, profile, *, contact=None, connect=None, external_route=None, require_update=False):
    """Return independently readable choices and a conservative create decision.

    A match is a confirmed native contact relationship, an exact Connect route,
    or an exact external-document route. Inaccessible matches also prevent a new
    deal; their identities, titles and count never enter the result.
    The caller must hold the appropriate identity locks for mutations.
    """
    matches, args = [], []
    if contact:
        matches.append("d.contact_id=%s::uuid")
        args.append(contact)
    if connect:
        matches.append("(d.channel_id=%s::uuid AND d.conversation_id=%s)")
        args.extend(connect)
    if external_route:
        matches.append("""EXISTS (SELECT 1 FROM saas_external_dialog_documents e
          WHERE e.tenant_id=d.tenant_id AND e.kind='deal' AND e.id=d.id AND e.route_id=%s::uuid)""")
        args.append(external_route)
    if not matches:
        # No proof of identity, not evidence that there are no matches.
        return {"choices": [], "can_create": False}
    predicate, grants = scoped_sql(profile, 'deals', 'view', 'd')
    if require_update:
        edit, edit_grants = scoped_sql(profile, 'deals', 'update', 'd')
        predicate, grants = f'({predicate}) AND ({edit})', [*grants,*edit_grants]
    cur.execute(f"""SELECT d.id::text AS id,d.title,d.pipeline_id,d.stage_id
        FROM saas_crm_native_deals d
        WHERE d.tenant_id=%s::uuid AND d.archived_at IS NULL
          AND ({' OR '.join(matches)}) AND ({predicate})
          AND (%s::uuid IS NULL OR d.contact_id IS NULL OR d.contact_id=%s::uuid)
        ORDER BY d.created_at DESC,d.id DESC LIMIT %s""",
        [profile['tenant_id'], *args, *grants, contact, contact, LIMIT])
    choices = cur.fetchall()
    if choices:
        return {"choices": [dict(row) for row in choices], "can_create": False}
    cur.execute(f"""SELECT 1 FROM saas_crm_native_deals d
        WHERE d.tenant_id=%s::uuid AND d.archived_at IS NULL
          AND ({' OR '.join(matches)}) LIMIT 1""", [profile['tenant_id'], *args])
    return {"choices": [], "can_create": cur.fetchone() is None}
