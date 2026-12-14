"""Display-only Connect dialogues of the current, proven CRM task customer."""
from tenant_crm_native_access import scoped_sql
from tenant_dialog_crm_relations import _phone_digits, _saved_dialog_contact, _verified_phone
from tenant_kommo_board_provenance import digest
from tenant_linear_policy import TenantLinearError
from tenant_operator_access import assert_route


def routes(cur, tenant, policy, contact_id, task_key, *, limit=30):
    from tenant_dialog_compose_api import _display_route
    if not contact_id:
        return []
    scope, args = scoped_sql(policy.profile, 'customers', 'view', 'c')
    cur.execute(f"""SELECT c.id::text,c.phone FROM saas_crm_native_contacts c
      WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid AND c.archived_at IS NULL AND ({scope})""",
      (tenant,contact_id,*args))
    contact = cur.fetchone()
    if not contact:
        return []
    contact_id = contact['id']
    canonical, digits = _phone_digits(contact['phone'])
    aliases = []
    if canonical:
        # Count all active CRM contacts before ACL filtering. Otherwise an
        # unreadable duplicate number would turn into a false unique match.
        digits = [*digits, '00'+canonical[1:]]
        cur.execute("""SELECT id::text FROM saas_crm_native_contacts
          WHERE tenant_id=%s::uuid AND archived_at IS NULL
            AND regexp_replace(phone,'[^0-9]','','g')=ANY(%s::text[]) LIMIT 2""", (tenant,digits))
        if [row['id'] for row in cur.fetchall()] == [contact_id]:
            cur.execute("""SELECT contact_id::text FROM saas_crm_native_contact_identities
                WHERE tenant_id=%s::uuid AND identity_type='whatsapp_phone' AND identity_value=%s""",
                (tenant,canonical[1:]))
            claim=cur.fetchone()
            if not claim or claim['contact_id']==contact_id:
                aliases = [canonical[1:]+'@s.whatsapp.net',canonical[1:]+'@c.us']
    cur.execute("""WITH candidates AS (
        SELECT d.channel_id,d.conversation_id FROM saas_crm_native_dialog_contacts d
        WHERE d.tenant_id=%s::uuid AND d.provider='connect' AND d.contact_id=%s::uuid
        UNION
        SELECT s.channel_id::text,s.conversation_id FROM saas_crm_native_contact_conversations s
        WHERE s.tenant_id=%s::uuid AND s.provider='connect' AND s.contact_id=%s::uuid
        UNION
        SELECT i.connect_channel_id::text,i.canonical_conversation_id FROM saas_connect_direct_identities i
        WHERE i.tenant_id=%s::uuid AND i.identity_key=ANY(%s::text[])
      ) SELECT c.*,ch.name AS channel_name,
        coalesce(d.contact_id,s.contact_id)::text AS mapped_contact
      FROM candidates v JOIN saas_connect_conversations c
        ON c.tenant_id=%s::uuid AND c.connect_channel_id::text=v.channel_id AND c.conversation_id=v.conversation_id
      JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id AND ch.active
      LEFT JOIN saas_crm_native_dialog_contacts d ON d.tenant_id=c.tenant_id AND d.provider='connect'
        AND d.channel_id=c.connect_channel_id::text AND d.conversation_id=c.conversation_id AND d.lead_id=c.lead_id
      LEFT JOIN saas_crm_native_contact_conversations s ON s.tenant_id=c.tenant_id AND s.provider='connect'
        AND s.channel_id=c.connect_channel_id AND s.conversation_id=c.conversation_id
      WHERE c.conversation_kind='contact'
        AND (d.contact_id IS NULL OR d.contact_id=%s::uuid) AND (s.contact_id IS NULL OR s.contact_id=%s::uuid)
        AND (coalesce(d.contact_id,s.contact_id) IS NOT NULL OR EXISTS(
          SELECT 1 FROM saas_connect_direct_identities i WHERE i.tenant_id=c.tenant_id
            AND i.connect_channel_id=c.connect_channel_id AND i.canonical_conversation_id=c.conversation_id
            AND i.identity_key=ANY(%s::text[])))
        AND EXISTS(SELECT 1 FROM saas_crm_messages m WHERE m.tenant_id=c.tenant_id
          AND m.channel='connect:'||c.connect_channel_id::text AND m.kommo_lead_id=c.lead_id
          AND m.direction IN ('incoming','outgoing'))
      ORDER BY (coalesce(d.contact_id,s.contact_id) IS NOT NULL) DESC,c.last_message_at DESC NULLS LAST,c.lead_id""", (tenant,contact_id,tenant,contact_id,tenant,aliases,tenant,contact_id,contact_id,aliases))
    rows = cur.fetchall()
    token = digest([str(tenant), *task_key, contact_id, canonical or ''])
    result=[]
    for row in rows:
        route=_display_route(row)
        try:
            assert_route(cur,tenant,policy,'connect',route['conversation_id'],route['channel_id'],route['lead_id'],
                         allow_closed_archive=True,owner_overview=policy.profile.get('role')=='owner')
        except TenantLinearError as error:
            if error.status not in (401,403,404,409):
                raise
            continue
        from tenant_connect_identity import conflicted
        if conflicted(cur,tenant,route['channel_id'],route['conversation_id']):
            continue
        saved=_saved_dialog_contact(cur,tenant,route)
        if saved:
            if saved.get('conflict') or str(saved.get('contact_id'))!=contact_id:
                continue
        elif (row.get('mapped_contact') or not aliases
              or _verified_phone(cur,tenant,{**route,'conversation_kind':'contact'})!=canonical[1:]):
            continue
        result.append({**route,'relation':'contact','task_client_history_key':token})
        if limit is not None and len(result) >= limit:
            break
    return result


def append_distinct(exact, candidates):
    # A direct/episode proof wins over a customer candidate with the same route.
    keys={(r['provider'],r['channel_id'],r['conversation_id'],str(r['lead_id'])) for r in exact}
    return [*exact,*(r for r in candidates
                     if (r['provider'],r['channel_id'],r['conversation_id'],str(r['lead_id'])) not in keys)]
