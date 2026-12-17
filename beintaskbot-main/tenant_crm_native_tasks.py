"""Native, tenant-owned task lifecycle and stage-entry workflow hook."""
from __future__ import annotations
import uuid
import hashlib
import json
from tenant_native_task_context import normalize_origin, inherit, audit, visible_context
from datetime import datetime,timedelta,timezone
from tenant_platform_core import _connect
from tenant_policy import TenantPolicy
from tenant_scoped_access import scoped_access_enabled, ACTIVE_TENANT_STATUSES
from tenant_scoped_access_store import resource_scope_sql
from tenant_member_access import page_capabilities
from tenant_native_task_access import allows as scoped_task_allowed, capabilities as task_capabilities, read_where

from tenant_workflow_store import _read_tenant_workflow


class NativeTaskAccessError(ValueError):
    def __init__(self,code,status=403):
        super().__init__(code)
        self.code,self.status=code,status


def _require_schema(conn):
    """Startup owns schema installation; task reads/writes never repair it."""
    with conn.cursor() as cur:
        cur.execute('''SELECT bool_and(to_regclass(name) IS NOT NULL) AS ready
          FROM unnest(%s::text[]) AS required(name)''',([
            'saas_tenants','saas_tenant_members','saas_tenant_pipelines',
            'saas_tenant_pipeline_stages','saas_tenant_workflow_policies',
            'saas_crm_native_tasks','saas_crm_native_deals','saas_crm_native_contacts'],))
        if not (cur.fetchone() or {}).get('ready'):
            raise NativeTaskAccessError('task_schema_unavailable',503)


def _tenant(cur,tenant_id,*,lock=False):
    cur.execute('SELECT id,modules,status FROM saas_tenants WHERE id=%s::uuid'+(' FOR SHARE' if lock else ''),(tenant_id,))
    row=cur.fetchone()
    if not row or row.get('status','active') not in ACTIVE_TENANT_STATUSES:raise NativeTaskAccessError('task_access_revoked')
    return row


def _profiles(cur,tenant_id,company,ids=None,*,lock=False):
    # Workflow writes update these policies before memberships. Notifications
    # and unrelated policy rows are deliberately outside this fence.
    if lock:
        cur.execute('''SELECT policy_key FROM saas_tenant_workflow_policies
          WHERE tenant_id=%s::uuid AND policy_key=ANY(%s::text[])
          ORDER BY policy_key FOR SHARE''',(tenant_id,['members','modules']))
        cur.fetchall()
    args=[tenant_id]
    clause=''
    if ids is not None:
        clause=' AND telegram_id=ANY(%s::bigint[])';args.append(sorted(set(ids)))
    cur.execute('''SELECT tenant_id,telegram_id,display_name,role,permissions,active,department_id
      FROM saas_tenant_members WHERE tenant_id=%s::uuid'''+clause+
      ' ORDER BY telegram_id'+(' FOR SHARE' if lock else ''),args)
    rows=cur.fetchall()
    # Read pipeline/stage visibility at the admission point, after a pending
    # membership/policy writer has committed. No stage locks invert FK checks.
    workflow=_read_tenant_workflow(cur,tenant_id)
    return {int(row['telegram_id']):{**dict(row),'tenant_id':str(tenant_id),
        'permissions':row['permissions'] if isinstance(row['permissions'],list) else [],
        'modules':company.get('modules') or {},'tenant_status':company.get('status','active'),'workflow':workflow} for row in rows}


def can_transfer_to_manager(policy):
    return (policy.profile.get('role')=='operator' and policy.allows_action('tasks','assign')
            and bool({'tasks:assign','tasks:manage'} & set(policy.profile.get('permissions') or ())))


def task_assignee_scope(policy):
    view = policy.action_scope('tasks', 'view')
    return 'tenant' if view == 'all' or view is None and policy.privileged else 'self'


def task_can_assign_others(policy):
    # A view scope only exposes eligible names; writes keep the independent
    # assignment grant and existing task/approval checks.
    return task_assignee_scope(policy) == 'tenant' and (
        policy.privileged or policy.allows_action('tasks', 'assign'))


def _actor(profiles,actor_id,action):
    policy=TenantPolicy(profiles.get(int(actor_id)) or {})
    # API creator authority retains its existing granular-action contract.
    # Work eligibility separately requires a visible Tasks page and view/update.
    if not policy.allows_action('tasks',action):
        raise NativeTaskAccessError('task_access_revoked')
    return policy


def _in_manager_scope(policy,deal):
    return any(str(deal.get('pipeline_id'))==str(item['pipeline_id'])
      and (not item['status_ids'] or str(deal.get('stage_id')) in {str(value) for value in item['status_ids']})
      for item in policy.pipeline_scope())


def _eligible(profile,deal):
    policy=TenantPolicy(profile or {})
    if profile and policy.has_scoped_access('tasks'):
        return profile.get('active') is True
    return bool(profile and page_capabilities(profile)['tasks'] and policy.allows_action('tasks','view')
        and policy.allows_action('tasks','update')
        and (profile.get('role')!='manager' or not deal or _in_manager_scope(policy,deal)))


def task_access_allowed(policy,row,actor_id,operation='view'):
    return scoped_task_allowed(policy,row,actor_id,operation)


def _creation_deal_allowed(policy,deal,actor_id):
    # Creating a new task/deal link is not permission to enumerate an otherwise
    # closed deal section. Preserve legacy creation restrictions as an additional
    # condition; related data in an already-authorized task is handled separately.
    if policy.has_scoped_access('deals','view') and not policy.allows_resource('deals','view',{
            **deal,'responsible_member_id':deal.get('access_responsible_id'),
            'responsible_department_id':deal.get('access_responsible_department_id')}):
        return False
    return bool(policy.privileged or (int(deal.get('responsible_id') or 0)==int(actor_id)
      and (policy.profile.get('role')!='manager' or not deal or _in_manager_scope(policy,deal))))


def _admit(cur,tenant_id,company,deal,responsible_id,actor_id=None,*,task=None,action='create',customer_contact_id=None):
    ids=[int(responsible_id)]
    if actor_id is not None:ids.append(int(actor_id))
    if task and task.get('access_responsible_id'):ids.append(int(task['access_responsible_id']))
    if task is None and deal.get('access_responsible_id'):ids.append(int(deal['access_responsible_id']))
    profiles=_profiles(cur,tenant_id,company,ids,lock=True)
    if actor_id is not None:
        if task is None and deal:
            deal_owner=profiles.get(int(deal.get('access_responsible_id') or 0)) or {}
            deal={**deal,'access_responsible_department_id':deal_owner.get('department_id')}
        policy=_actor(profiles,actor_id,action)
        if task is not None:
            owner=profiles.get(int(task.get('access_responsible_id') or 0)) or {}
            current={**deal,**task,'tenant_id':str(tenant_id),
                'access_responsible_department_id':owner.get('department_id')}
            if not task_access_allowed(policy,current,actor_id,action):
                raise NativeTaskAccessError('task_unavailable',404)
        elif deal and not _creation_deal_allowed(policy,deal,actor_id):
            raise NativeTaskAccessError('deal_unavailable',404)
        if task is None and policy.has_scoped_access('tasks','create') and not policy.allows_resource('tasks','create',
                {'tenant_id':str(tenant_id),'responsible_member_id':int(actor_id),
                 'responsible_department_id':profiles[int(actor_id)].get('department_id')}):
            raise NativeTaskAccessError('task_access_revoked')
        # Creation always owns the new document. Assignment scope is a separate
        # unresolved policy: preserve the existing self-only non-admin rule.
        changing_assignee=not scoped_access_enabled() or task is None or int(task['responsible_id'])!=int(responsible_id)
        if changing_assignee and not task_can_assign_others(policy) and int(responsible_id)!=int(actor_id):
            target=profiles.get(int(responsible_id)) or {}
            if not (task and int(task['responsible_id'])==int(actor_id)
                    and target.get('role')=='manager' and can_transfer_to_manager(policy)
                    and policy.action_scope('tasks','view') in (None,'all')):
                raise NativeTaskAccessError('forbidden_assignment')
        if action=='create' and not policy.privileged and policy.requires_task_approval(
                creator_id=int(actor_id),executor_id=int(responsible_id)):
            raise NativeTaskAccessError('approval_required')
        if customer_contact_id:
            _require_task_customer(cur,tenant_id,customer_contact_id,profiles[actor_id])
            # Creating a standalone customer task for oneself must not require
            # list or edit access. Other assignees keep the existing checks.
            if not deal and int(responsible_id)==int(actor_id):
                return int(actor_id)
    # An unchanged assigned member need not retain generic task update rights.
    if scoped_access_enabled() and task and int(task['responsible_id'])==int(responsible_id):
        return int(responsible_id)
    assignment_deal = {} if task and (task.get('origin') or {}).get('kind') in {'standalone','dialog','case'} else deal
    return _assignee(cur,tenant_id,responsible_id,deal=assignment_deal,profiles=profiles)


def _id(value,label):
    try:return str(uuid.UUID(str(value)))
    except (ValueError,TypeError,AttributeError):raise ValueError(f'invalid {label}') from None

def _text(value):
    value=str(value or '').strip()
    if not value or len(value)>3500:return None
    return value

def _due(value):
    if value in (None,''):return None
    try:dt=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    except (TypeError,ValueError):raise ValueError('invalid due date') from None
    if dt.tzinfo is None:raise ValueError('due date needs timezone')
    return dt.astimezone(timezone.utc)

def _assignee(cur,tenant_id,responsible_id,*,deal=None,profiles=None):
    try:person=int(responsible_id)
    except (ValueError,TypeError):raise ValueError('invalid responsible') from None
    if profiles is None:
        company=_tenant(cur,tenant_id,lock=True)
        profiles=_profiles(cur,tenant_id,company,[person],lock=True)
    if not _eligible(profiles.get(person),deal or {}):
        raise NativeTaskAccessError('assignee_unavailable',409)
    return person

def _deal(cur,tenant_id,deal_id,*,lock=True,active_only=True):
    if not deal_id:return {}
    cur.execute("""SELECT d.id,d.title,d.archived_at,d.contact_id,d.company_id,d.responsible_id,d.channel_id,d.conversation_id,d.pipeline_id,d.stage_id,
        d.tenant_id,d.access_responsible_id,owner.department_id AS access_responsible_department_id
        FROM saas_crm_native_deals d
        LEFT JOIN saas_tenant_members owner ON owner.tenant_id=d.tenant_id AND owner.telegram_id=d.access_responsible_id
        WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid"""+(' AND d.archived_at IS NULL' if active_only else '')+(' FOR UPDATE OF d' if lock else ''),(tenant_id,deal_id))
    row=cur.fetchone()
    if not row:raise NativeTaskAccessError('deal_unavailable',404)
    return row


def _row(cur,tenant_id,task_id):
    cur.execute("""SELECT t.id,t.deal_id,d.title AS deal_title,t.contact_id,c.display_name AS contact_name,
        t.channel_id,t.conversation_id,t.text,t.due_at,t.responsible_id,m.display_name AS responsible_name,
        t.status,t.completed_at,t.created_by,t.created_at,t.updated_at,d.pipeline_id,d.stage_id,
        t.company_id,t.operator_company_ref,t.origin,t.creation_reason,t.priority,t.resolution,t.sales_handoff,
        t.sales_outcome,d.id IS NOT NULL AND d.archived_at IS NULL AS linked_deal_active,
        t.tenant_id,t.access_responsible_id,owner.department_id AS access_responsible_department_id
        FROM saas_crm_native_tasks t LEFT JOIN saas_crm_native_deals d ON d.tenant_id=t.tenant_id AND d.id=t.deal_id
        LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=t.tenant_id AND c.id=t.contact_id
        LEFT JOIN saas_tenant_members m ON m.tenant_id=t.tenant_id AND m.telegram_id=t.responsible_id
        LEFT JOIN saas_tenant_members owner ON owner.tenant_id=t.tenant_id AND owner.telegram_id=t.access_responsible_id
        WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.archived_at IS NULL""",(tenant_id,task_id))
    return cur.fetchone()

def _priority(value):
    if value not in ('low','normal','high','urgent'):
        raise ValueError('invalid priority')
    return value


def _note(value):
    if not isinstance(value,str) or len(value)>3500:
        raise ValueError('invalid task note')
    return value.strip()


def _task_customer_search(query):
    import re
    from tenant_crm_queries import search_predicate
    query=query.strip() if isinstance(query,str) else ''
    if not query or len(query)>100 or any(ord(ch)<32 or ord(ch)==127 for ch in query):
        raise NativeTaskAccessError('task_invalid_customer',400)
    if re.fullmatch(r'[+0-9() .\-]+',query):
        phone=re.sub(r'[^0-9]','',query)
        if not 4<=len(phone)<=18:
            raise NativeTaskAccessError('task_invalid_customer',400)
        from tenant_crm_queries import phone_search
        terms,values,_=phone_search(query,("COALESCE(c.phone,'')",))
        if not terms:
            raise NativeTaskAccessError('task_invalid_customer',400)
        return ' OR '.join(terms),values
    parts=query.split()
    if sum(ch.isalpha() for ch in query)<2 or len(parts)>5:
        raise NativeTaskAccessError('task_invalid_customer',400)
    matches=[search_predicate(part,('c.display_name',)) for part in parts]
    return ' AND '.join(predicate for predicate,_ in matches),[p for _,params in matches for p in params]


def find_task_customers(tenant_id, actor_id, query, task_id=None):
    from tenant_crm_native_access import current_access, scoped_sql
    search,search_args=_task_customer_search(query)
    with _connect() as conn:
        _require_schema(conn)
        with conn.cursor() as cur:
            if task_id:
                company=_tenant(cur,tenant_id,lock=True)
                task=_row(cur,tenant_id,_id(task_id,'task id'))
                if not task:raise NativeTaskAccessError('task_unavailable',404)
                deal=_deal(cur,tenant_id,task['deal_id'],active_only=False)
                _task_actor(cur,tenant_id,company,task,deal,actor_id,'update')
                profile=_profiles(cur,tenant_id,company,[actor_id])[int(actor_id)]
            else:
                profile=current_access(cur,tenant_id,actor_id,'tasks','create')
            policy=TenantPolicy(profile)
            if not policy.allows_action('customers','view'):raise NativeTaskAccessError('task_contact_unavailable',403)
            scope,params=scoped_sql(profile,'customers','view','c')
            cur.execute(f"""SELECT c.id::text,c.display_name,COALESCE(c.phone,'') AS phone FROM saas_crm_native_contacts c
                WHERE c.tenant_id=%s::uuid AND c.archived_at IS NULL AND ({scope})
                AND ({search})
                ORDER BY c.display_name,c.id LIMIT 8""",[tenant_id,*params,*search_args])
            return {'customers':cur.fetchall(),'can_create_customer':policy.allows_action('customers','create')}


def _require_task_customer(cur,tenant_id,contact_id,profile):
    from tenant_crm_native_access import scoped_sql
    scope,args=scoped_sql(profile,'customers','view','c')
    cur.execute(f'''SELECT c.id FROM saas_crm_native_contacts c WHERE c.tenant_id=%s::uuid
        AND c.id=%s::uuid AND c.archived_at IS NULL AND ({scope}) FOR SHARE OF c''',
        [tenant_id,contact_id,*args])
    if not cur.fetchone():raise NativeTaskAccessError('task_contact_unavailable',404)


def create_task(tenant_id,deal_id,text,responsible_id,*,due_at=None,created_by=None,idempotency_key=None,
                actor_id=None,origin=None,creation_reason='',priority='normal',tiktok_thread=None,connection=None,route_proof=None, reject_existing=False,sales=None,customer_name='',customer_phone='',customer_contact_id=None,feed_deal=None):
    deal_id=_id(deal_id,'deal id') if deal_id else None
    origin=normalize_origin(origin,deal_id)
    zernio=origin.get('provider')=='tiktok' and 'source_revision' in origin
    if zernio and (route_proof is not None or tiktok_thread is not None or sales is not None):
        raise NativeTaskAccessError('task_origin_unavailable',409)
    reason,priority=_note(creation_reason),_priority(priority)
    text=_text(text)
    if not text:raise ValueError('invalid task text')
    due=_due(due_at); key='manual:'+_id(idempotency_key,'request id')
    created_by=int(created_by) if created_by else None
    actor_id=int(actor_id) if actor_id is not None else created_by
    if actor_id is not None and created_by!=actor_id:raise NativeTaskAccessError('task_access_revoked')
    if feed_deal and (not actor_id or not due):
        raise NativeTaskAccessError('task_access_revoked')
    facts=[deal_id,origin,text,int(responsible_id),str(due),created_by,reason,priority]
    if feed_deal:
        facts.append({'from_deal':feed_deal})
    if origin.get('provider')=='instagram' and not route_proof:
        raise NativeTaskAccessError('task_origin_unavailable',409)
    if route_proof is not None:
        tiktok_thread=(route_proof['channel_id'],route_proof['conversation_id'])
        expected={'kind':'dialog','provider':route_proof['provider'],'channel_id':tiktok_thread[0],'conversation_id':tiktok_thread[1]}
        if route_proof['provider']=='instagram':
            expected['source_revision']=route_proof['source_revision']
        if route_proof['provider'] not in ('instagram','tiktok') or origin!=expected:
            raise NativeTaskAccessError('task_origin_unavailable',409)
        facts.append(route_proof['source_revision'])
    if sales is not None:
        if connection is None or not actor_id or origin['kind']!='dialog' or deal_id is not None:
            raise NativeTaskAccessError('sales_handoff_context_required',409)
        from tenant_sales_handoff import task_metadata
        sales=task_metadata(sales,tenant_id,origin)
        facts.append(sales)
    customer_contact_id=_id(customer_contact_id,'contact id') if customer_contact_id is not None else None
    if customer_contact_id:
        if actor_id is None:raise NativeTaskAccessError('task_contact_unavailable',404)
        facts.append({'customer_contact_id':customer_contact_id})
    customer_values=('', '')
    if customer_name != '' or customer_phone != '':
        from tenant_task_customer import initial_values
        customer_values=initial_values(customer_name,customer_phone)
        if any(customer_values):facts.append({'customer':customer_values})
    fingerprint=hashlib.sha256(json.dumps(facts,sort_keys=True).encode()).hexdigest()
    from tenant_crm_transaction import transaction_connection
    with transaction_connection(_connect, connection) as conn:
        _require_schema(conn)
        with conn.cursor() as cur:
            existing_sales=None
            if sales:
                from tenant_sales_handoff import lock_candidate
                existing_sales=lock_candidate(cur,tenant_id,sales)
            route_id=None
            if zernio:
                from tenant_external_dialog_documents import _route as save_external_route
                from tenant_zernio_task_origin import authorize as zernio_authorize
                proof=zernio_authorize(cur,{'tenant_id':tenant_id,'telegram_id':actor_id},origin,write=True)
                route_id=save_external_route(cur,tenant_id,proof)
            elif route_proof is not None:
                from tenant_external_dialog_documents import admit_task_route
                route_id=admit_task_route(cur,tenant_id,actor_id,route_proof)
            elif sales and origin.get('provider')=='operator_widget':
                from tenant_ai_tool_source import widget_origin
                from tenant_external_dialog_documents import _route as save_external_route
                current=widget_origin(cur,tenant_id,actor_id,origin,write=True)
                route_id=save_external_route(cur,tenant_id,current)
            if feed_deal and feed_deal['source']=='kommo':
                # Fence disconnect/reconnect before taking task/member locks.
                from tenant_crm_relation_identity import current_binding
                current_binding(cur, tenant_id)
            company=_tenant(cur,tenant_id,lock=True)
            deal=_deal(cur,tenant_id,deal_id)
            feed_context=None
            if feed_deal:
                if feed_deal['source']=='native':
                    responsible_id=deal.get('responsible_id')
                    if not responsible_id:
                        cur.execute("""SELECT actor_telegram_id FROM saas_tenant_audit_events WHERE tenant_id=%s::uuid
                            AND entity_type='native_deal' AND entity_id=%s AND action='deal_lifecycle_recorded'
                            AND payload->>'kind'='created' ORDER BY created_at,id LIMIT 1""",(tenant_id,deal_id))
                        responsible_id=(cur.fetchone() or {}).get('actor_telegram_id')
                    if not responsible_id:
                        raise NativeTaskAccessError('deal_assignee_unavailable',409)
                else:
                    from tenant_deal_feed_tasks import resolve_kommo
                    origin,responsible_id,feed_context=resolve_kommo(
                        cur,tenant_id,company,actor_id,feed_deal['id'],offline_revision=feed_deal.get('offline_revision'))
                    fingerprint=hashlib.sha256((fingerprint+json.dumps(origin,sort_keys=True)).encode()).hexdigest()
            if origin.get('kind') == 'dialog':
                scope=json.dumps([str(tenant_id),origin],sort_keys=True)
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",('native-task-dialog:'+scope,))
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(f'{tenant_id}:native-task:{key}',))
            assignee=_admit(cur,tenant_id,company,deal,responsible_id,actor_id,
                customer_contact_id=customer_contact_id)
            cur.execute("SELECT * FROM saas_crm_native_tasks WHERE tenant_id=%s::uuid AND idempotency_key=%s",(tenant_id,key))
            previous=cur.fetchone()
            if previous:
                legacy_match=(not customer_contact_id and not any(customer_values) and not previous['creation_fingerprint'] and not reason and priority=='normal'
                    and origin=={'kind':'deal','id':deal_id}
                    and (str(previous['deal_id']),previous['text'],previous['responsible_id'],
                         previous['due_at'],previous['created_by'])==(deal_id,text,assignee,due,created_by))
                if previous['creation_fingerprint']!=fingerprint and not legacy_match:
                    raise NativeTaskAccessError('task_request_conflict',409)
                if previous['archived_at'] is not None:raise NativeTaskAccessError('task_request_conflict',409)
                task_id=str(previous['id'])
            else:
                if existing_sales:
                    raise NativeTaskAccessError('ai_tool_existing_task',409)
                if reject_existing and origin.get('kind') == 'dialog':
                    cur.execute("""SELECT 1 FROM saas_crm_native_tasks WHERE tenant_id=%s::uuid
                        AND archived_at IS NULL AND status='open' AND origin=%s::jsonb
                        AND lower(btrim(text))=lower(btrim(%s)) LIMIT 1""",(tenant_id,json.dumps(origin),text))
                    if cur.fetchone(): raise NativeTaskAccessError('ai_tool_existing_task',409)
                if feed_context is not None:
                    context=feed_context
                elif zernio:
                    from tenant_zernio_task_origin import inherit_company
                    context=inherit_company(cur,tenant_id,actor_id,proof,
                        inherit(cur,tenant_id,actor_id,{'kind':'standalone'},None))
                elif origin.get('provider')=='instagram':
                    from tenant_external_dialog_documents import _references
                    context=inherit(cur,tenant_id,actor_id,{'kind':'standalone'},None)
                    refs=_references(cur,tenant_id,route_id)
                    for kind in ('contact','company'):
                        ids=[i for k,i in refs if k==kind]
                        if len(ids)==1:context[kind+'_id']=ids[0]
                else:
                    context=inherit(cur,tenant_id,actor_id,origin,deal,tiktok_thread=tiktok_thread)
                if customer_contact_id:
                    context['contact_id']=customer_contact_id
                task_id=str(uuid.uuid4())
                cur.execute("""INSERT INTO saas_crm_native_tasks
                  (id,tenant_id,deal_id,contact_id,company_id,channel_id,conversation_id,text,due_at,
                   responsible_id,created_by,access_responsible_id,idempotency_key,origin,creation_reason,priority,creation_fingerprint,operator_company_ref,
                   sales_handoff,sales_route_key,sales_evidence_key,sales_rule_id)
                  VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s,%s::uuid)""",
                  (task_id,tenant_id,deal_id,context['contact_id'],context['company_id'],context['channel_id'],
                   context['conversation_id'],text,due,assignee,created_by,created_by,key,json.dumps(origin),reason,priority,fingerprint,
                   json.dumps(context['operator_company_ref']) if context['operator_company_ref'] else None,
                   json.dumps(sales['summary']) if sales else None,sales['route_key'] if sales else None,
                   sales['evidence_key'] if sales else None,sales['rule_id'] if sales else None))
                if any(customer_values):
                    from tenant_task_customer import insert_native
                    insert_native(cur,tenant_id,task_id,customer_values)
                if route_id is not None:
                    from tenant_external_dialog_documents import link_route_task
                    link_route_task(cur,tenant_id,actor_id,route_id,task_id)
                audit(cur,tenant_id,actor_id,task_id,'task_created',
                      {'origin':origin,'case_id':origin.get('id') if origin['kind']=='case' else None,
                       'assignee':assignee,'priority':priority})
            result=_row(cur,tenant_id,task_id)
            if previous is None and result:
                from tenant_new_company_activity_store import enqueue_crm_event
                enqueue_crm_event(cur,tenant_id,'task',None,result,created=True)
            if actor_id is not None:
                result['capabilities']=task_capabilities(TenantPolicy(_profiles(cur,tenant_id,company,[actor_id])[actor_id]),result,actor_id)
        conn.commit()
    return result

def list_tasks(tenant_id,*,search='',responsible_id=None,scope=None,limit=100,actor_id=None):
    q='%'+str(search or '').strip()[:120].replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
    args=[tenant_id,q,q]
    clause='t.tenant_id=%s::uuid AND t.archived_at IS NULL AND (t.text ILIKE %s ESCAPE \'\\\' OR d.title ILIKE %s ESCAPE \'\\\')'
    if responsible_id is not None:clause+=' AND (t.responsible_id=%s OR t.created_by=%s)';args.extend([int(responsible_id),int(responsible_id)])
    if scope is not None:
        parts=[]
        for item in scope:
            part='d.pipeline_id=%s';args.append(str(item['pipeline_id']))
            if item.get('status_ids'):
                part+=' AND d.stage_id=ANY(%s)';args.append([str(value) for value in item['status_ids']])
            parts.append('('+part+')')
        clause+=' AND ('+' OR '.join(parts)+')' if parts else ' AND FALSE'
    with _connect() as conn:
        _require_schema(conn)
        with conn.cursor() as cur:
            policy=None
            if actor_id is not None:
                company=_tenant(cur,tenant_id,lock=True)
                profiles=_profiles(cur,tenant_id,company,lock=True)
                profile=profiles.get(int(actor_id))
                if not profile or profile.get('active') is not True:raise NativeTaskAccessError('task_access_revoked')
                policy=TenantPolicy(profile)
                clause,args=read_where(profile)
                clause+=" AND (t.text ILIKE %s ESCAPE '\\' OR d.title ILIKE %s ESCAPE '\\')"
                args.extend([q,q])
            cur.execute(f"""SELECT t.id,t.deal_id,d.title AS deal_title,t.contact_id,c.display_name AS contact_name,
                t.channel_id,t.conversation_id,t.text,t.due_at,t.responsible_id,m.display_name AS responsible_name,
                t.status,t.completed_at,t.created_by,t.created_at,t.updated_at,d.pipeline_id,d.stage_id,
        t.company_id,t.operator_company_ref,t.origin,t.creation_reason,t.priority,t.resolution,t.sales_handoff,
                t.tenant_id,t.access_responsible_id,owner.department_id AS access_responsible_department_id FROM saas_crm_native_tasks t
                LEFT JOIN saas_crm_native_deals d ON d.tenant_id=t.tenant_id AND d.id=t.deal_id
                LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=t.tenant_id AND c.id=t.contact_id
                LEFT JOIN saas_tenant_members m ON m.tenant_id=t.tenant_id AND m.telegram_id=t.responsible_id
        LEFT JOIN saas_tenant_members owner ON owner.tenant_id=t.tenant_id AND owner.telegram_id=t.access_responsible_id
                WHERE {clause} ORDER BY (t.status='open') DESC,t.due_at ASC NULLS LAST,t.created_at DESC LIMIT %s""",[*args,max(1,min(int(limit),200))])
            rows=cur.fetchall()
            if policy:
                for row in rows:row['capabilities']=task_capabilities(policy,row,int(actor_id))
            return rows

def task_options(tenant_id,actor_id,privileged=False,*,deal_id=None,task_id=None,standalone=False,customer_contact_id=None):
    """The legacy privilege argument is not authority; resolve current rows."""
    actor_id=int(actor_id)
    with _connect() as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL '+('READ COMMITTED' if scoped_access_enabled() else 'REPEATABLE READ'))
        _require_schema(conn)
        with conn.cursor() as cur:
            company=_tenant(cur,tenant_id,lock=scoped_access_enabled())
            profiles=_profiles(cur,tenant_id,company,lock=scoped_access_enabled())
            policy=TenantPolicy(profiles.get(actor_id) or {})
            if not profiles.get(actor_id) or profiles[actor_id].get('active') is not True:
                raise NativeTaskAccessError('task_access_revoked')
            action='create' if customer_contact_id is not None else ('update' if task_id else 'create') if scoped_access_enabled() else 'view'
            if not policy.allows_action('tasks',action):raise NativeTaskAccessError('task_access_revoked')
            if customer_contact_id is not None:
                contact_id=_id(customer_contact_id,'contact id')
                _require_task_customer(cur,tenant_id,contact_id,profiles[actor_id])
                if policy.has_scoped_access('tasks','create') and not policy.allows_resource('tasks','create',
                        {'tenant_id':str(tenant_id),'responsible_member_id':actor_id,
                         'responsible_department_id':profiles[actor_id].get('department_id')}):
                    raise NativeTaskAccessError('task_access_revoked')
                can_assign=task_can_assign_others(policy)
                people=profiles.values() if can_assign else [profiles[actor_id]]
                members=[{'telegram_id':person['telegram_id'],'display_name':person['display_name']}
                         for person in people if (int(person['telegram_id'])==actor_id or _eligible(person,{})) and not (not policy.privileged and
                         policy.requires_task_approval(creator_id=actor_id,executor_id=int(person['telegram_id'])))]
                members.sort(key=lambda row:(row['display_name'],int(row['telegram_id'])))
                return {'customer_create':{'contact_id':contact_id,'tenant_id':str(tenant_id),'actor_id':str(actor_id)},
                        'deals':[],'members':members,'selected_deal_id':None,
                        'assignment':{'scope':'tenant' if can_assign else 'self',
                        'criterion':'active_tasks_assignment' if scoped_access_enabled() else 'active_tasks_view_update',
                        'status':'ready' if members else 'no_eligible_members'}}
            args=[tenant_id]
            scope=''
            if not policy.privileged:
                scope=' AND d.responsible_id=%s';args.append(actor_id)
                if policy.profile.get('role')=='manager':
                    parts=[]
                    for item in policy.pipeline_scope():
                        part='d.pipeline_id=%s';args.append(str(item['pipeline_id']))
                        if item['status_ids']:
                            part+=' AND d.stage_id=ANY(%s::text[])'
                            args.append([str(value) for value in item['status_ids']])
                        parts.append('('+part+')')
                    scope+=' AND ('+' OR '.join(parts)+')' if parts else ' AND FALSE'
            if policy.has_scoped_access('deals','view'):
                allowed,values=resource_scope_sql(policy.profile,'deals','view',alias='d')
                scope+=' AND ('+allowed+')';args.extend(values)
            from tenant_crm_native_access import scoped_sql
            contact_scope,contact_args=scoped_sql(policy.profile,'customers','view','c')
            cur.execute('''SELECT d.id,d.title,d.contact_id,c.display_name AS contact_name,c.phone AS contact_phone,
              d.channel_id,d.conversation_id,d.responsible_id,d.pipeline_id,d.stage_id
              FROM saas_crm_native_deals d
              LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=d.tenant_id AND c.id=d.contact_id
                AND c.archived_at IS NULL AND ('''+contact_scope+''')
              WHERE d.tenant_id=%s::uuid AND d.archived_at IS NULL'''+scope+
              ' ORDER BY d.updated_at DESC,d.id LIMIT 200',[*contact_args,*args])
            deals=cur.fetchall()
            selected=None
            independent=False
            assignment_deal={}
            if task_id:
                task=_row(cur,tenant_id,_id(task_id,'task id'))
                if not task_access_allowed(policy,task,actor_id,'update' if scoped_access_enabled() else 'view'):raise NativeTaskAccessError('task_unavailable',404)
                assignment_deal=_deal(cur,tenant_id,task['deal_id'],lock=False,active_only=False)
                selected=assignment_deal
                independent=(task.get('origin') or {}).get('kind') in {'standalone','dialog','case'}
                if selected and selected['archived_at'] is not None:
                    selected={}
                if deal_id and _id(deal_id,'deal id')!=str(selected.get('id')):
                    raise NativeTaskAccessError('deal_unavailable',404)
            elif deal_id:
                # The current selection can legitimately be older than this
                # bounded picker window; authorize it independently.
                selected=_deal(cur,tenant_id,_id(deal_id,'deal id'),lock=False)
                assignment_deal=selected
                if not _creation_deal_allowed(policy,selected,actor_id):
                    raise NativeTaskAccessError('deal_unavailable',404)
            elif deals and not standalone:
                selected=assignment_deal=deals[0]
            if selected and not any(str(row['id'])==str(selected['id']) for row in deals):
                deals=[selected,*deals[:199]]
            transfer=bool(task_id and int(task['responsible_id'])==actor_id and can_transfer_to_manager(policy))
            picker_scope=task_assignee_scope(policy)
            full_assignment=task_can_assign_others(policy)
            people=profiles.values() if picker_scope=='tenant' else [profiles[actor_id]]
            members=[{'telegram_id':person['telegram_id'],'display_name':person['display_name'],
                'assignable':int(person['telegram_id'])==actor_id or full_assignment or
                    (transfer and person.get('role')=='manager') or
                    bool(task_id and scoped_access_enabled() and int(person['telegram_id'])==int(task['responsible_id']))}
              for person in people if _eligible(person,{} if independent else assignment_deal)]
            members.sort(key=lambda row:(row['display_name'],int(row['telegram_id'])))
    fields=('id','title','contact_id','contact_name','contact_phone','channel_id','conversation_id')
    return {'deals':[{key:row.get(key) for key in fields} for row in deals], 'members':members,
      'selected_deal_id':str(selected['id']) if selected else None,
      'assignment':{'scope':picker_scope,'criterion':'active_tasks_assignment' if scoped_access_enabled() else 'active_tasks_view_update',
        'status':'ready' if members else 'no_eligible_members',
        'can_manage_employees':policy.allows_action('employees','manage'),
        'settings_available':policy.allows('settings')}}

def get_task(tenant_id,task_id,*,actor_id=None,operation='view'):
    task_id=_id(task_id,'task id')
    with _connect() as conn:
        _require_schema(conn)
        with conn.cursor() as cur:
            row=_row(cur,tenant_id,task_id)
            if actor_id is not None:
                company=_tenant(cur,tenant_id,lock=True)
                profiles=_profiles(cur,tenant_id,company,lock=True)
                profile=profiles.get(int(actor_id))
                if not profile or profile.get('active') is not True:raise NativeTaskAccessError('task_access_revoked')
                # Re-read after the membership/department fence, not before it.
                row=_row(cur,tenant_id,task_id)
                policy=TenantPolicy(profile)
                if not task_access_allowed(policy,row,actor_id,operation):return None
                row['capabilities']=task_capabilities(policy,row,int(actor_id))
                if row.get('contact_id'):
                    from tenant_crm_native_access import scoped_sql
                    contact_scope,contact_args=scoped_sql(policy.profile,'customers','view','c')
                    cur.execute('''SELECT c.display_name,c.phone FROM saas_crm_native_contacts c
                      WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid AND c.archived_at IS NULL
                      AND ('''+contact_scope+')',[tenant_id,row['contact_id'],*contact_args])
                    contact=cur.fetchone()
                    row['form_contact_name']=contact.get('display_name') if contact else None
                    row['contact_phone']=contact.get('phone') if contact else None
                visible_context(cur,policy.profile,row)
                from tenant_native_task_context import redact_context
                from tenant_sales_outcome import project
                project(row)
                redact_context(row,detail=True)
            return row


def _locked_task(cur,tenant_id,task_id):
    cur.execute('''SELECT id,tenant_id,deal_id,contact_id,responsible_id,created_by,access_responsible_id,status,updated_at,priority,resolution,origin,due_at,sales_handoff,sales_outcome FROM saas_crm_native_tasks
      WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL FOR UPDATE''',(tenant_id,task_id))
    return cur.fetchone()


def _check_version(task,expected_updated_at):
    if expected_updated_at is None:return
    if not isinstance(expected_updated_at,str) or not expected_updated_at:
        raise ValueError('invalid task version')
    current=task.get('updated_at')
    if not current or current.isoformat()!=expected_updated_at:
        raise NativeTaskAccessError('task_conflict',409)


def _task_actor(cur,tenant_id,company,task,deal,actor_id,action,*,completion=False,archive=False):
    if actor_id is None:return
    ids=[int(actor_id)]
    if task.get('access_responsible_id'):ids.append(int(task['access_responsible_id']))
    profiles=_profiles(cur,tenant_id,company,ids,lock=True)
    profile=profiles.get(int(actor_id))
    if not profile or profile.get('active') is not True:raise NativeTaskAccessError('task_access_revoked')
    policy=TenantPolicy(profile)
    owner=profiles.get(int(task.get('access_responsible_id') or 0)) or {}
    current={**deal,**task,'tenant_id':str(tenant_id),
        'access_responsible_department_id':owner.get('department_id')}
    operation='complete' if completion else 'delete' if archive else action
    if not task_access_allowed(policy,current,actor_id,operation):raise NativeTaskAccessError('task_unavailable',404)
    if not scoped_access_enabled() and completion and not policy.privileged and policy.requires_task_approval(
            creator_id=int(task.get('created_by') or 0),executor_id=int(task['responsible_id']),completion=True):
        raise NativeTaskAccessError('approval_required')


def update_task(tenant_id,task_id,text,responsible_id,*,due_at=None,priority=None,actor_id=None,expected_updated_at=None,
                connection=None):
    task_id=_id(task_id,'task id'); text=_text(text)
    if not text:raise ValueError('invalid task text')
    due=_due(due_at)
    from tenant_crm_transaction import transaction_connection
    with transaction_connection(_connect,connection) as conn:
        _require_schema(conn)
        with conn.cursor() as cur:
            company=_tenant(cur,tenant_id,lock=True)
            task=_locked_task(cur,tenant_id,task_id)
            if not task: return None
            deal=_deal(cur,tenant_id,task['deal_id'],active_only=False)
            assignee=_admit(cur,tenant_id,company,deal,responsible_id,actor_id,task=task,action='update')
            _check_version(task,expected_updated_at)
            cur.execute("UPDATE saas_crm_native_tasks SET text=%s,responsible_id=%s,due_at=%s,priority=COALESCE(%s,priority),updated_at=clock_timestamp() WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL",(text,assignee,due,_priority(priority) if priority is not None else None,tenant_id,task_id))
            audit(cur,tenant_id,actor_id,task_id,"task_updated",{"assignee_before":task["responsible_id"],"assignee":assignee,"priority":priority or task["priority"],"due_at":str(due) if due else None})
            row=_row(cur,tenant_id,task_id)
            if actor_id is not None:
                row['capabilities']=task_capabilities(TenantPolicy(_profiles(cur,tenant_id,company,[actor_id])[actor_id]),row,actor_id)
        conn.commit()
    return row

def set_task_customer(tenant_id,task_id,contact_id,*,actor_id,expected_updated_at):
    """Change only the task's contact; the selected record and deal stay unchanged."""
    from tenant_crm_native_access import scoped_sql
    task_id=_id(task_id,'task id')
    contact_id=_id(contact_id,'contact id') if contact_id is not None else None
    with _connect() as conn:
        _require_schema(conn)
        with conn.cursor() as cur:
            company=_tenant(cur,tenant_id,lock=True)
            task=_locked_task(cur,tenant_id,task_id)
            if not task:raise NativeTaskAccessError('task_unavailable',404)
            deal=_deal(cur,tenant_id,task['deal_id'],active_only=False)
            _task_actor(cur,tenant_id,company,task,deal,actor_id,'update')
            _check_version(task,expected_updated_at)
            selected=None
            if contact_id:
                profile=_profiles(cur,tenant_id,company,[actor_id])[int(actor_id)]
                predicate,args=scoped_sql(profile,'customers','view','c')
                cur.execute(f"""SELECT c.id::text,c.display_name,c.phone FROM saas_crm_native_contacts c
                  WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid AND c.archived_at IS NULL
                  AND ({predicate}) FOR SHARE OF c""",[tenant_id,contact_id,*args])
                selected=cur.fetchone()
                if selected is None:raise NativeTaskAccessError('task_contact_unavailable',404)
            previous=str(task['contact_id']) if task.get('contact_id') else None
            version=task['updated_at']
            if previous!=contact_id:
                cur.execute("""UPDATE saas_crm_native_tasks SET contact_id=%s::uuid,updated_at=clock_timestamp()
                    WHERE tenant_id=%s::uuid AND id=%s::uuid RETURNING updated_at""",(contact_id,tenant_id,task_id))
                version=cur.fetchone()['updated_at']
                # Overrides belong to the former client, not to the new association.
                cur.execute("""DELETE FROM saas_crm_task_customer_overrides
                    WHERE tenant_id=%s::uuid AND source='native' AND task_ref=%s""",(tenant_id,task_id))
                audit(cur,tenant_id,actor_id,task_id,'task_contact_changed',
                      {'previous_contact_id':previous,'contact_id':contact_id})
        conn.commit()
    return {'task_id':task_id,'updated_at':version,'contact':selected}


def set_task_state(tenant_id,task_id,status,*,resolution=None,sales_outcome=None,actor_id=None,expected_updated_at=None,connection=None):
    if status not in {'open','completed'}:raise ValueError('invalid task status')
    from tenant_crm_transaction import transaction_connection
    with transaction_connection(_connect,connection) as conn:
        _require_schema(conn)
        with conn.cursor() as cur:
            if status=='open':
                cur.execute("""SELECT sales_route_key FROM saas_crm_native_tasks
                    WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL""",
                    (tenant_id,_id(task_id,'task id')))
                sales_route=(cur.fetchone() or {}).get('sales_route_key')
                if sales_route:
                    from tenant_sales_handoff import lock_distribution
                    lock_distribution(cur,tenant_id)
            company=_tenant(cur,tenant_id,lock=True)
            task=_locked_task(cur,tenant_id,_id(task_id,'task id'))
            if not task:return None
            deal=_deal(cur,tenant_id,task['deal_id'],active_only=False)
            _task_actor(cur,tenant_id,company,task,deal,actor_id,'update',completion=status=='completed')
            _check_version(task,expected_updated_at)
            if sales_outcome is not None:
                from tenant_sales_outcome import options
                if (status!='completed' or not isinstance(sales_outcome,str) or
                        sales_outcome not in options({**task,'linked_deal_active':bool(deal and not deal['archived_at'])})):
                    raise NativeTaskAccessError('sales_outcome_unavailable',409)
            if status=='open' and sales_route:
                cur.execute("""SELECT 1 FROM saas_crm_native_tasks WHERE tenant_id=%s::uuid
                    AND sales_route_key=%s AND id<>%s::uuid AND archived_at IS NULL AND status='open'""",
                    (tenant_id,sales_route,task_id))
                if cur.fetchone():
                    raise NativeTaskAccessError('ai_tool_existing_task',409)
            cur.execute("""UPDATE saas_crm_native_tasks SET status=%s,resolution=COALESCE(%s,resolution),
                sales_outcome=CASE WHEN %s='open' THEN NULL ELSE COALESCE(%s,sales_outcome) END,
                completed_at=CASE WHEN %s='completed' THEN COALESCE(completed_at,now()) ELSE NULL END,
                updated_at=clock_timestamp() WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL RETURNING id""",
                (status,_note(resolution) if resolution is not None else None,status,sales_outcome,status,tenant_id,_id(task_id,'task id')))
            row=cur.fetchone()
            result=_row(cur,tenant_id,task_id) if row else None
            if result:
                audit(cur,tenant_id,actor_id,task_id,'task_'+('completed' if status=='completed' else 'reopened'),{'status':status,'previous_status':task['status'],'resolution_recorded':bool(resolution),
                       **({'sales_outcome':sales_outcome} if sales_outcome else {})})
            if result and actor_id is not None:
                result['capabilities']=task_capabilities(TenantPolicy(_profiles(cur,tenant_id,company,[actor_id])[actor_id]),result,actor_id)
        conn.commit()
    return result

def archive_task(tenant_id,task_id,*,actor_id=None,expected_updated_at=None):
    with _connect() as conn:
        _require_schema(conn)
        with conn.cursor() as cur:
            company=_tenant(cur,tenant_id,lock=True)
            task=_locked_task(cur,tenant_id,_id(task_id,'task id'))
            if not task:return False
            deal=_deal(cur,tenant_id,task['deal_id'],active_only=False)
            _task_actor(cur,tenant_id,company,task,deal,actor_id,'delete',archive=True)
            _check_version(task,expected_updated_at)
            cur.execute("UPDATE saas_crm_native_tasks SET archived_at=now(),updated_at=clock_timestamp() WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL RETURNING id",(tenant_id,_id(task_id,'task id')))
            result=cur.fetchone() is not None
            if result:audit(cur,tenant_id,actor_id,task_id,'task_archived',{})
        conn.commit()
    return result

def maybe_create_stage_task(cur,tenant_id,deal,*,event_key):
    """Owner-configured trigger. Off unless that exact stage opts in."""
    cur.execute("SELECT settings FROM saas_tenant_pipeline_stages WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s",(tenant_id,deal['pipeline_id'],deal['stage_id']))
    row=cur.fetchone(); settings=(row or {}).get('settings') or {}
    if not isinstance(settings,dict):return None
    trigger=settings.get('native_task') or {}
    if not isinstance(trigger,dict) or trigger.get('enabled') is not True or not str(trigger.get('text') or '').strip():return None
    assignee=trigger.get('responsible_id') or deal.get('responsible_id')
    if not assignee:return None
    try:days=max(0,min(int(trigger.get('due_days',1)),365))
    except (ValueError,TypeError):return None
    due=datetime.now(timezone.utc).replace(microsecond=0)
    text=_text(trigger.get('text'))
    if not text:return None
    try:assignee=_assignee(cur,tenant_id,assignee,deal=deal)
    except (ValueError,TypeError):return None
    event_key='workflow:'+hashlib.sha256(str(event_key).encode('utf-8')).hexdigest()
    origin={'kind':'deal','id':str(deal['id'])}
    cur.execute("""INSERT INTO saas_crm_native_tasks(
        id,tenant_id,deal_id,contact_id,company_id,channel_id,conversation_id,text,due_at,responsible_id,created_by,idempotency_key,origin)
        VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s,NULL,%s,%s::jsonb)
        ON CONFLICT(tenant_id,idempotency_key) WHERE idempotency_key<>'' DO NOTHING RETURNING id""",
        (str(uuid.uuid4()),tenant_id,str(deal['id']),deal.get('contact_id'),deal.get('company_id'),
         deal.get('channel_id'),deal.get('conversation_id') or '',text,due+timedelta(days=days),
         int(assignee),event_key[:240],json.dumps(origin)))
    created=cur.fetchone()
    if created:
        audit(cur,tenant_id,None,str(created['id']),'task_created',
              {'origin':origin,'cause':'stage_rule','assignee':assignee})
        from tenant_new_company_activity_store import enqueue_crm_event
        enqueue_crm_event(cur,tenant_id,'task',None,created,created=True,event_version=event_key)
    return created
