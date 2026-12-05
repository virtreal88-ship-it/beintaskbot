"""Existing-deal choices and links from a sales callback, with exact source proof."""
from tenant_crm_native_access import CRMAccessError,locked_resource,require_local_relation,scoped_sql
from tenant_crm_native_tasks import NativeTaskAccessError,_check_version,_locked_task,_row,task_access_allowed
from tenant_crm_scalar_store import lock_admission
from tenant_crm_writer_fence import lock_card
from tenant_linear_policy import identifier
from tenant_native_task_context import audit
from tenant_native_task_links import current_profile
from tenant_platform_core import _connect
from tenant_policy import TenantPolicy
from tenant_sales_deal_candidates import find


def _task(cur,profile,task_id,*,lock=False):
    tenant=profile['tenant_id']
    if lock and not _locked_task(cur,tenant,task_id):
        raise CRMAccessError('task_unavailable',404)
    row=_row(cur,tenant,task_id)
    policy=TenantPolicy(profile)
    if (not task_access_allowed(policy,row,profile['telegram_id'],'view')
            or not task_access_allowed(policy,row,profile['telegram_id'],'update')
            or not row.get('sales_handoff')):
        raise CRMAccessError('task_unavailable',404)
    return row


def external_target(profile,task_id):
    """Resolve provider verification coordinates from the authorized task only."""
    with _connect() as conn,conn.cursor() as cur:
        current=current_profile(cur,profile)
        task=_task(cur,current,identifier(task_id))
        origin=task['origin'] or {}
        if origin.get('provider') in ('instagram','tiktok'):
            return {k:origin[k] for k in ('provider','channel_id','conversation_id')} | {'lead_id':0}
    return None


def _source(cur,profile,task,remote):
    """Revalidate against the exact original source, not a supplied contact ID."""
    tenant=profile['tenant_id']
    origin=task.get('origin') or {}
    provider=origin.get('provider')
    if origin.get('kind')=='dialog' and provider=='connect':
        from tenant_dialog_crm_relations import _route,_saved_dialog_contact
        _,_,_,route=_route(cur,profile,origin,action='update')
        channel,thread=route['channel_id'],route['conversation_id']
        if (str(task.get('channel_id') or ''),task.get('conversation_id'))!=(channel,thread):
            raise CRMAccessError('task_origin_unavailable',404)
        saved=_saved_dialog_contact(cur,tenant,route) or {}
        if saved.get('conflict'):
            raise CRMAccessError('sales_customer_changed',409)
        return (channel,thread),None,saved.get('contact_id')
    if origin.get('kind')!='dialog':
        raise CRMAccessError('task_origin_unavailable',404)
    if provider=='operator_widget':
        from tenant_ai_tool_source import widget_origin
        remote=widget_origin(cur,tenant,profile['telegram_id'],origin,write=True)
    if provider in ('instagram','tiktok','operator_widget') and remote:
        from tenant_external_dialog_documents import _principal
        if (any(origin.get(key)!=remote.get(key) for key in ('provider','channel_id','conversation_id'))
                or origin.get('source_revision',remote.get('source_revision'))!=remote.get('source_revision')):
            raise CRMAccessError('task_origin_unavailable',404)
        if provider!='operator_widget':
            _principal(cur,profile,remote,update=True)
        cur.execute("""SELECT r.id::text AS id FROM saas_external_dialog_routes r
            JOIN saas_external_dialog_documents d ON (r.tenant_id,r.id)=(d.tenant_id,d.route_id)
            WHERE r.tenant_id=%s::uuid AND r.provider=%s AND r.account_id=%s::uuid
              AND r.thread_id=%s AND r.peer_id=%s AND r.source_revision=%s
              AND d.kind='task' AND d.id=%s::uuid FOR SHARE OF r,d""",
            (tenant,provider,remote['channel_id'],remote['conversation_id'],remote['peer_id'],remote['source_revision'],task['id']))
        route=cur.fetchone()
        if not route:
            raise CRMAccessError('task_origin_unavailable',404)
        cur.execute("""SELECT id::text AS id FROM saas_external_dialog_documents
          WHERE tenant_id=%s::uuid AND route_id=%s::uuid AND kind='contact' ORDER BY id LIMIT 2""",
          (tenant,route['id']))
        contacts=cur.fetchall()
        if len(contacts)>1:
            raise CRMAccessError('sales_customer_changed',409)
        return None,route['id'],contacts[0]['id'] if contacts else None
    raise CRMAccessError('task_origin_unavailable',404)


def identity(cur,profile,task,remote=None):
    connect,external,contact=_source(cur,profile,task,remote)
    prior=str(task.get('contact_id') or '')
    contact=str(contact) if contact else None
    if prior and prior!=contact:
        raise CRMAccessError('sales_customer_changed',409)
    if contact:
        where,args=scoped_sql(profile,'customers','view','c')
        cur.execute(f"""SELECT 1 FROM saas_crm_native_contacts c WHERE c.tenant_id=%s::uuid
          AND c.id=%s::uuid AND c.archived_at IS NULL AND ({where}) FOR SHARE OF c""",
          [profile['tenant_id'],contact,*args])
        if not cur.fetchone():
            raise CRMAccessError('sales_customer_unavailable',404)
    return {'connect':connect,'external_route':external,'contact':contact}



def lock_identity(cur, tenant, keys):
    """Serialize sales creation on every confirmed origin and contact in stable order."""
    import json
    values=[json.dumps([tenant,field,value],separators=(',',':')) for field,value in keys.items() if value]
    for key in sorted(values):
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",('sales-deal:'+key,))


def _legacy_widget_match(cur,tenant,task):
    origin=task.get('origin') or {}
    if origin.get('provider')!='operator_widget':
        return False
    # A legacy task/deal receipt alone has no generation proof. Never project
    # it as a choice, but stop creating another until history is resolved.
    from tenant_ai_related_documents import widget_deals
    return bool(widget_deals(cur,tenant,origin))


def create_identity(cur, profile, task, expected_updated_at, remote):
    if not TenantPolicy(profile).allows_action('deals','create'):
        raise CRMAccessError()
    if not isinstance(expected_updated_at,str) or not expected_updated_at:
        raise CRMAccessError('task_context_changed',409)
    if not task_access_allowed(TenantPolicy(profile),task,profile['telegram_id'],'view'):
        raise CRMAccessError('task_unavailable',404)
    try:
        _check_version(task,expected_updated_at)
    except NativeTaskAccessError as error:
        raise CRMAccessError(error.code,error.status) from None
    keys=identity(cur,profile,task,remote)
    lock_identity(cur,str(profile['tenant_id']),keys)
    if _legacy_widget_match(cur,profile['tenant_id'],task) or not find(cur,profile,**keys)['can_create']:
        raise CRMAccessError('sales_existing_deal',409)
    return keys


def choices(profile,task_id,*,remote=None):
    with _connect() as conn,conn.cursor() as cur:
        current=current_profile(cur,profile)
        task=_task(cur,current,identifier(task_id))
        keys=identity(cur,current,task,remote)
        if task.get('deal_id'):
            return {'choices':[],'can_create':False,'task_version':task['updated_at'].isoformat()}
        result=find(cur,current,**keys,require_update=True)
        result['can_create'] &= (TenantPolicy(current).allows_action('deals','create')
                                 and not _legacy_widget_match(cur,current['tenant_id'],task))
        return {**result,'task_version':task['updated_at'].isoformat()}


def link(profile,task_id,deal_id,expected_updated_at,*,remote=None):
    if not isinstance(expected_updated_at,str) or not expected_updated_at:
        raise ValueError('invalid task version')
    tenant,actor=str(profile['tenant_id']),int(profile['telegram_id'])
    task_id,deal_id=identifier(task_id),identifier(deal_id)
    with _connect() as conn,conn.cursor() as cur:
        lock_card(cur,tenant,'deal',deal_id)
        lock_admission(cur,tenant,actor)
        current=current_profile(cur,profile)
        task=_task(cur,current,task_id,lock=True)
        _check_version(task,expected_updated_at)
        if task.get('deal_id'):
            raise CRMAccessError('task_already_linked',409)
        require_local_relation(cur,tenant,'deal')
        keys=identity(cur,current,task,remote)
        deal=locked_resource(cur,current,'deals','update','saas_crm_native_deals',tenant,deal_id)
        if not deal or not any(r['id']==deal_id for r in find(cur,current,**keys,require_update=True)['choices']):
            raise CRMAccessError('deal_unavailable',404)
        if keys['external_route']:
            from tenant_external_dialog_documents import _link
            _link(cur,tenant,actor,keys['external_route'],('deal',deal_id),[('task',task_id)])
        cur.execute("""UPDATE saas_crm_native_tasks SET deal_id=%s::uuid,
            contact_id=COALESCE(contact_id,%s::uuid),updated_at=clock_timestamp()
            WHERE tenant_id=%s::uuid AND id=%s::uuid RETURNING updated_at""",
            (deal_id,keys['contact'],tenant,task_id))
        changed=cur.fetchone()
        audit(cur,tenant,actor,task_id,'task_deal_linked',{'deal_id':deal_id})
        conn.commit()
        return {'deal_id':deal_id,'task_version':changed['updated_at'].isoformat()}
