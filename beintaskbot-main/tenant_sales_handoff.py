"""Contract for the sales-only extension of the existing CRM task action."""
from tenant_linear_policy import TenantLinearError

MODES = frozenset(('fixed','choose','round_robin','least_load'))
INTENTS = frozenset(('manager_request','qualified_lead'))
ACTIONS = ['crm_create_task']


def manager_config(value):
    """A bounded, ordered pool of explicit tenant member identifiers."""
    if not isinstance(value,dict) or value.keys() != {'mode','manager_ids'}:
        raise TenantLinearError('sales_manager_config_invalid',400)
    mode,ids=value['mode'],value['manager_ids']
    if (not isinstance(mode,str) or mode not in MODES or
            not isinstance(ids,list) or not 1<=len(ids)<=32 or
            any(type(ident) is not int or not 0<ident<2**63 for ident in ids) or
            len(set(ids))!=len(ids) or mode=='fixed' and len(ids)!=1):
        raise TenantLinearError('sales_manager_config_invalid',400)
    return {'mode':mode,'manager_ids':list(ids)}


def is_sales_rule(rule):
    """Only genuine, task-only sales rules may be ignored by reply-only paths."""
    if not isinstance(rule,dict) or rule.get('trigger_type')!='phrase' or rule.get('actions')!=ACTIONS:
        return False
    cond=rule.get('condition')
    if not isinstance(cond,dict) or set(cond)-{
            'phrase','target_stage_id','task_text','native_task_text',
            'native_responsible_id','crm_task_due_hours','semantic','sales_handoff'}:
        return False
    if any(cond.get(key) for key in ('phrase','target_stage_id','task_text','native_responsible_id')):
        return False
    semantic=cond.get('semantic')
    raw_text=cond.get('native_task_text')
    hours=cond.get('crm_task_due_hours')
    if (not isinstance(semantic,dict) or not isinstance(semantic.get('intake'),str) or
            semantic['intake'] not in INTENTS or type(hours) is not int or not 1<=hours<=720 or
            not isinstance(raw_text,str) or not 1<=len(raw_text.strip())<=500):
        return False
    try:
        from tenant_ai_semantic_triggers import validate
        validate(semantic)
        manager_config(cond.get('sales_handoff'))
    except (TenantLinearError, ValueError, TypeError):
        return False
    return True


def choose_manager(config, eligible, *, chosen=None, previous=None, open_counts=None):
    """Select from freshly authorized members; absence never defaults to an outsider."""
    cfg=manager_config(config)
    mode=cfg['mode']
    pool=cfg['manager_ids']
    members=set(eligible)
    candidates=[ident for ident in pool if ident in members]
    if not candidates:
        raise TenantLinearError('sales_manager_unavailable',409)
    if mode=='choose':
        if chosen is None:
            raise TenantLinearError('sales_manager_selection_required',409)
        if type(chosen) is not int or chosen not in candidates:
            raise TenantLinearError('sales_manager_selection_changed',409)
        return chosen
    if chosen is not None:
        raise TenantLinearError('sales_manager_selection_unavailable',409)
    if mode=='round_robin' and previous in pool:
        start=pool.index(previous)+1
        return next(ident for ident in pool[start:]+pool[:start] if ident in members)
    if mode=='least_load':
        counts=open_counts or {}
        return min(candidates,key=lambda ident: counts.get(ident,0))
    return candidates[0]


def task_metadata(data, tenant, origin):
    """Canonical obligation/evidence keys. No actor, assignee or mutable prose in either."""
    import hashlib
    import json
    import re
    from uuid import UUID
    keys={'request_message_id','rule_id','product','business_type','contact_request','phone','phone_state'}
    if (not isinstance(data,dict) or set(data)!=keys or
            origin.get('provider') not in {'connect','instagram','tiktok','operator_widget'}):
        raise TenantLinearError('sales_handoff_context_required',409)
    msg=data['request_message_id']
    if not isinstance(msg,str) or not 1<=len(msg)<=1024 or any(ord(c)<32 for c in msg):
        raise TenantLinearError('sales_handoff_context_required',409)
    try:
        rule=str(UUID(str(data['rule_id'])))
    except (ValueError,TypeError):
        raise TenantLinearError('sales_handoff_context_required',409) from None
    summary={}
    for key,max_length in (('product',120),('business_type',120),('contact_request',32)):
        if not isinstance(data[key],str) or len(data[key])>max_length:
            raise TenantLinearError('sales_handoff_context_required',409)
        summary[key]=' '.join(data[key].split())
    if summary['contact_request'] not in ('callback','consultation','demo','interest'):
        raise TenantLinearError('sales_handoff_context_required',409)
    number,state=data['phone'],data['phone_state']
    if (state not in ('missing','customer_supplied','confirmed') or not isinstance(number,str) or
            (not re.fullmatch(r'\+?[0-9]{7,15}',number) if state!='missing' else bool(number))):
        raise TenantLinearError('sales_handoff_context_required',409)
    summary.update(phone=number,phone_state=state)
    route=[str(tenant),origin['provider'],origin['channel_id'],origin['conversation_id'],
           origin.get('source_revision','')]
    def digest(value):
        return hashlib.sha256(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    return {'summary':summary,'route_key':digest(route),'evidence_key':digest([*route,msg]),'rule_id':rule}


def lock_distribution(cur,tenant):
    # Different rules can share managers, so they must not read the same
    # pre-assignment load concurrently inside one tenant.
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                (f'sales-handoff:{tenant}:distribution',))


def lock_candidate(cur, tenant, metadata):
    """Serialize callback selection and pool allocation for this company."""
    lock_distribution(cur,tenant)
    cur.execute("""SELECT id,status,responsible_id FROM saas_crm_native_tasks
        WHERE tenant_id=%s::uuid AND (sales_evidence_key=%s OR
            (sales_route_key=%s AND archived_at IS NULL AND status='open'))
        ORDER BY (sales_evidence_key=%s) DESC NULLS LAST LIMIT 1 FOR UPDATE""",
        (tenant,metadata['evidence_key'],metadata['route_key'],metadata['evidence_key']))
    return cur.fetchone()


def eligible_managers(cur, tenant, actor, config):
    from tenant_crm_native_tasks import _profiles,_tenant,_eligible,can_transfer_to_manager
    from tenant_policy import TenantPolicy
    pool=manager_config(config)['manager_ids']
    profiles=_profiles(cur,tenant,_tenant(cur,tenant,lock=True),[actor,*pool],lock=True)
    policy=TenantPolicy(profiles.get(actor) or {})
    if not policy.allows_action('tasks','create'):
        raise TenantLinearError('ai_tool_permission_required',403)
    return {person:profiles[person]['display_name'] for person in pool
            if person in profiles and profiles[person].get('active') is True
            and _eligible(profiles[person],{})
            and (actor==person or policy.privileged or
                 (profiles[person].get('role')=='manager' and can_transfer_to_manager(policy)))
            and (policy.privileged or not policy.requires_task_approval(creator_id=actor,executor_id=person))}


def manager_for_request(cur, tenant, rule, config, eligible, *, chosen=None):
    mode=config['mode']
    previous=None
    counts={}
    if mode=='round_robin':
        cur.execute("""SELECT responsible_id FROM saas_crm_native_tasks
            WHERE tenant_id=%s::uuid AND sales_rule_id=%s::uuid
            ORDER BY created_at DESC,id DESC LIMIT 1""",(tenant,rule))
        previous=(cur.fetchone() or {}).get('responsible_id')
    elif mode=='least_load':
        cur.execute("""SELECT responsible_id,count(*) AS n FROM saas_crm_native_tasks
            WHERE tenant_id=%s::uuid AND sales_route_key IS NOT NULL
              AND status='open' AND archived_at IS NULL AND responsible_id=ANY(%s::bigint[])
            GROUP BY responsible_id""",(tenant,list(eligible)))
        counts={row['responsible_id']:row['n'] for row in cur.fetchall()}
    return choose_manager(config,eligible,chosen=chosen,previous=previous,open_counts=counts)


def create_manual(profile, args, *, remote=None):
    """Staff explicitly classifies the current authorized inbound; no model or output send."""
    from uuid import NAMESPACE_URL,uuid5
    from tenant_ai_crm_tool_runtime import _message
    from tenant_ai_tool_source import lock_source
    from tenant_ai_unverified_phone import extract,incoming_text
    from tenant_crm_native_tasks import _connect,create_task
    from tenant_native_task_context import authorized_route,normalize_origin
    from tenant_dialog_crm_relations import _verified_phone
    from re import fullmatch

    tenant,actor=str(profile['tenant_id']),int(profile['telegram_id'])
    manual=args.get('sales_callback')
    if (not isinstance(manual,dict) or set(manual)!={'product','business_type','contact_request'}
            or args.get('deal_id') or not args.get('due_at')):
        raise TenantLinearError('sales_handoff_context_required',400)
    origin=normalize_origin(args.get('origin'),None)
    provider=origin.get('provider')
    if origin['kind']!='dialog' or provider not in {'connect','operator_widget','tiktok','instagram'}:
        raise TenantLinearError('sales_handoff_context_required',400)
    proof=None
    with _connect() as conn,conn.cursor() as cur:
        lock_source(cur,tenant,origin)
        if provider in ('tiktok','instagram'):
            proof=(remote or {}).get('proof') or {}
            if (any(proof.get(key)!=origin[key] for key in ('provider','channel_id','conversation_id')) or
                    provider=='instagram' and proof.get('source_revision')!=origin.get('source_revision')):
                raise TenantLinearError('sales_handoff_context_required',409)
            if provider=='instagram':
                from tenant_ai_crm_tool_runtime import route_state
                route_state(cur,tenant,origin,remote)
        elif provider=='operator_widget':
            from tenant_ai_tool_source import widget_authority
            widget_authority(cur,profile,origin,write=True)
        else:
            admitted_tenant,admitted_actor,_,resolved=authorized_route(cur,profile,origin)
            from tenant_ai_group_coordination import group_jid
            if (admitted_tenant!=tenant or int(admitted_actor)!=actor or resolved.get('owner_overview_read_only') or
                    group_jid(origin['conversation_id']) or resolved.get('group_jid')):
                raise TenantLinearError('sales_handoff_context_required',409)
        source=_message(cur,tenant,origin,remote)
        if not source or source.get('direction')!='incoming':
            raise TenantLinearError('sales_handoff_incoming_required',409)
        verified=_verified_phone(cur,tenant,origin) if provider=='connect' else str((proof or {}).get('confirmed_phone') or '')
        number=verified if fullmatch(r'\+?[0-9]{7,15}',verified) else ''
        supplied=extract(incoming_text(cur,tenant,origin,source,remote)) if not number else None
        ticket={**manual,'request_message_id':source['id'],
                'rule_id':str(uuid5(NAMESPACE_URL,'beintaskbot:staff-sales:'+tenant)),
                'phone':number or supplied or '',
                'phone_state':'confirmed' if number else 'customer_supplied' if supplied else 'missing'}
        return create_task(tenant,None,args.get('text'),int(args.get('responsible_id') or actor),
            due_at=args['due_at'],created_by=actor,idempotency_key=args.get('request_id'),actor_id=actor,
            origin=origin,creation_reason=args.get('creation_reason',''),priority=args.get('priority','normal'),
            route_proof=proof,connection=conn,sales=ticket,
            customer_name=args.get('customer_name',''),customer_phone=args.get('customer_phone',''),customer_contact_id=args.get('customer_contact_id'))


def notify_manager_unavailable(cur,tenant,route,source):
    """One existing bell notification per exact inbound, with no transcript or phone."""
    from hashlib import sha256
    import json
    from uuid import NAMESPACE_URL,uuid5
    key='sales-manager-unavailable:'+sha256(json.dumps(
        [route['provider'],route['channel_id'],route['conversation_id'],source['id']],
        separators=(',',':')).encode()).hexdigest()
    cur.execute("""SELECT telegram_id FROM saas_tenant_members
        WHERE tenant_id=%s::uuid AND active AND role='owner'""",(tenant,))
    for owner in cur.fetchall():
        ident=str(uuid5(NAMESPACE_URL,f'beintaskbot:{tenant}:{owner["telegram_id"]}:{key}'))
        cur.execute("""INSERT INTO saas_tenant_notifications(id,tenant_id,telegram_id,event_key,title,body,target_url)
            VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,'/app?view=dialogs') ON CONFLICT (id) DO NOTHING""",
            (ident,tenant,owner['telegram_id'],key,'Продажи: не назначен менеджер',
             'Запрос клиента ждёт обработки. Проверьте настройки распределения.'))
