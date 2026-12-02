"""Source resolution for native tasks. Context references never grant access."""
import json
import uuid

from tenant_crm_native_access import CRMAccessError, scoped_sql
from tenant_policy import TenantPolicy
from tenant_linear_policy import TenantLinearError


def normalize_origin(value, deal_id):
    if value is None:
        return {'kind': 'deal', 'id': deal_id} if deal_id else {'kind': 'standalone'}
    if not isinstance(value, dict) or deal_id:
        raise ValueError('invalid task origin')
    kind = value.get('kind')
    if kind == 'case' and set(value) == {'kind', 'id'}:
        return {'kind': kind, 'id': str(uuid.UUID(str(value['id'])))}
    if kind == 'dialog' and set(value) == {'kind','provider','lead_id','channel_id','conversation_id'}:
        if value['provider'] not in ('connect','kommo'):
            raise ValueError('invalid task origin')
        lead = int(value['lead_id'])
        channel, conversation = value['channel_id'], value['conversation_id']
        if (not 0 < lead < 2**63 or not isinstance(channel,str) or len(channel)>256
                or not isinstance(conversation,str) or len(conversation)>256):
            raise ValueError('invalid task origin')
        if value['provider']=='connect':
            channel = str(uuid.UUID(channel))
        return {**value, 'lead_id': lead, 'channel_id': channel}
    raise ValueError('invalid task origin')


def _case_route(cur, profile, case_id, action):
    from tenant_support_access import require
    tenant, _, _ = require(cur, profile, case_id, action)
    cur.execute("""SELECT 'connect' AS provider,c.lead_id,t.channel_id::text AS channel_id,t.conversation_id
        FROM saas_support_tickets t JOIN saas_connect_conversations c
          ON (c.tenant_id,c.connect_channel_id,c.conversation_id)=(t.tenant_id,t.channel_id,t.conversation_id)
        WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.deleted_at IS NULL""",(tenant,case_id))
    row = cur.fetchone()
    if not row:
        raise TenantLinearError('case_unavailable',404)
    return row


def authorized_route(cur, profile, source):
    from tenant_dialog_crm_relations import _route
    return _route(cur, profile, source)


def current_operator_company(cur, tenant, profile, value, *, lock=False):
    if not value or not profile or not TenantPolicy(profile).allows_action('operator_data','view'):
        return None
    from tenant_beinsystems_operator import _operator_row, _link_connection_scope
    from tenant_beinsystems_operator_access import dialogue_chooser_enabled
    if not dialogue_chooser_enabled(tenant):
        return None
    integration=_operator_row(cur,tenant,lock=lock)
    generation,instance=_link_connection_scope(integration)
    if generation and instance and integration.get('status')=='connected' and (
            str(value.get('generation')),str(value.get('instance_id')))==(generation,instance):
        return {key:str(value[key]) for key in ('account','generation','instance_id')}
    return None


def inherit(cur, tenant, actor, origin, deal):
    """Resolve server-owned values; the caller provides only a source reference."""
    from tenant_dialog_crm_relations import _dialog_company, _saved_dialog_contact, _verified_phone
    context = {'contact_id':None,'company_id':None,'channel_id':None,'conversation_id':'','operator_company_ref':None}
    if deal:
        context.update({key:deal.get(key) for key in context})
        from tenant_beinsystems_operator_access import dialogue_chooser_enabled
        if actor is not None and dialogue_chooser_enabled(tenant):
            from tenant_deal_operator_company import _row
            from tenant_scoped_access_store import read_access_profile
            current=read_access_profile(cur,tenant,actor,lock=True)
            bound=_row(cur,tenant,('native',str(deal['id'])),'')
            if bound and bound.get('account'):
                context['operator_company_ref']=current_operator_company(cur,tenant,current,bound)
        return context
    if origin['kind']=='standalone':
        return context
    if actor is None:
        raise CRMAccessError('task_origin_unavailable',404)
    profile = {'tenant_id':tenant,'telegram_id':actor}
    source = _case_route(cur,profile,origin['id'],'update') if origin['kind']=='case' else origin
    _, _, policy, route = authorized_route(cur, profile, source)
    if route.get('owner_overview_read_only'):
        raise CRMAccessError('task_origin_unavailable',404)
    if route['provider']=='connect':
        context.update(channel_id=route['channel_id'],conversation_id=route['conversation_id'])
    contact = _saved_dialog_contact(cur,tenant,route)
    if contact and not contact.get('conflict'):
        context['contact_id'] = contact['contact_id']
    company = _dialog_company(cur,tenant,actor,policy,route).get('company_id')
    from tenant_beinsystems_operator_access import dialogue_chooser_enabled
    if dialogue_chooser_enabled(tenant):
        from tenant_dialog_company_set import read_set
        from tenant_dialog_company_binding import _key
        key = _key(route['provider'],route['lead_id'],route['channel_id'],route['conversation_id'])
        selected = read_set(cur,tenant,key,policy=policy)
        active=selected.active.company if selected.active else None
        company=active.id if active else None
        if active and active.account:
            context['operator_company_ref']=current_operator_company(cur,tenant,policy.profile,{
                'account':active.account,'generation':active.generation,'instance_id':active.instance})
            # The external identity and internal company can legitimately have
            # different IDs. Preserve the verified reference without inventing an FK.
            return context
        # A multi-company group without an active selection leaves company empty.
        if selected.companies and not selected.active:
            return context
    if company:
        cur.execute("""SELECT id FROM saas_crm_native_companies
          WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL""",(tenant,company))
        row=cur.fetchone()
        context['company_id'] = row['id'] if row else None
    elif context['contact_id'] and _verified_phone(cur,tenant,route) and not route.get('group_jid'):
        cur.execute("""SELECT co.id FROM saas_crm_native_contacts c JOIN saas_crm_native_companies co
          ON (co.tenant_id,co.id)=(c.tenant_id,c.company_id)
          WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid AND co.archived_at IS NULL""",(tenant,context['contact_id']))
        row=cur.fetchone()
        context['company_id'] = row['id'] if row else None
    return context


def readable_deal(cur, profile, ident):
    predicate,args=scoped_sql(profile,'deals','view','d')
    cur.execute(f'''SELECT d.id FROM saas_crm_native_deals d WHERE d.tenant_id=%s::uuid
      AND d.id=%s::uuid AND d.archived_at IS NULL AND ({predicate})''',[profile['tenant_id'],ident,*args])
    return bool(cur.fetchone())


def redact_context(task, *, detail=False):
    # Source identifiers stay internal unless the caller can open that record.
    if detail:
        if not task.get('related_deal_id'):
            task.update(deal_id=None,deal_title=None)
        if not task.get('related_contact'):
            task.update(contact_id=None,contact_name=None)
    if not task.get('related_dialog'):
        task.update(channel_id=None,conversation_id='')
    return task


def visible_context(cur, profile, task):
    """Project links only after their target can be opened by this employee."""
    from tenant_support_access import require
    tenant = profile['tenant_id']
    origin = task.get('origin') or {}
    if origin.get('kind') == 'case':
        try:
            require(cur,profile,origin['id'])
        except TenantLinearError as error:
            if error.status not in (403,404,409):
                raise
        else:
            task['related_case_id'] = origin['id']
    source = origin if origin.get('kind')=='dialog' else None
    if source is None and task.get('channel_id'):
        cur.execute("""SELECT 'connect' AS provider,lead_id,connect_channel_id::text AS channel_id,conversation_id
            FROM saas_connect_conversations WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid
            AND conversation_id=%s""",(tenant,task['channel_id'],task['conversation_id']))
        source=cur.fetchone()
    if source:
        try:
            _, _, _, route = authorized_route(cur,profile,source)
        except TenantLinearError as error:
            if error.status not in (403,404,409):
                raise
        else:
            task['related_dialog'] = {k:route[k] for k in ('provider','lead_id','channel_id','conversation_id')}
    if task.get('deal_id') and readable_deal(cur,profile,task['deal_id']):
        task['related_deal_id'] = str(task['deal_id'])
    for task_key,module,table,column,name in (
        ('company_id','companies','saas_crm_native_companies','name','related_company'),
        ('contact_id','customers','saas_crm_native_contacts','display_name','related_contact'),
    ):
        if task.get(task_key):
            predicate,args=scoped_sql(profile,module,'view','r')
            cur.execute(f'''SELECT r.id::text,r.{column} AS name FROM {table} r
              WHERE r.tenant_id=%s::uuid AND r.id=%s::uuid AND r.archived_at IS NULL AND ({predicate})''',
              [tenant,task[task_key],*args])
            if entry:=cur.fetchone():
                task[name]=dict(entry)
    bound=current_operator_company(cur,tenant,profile,task.get('operator_company_ref'))
    if bound:
        task['operator_company_name']=bound['account']
    task['can_create_deal'] = (not task.get('deal_id')
        and (not task.get('company_id') or bool(task.get('related_company')))
        and (not task.get('operator_company_ref') or bool(bound))
        and (not task.get('contact_id') or bool(task.get('related_contact')))
        and (not task.get('channel_id') or bool(task.get('related_dialog'))) and task.get('capabilities',{}).get('update') is True
        and TenantPolicy(profile).allows_action('deals','create'))


def audit(cur, tenant, actor, task, action, payload):
    cur.execute("""INSERT INTO saas_tenant_audit_events
      (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
      SELECT %s,t.tenant_id,%s,%s,'native_task',t.id::text,
        %s::jsonb || CASE WHEN t.origin->>'kind'='case'
          THEN jsonb_build_object('case_id',t.origin->>'id') ELSE '{}'::jsonb END
      FROM saas_crm_native_tasks t WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid""",
      (uuid.uuid4(),actor,action,json.dumps(payload),tenant,task))


def related_tasks(cur, profile, *, contact_id=None, company_id=None):
    if not profile:
        return []
    from tenant_native_task_access import read_where
    where,args=read_where(profile)
    column,ident=('contact_id',contact_id) if contact_id else ('company_id',company_id)
    cur.execute(f"""SELECT t.id::text,t.text,t.status FROM saas_crm_native_tasks t
      LEFT JOIN saas_crm_native_deals d ON d.tenant_id=t.tenant_id AND d.id=t.deal_id
      WHERE {where} AND t.{column}=%s::uuid
      ORDER BY t.created_at DESC,t.id DESC LIMIT 30""",[*args,ident])
    return [dict(row) for row in cur.fetchall()]
