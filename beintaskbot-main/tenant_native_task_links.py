"""Read-only, one-hop document links. Every request proves its own origin."""
from urllib.parse import urlencode
from tenant_linear_policy import TenantLinearError, identifier
from tenant_platform_core import _connect
from tenant_scoped_access_store import read_access_profile
from tenant_scoped_access import ACTIVE_TENANT_STATUSES
from tenant_policy import TenantPolicy


def unavailable():
    return TenantLinearError('linked_document_unavailable',404)


def current_profile(cur, profile):
    row=read_access_profile(cur,profile['tenant_id'],profile['telegram_id'],lock=True)
    if not row or row.get('active') is not True or row.get('tenant_status') not in ACTIVE_TENANT_STATUSES:
        raise unavailable()
    return row


def task_for_read(cur, profile, task_id):
    from tenant_crm_native_tasks import _row,task_access_allowed
    profile=current_profile(cur,profile)
    row=_row(cur,profile['tenant_id'],identifier(task_id))
    if not task_access_allowed(TenantPolicy(profile),row,profile['telegram_id']):
        raise unavailable()
    return profile,row


def _tiktok_contact_routes(cur, profile, contact_id):
    import os

    from tenant_zernio_dialog_read import _rev
    from tenant_zernio_direct_work import enabled
    from tenant_zernio_task_origin import authorize
    from tenant_zernio_webhook import configured_receiver

    scope = configured_receiver(os.environ)
    if not scope or scope.tenant_id != str(profile['tenant_id']) or not enabled(os.environ):
        return []
    # Contact links store the current incarnation and a hash of the original thread.
    cur.execute("""SELECT c.conversation_id
        FROM saas_zernio_tiktok_conversations c
        JOIN saas_crm_native_contact_conversations l
          ON l.tenant_id=c.tenant_id AND l.channel_id=c.source_id AND l.provider='tiktok'
         AND l.conversation_id=%s || encode(sha256(convert_to(c.conversation_id,'UTF8')),'hex')
        WHERE c.tenant_id=%s::uuid AND c.source_id=%s::uuid AND c.account_id=%s
          AND l.contact_id=%s::uuid
        ORDER BY c.conversation_id LIMIT 50""",
        ('zernio:'+scope.incarnation+':', *scope.scope[:2], scope.account_id, contact_id))
    routes = []
    for row in cur.fetchall():
        thread = row['conversation_id']
        revision = _rev((*scope.scope[:2],scope.account_id),scope.incarnation,thread)
        origin = {'kind':'dialog','provider':'tiktok','channel_id':scope.source_id,
                  'conversation_id':thread,'source_revision':revision}
        try:
            authorize(cur,profile,origin)
        except TenantLinearError as error:
            if error.status not in (401,403,404,409):
                raise
            continue
        routes.append({**{key:value for key,value in origin.items() if key!='kind'},'lead_id':0,'zernio':True})
    return routes


def task_dialogs(profile, task_id):
    """Return only ordinary-access dialog routes for the task's current contact."""
    import re
    from tenant_crm_native_access import scoped_sql
    from tenant_native_task_context import authorized_route
    from tenant_dialog_compose_api import _display_route
    from tenant_connect_direct_identity import verified_phone_jid
    from tenant_connect_identity import conflicted
    with _connect() as conn, conn.cursor() as cur:
        current,task=task_for_read(cur,profile,task_id)
        tenant=current['tenant_id']
        if not task.get('contact_id'):
            return []
        predicate,args=scoped_sql(current,'customers','view','c')
        cur.execute(f"""SELECT c.phone FROM saas_crm_native_contacts c
            WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid AND c.archived_at IS NULL AND ({predicate})""",
            [tenant,task['contact_id'],*args])
        contact=cur.fetchone()
        if not contact:
            return []
        routes=_tiktok_contact_routes(cur,current,task['contact_id'])
        phone=re.sub(r'[\s().-]','',str(contact.get('phone') or ''))
        if not re.fullmatch(r'\+[1-9][0-9]{5,14}',phone):
            return routes
        cur.execute("""SELECT c.*,ch.name AS channel_name FROM saas_native_task_dialog_routes l
            JOIN saas_connect_conversations c ON c.tenant_id=l.tenant_id AND c.connect_channel_id=l.channel_id
              AND c.conversation_id=l.conversation_id AND c.lead_id=l.lead_id
            JOIN saas_connect_channels ch ON ch.tenant_id=l.tenant_id AND ch.connect_channel_id=l.channel_id AND ch.active
            WHERE l.tenant_id=%s::uuid AND l.task_id=%s::uuid AND l.contact_id=%s::uuid AND l.phone=%s
            ORDER BY l.linked_at DESC,l.lead_id LIMIT 50""",(tenant,task_id,task['contact_id'],phone[1:]))
        rows=cur.fetchall()
        for row in rows:
            route=_display_route(row)
            if (verified_phone_jid(cur,tenant,route['channel_id'],route['conversation_id'])!=phone[1:]+'@s.whatsapp.net'
                    or conflicted(cur,tenant,route['channel_id'],route['conversation_id'])):
                continue
            try:
                _,_,_,visible=authorized_route(cur,current,route)
            except TenantLinearError as error:
                if error.status not in (401,403,404,409):
                    raise
                continue
            if visible.get('owner_overview_read_only'):
                route['owner_overview_read_only']=True
            routes.append(route)
        return routes


def proof(cur, profile, ref, *, tiktok_thread=None):
    from tenant_crm_native_access import scoped_sql
    from tenant_native_task_context import authorized_route
    if not isinstance(ref,dict):
        raise unavailable()
    profile=current_profile(cur,profile)
    tenant=profile['tenant_id']
    kind=ref.get('kind')
    if kind=='kommo_deal':
        from tenant_deal_feed_tasks import task_deal_target
        return task_deal_target(cur,profile,ref.get('id'))[0]
    if kind=='case':
        from tenant_support_access import require
        require(cur,profile,identifier(ref.get('id')))
        return
    if kind=='dialog':
        if ref.get('provider')=='tiktok':
            from tenant_zernio_task_origin import authorize, matches, reserved_source
            if matches(ref):
                authorize(cur,profile,ref)
                return
            if reserved_source(profile,ref):
                raise unavailable()
            from tenant_tiktok_source import source_access,source_for
            expected=(source_for(tenant),ref.get('conversation_id'))
            if not source_access(profile) or (ref.get('channel_id'),ref.get('conversation_id'))!=expected or tiktok_thread!=expected:
                raise unavailable()
            return
        authorized_route(cur,profile,{**ref,'lead_id':int(ref.get('lead_id'))})
        return
    options={'deal':('deals','saas_crm_native_deals'),
             'contact':('customers','saas_crm_native_contacts'),
             'company':('companies','saas_crm_native_companies')}
    if kind not in options:
        raise unavailable()
    module,table=options[kind]
    predicate,args=scoped_sql(profile,module,'view','r')
    cur.execute(f"""SELECT 1 FROM {table} r WHERE r.tenant_id=%s::uuid
       AND r.id=%s::uuid AND r.archived_at IS NULL AND ({predicate})""",
       [tenant,identifier(ref.get('id')),*args])
    if not cur.fetchone():
        raise unavailable()


def _same_route(left,right):
    return all(str(left.get(key) or '')==str(right.get(key) or '')
               for key in ('provider','lead_id','channel_id','conversation_id'))


def _linked_task_rows(cur,match,args):
    cur.execute(f"""SELECT t.id::text,'native' AS source,t.text,t.status,t.priority,t.creation_reason,t.resolution,
            t.created_at,t.due_at,t.completed_at,t.updated_at,assignee.display_name AS responsible_name,
            author.display_name AS created_by_name
          FROM saas_crm_native_tasks t
          LEFT JOIN saas_tenant_members assignee ON assignee.tenant_id=t.tenant_id AND assignee.telegram_id=t.responsible_id
          LEFT JOIN saas_tenant_members author ON author.tenant_id=t.tenant_id AND author.telegram_id=t.created_by
          WHERE t.tenant_id=%s::uuid AND t.archived_at IS NULL AND ({match})
          ORDER BY t.created_at DESC,t.id DESC LIMIT 50""",args)
    return cur.fetchall()



def _deal_task_match(cur,deal_id,binding=None):
    from tenant_task_deal_binding import feed_match
    if binding is None:
        return feed_match(cur,'native','native',identifier(deal_id),None,'t.deal_id=%s::uuid',[identifier(deal_id)])
    legacy="t.origin->>'kind'='kommo_deal' AND t.origin->>'id'=%s AND t.origin->>'account_id'=%s AND t.origin->>'connection_generation'=%s"
    return feed_match(cur,'native','kommo',deal_id,binding,legacy,[str(deal_id),binding.account_id,binding.connection_generation])


def deal_feed_linked_tasks(cur,tenant,deal_id,*,binding=None):
    """Reuse linked-task scope after the caller has proved this exact deal."""
    from tenant_task_flow import public
    match,args=_deal_task_match(cur,deal_id,binding)
    return public(_linked_task_rows(cur,match,[tenant,*args]))


def linked_tasks(profile,ref,*,target_id=None,tiktok_thread=None):
    """An ordinary source read authorizes only the tasks directly linked to it."""
    from tenant_task_flow import public
    tenant=profile['tenant_id']
    with _connect() as conn,conn.cursor() as cur:
        origin_binding=proof(cur,profile,ref,tiktok_thread=tiktok_thread)
        args=[tenant]
        kind=ref['kind']
        if kind in {'deal','kommo_deal'}:
            match,relation_args=_deal_task_match(cur,ref['id'],origin_binding if kind=='kommo_deal' else None)
            args.extend(relation_args)
        elif kind in {'contact','company'}:
            match=f"t.{kind}_id=%s::uuid"
            args.append(identifier(ref['id']))
        elif kind=='case':
            match="t.origin->>'kind'='case' AND t.origin->>'id'=%s"
            args.append(identifier(ref['id']))
        elif ref['provider']=='connect':
            match='t.channel_id=%s::uuid AND t.conversation_id=%s'
            args.extend([ref['channel_id'],ref['conversation_id']])
        else:
            match="""t.origin->>'kind'='dialog' AND t.origin->>'provider'=%s
                 AND COALESCE(t.origin->>'lead_id','')=%s
                 AND t.origin->>'channel_id'=%s AND t.origin->>'conversation_id'=%s"""
            args.extend([ref['provider'],str(ref.get('lead_id') or ''),ref['channel_id'],ref['conversation_id']])
            if ref['provider']=='tiktok':
                if 'source_revision' in ref:
                    match+=" AND t.origin->>'source_revision'=%s"
                    args.append(ref['source_revision'])
                else:
                    match+=" AND NOT (t.origin ? 'source_revision')"
            if ref['provider']=='kommo':
                from tenant_crm_relation_identity import current_binding
                binding=current_binding(cur,tenant)
                if not binding:
                    raise unavailable()
                match+=" AND t.origin->>'account_id'=%s AND t.origin->>'connection_generation'=%s"
                args.extend([binding.account_id,binding.connection_generation])
        if target_id:
            match=f'({match}) AND t.id=%s::uuid'
            args.append(identifier(target_id))
        rows=_linked_task_rows(cur,match,args)
        if target_id and not rows:
            raise unavailable()
        if not target_id:
            return public(rows)
        result=dict(rows[0],ordinary_task_read=False)
        try:
            task_for_read(cur,profile,target_id)
        except TenantLinearError as error:
            if error.status not in (403,404):
                raise
        else:
            result['ordinary_task_read']=True
            cur.execute("""SELECT sales_handoff,sales_outcome FROM saas_crm_native_tasks
                WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL""",(tenant,target_id))
            details=cur.fetchone() or {}
            if details.get('sales_handoff'):
                result['sales_handoff']=details['sales_handoff']
                result['sales_outcome']=details['sales_outcome']
        return public(result)


def exact_dialog(cur,tenant,task):
    origin=task.get('origin') or {}
    if origin.get('kind')=='dialog' and origin.get('provider')=='operator_widget':
        return {key:origin[key] for key in ('provider','lead_id','channel_id','conversation_id')}
    if origin.get('kind')=='dialog' and origin.get('provider')=='tiktok':
        if 'source_revision' in origin:
            return {key:origin[key] for key in ('provider','channel_id','conversation_id','source_revision')}
        from tenant_tiktok_source import source_for
        if origin.get('channel_id')==source_for(tenant):
            return {key:origin[key] for key in ('provider','channel_id','conversation_id')}
        return None
    if origin.get('kind')=='dialog' and origin.get('provider')=='kommo':
        from tenant_crm_relation_identity import current_binding
        from tenant_kommo_board_provenance import revisions
        binding=current_binding(cur,tenant)
        if not binding:
            return None
        if origin.get('account_id')!=binding.account_id or origin.get('connection_generation')!=binding.connection_generation:
            return None
        cur.execute("""SELECT raw FROM saas_crm_deals WHERE tenant_id=%s::uuid AND kommo_lead_id=%s
          AND deleted_at IS NULL""",(tenant,origin['lead_id']))
        row=cur.fetchone()
        if row and revisions(cur,tenant,'leads',[origin['lead_id']],binding=binding,
             expected_raw={str(origin['lead_id']):row['raw']}).get(str(origin['lead_id'])):
            return {key:origin[key] for key in ('provider','lead_id','channel_id','conversation_id')}
        return None
    if task.get('channel_id'):
        cur.execute("""SELECT 'connect' AS provider,c.lead_id,c.connect_channel_id::text AS channel_id,c.conversation_id
            FROM saas_connect_conversations c JOIN saas_connect_channels s
            ON (c.tenant_id,c.connect_channel_id)=(s.tenant_id,s.connect_channel_id)
            WHERE c.tenant_id=%s::uuid AND c.connect_channel_id=%s::uuid AND c.conversation_id=%s""",
            (tenant,task['channel_id'],task['conversation_id']))
        return cur.fetchone()
    return None


def tiktok_target(profile,task_id):
    with _connect() as conn,conn.cursor() as cur:
        current,task=task_for_read(cur,profile,task_id)
        source=exact_dialog(cur,current['tenant_id'],task)
        if not source or source['provider']!='tiktok' or 'source_revision' in source:
            raise unavailable()
        from tenant_zernio_task_origin import reserved_source
        if reserved_source(current,source):
            raise unavailable()
        return source['channel_id'],source['conversation_id']


def read_target(profile,task_id,kind,before=None):
    from tenant_task_flow import public
    with _connect() as conn,conn.cursor() as cur:
        profile,task=task_for_read(cur,profile,task_id)
        tenant=profile['tenant_id']
        if kind=='dialog':
            source=exact_dialog(cur,tenant,task)
            if not source or source['provider']=='tiktok':
                raise unavailable()
            channel='connect:'+source['channel_id'] if source['provider']=='connect' else source['channel_id']
            if not channel:
                raise unavailable()
            cur.execute("""SELECT id::text,external_id,direction,author_name,body,message_type,
                COALESCE(happened_at,created_at) AS at, raw
              FROM saas_crm_messages WHERE tenant_id=%s::uuid AND channel=%s AND kommo_lead_id=%s
              AND direction IN ('incoming','outgoing')
              AND (%s::uuid IS NULL OR (COALESCE(happened_at,created_at),id)<(
                SELECT COALESCE(happened_at,created_at),id FROM saas_crm_messages
                WHERE tenant_id=%s::uuid AND channel=%s AND kommo_lead_id=%s AND id=%s::uuid))
              ORDER BY COALESCE(happened_at,created_at) DESC,id DESC LIMIT 51""",
              (tenant,channel,source['lead_id'],before,tenant,channel,source['lead_id'],before))
            rows=cur.fetchall()
            messages=[]
            kinds={'image','photo','audio','ptt','voice','voice_message','video','document','file'}
            for value in reversed(rows[:50]):
                row=dict(value)
                external_id=row.pop('external_id')
                raw=row.pop('raw',None)
                if external_id and row['message_type'] in kinds:
                    from tenant_media_evidence import media_version
                    version = {'expected_media_version': media_version(raw)} if source['provider']=='connect' else {}
                    row['attachment_url']='/api/platform/crm/chat/attachment?'+urlencode({
                        'linked_task_id':task_id,'lead_id':source['lead_id'],'message_id':external_id,
                        'channel_id':source['channel_id'],'conversation_id':source['conversation_id'],
                        'expected_tenant_id':tenant,'expected_user_id':profile['telegram_id'],**version})
                messages.append(row)
            return public({'kind':kind,'messages':messages,
                           'next_before':rows[49]['id'] if len(rows)>50 else None})
        origin=task.get('origin') or {}
        if kind=='case' and origin.get('kind')=='case':
            cur.execute("""SELECT id::text,title,description,employee_request,status,priority,created_at,resolved_at
              FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid AND deleted_at IS NULL""",
              (tenant,origin['id']))
        elif kind=='deal' and task.get('deal_id'):
            cur.execute("""SELECT d.id::text,d.title,d.description,d.created_at,s.name AS status,
                m.display_name AS responsible_name
              FROM saas_crm_native_deals d
              LEFT JOIN saas_tenant_pipeline_stages s
                ON (d.tenant_id,d.pipeline_id,d.stage_id)=(s.tenant_id,s.pipeline_id,s.stage_id)
              LEFT JOIN saas_tenant_members m ON (m.tenant_id,m.telegram_id)=(d.tenant_id,d.responsible_id)
              WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL""",(tenant,task['deal_id']))
        elif kind=='contact' and task.get('contact_id'):
            cur.execute("""SELECT id::text,display_name AS title,phone,email
              FROM saas_crm_native_contacts WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL""",
              (tenant,task['contact_id']))
        elif kind=='company' and task.get('company_id'):
            cur.execute("""SELECT id::text,name AS title,phone,email,description
              FROM saas_crm_native_companies WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL""",
              (tenant,task['company_id']))
        else:
            raise unavailable()
        row=cur.fetchone()
        if not row:
            raise unavailable()
        return public({'kind':kind,**row})
