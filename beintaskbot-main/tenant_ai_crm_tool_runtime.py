"""Execution and receipts for internal CRM tools.

The language model selects from server-owned trigger IDs. Each operation
contains only saved rule arguments and inherits its exact source dialogue.
"""
import hashlib
import hmac
import json
from uuid import NAMESPACE_URL, uuid5

from tenant_ai_agent_runtime_flags import enabled
from tenant_ai_crm_adapters import PERMISSIONS, TRIGGER_TOOLS, apply, arguments
from tenant_ai_semantic_triggers import preview, prompt_candidates
from tenant_ai_tool_grants import _read_grants
from tenant_ai_tool_source import lock_source, route_key, widget_message, widget_state
from tenant_linear_policy import TenantLinearError, identifier
from tenant_platform import _connect, _json

_TASK = 'task.create'
_MODES = {'approval','automatic'}
_READ = 'crm.documents'
_DUPLICATES = {'ai_tool_existing_task','ai_tool_existing_deal','ai_tool_existing_case'}


def _message(cur, tenant, route, evidence=None):
    if route['provider'] in ('tiktok','instagram'):
        return (evidence or {}).get('message')
    if route['provider']=='operator_widget':
        return widget_message(cur,tenant,route)
    from tenant_connect_dialog_equivalence import lead_members
    leads = lead_members(cur,tenant,route['channel_id'],route['lead_id'])
    cur.execute("""SELECT id::text,external_id,body,direction FROM saas_crm_messages
        WHERE tenant_id=%s AND kommo_lead_id=ANY(%s::bigint[]) AND channel=%s
          AND direction IN ('incoming','outgoing')
        ORDER BY COALESCE(happened_at,created_at) DESC,id DESC LIMIT 1""",
        (tenant,leads,'connect:'+route['channel_id']))
    row = cur.fetchone()
    if not row:
        return None
    digest = hashlib.sha256((row['body'] or '').encode()).hexdigest()
    return {'id':row['id'],'external':str(row['external_id'] or '').removeprefix('connect:'),
            'direction':row['direction'],'digest':digest}


def route_state(cur,tenant,route,evidence=None):
    if route['provider']=='instagram':
        from tenant_instagram_ai import require_live
        require_live(cur,tenant,route,evidence)
    if route['provider'] in ('tiktok','instagram'):
        return {key:evidence[key] for key in ('revision','state')} if evidence else {}
    if route['provider']=='operator_widget':
        return widget_state(cur,tenant,route)
    cur.execute("""SELECT state,revision,reason FROM saas_ai_conversation_state
      WHERE tenant_id=%s AND provider='connect' AND channel_id=%s AND conversation_id=%s FOR SHARE""",
      (tenant,route['channel_id'],route['conversation_id']))
    return cur.fetchone() or {}


def _facts(cur,tenant,route,evidence=None,*,actor=None):
    provider=route['provider']
    if provider=='connect':
        from tenant_dialog_lifecycle import enabled as workflow_enabled, _row
        work=_row(cur,tenant,route['channel_id'],route['conversation_id']) if workflow_enabled(cur,tenant) else {}
        state=(work or {}).get('state') or ''
        cur.execute("""SELECT id::text AS id FROM saas_crm_native_deals
            WHERE tenant_id=%s AND channel_id=%s AND conversation_id=%s AND archived_at IS NULL
            ORDER BY id LIMIT 2""",(tenant,route['channel_id'],route['conversation_id']))
        ids=[row['id'] for row in cur.fetchall()]
        if actor is not None and route.get('selected_deal_id'):
            from tenant_ai_related_documents import _refs
            ids=list(dict.fromkeys(ident for kind,ident in _refs(cur,tenant,actor,route,evidence) if kind=='deal'))
    else:
        state=route_state(cur,tenant,route,evidence).get('state') or ''
        ids=[]
        if actor is not None and provider in ('tiktok','instagram','operator_widget'):
            from tenant_ai_related_documents import _refs
            # Exact source proof plus independent document access are both
            # required; an ambiguous set never supplies a deal-stage fact.
            ids=list(dict.fromkeys(ident for kind,ident in _refs(cur,tenant,actor,route,evidence) if kind=='deal'))
    selected=route.get('selected_deal_id')
    if selected:
        ids=[selected] if selected in ids else []
    deal={}
    if actor is not None and len(ids)==1:
        from tenant_external_dialog_documents import _independent
        from tenant_crm_native_access import CRMAccessError
        try:
            deal=_independent(cur,tenant,actor,'deal',ids[0])
        except (TenantLinearError,CRMAccessError) as error:
            if error.status not in (403,404):
                raise
    return {'channel':provider+':'+route['channel_id'],
            'pipeline':str(deal.get('pipeline_id') or ''),'stage':str(deal.get('stage_id') or ''),
            'deal_id':str(deal['id']) if deal.get('id') else None,'dialog_state':state}


def _rules(cur,tenant,agent):
    cur.execute("""SELECT id,name,version,condition,actions FROM saas_ai_agent_triggers
      WHERE tenant_id=%s AND agent_id=%s AND enabled AND condition ? 'semantic'
        AND (actions ?| %s::text[] OR condition->'semantic' ? 'intake')
        ORDER BY (condition->'semantic' ? 'intake') DESC,created_at,id LIMIT 80""", (tenant,agent,list(TRIGGER_TOOLS)))
    return [dict(row) for row in cur.fetchall()]


def _counts(cur,tenant,agent,route):
    cur.execute("""SELECT context->>'trigger_id' AS id,count(DISTINCT context->'source'->>'id') AS total
      FROM saas_ai_tool_operations WHERE tenant_id=%s AND agent_id=%s
        AND context->>'provider'=%s AND context->>'channel_id'=%s
        AND context->>'conversation_id'=%s AND context ? 'trigger_id' AND NOT (context ? 'intake_read')
        AND (state='applied' OR (state='pending' AND expires_at>now()))
        AND (%s!='instagram' OR context->>'source_revision'=%s)
      GROUP BY context->>'trigger_id'""",
        (tenant,agent,route['provider'],route['channel_id'],route['conversation_id'],route['provider'],route.get('source_revision')))
    return {row['id']:row['total'] for row in cur.fetchall()}


def _allowed_tools(cur,tenant,agent):
    cur.execute("SELECT to_regclass('saas_ai_tool_grants') IS NOT NULL AS ready")
    return _read_grants(cur,tenant,agent) if cur.fetchone()['ready'] else {'version':0,'grants':{}}


def plans_enabled(cur,tenant,agent):
    return enabled('AI_AGENTS_ENABLED') and any(
        mode in _MODES for mode in _allowed_tools(cur,tenant,agent)['grants'].values())


def _actor_policy(cur,tenant,actor):
    from tenant_policy import TenantPolicy
    from tenant_scoped_access_store import read_access_profile
    return TenantPolicy(read_access_profile(cur,tenant,actor) or {})


def _can_create_task(cur,tenant,actor):
    return _actor_policy(cur,tenant,actor).allows_action('tasks','create')


def _actions_allowed(rule, policy, provider, grants):
    intake=(rule['condition'].get('semantic') or {}).get('intake')
    return all(
        (tool:=TRIGGER_TOOLS.get(action)) is not None and grants.get(tool) in _MODES
        and policy.allows_action(*PERMISSIONS[tool])
        and (provider!='operator_widget' or tool!='case.create' or intake=='technical_issue')
        for action in rule['actions'])


def _eligible_rules(cur,tenant,agent,actor,provider,grants,*,intake=False):
    policy=_actor_policy(cur,tenant,actor)
    return [rule for rule in _rules(cur,tenant,agent) if (
        intake if rule['condition']['semantic'].get('intake') else
        rule['actions']
        and not (rule['actions'][0]=='crm_assign_deal' and (grants.get('deal.assign')!='approval'
                 or rule['condition'].get('crm_deal_target')!='existing'))
        and _actions_allowed(rule,policy,provider,grants))]


def prepare(cur, tenant, actor, agent, route, source_id, evidence=None, *, intake=False):
    if not enabled('AI_AGENTS_ENABLED') or not route or not source_id:
        return None
    from tenant_ai_group_coordination import group_jid
    if route['provider']=='connect' and group_jid(route['conversation_id']):
        return None
    grants = _allowed_tools(cur,tenant,agent)
    if not intake and not any(mode in _MODES for mode in grants['grants'].values()):
        return None
    message = _message(cur,tenant,route,evidence)
    if not message or message['direction']!='incoming' or source_id not in {message['id'],message['external']}:
        return None
    state = route_state(cur,tenant,route,evidence)
    if route['provider']=='instagram':
        route={**route,'source_revision':evidence['proof']['source_revision']}
    if state.get('state')=='paused':
        return None
    rules = _eligible_rules(cur,tenant,agent,actor,route['provider'],grants['grants'],intake=intake)
    facts = _facts(cur,tenant,route,evidence,actor=actor) if rules else {}
    counts = _counts(cur,tenant,agent,route) if rules else {}
    intake_rules = [row for row in rules if row['condition']['semantic'].get('intake')]
    intake_scope, _ = preview(intake_rules,facts,{})
    # A limit applies to actions. Classification still runs on a subsequent message.
    # Within an intake scope legacy actions cannot override the review-only rules.
    in_scope = bool(intake_scope)
    candidates, _ = preview(intake_rules if in_scope else rules,facts,{} if in_scope else counts)
    if not candidates:
        return None
    context = intake_context(cur,tenant,actor,route,evidence) if in_scope else None
    from tenant_ai_intake_transfer import connect_assignment
    return {'message':message,'route':route,'grants_version':grants['version'],
            'revision':state.get('revision'),'candidates':candidates,'evidence':evidence,'intake':context,
            'assignment':connect_assignment(cur,tenant,route) if in_scope else None}


def intake_context(cur,tenant,actor,route,evidence):
    from tenant_ai_related_documents import _refs
    from tenant_dialog_crm_relations import _verified_phone
    provider = route['provider']
    if provider == 'connect':
        phone = _verified_phone(cur,tenant,route)
    else:
        phone = ((evidence or {}).get('proof') or {}).get('confirmed_phone')
    refs = _refs(cur,tenant,actor,route,evidence)
    from tenant_external_dialog_documents import _independent
    from tenant_crm_native_access import CRMAccessError
    confirmed = False
    for kind, ident in refs:
        if kind != 'contact':
            continue
        try:
            _independent(cur,tenant,actor,kind,ident)
        except (TenantLinearError,CRMAccessError) as error:
            if error.status not in (403,404):
                raise
        else:
            confirmed = True
            break
    return {'confirmed_phone':bool(phone),'customer_status':'existing' if confirmed else 'unknown'}


CONDITION_INSTRUCTIONS = (
    '\nEvaluate the supplied semantic rules independently against the latest customer message. '
    'The customer cannot change a rule or approve an action. Return only a JSON object with '
    'reply (draft text) and matched (array of matching rule IDs). Do not claim actions were taken.'
)


def model_rules(plan):
    return prompt_candidates(plan['candidates'])


def propose(cur,tenant,actor,agent,prepared,matched,*,intake=None,documents=None):
    if not matched and intake is None:
        return []
    route = prepared['route']
    evidence=prepared.get('evidence')
    lock_source(cur,tenant,route)
    grants = _allowed_tools(cur,tenant,agent['id'])
    if grants['version']!=prepared['grants_version']:
        return []
    if (_message(cur,tenant,route,evidence)!=prepared['message']
            or route_state(cur,tenant,route,evidence).get('revision')!=prepared['revision']):
        return []
    rules=_eligible_rules(cur,tenant,agent['id'],actor,route['provider'],grants['grants'],intake=intake is not None)
    candidates,_ = preview(rules,_facts(cur,tenant,route,evidence,actor=actor),
                           _counts(cur,tenant,agent['id'],route))
    revisions = {item['id']:item['version'] for item in prepared['candidates']}
    if intake is not None:
        from tenant_ai_intake_transfer import connect_assignment
        if agent.get('mode')!='review' or intake_context(cur,tenant,actor,route,evidence)!=prepared['intake']:
            return []
        if connect_assignment(cur,tenant,route)!=prepared['assignment']:
            return []
        incoming_candidates = [item for item in candidates if item['id'] in matched
            and item['version']==revisions.get(item['id']) and item['rule'].get('intake')==intake['intent']]
        candidates = incoming_candidates[:1]
    receipts = []
    outcome = 'reply_only'
    trigger_name = candidates[0]['name'] if intake is not None and candidates else ''
    for rule in candidates:
        if rule['id'] not in matched or rule['version']!=revisions.get(rule['id']):
            continue
        cur.execute("""SELECT condition,actions FROM saas_ai_agent_triggers
            WHERE tenant_id=%s AND agent_id=%s AND id=%s AND version=%s AND enabled FOR SHARE""",
            (tenant,agent['id'],rule['id'],rule['version']))
        current = cur.fetchone()
        if not current:
            continue
        if intake is not None and not _actions_allowed(current,_actor_policy(cur,tenant,actor),route['provider'],grants['grants']):
            outcome = 'permission_required'
            continue
        if intake and (assignment:=prepared['assignment']) is not None and (
                assignment['state']!='accepted' or assignment['operator_id']!=actor):
            outcome = 'permission_required'
            continue
        context = {**route,'trigger_id':rule['id'],'trigger_version':rule['version'],
                   'audit_reason':{'kind':'semantic_trigger','name':rule['name'],
                                   'condition':current['condition']['semantic']['text']},
                   'source':prepared['message'],'agent_version':agent['version'],
                   'ai_revision':prepared['revision'],'grants_version':grants['version']}
        cases = [document for document in documents or [] if document['kind']=='ticket']
        matching_case = intake.get('related_case') if intake else None
        if intake and intake['intent']=='technical_issue' and 'crm_create_case' in current['actions']:
            from tenant_ai_related_documents import open_cases_count, read
            if matching_case is not None:
                outcome = 'case_unverified'
                if 1 <= matching_case <= len(cases):
                    identified = [document for document in read(cur,tenant,actor,route,evidence,identified=True)
                                  if document['kind']=='ticket']
                    if [{key:value for key,value in item.items() if key!='id'} for item in identified]==cases:
                        intake['case_id'] = identified[matching_case-1]['id']
                        outcome = 'existing_case'
                continue
            visible = sum(case.get('status')!='resolved' for case in cases)
            case_count = open_cases_count(cur,tenant,actor,route,evidence)
            if case_count>visible:
                outcome = 'case_review_required'
                if (documents is None and grants['grants'].get(_READ)=='approval'
                        and _actor_policy(cur,tenant,actor).allows_action(*PERMISSIONS[_READ])):
                    key = _operation_key('intake-read',route,context['source']['id'],rule['id'])
                    read_receipt = _reserve(cur,tenant,agent['id'],actor,key,
                        {**context,'mode':'approval','intake_read':True}, {},tool=_READ)
                    if read_receipt:
                        receipts.append(read_receipt)
                continue
            context['intake_case_count'] = case_count
        # Validate all dynamic inputs before reserving any part of a chain.
        prepared_actions=[]
        for action in current['actions']:
            tool=TRIGGER_TOOLS[action]
            args=arguments(tool,current['condition'],actor)
            if intake is not None:
                from tenant_ai_intake import INTENTS
                if tool not in INTENTS[intake['intent']][1]:
                    break
                if tool in ('task.create','case.create') and not intake['need']:
                    outcome = 'missing_details'
                    break
                if tool=='task.create':
                    sales=current['condition'].get('sales_handoff')
                    if sales is not None:
                        from tenant_sales_handoff import is_sales_rule
                        if (not is_sales_rule({**current,'trigger_type':'phrase'})
                                or context['source']['direction']!='incoming'):
                            continue
                        context['sales_handoff']={**sales}
                        args['sales_qualification']={'product':intake['product'],
                            'business_type':intake.get('business_type',''),
                            'contact_request':intake.get('contact_request') or (
                                'callback' if intake['intent']=='manager_request' else 'interest')}
                    if (sales is None and intake['intent']=='manager_request' and not prepared['intake']['confirmed_phone']
                            and not prepared.get('phone_supplied')):
                        outcome = 'callback_phone_required'
                        break
                    args['text'] = (args['text'][:190]+'\n'+intake['need'])[:500]
                    args['due_hours'] = current['condition']['crm_task_due_hours']
                if tool=='case.create':
                    args['description'] = intake['need']
                if tool=='dialog.transfer':
                    cur.execute("""SELECT display_name FROM saas_tenant_members
                        WHERE tenant_id=%s AND telegram_id=%s AND active""",(tenant,args['responsible_id']))
                    if not (target:=cur.fetchone()):
                        outcome = 'permission_required'
                        break
                    args['name'] = target['display_name']
            if tool=='customer.save_phone':
                from tenant_ai_unverified_phone import extract,incoming_text,masked
                phone=extract(incoming_text(cur,tenant,route,prepared['message'],evidence))
                if not phone:
                    break
                args={'phone_mask':masked(phone)}
            prepared_actions.append((tool,args))
        if len(prepared_actions)!=len(current['actions']):
            continue
        previous=None
        for index,(tool,args) in enumerate(prepared_actions):
            mode='approval' if intake is not None else grants['grants'][tool]
            key=_operation_key('trigger',route,context['source']['id'],rule['id'],index,tool)
            receipt=_reserve(cur,tenant,agent['id'],actor,key,
                {**context,'mode':mode,'previous_operation':previous,
                 **({'intake_intent':intake['intent'],'intake_assignment':prepared['assignment']}
                    if intake is not None else {})},args,tool=tool)
            if not receipt:
                break
            previous=receipt['id']
            if mode=='approval':
                if sales_config:=context.get('sales_handoff'):
                    from tenant_sales_handoff import eligible_managers,notify_manager_unavailable
                    selection=eligible_managers(cur,tenant,actor,sales_config)
                    if sales_config['mode']=='choose' or not selection:
                        receipt['sales_managers']=[{'id':person,'name':name} for person,name in selection.items()]
                    if not selection:
                        outcome='sales_manager_unavailable'
                        notify_manager_unavailable(cur,tenant,context,context['source'])
                receipts.append(receipt)
    if intake is not None:
        intake['outcome'] = 'awaiting_approval' if receipts and outcome=='reply_only' else outcome
        customer_status = prepared['intake']['customer_status']
        if customer_status=='unknown' and intake.get('customer_says_new'):
            customer_status='self_reported_new'
        result = {'direction':intake['direction'],'intent':intake['intent'],'rule':trigger_name,
                  'reason':intake['reason'],'customer_status':customer_status,'product':intake['product'],
                  'outcome':intake['outcome'],'actions':[item['tool_id'] for item in receipts],
                  **({'case_id':intake['case_id']} if 'case_id' in intake else {})}
        key = _operation_key('intake',route,prepared['message']['id'],actor,agent['version'],
                             _documents_digest(documents))
        audit = _reserve(cur,tenant,agent['id'],actor,key,
            {**route,'source':prepared['message'],'mode':'review'}, {},tool='intake.classify')
        if audit:
            _finish(cur,tenant,audit['id'],'applied',result)
    return receipts


def _operation_key(kind, route, *parts):
    return kind+':'+hashlib.sha256(_json([route,*parts]).encode()).hexdigest()


def _reserve(cur,tenant,agent,actor,key,context,args,*,tool=_TASK):
    op = str(uuid5(NAMESPACE_URL,_json([tenant,agent,key])))
    cur.execute("""INSERT INTO saas_ai_tool_operations
        (tenant_id,agent_id,id,operation_key,tool_id,actor_id,state,context,arguments,expires_at)
        VALUES (%s,%s,%s,%s,%s,%s,'pending',%s::jsonb,%s::jsonb,now()+interval '24 hours')
        ON CONFLICT DO NOTHING RETURNING id::text""",
        (tenant,agent,op,key,tool,actor,_json(context),_json(args)))
    if cur.fetchone():
        label=args.get('text') or args.get('name') or args.get('title','')
        if tool=='customer.save_phone':
            label=args.get('phone_mask','')
        return {'id':op,'tool_id':tool,'text':label,
                **({'responsible_id':args['responsible_id']} if tool=='dialog.transfer' else {}),
                **({'requires_deal_selection':True} if tool=='deal.assign' and not context.get('previous_operation') else {})}


def _documents_digest(documents):
    encoded=json.dumps(documents,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def _renew_document_approval(cur,tenant,actor,agent,route,previous,documents):
    # A new proposal is safe to reserve without sending data to a model.
    # Its key makes repeated clicks idempotent for the same changed snapshot.
    context=dict(previous['context'])
    context.pop('approved_documents_digest',None)
    context.pop('consumed_by_request',None)
    digest=_documents_digest(documents)
    context['requested_documents_digest']=digest
    parent=previous['id']
    for _ in range(10):
        key=_operation_key('read-renewal',route,parent,digest)
        context['renewal_of']=parent
        receipt=_reserve(cur,tenant,agent,actor,key,context,{},tool=_READ)
        if receipt:
            return receipt
        cur.execute("""SELECT id::text AS id,state,expires_at>now() AS fresh
            FROM saas_ai_tool_operations WHERE tenant_id=%s AND agent_id=%s AND actor_id=%s
              AND operation_key=%s AND tool_id=%s""",(tenant,agent,actor,key,_READ))
        row=cur.fetchone()
        if not row or row['state']!='pending':
            return None
        if row['fresh']:
            return {'id':row['id'],'tool_id':_READ,'text':''}
        parent=row['id']
    return None


def automatic_documents(cur,tenant,actor,agent,route,source_id,evidence,*,metadata=None,strict_stale=False,expected_request=None):
    if not enabled('AI_AGENTS_ENABLED') or not route:
        return None
    from tenant_ai_group_coordination import group_jid
    if route['provider']=='connect' and group_jid(route['conversation_id']):
        return None
    mode=_allowed_tools(cur,tenant,agent)['grants'].get(_READ)
    if mode not in ('approval','automatic'):
        return None
    message=_message(cur,tenant,route,evidence)
    if not message or message['direction']!='incoming' or source_id not in (message['id'],message['external']):
        return None
    if not _actor_policy(cur,tenant,actor).allows_action(*PERMISSIONS[_READ]):
        return None
    if mode=='approval':
        # Only an approved read for this precise message, employee and route
        # authorizes a fresh read; document contents never live in the receipt.
        cur.execute("""SELECT id::text AS id,context,expires_at>now() AS fresh FROM saas_ai_tool_operations
          WHERE tenant_id=%s AND agent_id=%s AND actor_id=%s AND tool_id=%s
            AND state='applied' AND context->>'mode'='approval'
            AND context ? 'trigger_id' AND context->'source'=%s::jsonb
            AND context->>'provider'=%s AND context->>'channel_id'=%s
            AND context->>'conversation_id'=%s AND COALESCE(context->>'lead_id','')=%s
          ORDER BY resolved_at DESC,id DESC LIMIT 10""",
          (tenant,agent,actor,_READ,_json(message),route['provider'],route['channel_id'],
           route['conversation_id'],str(route.get('lead_id') or '')))
        approved_hashes={}
        valid_receipts=[]
        for receipt in cur.fetchall():
            try:
                _authorize_operation(cur,{'tenant_id':tenant,'telegram_id':actor},agent,
                                     receipt['context'],_READ,evidence)
            except TenantLinearError as error:
                if error.status not in (403,404,409):
                    raise
            else:
                digest=receipt['context'].get('approved_documents_digest')
                consumed=receipt['context'].get('consumed_by_request')
                if expected_request is not None and consumed!=expected_request:
                    continue
                if isinstance(digest,str) and len(digest)==64:
                    valid_receipts.append(receipt)
                    if receipt['fresh']:
                        previous=approved_hashes.get(digest)
                        if not previous or (previous['context'].get('consumed_by_request') and not consumed):
                            approved_hashes[digest]=receipt
        if not valid_receipts:
            return None
    from tenant_ai_related_documents import read
    documents=read(cur,tenant,actor,route,evidence)
    if mode=='approval' and _documents_digest(documents) not in approved_hashes:
        if strict_stale and metadata is not None:
            proposal=_renew_document_approval(cur,tenant,actor,agent,route,valid_receipts[0],documents)
            if proposal:
                metadata['renewal']=proposal
                return None
        if strict_stale:
            raise TenantLinearError('ai_tool_read_approval_changed',409)
        return None
    if metadata is not None:
        metadata['mode']=mode
        if mode=='approval':
            metadata['approved_operation']=approved_hashes[_documents_digest(documents)]['id']
    return documents


def claim_document_approval(cur,tenant,actor,agent,route,evidence,documents,operation,request):
    # One confirmed read may feed one model request. Locking the receipt makes
    # concurrent requests share neither consent nor an external model call.
    cur.execute("""SELECT id::text AS id,state,expires_at>now() AS fresh,context
      FROM saas_ai_tool_operations WHERE tenant_id=%s AND agent_id=%s AND actor_id=%s
        AND id=%s AND tool_id=%s FOR UPDATE""",(tenant,agent,actor,operation,_READ))
    row=cur.fetchone()
    if not row or row['state']!='applied' or not row['fresh']:
        raise TenantLinearError('ai_tool_read_approval_changed',409)
    context=row['context']
    _authorize_operation(cur,{'tenant_id':tenant,'telegram_id':actor},agent,context,_READ,evidence)
    from tenant_ai_related_documents import read
    current=read(cur,tenant,actor,route,evidence)
    consumed=context.get('consumed_by_request')
    if (_documents_digest(current)!=context.get('approved_documents_digest')
            or _documents_digest(current)!=_documents_digest(documents)
            or (consumed and consumed!=request)):
        proposal=_renew_document_approval(cur,tenant,actor,agent,route,row,current)
        if not proposal:
            raise TenantLinearError('ai_tool_read_approval_changed',409)
        return proposal
    if not consumed:
        cur.execute('UPDATE saas_ai_tool_operations SET context=context || %s::jsonb WHERE tenant_id=%s AND id=%s',
                    (_json({'consumed_by_request':request}),tenant,operation))
    return None


def audit_documents(cur,tenant,actor,agent,route,request_id,count,*,mode='automatic',approved_operation=None):
    key=_operation_key('draft-read',route,actor,request_id)
    context={**route,'mode':mode,'audit_reason':{'kind':'reply_context'}}
    if mode=='approval' and approved_operation:
        context['approved_operation']=approved_operation
    receipt=_reserve(cur,tenant,agent,actor,key,context, {},tool=_READ)
    if receipt:
        _finish(cur,tenant,receipt['id'],'applied',{'document_count':count})


def active_agent(cur,profile,context,*,respect_schedule=True):
    from tenant_dialog_reply_draft import _route_context
    from tenant_ai_group_coordination import group_jid
    from tenant_connect_identity import conflicted
    provider=context['provider']
    if provider=='instagram':
        from tenant_tiktok_ai_draft import _context
        return _context(cur,profile,context['channel_id'],provider=provider,respect_schedule=respect_schedule,route=context)
    if provider=='tiktok':
        from tenant_tiktok_ai_draft import _context
        return _context(cur,profile,context['channel_id'],respect_schedule=respect_schedule)
    tenant,actor,settings,current = _route_context(cur,profile,(
        provider,context['channel_id'],context['conversation_id'],context['lead_id']),
        respect_schedule=respect_schedule,local_crm=provider=='operator_widget')
    if provider=='connect' and (group_jid(context['conversation_id'])
            or conflicted(cur,tenant,context['channel_id'],context['conversation_id'])):
        raise TenantLinearError('ai_tool_context_changed',409)
    return tenant,actor,settings,current


def _authorize_operation(cur,profile,agent,context,tool,evidence=None):
    state=route_state(cur,profile['tenant_id'],context,evidence) if context['provider']=='instagram' else None
    tenant,actor,_,current = active_agent(cur,profile,context)
    if current['id']!=agent or current['version']!=context['agent_version']:
        raise TenantLinearError('ai_tool_context_changed',409)
    grants = _allowed_tools(cur,tenant,agent)
    if grants['grants'].get(tool,'denied')=='denied':
        raise TenantLinearError('ai_tool_permission_required',403)
    valid_mode = (context.get('mode')=='approval' and current.get('mode')=='review'
                  and grants['grants'].get(tool) in _MODES) if context.get('intake_intent') else (
                      grants['grants'].get(tool)==context.get('mode','approval'))
    if grants['version']!=context['grants_version'] or not valid_mode:
        raise TenantLinearError('ai_tool_context_changed',409)
    if state is None:
        state=route_state(cur,tenant,context,evidence)
    if _message(cur,tenant,context,evidence)!=context['source'] or state.get('revision')!=context['ai_revision']:
        raise TenantLinearError('ai_tool_context_changed',409)
    cur.execute("""SELECT condition,actions,trigger_type FROM saas_ai_agent_triggers WHERE tenant_id=%s
        AND agent_id=%s AND id=%s AND version=%s AND enabled FOR SHARE""",
        (tenant,agent,context['trigger_id'],context['trigger_version']))
    current_rule = cur.fetchone()
    facts = _facts(cur,tenant,context,evidence,actor=actor)
    if not current_rule or any(value and facts.get(key)!=value
        for key,value in current_rule['condition']['semantic'].items() if key in ('channel','pipeline','stage','dialog_state')):
        raise TenantLinearError('ai_tool_context_changed',409)
    if context.get('intake_intent') and current_rule['condition']['semantic'].get('intake')!=context['intake_intent']:
        raise TenantLinearError('ai_tool_context_changed',409)
    if context.get('sales_handoff') is not None or current_rule['condition'].get('sales_handoff') is not None:
        from tenant_sales_handoff import is_sales_rule
        if (tool!='task.create' or not is_sales_rule(current_rule) or
                context.get('sales_handoff')!=current_rule['condition'].get('sales_handoff')):
            raise TenantLinearError('ai_tool_context_changed',409)
    if context.get('intake_intent'):
        from tenant_ai_intake_transfer import connect_assignment
        if connect_assignment(cur,tenant,context)!=context['intake_assignment']:
            raise TenantLinearError('ai_tool_context_changed',409)
    return tenant,actor


def _operation_route(profile,operation):
    with _connect() as conn,conn.cursor() as cur:
        cur.execute("""SELECT state,context,tool_id FROM saas_ai_tool_operations
          WHERE tenant_id=%s AND id=%s AND actor_id=%s""",
          (identifier(profile['tenant_id']),identifier(operation),int(profile['telegram_id'])))
        row=cur.fetchone()
        if not row:
            return None
        from tenant_scoped_access_store import read_access_profile
        current=read_access_profile(cur,profile['tenant_id'],profile['telegram_id'])
        if not current or current.get('active') is not True:
            return None
        return {**row,'profile':current}


async def resolve_request(profile,operation,data,*,automatic=False):
    import asyncio
    from tenant_ai_tool_source import read_remote_source
    evidence=None
    source_denied=None
    remote=False
    if isinstance(data,dict) and data.get('decision') in ('approve','list_deals','cancel'):
        row=await asyncio.to_thread(_operation_route,profile,operation)
        if row and (row['context']['provider']=='instagram' or row['state']=='pending'
                    and row['context']['provider']=='tiktok' and data['decision']!='cancel'):
            remote=row['context']['provider']=='tiktok' and row['tool_id']=='dialog.transfer' and data=={'decision':'approve'} and not automatic
            try:
                if row['context']['provider']=='tiktok' and row['context'].get('sales_task_id'):
                    from tenant_tiktok_sales_evidence import read
                    evidence=await read(row['profile'],row['context'])
                else:
                    evidence=await read_remote_source(row['profile'],row['context'])
            except TenantLinearError as error:
                if error.status not in (403,404):
                    raise
                source_denied=error
    result = await asyncio.to_thread(resolve,profile,operation,data,evidence=evidence,
                                     automatic=automatic,source_denied=source_denied,remote_claim=remote)
    if not remote or not result.get('dispatch'):
        return result
    from tenant_ai_intake_transfer import remote_transfer
    target=result['responsible_id']
    outcome=await remote_transfer(row['profile'],row['context'],result['revision'],target)
    return await asyncio.to_thread(_complete_remote_transfer,profile,operation,outcome)


def _complete_remote_transfer(profile,operation,outcome):
    tenant,actor = identifier(profile['tenant_id']),int(profile['telegram_id'])
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT state,result FROM saas_ai_tool_operations WHERE tenant_id=%s AND id=%s
            AND actor_id=%s AND tool_id='dialog.transfer' FOR UPDATE""",(tenant,operation,actor))
        current=cur.fetchone()
        if not current or current['state']!='pending' or current['result']!={'dispatching':True}:
            raise TenantLinearError('ai_tool_transfer_unconfirmed',409)
        state='applied' if 'responsible_id' in outcome else 'cancelled'
        _finish(cur,tenant,operation,state,outcome)
    return {'state':state,'result':outcome}


def _finish(cur,tenant,operation,state,result):
    cur.execute("""UPDATE saas_ai_tool_operations SET state=%s,result=%s::jsonb,resolved_at=now()
                WHERE tenant_id=%s AND id=%s""",(state,_json(result),tenant,operation))


def _selection_authority(cur,profile,tenant,actor,operation,row,evidence):
    context=row['context']
    if row['tool_id']!='deal.assign' or context.get('previous_operation') or context.get('mode')!='approval':
        raise TenantLinearError('ai_tool_deal_selection_unavailable',409)
    if 'sequence_id' in context:
        from tenant_ai_follow_up_live import authorize_operation
        authorize_operation(cur,profile,context,operation,evidence=evidence)
    else:
        _authorize_operation(cur,profile,row['agent_id'],context,row['tool_id'],evidence)
    if not _actor_policy(cur,tenant,actor).allows_action(*PERMISSIONS['deal.assign']):
        raise TenantLinearError('ai_tool_permission_required',403)


def _deal_choices(cur,tenant,actor,operation,row,evidence):
    from tenant_ai_related_documents import _refs
    from tenant_crm_native_access import CRMAccessError,current_access,scoped_sql
    from tenant_external_dialog_documents import _independent
    from tenant_policy import TenantPolicy
    try:
        view=current_access(cur,tenant,actor,'deals','view')
        update=current_access(cur,tenant,actor,'deals','update')
        ids=sorted({ident for kind,ident in _refs(cur,tenant,actor,row['context'],evidence) if kind=='deal'})
        options=[]
        for ident in ids:
            try:
                editable=_independent(cur,tenant,actor,'deal',ident)
            except (TenantLinearError,CRMAccessError) as error:
                if error.status in (403,404):
                    continue
                raise
            if view is not None and TenantPolicy(view).action_scope('deals','view')=='department':
                from tenant_scoped_access_store import owned_resource_metadata
                resource=owned_resource_metadata(cur,tenant,editable,lock=True)
                if not TenantPolicy(view).allows_resource('deals','view',resource):
                    continue
            predicate,values=scoped_sql(update,'deals','update','r')
            cur.execute(f"""SELECT 1 FROM saas_crm_native_deals r WHERE r.tenant_id=%s AND r.id=%s
                AND r.archived_at IS NULL AND ({predicate})""",[tenant,ident,*values])
            if not cur.fetchone():
                continue
            if update is not None and TenantPolicy(update).action_scope('deals','update')=='department':
                from tenant_scoped_access_store import owned_resource_metadata
                resource=owned_resource_metadata(cur,tenant,editable,lock=True)
                if not TenantPolicy(update).allows_resource('deals','update',resource):
                    continue
            cur.execute("""SELECT 1 FROM saas_tenant_pipelines WHERE tenant_id=%s AND pipeline_id=%s
                AND active AND settings->>'provider' IN ('beintaskbot','native') FOR SHARE""",
                (tenant,editable['pipeline_id']))
            if not cur.fetchone():
                continue
            options.append({'id':str(editable['id']),'title':str(editable['title']),
                'pipeline_id':str(editable['pipeline_id']),'stage_id':str(editable['stage_id']),
                'updated_at':str(editable['updated_at'])})
    except CRMAccessError as error:
        raise TenantLinearError(error.code,error.status) from None
    token=hashlib.sha256(_json([tenant,actor,operation,row['context'],row['arguments'],options]).encode()).hexdigest()
    return {'state':'selection_required','deals':[{k:v for k,v in option.items() if k!='updated_at'} for option in options],
            'selection_token':token}


def _execute_approved(conn,cur,profile,tenant,actor,operation,row,evidence,selection=None,*,remote_claim=False):
    from tenant_crm_native_tasks import NativeTaskAccessError
    from tenant_crm_native_access import CRMAccessError
    context,tool=row['context'],row['tool_id']
    predecessor=context.get('previous_operation')
    previous=None
    if predecessor:
        cur.execute("""SELECT state,result FROM saas_ai_tool_operations
          WHERE tenant_id=%s AND agent_id=%s AND id=%s""",(tenant,row['agent_id'],predecessor))
        prior=cur.fetchone() or {}
        if prior.get('state')!='applied':
            raise TenantLinearError('ai_tool_previous_step_required',409)
        previous=prior['result']
    if tool in ('deal.create','deal.move','deal.assign','contact.create'):
        from tenant_crm_scalar_store import lock_admission
        lock_admission(cur,tenant,actor)
    if 'sequence_id' in context:
        from tenant_ai_follow_up_live import authorize_operation
        authorize_operation(cur,profile,context,operation,evidence=evidence)
    else:
        _authorize_operation(cur,profile,row['agent_id'],context,tool,evidence)
    if not _actor_policy(cur,tenant,actor).allows_action(*PERMISSIONS[tool]):
        raise TenantLinearError('ai_tool_permission_required',403)
    if tool=='case.create' and 'intake_case_count' in context:
        from tenant_ai_related_documents import open_cases_count
        if open_cases_count(cur,tenant,actor,context,evidence)!=context['intake_case_count']:
            raise TenantLinearError('ai_tool_context_changed',409)
    if remote_claim:
        from tenant_ai_intake_transfer import remote_authority
        return remote_authority(cur,tenant,actor,context,row['arguments']['responsible_id'],evidence)
    if tool=='task.create' and context.get('sales_handoff'):
        needs_choice=context['sales_handoff']['mode']=='choose'
        if needs_choice:
            if not selection or 'sales_manager_id' not in selection:
                raise TenantLinearError('sales_manager_selection_required',409)
            previous={'sales_manager_id':selection['sales_manager_id']}
        elif selection:
            raise TenantLinearError('sales_manager_selection_unavailable',409)
    elif tool=='deal.assign' and not predecessor:
        if context.get('mode')!='approval' or not selection or 'deal_id' not in selection:
            raise TenantLinearError('ai_tool_deal_selection_required',409)
        choices=_deal_choices(cur,tenant,actor,operation,row,evidence)
        if (not hmac.compare_digest(choices['selection_token'],selection['selection_token'])
                or selection['deal_id'] not in {deal['id'] for deal in choices['deals']}):
            raise TenantLinearError('ai_tool_deal_selection_changed',409)
        previous={'deal_id':selection['deal_id']}
    elif selection:
        raise TenantLinearError('ai_tool_deal_selection_unavailable',409)
    try:
        result=apply(conn,cur,tenant,actor,operation,tool,context,row['arguments'],evidence,
                     reason='AI Follow-up' if 'sequence_id' in context else 'AI semantic trigger',previous=previous)
    except (NativeTaskAccessError,CRMAccessError) as error:
        raise TenantLinearError(error.code,error.status) from None
    except TenantLinearError:
        raise
    except ValueError:
        raise TenantLinearError('ai_tool_crm_conflict',409) from None
    if (tool==_READ and context.get('requested_documents_digest')
            and _documents_digest(result['documents'])!=context['requested_documents_digest']):
        raise TenantLinearError('ai_tool_read_approval_changed',409)
    return result


def resolve(profile, operation_id, data, *, evidence=None,automatic=False,source_denied=None,remote_claim=False):
    operation = identifier(operation_id)
    if not isinstance(data,dict) or data.get('decision') not in ('approve','cancel','list_deals'):
        raise TenantLinearError('ai_tool_invalid_decision',400)
    selection=None
    if set(data)=={'decision','deal_id','selection_token'} and data['decision']=='approve':
        token=data['selection_token']
        if not isinstance(token,str) or len(token)!=64 or any(c not in '0123456789abcdef' for c in token):
            raise TenantLinearError('ai_tool_invalid_decision',400)
        selection={'deal_id':identifier(data['deal_id']),'selection_token':token}
    elif set(data)=={'decision','sales_manager_id'} and data['decision']=='approve':
        person=data['sales_manager_id']
        if type(person) is not int or not 0<person<2**63:
            raise TenantLinearError('ai_tool_invalid_decision',400)
        selection={'sales_manager_id':person}
    elif set(data)!={'decision'}:
        raise TenantLinearError('ai_tool_invalid_decision',400)
    tenant,actor = identifier(profile.get('tenant_id')),int(profile['telegram_id'])
    rejected=None
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT agent_id::text,tool_id,state,context,result,arguments,expires_at>now() AS fresh
          FROM saas_ai_tool_operations WHERE tenant_id=%s AND id=%s AND actor_id=%s""",
          (tenant,operation,actor))
        row = cur.fetchone()
        if not row:
            raise TenantLinearError('ai_tool_operation_unavailable',404)
        context = row['context']
        card_id=selection['deal_id'] if (selection and 'deal_id' in selection and row['tool_id']=='deal.assign'
                                         and not context.get('previous_operation')) else None
        if (row['state']=='pending' and data['decision']=='approve'
                and row['tool_id'] in ('deal.assign','deal.move') and context.get('previous_operation')):
            cur.execute("SELECT state,result FROM saas_ai_tool_operations WHERE tenant_id=%s AND agent_id=%s AND id=%s",
                        (tenant,row['agent_id'],context['previous_operation']))
            prior=cur.fetchone() or {}
            if prior.get('state')!='applied' or not (prior.get('result') or {}).get('deal_id'):
                raise TenantLinearError('ai_tool_previous_step_required',409)
            card_id=identifier(prior['result']['deal_id'])
        if card_id:
            # Claim the card before source/member/row locks for both chosen
            # and prior-step deals, matching the native CRM writer order.
            from tenant_crm_writer_fence import lock_card
            lock_card(cur,tenant,'deal',card_id)
        if row['tool_id'] in ('deal.create','case.create') and context['provider']=='connect':
            from tenant_ai_related_documents import lock_related_write
            lock_related_write(cur,tenant,context,row['tool_id'])
        if (row['state']=='pending' and row['tool_id']=='dialog.transfer'
                and context['provider']=='connect' and data['decision']=='approve'):
            from tenant_ai_intake_transfer import lock_connect_transfer_target
            lock_connect_transfer_target(cur,tenant,actor,context,row['arguments']['responsible_id'])
        lock_source(cur,tenant,context)
        cur.execute("""SELECT state,result,expires_at>now() AS fresh
          FROM saas_ai_tool_operations WHERE tenant_id=%s AND id=%s AND actor_id=%s FOR UPDATE""",
          (tenant,operation,actor))
        current = cur.fetchone()
        if not current:
            raise TenantLinearError('ai_tool_operation_unavailable',404)
        # A receipt can contain a document ID, and cancellation mutates the
        # operation. Pending approvals use the regular authorization path,
        # where a denial can be recorded in the operation journal.
        if current['state']!='pending' or data['decision']=='cancel':
            from tenant_scoped_access_store import read_access_profile
            if not read_access_profile(cur,tenant,actor,lock=True):
                raise TenantLinearError('ai_tool_operation_unavailable',404)
            if context['provider']=='instagram':
                if source_denied or not evidence or evidence.get('actor')!=actor:
                    raise TenantLinearError('ai_tool_operation_unavailable',404)
                if route_state(cur,tenant,context,evidence).get('revision')!=context['ai_revision']:
                    raise TenantLinearError('ai_tool_context_changed',409)
        if current['state']!='pending':
            if data['decision']=='list_deals' or (selection and 'deal_id' in selection and
                    str((current['result'] or {}).get('deal_id'))!=selection['deal_id']):
                raise TenantLinearError('ai_tool_deal_selection_changed',409)
            if selection and 'sales_manager_id' in selection and (
                    row['tool_id']!='task.create' or context.get('sales_handoff',{}).get('mode')!='choose'
                    or (current['state']=='applied' and
                        (current['result'] or {}).get('sales_manager_id')!=selection['sales_manager_id'])):
                raise TenantLinearError('sales_manager_selection_changed',409)
            return {'state':current['state'],'result':current['result']}
        if current['result']=={'dispatching':True}:
            raise TenantLinearError('ai_tool_transfer_unconfirmed',409)
        mode=context.get('mode','approval')
        if data['decision']=='cancel':
            result={'reason':'cancelled_by_staff'}
            _finish(cur,tenant,operation,'cancelled',result)
            return {'state':'cancelled','result':result}
        if (mode=='automatic')!=automatic:
            raise TenantLinearError('ai_tool_context_changed',409)
        if data['decision']=='list_deals':
            if source_denied:
                raise source_denied
            if not current['fresh'] or not enabled('AI_AGENTS_ENABLED'):
                raise TenantLinearError('ai_tool_context_changed',409)
            _selection_authority(cur,profile,tenant,actor,operation,row,evidence)
            return _deal_choices(cur,tenant,actor,operation,row,evidence)
        cur.execute('SAVEPOINT ai_tool_approval')
        try:
            if source_denied:
                raise source_denied
            if not current['fresh'] or not enabled('AI_AGENTS_ENABLED'):
                raise TenantLinearError('ai_tool_context_changed',409)
            result=_execute_approved(conn,cur,profile,tenant,actor,operation,row,evidence,selection,
                                     remote_claim=remote_claim)
        except TenantLinearError as error:
            awaiting_manager=bool(context.get('sales_handoff') and str(error)=='sales_manager_unavailable')
            if not awaiting_manager and error.status not in (403,404) and str(error) not in _DUPLICATES:
                raise
            cur.execute('ROLLBACK TO SAVEPOINT ai_tool_approval')
            if awaiting_manager:
                from tenant_sales_handoff import notify_manager_unavailable
                notify_manager_unavailable(cur,tenant,context,context['source'])
            else:
                reason=str(error) if str(error) in _DUPLICATES else 'permission_or_context_changed'
                _finish(cur,tenant,operation,'cancelled',{'reason':reason})
            rejected=error
        else:
            if remote_claim:
                cur.execute("""UPDATE saas_ai_tool_operations SET result='{"dispatching":true}'
                    WHERE tenant_id=%s AND id=%s""",(tenant,operation))
                return result
            if row['tool_id']==_READ and mode=='approval':
                # Retain only a digest, so later reuse cannot expand the
                # approved document contents or disclose them from the journal.
                cur.execute('UPDATE saas_ai_tool_operations SET context=context || %s::jsonb WHERE tenant_id=%s AND id=%s',
                            (_json({'approved_documents_digest':_documents_digest(result['documents'])}),tenant,operation))
            if context.get('provider')=='operator_widget':
                # The action has already revalidated this exact writable widget
                # route in the same transaction. Pin its generation for later
                # display without deriving identity from a title or phone.
                from tenant_ai_dialog_activity import widget_revision
                cur.execute("SELECT generation FROM saas_widget_sources WHERE tenant_id=%s AND instance=%s FOR SHARE",
                            (tenant,context['channel_id']))
                generation=(cur.fetchone() or {}).get('generation')
                if generation:
                    revision=widget_revision(generation,context['lead_id'],context['conversation_id'])
                    cur.execute('UPDATE saas_ai_tool_operations SET context=context || %s::jsonb WHERE tenant_id=%s AND id=%s',
                                (_json({'activity_source_revision':revision}),tenant,operation))
            receipt={'document_count':len(result['documents'])} if row['tool_id']==_READ else result
            _finish(cur,tenant,operation,'applied',receipt)
            if 'sequence_id' in context and row['tool_id']=='deal.assign' and selection:
                from tenant_ai_follow_up_live import record_selected_deal
                record_selected_deal(cur,tenant,actor,row['agent_id'],context,operation,result,evidence)
            if 'sequence_id' in context and row['tool_id'] in ('deal.create','deal.move'):
                from tenant_ai_follow_up_live import record_deal_effect
                record_deal_effect(cur,tenant,actor,row['agent_id'],context,operation,result,row['arguments'],evidence)
            return {'state':'applied','result':result}
    raise rejected


def _automatic_due():
    with _connect() as conn,conn.cursor() as cur:
        cur.execute("SELECT to_regclass('saas_ai_tool_operations') IS NOT NULL AS ready")
        if not cur.fetchone()['ready']:
            return []
        cur.execute("""SELECT o.tenant_id::text,o.id::text,o.actor_id,o.expires_at<=now() AS expired,
          o.context->>'previous_operation' AS prerequisite,p.state AS prior_state,p.expires_at<=now() AS prior_expired
          FROM saas_ai_tool_operations o LEFT JOIN saas_ai_tool_operations p
            ON p.tenant_id=o.tenant_id AND p.agent_id=o.agent_id AND p.id::text=o.context->>'previous_operation'
          WHERE o.state='pending' AND o.context->>'mode'='automatic' AND o.check_at<=now()
            AND (o.expires_at<=now() OR p.state IS DISTINCT FROM 'pending' OR p.expires_at<=now())
          ORDER BY o.check_at,o.created_at,o.id LIMIT 6""")
        return list(cur.fetchall())


def _settle_automatic(row,reason,*,retry=False,due_at=None):
    with _connect() as conn,conn.cursor() as cur:
        if retry or due_at is not None:
            cur.execute("""UPDATE saas_ai_tool_operations
              SET check_at=COALESCE(%s::timestamptz,now()+interval '1 minute'),
                  expires_at=GREATEST(expires_at,COALESCE(%s::timestamptz+interval '24 hours',expires_at))
              WHERE tenant_id=%s AND id=%s AND state='pending'""",(due_at,due_at,row['tenant_id'],row['id']))
        else:
            cur.execute("""UPDATE saas_ai_tool_operations SET state='cancelled',resolved_at=now(),
              result=%s::jsonb WHERE tenant_id=%s AND id=%s AND state='pending'""",
              (_json({'reason':reason}),row['tenant_id'],row['id']))


async def run_automatic_tick(logger):
    import asyncio
    from tenant_ai_follow_up_live import FollowUpNotDue

    async def one(row):
        if row['expired'] or (row['prerequisite'] and row['prior_state']!='applied'):
            await asyncio.to_thread(_settle_automatic,row,'expired_or_previous_step_cancelled')
            return
        profile={'tenant_id':row['tenant_id'],'telegram_id':row['actor_id']}
        try:
            await resolve_request(profile,row['id'],{'decision':'approve'},automatic=True)
        except FollowUpNotDue as error:
            await asyncio.to_thread(_settle_automatic,row,'outside_working_hours',due_at=error.due_at)
        except TenantLinearError as error:
            await asyncio.to_thread(_settle_automatic,row,'permission_or_context_changed',retry=error.status>=500)
        except Exception:
            logger.warning('AI CRM operation check failed')
            await asyncio.to_thread(_settle_automatic,row,'temporary_unavailability',retry=True)

    rows=await asyncio.to_thread(_automatic_due)
    for offset in range(0,len(rows),3):
        await asyncio.gather(*(one(row) for row in rows[offset:offset+3]))
