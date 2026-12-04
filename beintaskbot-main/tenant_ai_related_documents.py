"""Current, exact-route CRM context for the primary AI agent."""
from tenant_crm_native_access import CRMAccessError
from tenant_linear_policy import TenantLinearError


FIELDS = {
    'deal': ('title','pipeline_id','stage_id'),
    'task': ('text','status','due_at'),
    'ticket': ('title','status','priority','description'),
    'contact': ('display_name',),
    'company': ('name',),
}
LIMIT = 8


def connect_members(cur,tenant,route):
    from tenant_connect_dialog_equivalence import members
    return sorted(members(cur,tenant,route['channel_id'],route['conversation_id']))


def lock_related_write(cur,tenant,route,tool):
    """Serialize AI creates across proven aliases before acquiring the source lock."""
    from tenant_connect_dialog_equivalence import canonical
    channel=route['channel_id']
    conversation=canonical(cur,tenant,channel,route['conversation_id'])
    cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                (f'ai-crm-document:{tenant}:{channel}:{tool}:{conversation}',))


def external_route_id(cur,tenant,route,evidence):
    proof=(evidence or {}).get('proof') or {}
    if not proof or any(proof.get(key)!=route[key] for key in ('provider','channel_id','conversation_id')):
        return None
    cur.execute("""SELECT id FROM saas_external_dialog_routes WHERE tenant_id=%s AND provider=%s
        AND account_id=%s AND thread_id=%s AND peer_id=%s AND source_revision=%s""",
        (tenant,route['provider'],route['channel_id'],route['conversation_id'],proof.get('peer_id'),proof.get('source_revision')))
    row=cur.fetchone()
    return row['id'] if row else None


def widget_deals(cur,tenant,route,*,title=None,pipeline=None):
    # Earlier widget writes have their exact origin on the applied receipt.
    where=""
    params=[tenant,route['channel_id'],route['conversation_id'],str(route['lead_id'])]
    if title is not None:
        where=" AND lower(btrim(d.title))=lower(btrim(%s)) AND d.pipeline_id=%s"
        params.extend((title,pipeline))
    cur.execute("""SELECT DISTINCT d.id::text AS id FROM saas_ai_tool_operations o
        JOIN saas_crm_native_deals d ON d.tenant_id=o.tenant_id AND d.id::text=o.result->>'deal_id'
        WHERE o.tenant_id=%s AND o.tool_id='deal.create' AND o.state='applied'
          AND o.context->>'provider'='operator_widget' AND o.context->>'channel_id'=%s
          AND o.context->>'conversation_id'=%s AND o.context->>'lead_id'=%s
          AND d.archived_at IS NULL""" + where + " ORDER BY id LIMIT %s",[*params,LIMIT])
    return [row['id'] for row in cur.fetchall()]


def _refs(cur,tenant,actor,route,evidence):
    provider=route['provider']
    if provider in ('tiktok','instagram'):
        from tenant_external_dialog_documents import _principal
        proof=(evidence or {}).get('proof')
        identity=external_route_id(cur,tenant,route,evidence)
        if not identity:
            return []
        _principal(cur,{'tenant_id':tenant,'telegram_id':actor},proof)
        cur.execute("""SELECT kind,id::text AS id FROM (
            SELECT kind,id, row_number() OVER(PARTITION BY kind ORDER BY created_at DESC,id) AS rank
            FROM saas_external_dialog_documents WHERE tenant_id=%s AND route_id=%s
        ) refs WHERE rank<=%s ORDER BY kind,rank""",(tenant,identity,LIMIT))
        return [(row['kind'],row['id']) for row in cur.fetchall()]
    if provider=='operator_widget':
        from tenant_ai_tool_source import widget_authority,route_key,widget_origin
        from tenant_operator_widget_queue import attach_companies
        row,_,policy=widget_authority(cur,{'tenant_id':tenant,'telegram_id':actor},route,write=False)
        attach_companies(cur,policy,route['channel_id'],[row])
        refs=[('deal',ident) for ident in widget_deals(cur,tenant,route)]
        if row.get('crm_company_id'):
            refs.append(('company',row['crm_company_id']))
        from tenant_platform import _json
        cur.execute("""SELECT id::text AS id FROM saas_crm_native_tasks WHERE tenant_id=%s
            AND origin=%s::jsonb AND archived_at IS NULL ORDER BY updated_at DESC,id LIMIT %s""",
            (tenant,_json(route_key(route)),LIMIT))
        refs.extend(('task',task['id']) for task in cur.fetchall())
        proof = widget_origin(cur,tenant,actor,route,write=False)
        if origin := external_route_id(cur,tenant,route,{'proof':proof}):
            cur.execute("""SELECT id::text AS id FROM saas_support_tickets
              WHERE tenant_id=%s AND external_route_id=%s AND deleted_at IS NULL
              ORDER BY updated_at DESC,id LIMIT %s""",(tenant,origin,LIMIT))
            refs.extend(('ticket', ticket['id']) for ticket in cur.fetchall())
        return refs
    from tenant_dialog_crm_relations import _route,_saved_dialog_contact,_dialog_company
    profile={'tenant_id':tenant,'telegram_id':actor}
    _,_,policy,current=_route(cur,profile,route)
    aliases=connect_members(cur,tenant,route)
    channel=route['channel_id']
    contact=_saved_dialog_contact(cur,tenant,current)
    company=_dialog_company(cur,tenant,actor,policy,current)
    refs=[]
    if contact and not contact.get('conflict'):
        refs.append(('contact',contact['contact_id']))
    if company.get('company_id'):
        refs.append(('company',company['company_id']))
    for kind,table,channel_field,archive_field in (
        ('deal','saas_crm_native_deals','channel_id','archived_at'),
        ('task','saas_crm_native_tasks','channel_id','archived_at'),
        ('ticket','saas_support_tickets','channel_id','deleted_at'),
    ):
        cur.execute(f"""SELECT id::text AS id FROM {table} WHERE tenant_id=%s AND {channel_field}=%s
            AND conversation_id=ANY(%s::text[]) AND {archive_field} IS NULL
            ORDER BY updated_at DESC,id LIMIT %s""",(tenant,channel,aliases,LIMIT))
        refs.extend((kind,row['id']) for row in cur.fetchall())
    return refs


def read(cur,tenant,actor,route,evidence,*,identified=False):
    from tenant_external_dialog_documents import _independent
    from tenant_crm_native_tasks import NativeTaskAccessError
    docs=[]
    for kind,ident in _refs(cur,tenant,actor,route,evidence):
        if kind not in FIELDS:
            continue
        try:
            row=_independent(cur,tenant,actor,kind,ident)
        except (TenantLinearError,CRMAccessError,NativeTaskAccessError) as error:
            if error.status not in (403,404):
                raise
        else:
            # IDs, contact details, raw notes and attachments are not model inputs.
            docs.append({'kind':kind,**({'id':ident} if identified else {}),
                         **{field:str(row[field])[:240] for field in FIELDS[kind] if row.get(field)}})
    return docs


def open_cases_count(cur,tenant,actor,route,evidence):
    """Fail closed on an unreviewed existing case without exposing its contents."""
    provider=route['provider']
    if provider=='connect':
        scope = 'channel_id=%s AND conversation_id=ANY(%s::text[])'
        keys = (route['channel_id'],connect_members(cur,tenant,route))
    else:
        if provider=='operator_widget':
            from tenant_ai_tool_source import widget_origin
            evidence={'proof':widget_origin(cur,tenant,actor,route,write=False)}
        if not (origin:=external_route_id(cur,tenant,route,evidence)):
            return 0
        scope, keys = 'external_route_id=%s', (origin,)
    cur.execute("""SELECT count(*) AS total FROM saas_support_tickets WHERE tenant_id=%s
        AND deleted_at IS NULL AND status<>'resolved' AND """ + scope,(tenant,*keys))
    return cur.fetchone()['total']
