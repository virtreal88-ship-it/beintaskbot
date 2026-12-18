"""Adapters over existing CRM writers. All effects borrow the journal transaction."""
from datetime import datetime, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5

from tenant_linear_policy import TenantLinearError

TRIGGER_TOOLS = {
    'crm_create_task':'task.create',
    'crm_create_contact':'contact.create',
    'crm_create_company':'company.create',
    'crm_create_deal':'deal.create',
    'crm_move_deal':'deal.move',
    'crm_assign_deal':'deal.assign',
    'crm_create_case':'case.create',
    'crm_assign_case':'case.assign',
    'crm_comment':'dialog.comment',
    'crm_assign_task':'task.assign',
    'crm_set_task_status':'task.set_status',
    'crm_read_documents':'crm.documents',
    'crm_capture_phone':'customer.save_phone',
    'crm_transfer_dialog':'dialog.transfer',
}
FIELD_LIMITS = {'crm_contact_name':180,'crm_case_title':160,
                'crm_case_description':1000,'crm_case_steps':1000,
                'crm_comment_text':2000,'crm_task_status':15,'crm_deal_stage_id':120}
TOOL_FIELDS = {
    'task.create': {'text':'native_task_text'},
    'contact.create': {'name':'crm_contact_name'},
    'company.create': {'name':'native_company_name'},
    'deal.create': {'title':'native_deal_title','pipeline_id':'native_pipeline_id','stage_id':'native_stage_id'},
    'deal.move': {'stage_id':'crm_deal_stage_id'},
    'deal.assign': {},
    'case.create': {'title':'crm_case_title','description':'crm_case_description','next_steps':'crm_case_steps'},
    'case.assign': {},
    'dialog.comment': {'text':'crm_comment_text'},
    'task.assign': {},
    'task.set_status': {'status':'crm_task_status'},
    'crm.documents': {},
    'customer.save_phone': {},
    'dialog.transfer': {},
}
PERMISSIONS = {
    'task.create':('tasks','create'),'contact.create':('customers','create'),
    'company.create':('companies','create'),'deal.create':('deals','create'),'deal.move':('deals','update'),'deal.assign':('deals','update'),
    'case.create':('support','create'),'case.assign':('support','update'),'dialog.comment':('dialogs','update'),
    'task.assign':('tasks','assign'),'task.set_status':('tasks','update'),
    'crm.documents':('dialogs','view'),
    'customer.save_phone':('customers','update'),
    'dialog.transfer':('dialogs','update'),
}
PREDECESSORS = {
    'task.assign': {'task.create','task.assign','task.set_status'},
    'task.set_status': {'task.create','task.assign','task.set_status'},
    'deal.move': {'deal.create','deal.assign'},
    'deal.assign': {'deal.create','deal.move'},
    'case.assign': {'case.create'},
}


def arguments(tool, condition, actor):
    args={key:str(condition.get(field) or '').strip() for key,field in TOOL_FIELDS[tool].items()}
    dynamic_description = tool=='case.create' and (condition.get('semantic') or {}).get('intake')=='technical_issue'
    if not all(value for key,value in args.items() if not (dynamic_description and key=='description')):
        raise TenantLinearError('ai_tool_arguments_required',400)
    if tool=='task.create':
        args['responsible_id']=condition.get('native_responsible_id') or actor
    if tool in ('task.assign','case.assign','deal.assign','dialog.transfer'):
        responsible=condition.get('native_responsible_id')
        if type(responsible) is not int or responsible<=0:
            raise TenantLinearError('ai_tool_arguments_required',400)
        args['responsible_id']=responsible
    if tool=='task.set_status' and args['status'] not in ('open','completed'):
        raise TenantLinearError('ai_tool_invalid_task_status',400)
    return args


def _link_external(cur, tenant, actor, tool, document, route, evidence):
    if route['provider'] in ('tiktok','instagram'):
        from tenant_external_dialog_documents import _link,admit_task_route
        route_id=admit_task_route(cur,tenant,actor,(evidence or {})['proof'])
        _link(cur,tenant,actor,route_id,(tool.split('.')[0],document))


def _create_case(cur,tenant,actor,operation,route,args,evidence):
    from tenant_support_access import require_create
    from tenant_support_inbox_store import _audit,create_external_in_transaction,create_in_transaction
    profile={'tenant_id':tenant,'telegram_id':actor}
    require_create(cur,profile)
    if route['provider'] in ('tiktok','instagram'):
        from tenant_external_dialog_documents import _link,admit_task_route
        route_id=admit_task_route(cur,tenant,actor,(evidence or {})['proof'])
        case=create_external_in_transaction(cur,profile,route_id,args,operation,reject_duplicate=True)
        _link(cur,tenant,actor,route_id,('ticket',case['id']))
        return case['id']
    if route['provider']=='operator_widget':
        from tenant_ai_tool_source import widget_origin
        from tenant_external_dialog_documents import _link,_route
        proof = widget_origin(cur,tenant,actor,route,write=True)
        route_id = _route(cur,tenant,proof)
        case = create_external_in_transaction(cur,profile,route_id,args,operation,reject_duplicate=True)
        _link(cur,tenant,actor,route_id,('ticket',case['id']))
        return case['id']
    from tenant_dialog_lifecycle import enabled,_row
    episode={}
    if enabled(cur,tenant):
        work=_row(cur,tenant,route['channel_id'],route['conversation_id']) or {}
        if work.get('state')!='accepted' or work.get('operator_id')!=actor:
            raise TenantLinearError('ai_dialog_assignment_required',409)
        episode={'episode_id':str(work['id']),'expected_revision':work['revision']}
    case=create_in_transaction(cur,tenant,route['channel_id'],route['conversation_id'],
        'AI CRM','ai-crm:'+operation,actor=actor,source='manual',lead_id=route['lead_id'],
        original_description=args['description'],employee_request=args['next_steps'],
        manual_input_hash=operation,reject_duplicate=True,**args,**episode)
    if case['created']:
        _audit(cur,tenant,actor,'support_create','support_ticket',case['id'],{'operation_id':operation})
    return case['id']


def _reject_existing_deal(cur,tenant,actor,route,args,evidence):
    from tenant_ai_related_documents import connect_members,widget_deals
    from tenant_crm_native_access import authorize_create,current_access
    profile=current_access(cur,tenant,actor,'deals','create')
    authorize_create(cur,profile,'deals',tenant,actor)
    if route['provider']=='operator_widget':
        if widget_deals(cur,tenant,route,title=args['title'],pipeline=args['pipeline_id']):
            raise TenantLinearError('ai_tool_existing_deal',409)
        return
    if route['provider']=='connect':
        cur.execute("""SELECT 1 FROM saas_crm_native_deals
            WHERE tenant_id=%s AND channel_id=%s AND conversation_id=ANY(%s::text[])
              AND archived_at IS NULL LIMIT 1""",(tenant,route['channel_id'],connect_members(cur,tenant,route)))
    else:
        from tenant_external_dialog_documents import admit_task_route
        origin=admit_task_route(cur,tenant,actor,(evidence or {})['proof'])
        cur.execute("""SELECT 1 FROM saas_external_dialog_documents r
            JOIN saas_crm_native_deals d ON (d.tenant_id,d.id)=(r.tenant_id,r.id)
            WHERE r.tenant_id=%s AND r.route_id=%s AND r.kind='deal' AND d.archived_at IS NULL
              AND lower(btrim(d.title))=lower(btrim(%s)) AND d.pipeline_id=%s LIMIT 1""",
            (tenant,origin,args['title'],args['pipeline_id']))
    if cur.fetchone():
        raise TenantLinearError('ai_tool_existing_deal',409)


def _comment(cur,tenant,actor,operation,route,text,evidence):
    from tenant_dialog_internal_comments import save_authorized
    from tenant_operator_access import access
    if len(text)>2000 or any(ord(char)==0 or 0xD800<=ord(char)<=0xDFFF for char in text):
        raise TenantLinearError('invalid_comment',400)
    profile={'tenant_id':tenant,'telegram_id':actor}
    _,_,policy=access(cur,profile,'dialogs','update')
    provider=route['provider']
    channel=route['channel_id']
    if provider=='instagram':
        # The ordinary internal comment timeline is keyed by this exact source generation and peer.
        channel=evidence['proof']['source_revision']
    elif provider=='tiktok':
        from tenant_external_dialog_documents import admit_task_route
        channel=admit_task_route(cur,tenant,actor,(evidence or {})['proof'])
    result=save_authorized(cur,(tenant,provider,channel,route['conversation_id'],route.get('lead_id',0)),
                           operation,actor,str(policy.profile.get('display_name') or '')[:120],text)
    return {'comment_id':result['id']}


def _move_deal(conn,cur,tenant,actor,previous,stage):
    from tenant_crm_native_deals import move_deal_stage
    deal=(previous or {}).get('deal_id')
    if not deal:
        raise TenantLinearError('ai_tool_previous_document_required',409)
    cur.execute("""SELECT updated_at FROM saas_crm_native_deals
        WHERE tenant_id=%s AND id=%s AND archived_at IS NULL""",(tenant,deal))
    current=cur.fetchone()
    if not current or not move_deal_stage(tenant,deal,stage,expected_updated_at=current['updated_at'],
                                           actor_id=actor,connection=conn,native_only=True):
        raise TenantLinearError('ai_tool_previous_document_required',409)
    return {'deal_id':deal}


def _assign_deal(conn,cur,tenant,actor,previous,responsible):
    from tenant_crm_native_deals import update_deal
    from tenant_crm_native_access import current_access,locked_resource
    from tenant_crm_scalar_store import lock_admission
    from tenant_crm_writer_fence import lock_card
    from tenant_scoped_access import scoped_access_enabled
    deal=(previous or {}).get('deal_id')
    if not deal:
        raise TenantLinearError('ai_tool_previous_document_required',409)
    if scoped_access_enabled():
        lock_card(cur,tenant,'deal',deal)
    lock_admission(cur,tenant,actor)
    profile=current_access(cur,tenant,actor,'deals','update')
    row=locked_resource(cur,profile,'deals','update','saas_crm_native_deals',tenant,deal)
    if not row:
        raise TenantLinearError('ai_tool_previous_document_required',409)
    cur.execute("""SELECT 1 FROM saas_tenant_pipelines WHERE tenant_id=%s AND pipeline_id=%s
        AND active AND settings->>'provider' IN ('beintaskbot','native') FOR SHARE""",(tenant,row['pipeline_id']))
    if not cur.fetchone():
        raise TenantLinearError('ai_tool_native_pipeline_required',409)
    result=update_deal(tenant,deal,row['title'],row['pipeline_id'],row['stage_id'],
        contact_id=row.get('contact_id'),responsible_id=responsible,channel_id=row.get('channel_id'),
        conversation_id=row.get('conversation_id') or '',description=row.get('description') or '',
        actor_id=actor,connection=conn)
    if not result:
        raise TenantLinearError('ai_tool_previous_document_required',409)
    return {'deal_id':str(result['id'])}


def apply(conn,cur,tenant,actor,operation,tool,route,args,evidence,*,reason,previous=None):
    from tenant_ai_tool_source import route_key
    if tool=='crm.documents':
        from tenant_ai_related_documents import read
        return {'documents':read(cur,tenant,actor,route,evidence)}
    if tool=='task.create':
        from tenant_crm_native_tasks import can_transfer_to_manager,create_task,update_task,_tenant,_profiles
        from tenant_platform import _json
        from tenant_policy import TenantPolicy
        policy=TenantPolicy(_profiles(cur,tenant,_tenant(cur,tenant),[actor],lock=True).get(actor,{}))
        sales=route.get('sales_handoff')
        origin=route_key(route)
        if route['provider']=='instagram':
            origin['source_revision']=evidence['proof']['source_revision']
        sales_data=None
        if sales is not None:
            from tenant_sales_handoff import eligible_managers,lock_candidate,manager_for_request,task_metadata
            from tenant_ai_unverified_phone import extract,incoming_text
            from tenant_dialog_crm_relations import _verified_phone
            from re import fullmatch
            source=route['source']
            verified=(_verified_phone(cur,tenant,route) if route['provider']=='connect'
                else str(((evidence or {}).get('proof') or {}).get('confirmed_phone') or ''))
            confirmed=verified if fullmatch(r'\+?[0-9]{7,15}',verified) else ''
            supplied=extract(incoming_text(cur,tenant,route,source,evidence)) if not confirmed else None
            sales_data={**args['sales_qualification'],'request_message_id':source['id'],
                'rule_id':route['trigger_id'],'phone':confirmed or supplied or '',
                'phone_state':'confirmed' if confirmed else 'customer_supplied' if supplied else 'missing'}
            meta=task_metadata(sales_data,tenant,origin)
            if lock_candidate(cur,tenant,meta):
                raise TenantLinearError('ai_tool_existing_task',409)
            eligible=eligible_managers(cur,tenant,actor,sales)
            responsible=manager_for_request(cur,tenant,route['trigger_id'],sales,eligible,
                chosen=(previous or {}).get('sales_manager_id'))
        else:
            responsible=args['responsible_id']
        transfer = bool(route.get('intake_intent') and responsible!=actor and not policy.privileged
                        and can_transfer_to_manager(policy))
        if ((not policy.privileged and responsible!=actor and not transfer)
                or (not policy.privileged and policy.requires_task_approval(creator_id=actor,executor_id=responsible))):
            raise TenantLinearError('ai_tool_task_assignment_forbidden',403)
        if sales is None and route.get('intake_intent')=='manager_request':
            cur.execute("""SELECT 1 FROM saas_ai_tool_operations o JOIN saas_crm_native_tasks t
                ON t.tenant_id=o.tenant_id AND t.id::text=o.result->>'task_id'
              WHERE o.tenant_id=%s AND o.tool_id='task.create' AND o.state='applied'
                AND o.context->>'trigger_id'=%s AND t.origin=%s::jsonb
                AND t.status='open' AND t.archived_at IS NULL LIMIT 1""",
              (tenant,route['trigger_id'],_json(origin)))
            if cur.fetchone():
                raise TenantLinearError('ai_tool_existing_task',409)
        if sales is None:
            cur.execute("""SELECT 1 FROM saas_crm_native_tasks
              WHERE tenant_id=%s AND created_by=%s AND responsible_id=%s AND origin=%s::jsonb
                AND archived_at IS NULL AND status='open' AND text=%s LIMIT 1""",
              (tenant,actor,responsible,_json(origin),args['text']))
            if cur.fetchone():
                raise TenantLinearError('ai_tool_existing_task',409)
        deadline = datetime.now(timezone.utc)+timedelta(hours=args['due_hours']) if args.get('due_hours') else None
        task=create_task(tenant,None,args['text'],actor if transfer else responsible,
            due_at=deadline,created_by=actor,actor_id=actor,
            idempotency_key=operation,origin=origin,route_proof=(evidence or {}).get('proof'),
            creation_reason=reason,connection=conn,reject_existing=sales is None,sales=sales_data)
        if transfer:
            update_task(tenant,task['id'],args['text'],responsible,due_at=deadline,actor_id=actor,connection=conn)
        return {'task_id':str(task['id']),**({'sales_manager_id':responsible} if sales else {})}
    if tool in ('task.assign','task.set_status'):
        from tenant_crm_native_tasks import _locked_task,_tenant,update_task,set_task_state
        task_id=(previous or {}).get('task_id')
        _tenant(cur,tenant,lock=True)
        if not task_id or not (task:=_locked_task(cur,tenant,task_id)):
            raise TenantLinearError('ai_tool_previous_task_required',409)
        if tool=='task.assign':
            row=update_task(tenant,task_id,task['text'],args['responsible_id'],due_at=task['due_at'],
                            actor_id=actor,connection=conn)
        else:
            row=set_task_state(tenant,task_id,args['status'],actor_id=actor,connection=conn)
        if not row:
            raise TenantLinearError('ai_tool_previous_task_required',409)
        return {'task_id':str(row['id'])}
    if tool=='dialog.comment':
        return _comment(cur,tenant,actor,operation,route,args['text'],evidence)
    if tool=='customer.save_phone':
        from tenant_ai_unverified_phone import extract,incoming_text,masked,note
        phone=extract(incoming_text(cur,tenant,route,route.get('source'),evidence))
        if not phone or masked(phone)!=args.get('phone_mask'):
            raise TenantLinearError('ai_tool_phone_unavailable',409)
        return _comment(cur,tenant,actor,operation,route,note(phone),evidence)
    if tool=='case.create':
        return {'case_id':str(_create_case(cur,tenant,actor,operation,route,args,evidence))}
    if tool=='case.assign':
        from tenant_support_inbox_store import update
        case=(previous or {}).get('case_id')
        if not case:
            raise TenantLinearError('ai_tool_previous_document_required',409)
        update({'tenant_id':tenant,'telegram_id':actor},case,{'assigned_to':args['responsible_id']},connection=conn)
        return {'case_id':case}
    if tool=='dialog.transfer':
        from tenant_ai_intake_transfer import local_transfer
        return local_transfer(conn,cur,tenant,actor,operation,route,args['responsible_id'],evidence=evidence)
    if tool=='deal.move':
        return _move_deal(conn,cur,tenant,actor,previous,args['stage_id'])
    if tool=='deal.assign':
        return _assign_deal(conn,cur,tenant,actor,previous,args['responsible_id'])
    ident=str(uuid5(NAMESPACE_URL,'ai-crm:'+tool+':'+operation))
    if tool=='contact.create':
        from tenant_crm_native_contacts import create_contact
        document=create_contact(tenant,args['name'],contact_id=ident,actor_id=actor,connection=conn)
    elif tool=='company.create':
        from tenant_crm_native_companies import create_company
        document=create_company(tenant,args['name'],company_id=ident,actor_id=actor,connection=conn)
    elif tool=='deal.create':
        from psycopg.errors import UniqueViolation
        from tenant_crm_native_deals import create_deal
        cur.execute("""SELECT 1 FROM saas_tenant_pipelines p JOIN saas_tenant_pipeline_stages s USING(tenant_id,pipeline_id)
            WHERE p.tenant_id=%s AND p.pipeline_id=%s AND s.stage_id=%s
            AND p.active AND p.settings->>'provider' IN ('beintaskbot','native')
            AND s.system_final_outcome IS NULL""",(tenant,args['pipeline_id'],args['stage_id']))
        if not cur.fetchone():
            raise TenantLinearError('ai_tool_native_pipeline_required',409)
        _reject_existing_deal(cur,tenant,actor,route,args,evidence)
        link={'channel_id':route['channel_id'],'conversation_id':route['conversation_id']} if route['provider']=='connect' else {}
        try:
            document=create_deal(tenant,**args,responsible_id=actor,deal_id=ident,actor_id=actor,connection=conn,**link)
        except UniqueViolation as error:
            if error.diag.constraint_name!='saas_crm_native_deals_chat_unique':
                raise
            raise TenantLinearError('ai_tool_existing_deal',409) from None
        except ValueError as error:
            if str(error)!='conversation already linked to another deal':
                raise
            raise TenantLinearError('ai_tool_existing_deal',409) from None
    else:
        raise TenantLinearError('ai_tool_unavailable',409)
    ident=str(document['id'])
    _link_external(cur,tenant,actor,tool,ident,route,evidence)
    return {tool.split('.')[0]+'_id':ident}
