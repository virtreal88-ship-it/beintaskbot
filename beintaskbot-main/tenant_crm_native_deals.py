"""Tenant-scoped native deal CRUD with atomic scoped scalar sync receipts."""
from __future__ import annotations
import re
import uuid

from tenant_platform_core import _connect, _ensure_schema
from tenant_policy import TenantPolicy
from tenant_crm_scalar_store import lock_admission, queue_edit, managed
from tenant_crm_native_access import current_access, scoped_sql, authorize_create, locked_resource, action_columns, public_row, CRMAccessError, require_defined_relation, related_scope_sql, require_local_relation


def _uuid(value, label):
    try:
        return str(uuid.UUID(str(value))) if value else None
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f'invalid {label}') from None


def _fields(title, pipeline_id, stage_id, *, contact_id=None, responsible_id=None,
            channel_id=None, conversation_id='', description=''):
    title = str(title or '').strip()
    pipeline_id, stage_id = str(pipeline_id or '').strip(), str(stage_id or '').strip()
    description = str(description or '').strip()
    conversation_id = str(conversation_id or '').strip()
    if not title or len(title) > 240 or not pipeline_id or len(pipeline_id) > 120 or not stage_id or len(stage_id) > 120 or len(description) > 12000:
        raise ValueError('invalid deal fields')
    if channel_id and not conversation_id or conversation_id and not channel_id:
        raise ValueError('channel and conversation must be provided together')
    if len(conversation_id) > 240:
        raise ValueError('invalid conversation id')
    responsible = int(responsible_id) if responsible_id not in (None, '') else None
    if responsible is not None and responsible <= 0:
        raise ValueError('invalid responsible')
    return (title, pipeline_id, stage_id, _uuid(contact_id, 'contact id'), responsible,
            _uuid(channel_id, 'channel id'), conversation_id, description)


def _related(cur, tenant_id, values, *, profile=None, previous=None, from_dialog=False, authorized_task_route=False, local_initial_selection=False):
    _, pipeline, stage, contact, responsible, channel, conversation, _ = values
    editing_existing = previous is not None
    previous = previous or {}
    if (editing_existing and profile is not None and TenantPolicy(profile).has_scoped_access('deals')
            and str(contact or '') != str(previous.get('contact_id') or '')):
        # The API's legacy outbox exports whole records. A relationship edit
        # must never fall back to that path while the narrow adapter is dormant.
        require_local_relation(cur, tenant_id, 'deal')
    scoped_initial_contact = (not editing_existing and contact and profile is not None
        and any(TenantPolicy(profile).has_scoped_access(module) for module in ('deals', 'customers')))
    if not authorized_task_route and (scoped_initial_contact or (from_dialog and contact and profile is not None)):
        # Initial selection is authorized by deal C plus current contact R,
        # never contact U. Keep the target/department grant locked through insert.
        if not locked_resource(cur, profile, 'customers', 'view',
                'saas_crm_native_contacts', tenant_id, contact):
            raise CRMAccessError('contact_unavailable', 404)
        if scoped_initial_contact and not local_initial_selection:
            require_local_relation(cur, tenant_id, 'deal')
    if not authorized_task_route and (str(channel or ''), conversation) != (str(previous.get('channel_id') or ''), previous.get('conversation_id') or ''):
        require_defined_relation(profile, 'deals', 'dialogs')
    cur.execute("""SELECT 1 FROM saas_tenant_pipeline_stages s JOIN saas_tenant_pipelines p
        USING (tenant_id,pipeline_id) WHERE s.tenant_id=%s::uuid AND s.pipeline_id=%s
        AND s.stage_id=%s AND p.active=TRUE""", (tenant_id, pipeline, stage))
    if not cur.fetchone():
        raise ValueError('pipeline or stage unavailable')
    if contact:
        cur.execute("SELECT 1 FROM saas_crm_native_contacts WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL", (tenant_id, contact))
        if not cur.fetchone(): raise ValueError('contact unavailable')
    if responsible:
        cur.execute("SELECT 1 FROM saas_tenant_members WHERE tenant_id=%s::uuid AND telegram_id=%s AND active=TRUE FOR SHARE", (tenant_id, responsible))
        if not cur.fetchone(): raise ValueError('responsible unavailable')
    if channel:
        cur.execute("SELECT 1 FROM saas_connect_conversations WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND conversation_id=%s", (tenant_id, channel, conversation))
        if not cur.fetchone(): raise ValueError('conversation unavailable')


def create_deal(tenant_id, title, pipeline_id, stage_id, *, contact_id=None, responsible_id=None,
                channel_id=None, conversation_id='', description='', deal_id=None, actor_id=None,
                dialog_phone=None, operator_company=None, operator_profile=None, source_task_id=None,
                sales_task_version=None, sales_route_proof=None, connection=None, standard_form=False, allow_system_terminal=False):
    from_dialog = dialog_phone is not None
    if from_dialog and not isinstance(dialog_phone, str):
        raise ValueError('invalid dialog phone')
    dialog_phone = (dialog_phone or '').strip()
    if dialog_phone and (len(dialog_phone) > 40 or not re.fullmatch(r'\+?[0-9][0-9 ()\-.]*', dialog_phone)
                         or not 7 <= len(re.sub(r'[^0-9]', '', dialog_phone)) <= 15):
        raise ValueError('invalid dialog phone')
    if responsible_id in (None, '') and actor_id is not None:
        responsible_id = actor_id
    default_title=standard_form and not str(title or '').strip()
    fields = _fields('Sövdələşmə' if default_title else title, pipeline_id, stage_id, contact_id=contact_id, responsible_id=responsible_id,
                     channel_id=channel_id, conversation_id=conversation_id, description=description)
    ident = _uuid(deal_id, 'deal id') if deal_id else str(uuid.uuid4())
    task_company = None
    task_operator_company = None
    sales_keys = None
    if source_task_id:
        source_task_id = _uuid(source_task_id,'source task')
        if actor_id is None or not deal_id or operator_company is not None or any(fields[n] for n in (3,5,6)) or from_dialog:
            raise ValueError('invalid task deal source')
    if operator_company is not None:
        from tenant_deal_operator_company import prepare_create
        if (not operator_profile or str(operator_profile.get('tenant_id')) != str(tenant_id)
                or str(operator_profile.get('telegram_id')) != str(actor_id)):
            raise CRMAccessError()
        company = prepare_create(operator_profile, operator_company)
    else:
        company = None
    from tenant_crm_transaction import transaction_connection
    with transaction_connection(_connect, connection) as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            if company:
                from tenant_deal_operator_company import check_create_connection, save_created_binding
                check_create_connection(cur, company)
            else:
                lock_admission(cur, tenant_id, actor_id)
            profile = current_access(cur, tenant_id, actor_id, 'deals', 'create')
            authorize_create(cur, profile, 'deals', tenant_id, actor_id)
            if source_task_id:
                from tenant_crm_native_tasks import _locked_task, _row, task_access_allowed
                from tenant_native_task_context import visible_context, current_operator_company
                task = _locked_task(cur,tenant_id,source_task_id)
                if not task:
                    raise CRMAccessError('task_unavailable',404)
                task = _row(cur,tenant_id,source_task_id)
                if not task_access_allowed(TenantPolicy(profile),task,actor_id,'update'):
                    raise CRMAccessError('task_unavailable',404)
                if task['deal_id'] and str(task['deal_id']) != ident:
                    raise CRMAccessError('task_already_linked',409)
                require_local_relation(cur,tenant_id,'deal')
                if task.get('sales_handoff') and not task['deal_id']:
                    from tenant_sales_task_deals import create_identity
                    sales_keys=create_identity(cur,profile,task,sales_task_version,sales_route_proof)
                elif not task.get('sales_handoff') and (sales_task_version is not None or sales_route_proof is not None):
                    raise CRMAccessError('task_context_changed',409)
                visible_context(cur,profile,task)
                if task.get('channel_id') and not task.get('related_dialog'):
                    raise CRMAccessError('task_origin_unavailable',404)
                if task.get('company_id'):
                    task_company = task['company_id']
                    if not task.get('related_company'):
                        raise CRMAccessError('company_unavailable',404)
                if task.get('operator_company_ref'):
                    from tenant_deal_operator_company import feature_for
                    task_operator_company = current_operator_company(cur,tenant_id,profile,task['operator_company_ref'])
                    if not task_operator_company or not feature_for(profile):
                        raise CRMAccessError('company_unavailable',404)
                contact = sales_keys['contact'] if sales_keys is not None else task['contact_id']
                fields = (*fields[:3],contact,fields[4],task['channel_id'],task['conversation_id'],fields[7])
            local_initial_selection = bool(standard_form and fields[3] and profile is not None
                and any(TenantPolicy(profile).has_scoped_access(module) for module in ('deals', 'customers')))
            _related(cur, tenant_id, fields, profile=profile, from_dialog=from_dialog or bool(source_task_id),
                     authorized_task_route=bool(source_task_id), local_initial_selection=local_initial_selection)
            if standard_form and fields[3]:
                contact=locked_resource(cur,profile,'customers','view','saas_crm_native_contacts',tenant_id,fields[3])
                if not contact:
                    raise CRMAccessError('contact_unavailable',404)
                if default_title:
                    fields=((str(contact.get('display_name') or '').strip()[:240] or fields[0]),*fields[1:])
            if fields[5]:
                cur.execute("""SELECT id,title,pipeline_id,stage_id,contact_id,responsible_id,channel_id,conversation_id,description,created_at,updated_at,dialog_phone,closure_outcome,closed_at
                    FROM saas_crm_native_deals WHERE tenant_id=%s::uuid AND channel_id=%s::uuid
                    AND conversation_id=%s AND archived_at IS NULL FOR UPDATE""", (tenant_id,fields[5],fields[6]))
                existing=cur.fetchone()
                if existing:
                    if source_task_id and not task['deal_id']:
                        raise CRMAccessError('conversation_already_has_deal',409)
                    if profile is not None:
                        authorized = locked_resource(cur, profile, 'deals', 'create', 'saas_crm_native_deals', tenant_id, existing['id'])
                        if not authorized or (TenantPolicy(profile).has_scoped_access('deals')
                                and str(authorized.get('access_responsible_id')) != str(actor_id)):
                            raise ValueError('deal id conflict')
                    if str(existing['id']) != ident or (existing['title'],existing['pipeline_id'],existing['stage_id'],str(existing['contact_id'] or ''),existing['responsible_id'],str(existing['channel_id']),existing['conversation_id'],existing['description']) != (fields[0],fields[1],fields[2],str(fields[3] or ''),fields[4],str(fields[5]),fields[6],fields[7]):
                        raise ValueError('conversation already linked to another deal')
                    if existing.get('dialog_phone', '') != dialog_phone:
                        raise ValueError('deal id conflict')
                    if company:
                        save_created_binding(cur, company, ident, created=False)
                    sync = queue_edit(cur, tenant_id, actor_id, profile, 'deal', existing,None,action='create',
                                      local_only=bool(existing.get('closure_outcome')))
                    if sync is not None: existing = {**existing, 'sync': sync}
                    conn.commit()
                    return existing
            if allow_system_terminal and actor_id is not None and not source_task_id and not from_dialog:
                from tenant_native_final_stages import authorize
                authorize(cur,tenant_id,ident,fields[1],fields[2])
            cur.execute("""INSERT INTO saas_crm_native_deals
                (id,tenant_id,title,pipeline_id,stage_id,contact_id,responsible_id,channel_id,conversation_id,description,access_responsible_id,dialog_phone,company_id)
                VALUES (%s::uuid,%s::uuid,%s,%s,%s,%s::uuid,%s,%s::uuid,%s,%s,%s,%s,%s::uuid)
                ON CONFLICT (id) DO NOTHING
                RETURNING id,title,pipeline_id,stage_id,contact_id,responsible_id,channel_id,conversation_id,description,created_at,updated_at,dialog_phone,closure_outcome,closed_at""",
                (ident,tenant_id,*fields,actor_id,dialog_phone,task_company))
            row = cur.fetchone()
            created = row is not None
            if row is None:
                cur.execute("SELECT id,title,pipeline_id,stage_id,contact_id,responsible_id,channel_id,conversation_id,description,created_at,updated_at,dialog_phone,closure_outcome,closed_at FROM saas_crm_native_deals WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL", (tenant_id, ident))
                row = cur.fetchone()
                if profile is not None:
                    row = locked_resource(cur, profile, 'deals', 'create', 'saas_crm_native_deals', tenant_id, ident)
                    if row and TenantPolicy(profile).has_scoped_access('deals') and str(row.get('access_responsible_id')) != str(actor_id):
                        row = None
                if not row or (row['title'],row['pipeline_id'],row['stage_id'],str(row['contact_id'] or ''),row['responsible_id'],str(row['channel_id'] or ''),row['conversation_id'],row['description']) != (fields[0],fields[1],fields[2],str(fields[3] or ''),fields[4],str(fields[5] or ''),fields[6],fields[7]): raise ValueError('deal id conflict')
            if row.get('dialog_phone', '') != dialog_phone:
                raise ValueError('deal id conflict')
            if created:
                from tenant_sales_deal_events import record
                record(cur,tenant_id,actor_id,row)
            if company:
                save_created_binding(cur, company, ident, created=created)
            if source_task_id:
                if not created and not task['deal_id']:
                    raise CRMAccessError('deal_id_conflict',409)
                if not task['deal_id']:
                    if task_operator_company:
                        from tenant_deal_operator_company import _save
                        _save(cur,tenant_id,actor_id,('native',ident),'',None,task_operator_company['account'],
                              task_operator_company['generation'],task_operator_company['instance_id'])
                    if sales_keys and sales_keys['external_route']:
                        from tenant_external_dialog_documents import _link
                        _link(cur,tenant_id,actor_id,sales_keys['external_route'],('deal',ident),[('task',source_task_id)])
                    from tenant_native_task_context import audit
                    cur.execute("""UPDATE saas_crm_native_tasks SET deal_id=%s::uuid,
                      contact_id=COALESCE(contact_id,%s::uuid),updated_at=clock_timestamp()
                      WHERE tenant_id=%s::uuid AND id=%s::uuid""",
                      (ident,sales_keys['contact'] if sales_keys is not None else None,tenant_id,source_task_id))
                    audit(cur,tenant_id,actor_id,source_task_id,'task_deal_created',{'deal_id':ident})
            elif not row.get('closure_outcome'):
                from tenant_crm_native_tasks import maybe_create_stage_task
                maybe_create_stage_task(cur,tenant_id,row,event_key='deal-created:'+str(row['id']))
            sync = queue_edit(cur, tenant_id, actor_id, profile, 'deal', row, None, action='create',
                              local_only=local_initial_selection or bool(row.get('closure_outcome')))
            if sync is not None: row = {**row, 'sync': sync}
        conn.commit()
    return public_row(row)


def public_deal(row, profile):
    from tenant_scoped_access import scoped_access_enabled
    result = public_row(row)
    if result is not None:
        result['scoped_relations'] = scoped_access_enabled()
        update = bool((result.get('actions') or {}).get('update'))
        result['relation_actions'] = {'link_company': update, 'unlink_company': update}
    return result


def get_deal(tenant_id, deal_id, *, actor_id=None, include_events=False):
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            row=read_deal(cur, tenant_id, deal_id, actor_id=actor_id)
            if row and include_events:
                from tenant_sales_deal_events import feed_events
                from tenant_native_task_links import deal_feed_linked_tasks
                from tenant_task_flow import _rows
                profile=current_access(cur,tenant_id,actor_id,'deals','view')
                tasks={'linked':deal_feed_linked_tasks(cur,tenant_id,deal_id)}
                if TenantPolicy(profile).kommo_task_access():
                    imported=_rows(cur,profile,'kommo',native_deal_filter=deal_id,limit=50)
                    tasks['linked'].extend({key:item[key] for key in
                        ('id','source','text','description','due_at','created_at','created_by_name','status','priority') if key in item}
                        for item in imported)
                row={**row,'feed_events':feed_events(cur,tenant_id,'native_deal',deal_id),'feed_tasks':tasks}
            return row


def read_deal(cur, tenant_id, deal_id, *, actor_id=None):
    """Read an authorized native deal within an existing transaction."""
    ident = _uuid(deal_id, 'deal id')
    profile = current_access(cur, tenant_id, actor_id, 'deals', 'view')
    where, params = scoped_sql(profile, 'deals', 'view', 'd')
    columns, action_params = action_columns(profile, 'deals', 'd')
    # The allowed deal contains its related client information, even
    # when the separate contact/company directory is closed.
    badge, badge_args = _company_priority_join(cur, profile)
    cur.execute(f"""SELECT d.id,d.title,d.pipeline_id,d.stage_id,d.contact_id,c.display_name AS contact_name,
        d.dialog_phone,c.phone AS contact_phone,c.email AS contact_email,
        d.client_name_override,d.client_phone_override,
        d.company_id,co.name AS company_name,co.phone AS company_phone,co.email AS company_email,
        d.responsible_id,m.display_name AS responsible_name,creator.actor_telegram_id AS created_by,author.display_name AS created_by_name,
        d.channel_id,d.conversation_id,d.description,d.budget,d.created_at,d.updated_at,d.closure_outcome,d.closed_at,priority.companies AS new_companies {columns}
        FROM saas_crm_native_deals d LEFT JOIN saas_crm_native_contacts c
          ON c.tenant_id=d.tenant_id AND c.id=d.contact_id
        LEFT JOIN saas_crm_native_companies co ON co.tenant_id=d.tenant_id AND co.id=d.company_id
        LEFT JOIN saas_tenant_members m ON m.tenant_id=d.tenant_id AND m.telegram_id=d.responsible_id
        LEFT JOIN LATERAL (
          SELECT a.actor_telegram_id FROM saas_tenant_audit_events a
          WHERE d.responsible_id IS NULL AND a.tenant_id=d.tenant_id AND a.entity_type='native_deal'
            AND a.entity_id=d.id::text AND a.action='deal_lifecycle_recorded' AND a.payload->>'kind'='created'
          ORDER BY a.created_at,a.id LIMIT 1
        ) creator ON TRUE
        LEFT JOIN saas_tenant_members author ON author.tenant_id=d.tenant_id AND author.telegram_id=creator.actor_telegram_id
        {badge} WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL AND ({where})""",
        [*action_params, *badge_args, tenant_id, ident, *params])
    return public_deal(cur.fetchone(), profile)


def _company_priority_join(cur, profile):
    from tenant_new_company_priority import badge_join, contact_company_sql, operator_link_sql

    from tenant_policy import TenantPolicy

    contacts, args = contact_company_sql(cur, profile, 'c')
    contact_scope, scope_args = related_scope_sql(profile, 'customers', 'c')

    external = 'FALSE'
    if profile and TenantPolicy(profile).allows_action('operator_data', 'view'):
        external = operator_link_sql('d.tenant_id', 'ob.account', 'ob.instance_id::text', 'ob.generation')
    company = f"""CASE
      WHEN d.company_id IS NOT NULL THEN np.id=d.company_id
      WHEN EXISTS (
        SELECT 1 FROM saas_operator_deal_accounts ob
        WHERE ob.tenant_id=d.tenant_id AND ob.source='native' AND ob.deal_scope=''
          AND ob.deal_id=d.id::text AND ob.account IS NOT NULL
      ) THEN EXISTS (
        SELECT 1 FROM saas_operator_deal_accounts ob
        WHERE ob.tenant_id=d.tenant_id AND ob.source='native' AND ob.deal_scope=''
          AND ob.deal_id=d.id::text AND ob.account IS NOT NULL AND ({external})
      ) ELSE c.archived_at IS NULL AND ({contact_scope}) AND ({contacts}) END"""
    return badge_join(profile, 'd.tenant_id', company, [*scope_args, *args])


def new_company_badges_for_deals(cur, profile, ids):
    from tenant_new_company_priority import settings

    if not ids or not settings(profile)['enabled']:
        return {}
    scope, scope_args = scoped_sql(profile, 'deals', 'view', 'd')
    badge, badge_args = _company_priority_join(cur, profile)
    cur.execute(f'''SELECT d.id::text,priority.companies FROM saas_crm_native_deals d
      LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=d.tenant_id AND c.id=d.contact_id
      {badge}
      WHERE d.tenant_id=%s::uuid AND d.id=ANY(%s::uuid[]) AND d.archived_at IS NULL
        AND ({scope}) AND priority.companies <> '[]'::jsonb''',
      (*badge_args, profile['tenant_id'], list(ids), *scope_args))
    return {row['id']: row['companies'] for row in cur.fetchall()}


def list_deals(tenant_id, search='', limit=50, *, actor_id=None, offset=0, pipeline_id=None, deal_id=None, outcome='all'):
    from tenant_crm_queries import search_predicate
    predicate, terms = search_predicate(search, ('d.title','d.client_name_override','d.client_phone_override','c.display_name','co.name','c.phone','co.phone','d.dialog_phone','d.stage_id','stage.name'),
                                        ('d.client_phone_override','c.phone','co.phone','d.dialog_phone')) if search else ('TRUE', [])
    pipeline_filter, pipeline_params = ('d.pipeline_id=%s', [pipeline_id]) if pipeline_id is not None else ('TRUE', [])
    deal_filter, deal_params = ('d.id=%s::uuid', [deal_id]) if deal_id is not None else ('TRUE', [])
    from tenant_native_final_stages import OUTCOMES
    if outcome not in OUTCOMES:
        raise ValueError('invalid outcome')
    age_filter, outcome_params = ('TRUE', []) if outcome=='all' else (
        ('d.closure_outcome IS NULL', []) if outcome=='open' else ('d.closure_outcome=%s', [outcome]))
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            from tenant_native_deal_last_message import dialog_policy, previews as message_previews
            message_policy = dialog_policy(cur, tenant_id, actor_id)
            profile = current_access(cur, tenant_id, actor_id, 'deals', 'view')
            where, params = scoped_sql(profile, 'deals', 'view', 'd')
            contact_scope, contact_params = related_scope_sql(profile, 'customers', 'c')
            company_scope, company_params = related_scope_sql(profile, 'companies', 'co')
            columns, action_params = action_columns(profile, 'deals', 'd')
            from tenant_new_company_priority import priority_order
            badge, badge_args = _company_priority_join(cur, profile)
            order = priority_order(profile, 'deals', 'priority.companies')
            cur.execute(f"""SELECT d.id,d.title,d.pipeline_id,d.stage_id,d.contact_id,c.display_name AS contact_name,c.phone AS contact_phone,
                d.client_name_override,d.client_phone_override,
                d.company_id,co.name AS company_name,d.responsible_id,d.channel_id,d.conversation_id,d.updated_at,d.closure_outcome,d.closed_at, priority.companies AS new_companies {columns}
                FROM saas_crm_native_deals d
                LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=d.tenant_id AND c.id=d.contact_id AND c.archived_at IS NULL AND ({contact_scope})
                LEFT JOIN saas_crm_native_companies co ON co.tenant_id=d.tenant_id AND co.id=d.company_id AND co.archived_at IS NULL AND ({company_scope})
                LEFT JOIN saas_tenant_pipeline_stages stage ON stage.tenant_id=d.tenant_id
                  AND stage.pipeline_id=d.pipeline_id AND stage.stage_id=d.stage_id
                {badge} WHERE d.tenant_id=%s::uuid AND d.archived_at IS NULL AND ({where})
                AND {predicate} AND {pipeline_filter} AND {deal_filter} AND {age_filter}
                ORDER BY {order} d.updated_at DESC,d.id LIMIT %s OFFSET %s""",
                [*action_params, *contact_params, *company_params, *badge_args, tenant_id, *params, *terms, *pipeline_params, *deal_params, *outcome_params, max(1, min(int(limit), 100)), offset])
            rows=[public_deal(row,profile) for row in cur.fetchall()]
            if not profile:
                return rows
            from tenant_deal_last_note import native_previews
            return message_previews(cur,message_policy,native_previews(cur,tenant_id,rows))


def workflow_options(cur, tenant_id, profile, *, internal_only=False):
    """Canonical stage visibility without disclosing CRM contacts or the roster."""
    cur.execute("""SELECT p.pipeline_id,p.name AS pipeline_name,s.stage_id,s.name AS stage_name,
               CASE s.system_final_outcome WHEN 'won' THEN 1000000000 WHEN 'lost' THEN 1000000001
                   ELSE s.sort_order END AS sort_order,
               s.settings->>'color' AS color,s.system_final_outcome,
               p.settings->>'staff_editor_telegram_id' AS staff_pipeline_creator,
               (p.settings->>'provider'='beintaskbot'
                OR (COALESCE(p.settings->>'provider','')='' AND p.pipeline_id !~ '^[1-9][0-9]*$')) AS is_internal_stage,
                s.settings->'visible' IS DISTINCT FROM 'false'::jsonb AS placement_visible,
               (%s AND (p.settings->>'provider'='beintaskbot'
                OR (COALESCE(p.settings->>'provider','')='' AND p.pipeline_id !~ '^[1-9][0-9]*$'))) AS can_manage_columns
        FROM saas_tenant_pipelines p JOIN saas_tenant_pipeline_stages s
        USING (tenant_id,pipeline_id) WHERE p.tenant_id=%s::uuid AND p.active=TRUE
        AND ((COALESCE(p.settings->>'provider','') NOT IN ('kommo','kommo_manual')
             AND NOT (COALESCE(p.settings->>'provider','')=''
                 AND p.pipeline_id ~ '^[1-9][0-9]*$'
                 AND EXISTS(SELECT 1 FROM saas_tenant_integrations i WHERE i.tenant_id=p.tenant_id
                            AND i.provider IN ('kommo','kommo_manual'))))
             OR EXISTS(SELECT 1 FROM saas_tenant_integrations i WHERE i.tenant_id=p.tenant_id
                       AND i.provider IN ('kommo','kommo_manual') AND i.status='connected'))
        ORDER BY p.name,p.pipeline_id,(s.system_final_outcome IS NOT NULL),sort_order,s.name,s.stage_id""",(bool(profile and profile.get('role') == 'owner'), tenant_id))
    from tenant_native_final_stages import stage_metadata
    from tenant_kommo_native_placement import can_target_internal_pipeline
    from tenant_board_columns import (can_see_staff_created_pipeline, staff_pipeline_create_allowed, staff_pipeline_edit_allowed,
                                      staff_stage_layout_allowed)
    staff_editor = staff_pipeline_create_allowed(profile)
    workflows=[]
    for row in cur.fetchall():
        internal=row.pop('is_internal_stage'); visible=row.pop('placement_visible')
        row.update(stage_metadata(row.pop('system_final_outcome', None), row['stage_name']))
        allowed=internal and not row.get('system_final') and (row['can_manage_columns'] or visible) and can_target_internal_pipeline(profile,row['pipeline_id'])
        creator = row.pop('staff_pipeline_creator')
        # The A01 create-only catalog has no explicit close/reopen affordance.
        if internal_only and (not internal or not visible or row.get('system_final')):
            continue
        if internal and not can_see_staff_created_pipeline(profile, row['pipeline_id'], creator):
            continue
        edit_pipeline = internal and staff_pipeline_edit_allowed(profile, row['pipeline_id'], creator)
        layout_grant = edit_pipeline if staff_editor else staff_stage_layout_allowed(profile, row['pipeline_id'])
        edit_layout = internal and not row.get('system_final') and visible and row['stage_name'].strip().casefold() not in ('неразобранное', 'unsorted') and layout_grant
        workflows.append({**row,'can_place_kommo':bool(allowed),'can_edit_stage_layout':bool(edit_layout),
                          'can_edit_native_pipeline':bool(edit_pipeline),
                          **({'can_rename_stage': bool(internal and (row['can_manage_columns'] or (visible and layout_grant))),
                              'can_color_stage': bool(internal and (row['can_manage_columns'] or (visible and edit_pipeline)))}
                             if row.get('system_final') else {})})
    return workflows,staff_editor


def deal_options(tenant_id, *, actor_id=None, action='view'):
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            profile = current_access(cur, tenant_id, actor_id, 'deals', action)
            workflows,staff_editor=workflow_options(cur,tenant_id,profile)
            cur.execute("SELECT telegram_id,display_name FROM saas_tenant_members WHERE tenant_id=%s::uuid AND active=TRUE ORDER BY display_name",(tenant_id,))
            members=cur.fetchall()
            scoped_contact_selection = profile is not None and any(
                TenantPolicy(profile).has_scoped_access(module) for module in ('deals','customers'))
            where, params = (scoped_sql(profile, 'customers', 'view', 'c') if scoped_contact_selection
                             else related_scope_sql(profile, 'customers', 'c'))
            cur.execute(f"""SELECT c.id,c.display_name FROM saas_crm_native_contacts c
              WHERE c.tenant_id=%s::uuid AND c.archived_at IS NULL AND ({where})
              ORDER BY c.display_name LIMIT 250""", [tenant_id, *params])
            contacts=cur.fetchall()
    from tenant_scoped_access import scoped_access_enabled
    update = profile is not None and TenantPolicy(profile).allows_action('deals','update')
    return {'workflows':workflows,'members':members,'contacts':contacts,
            'scoped_relations':scoped_access_enabled(), 'bulk_local_mutations':update,
            'can_create_native_pipeline':bool(profile and profile.get('role') == 'owner') or staff_editor,
            'relation_actions':{'link_company':update,'unlink_company':update}}


def search_create_contacts(tenant_id, search, *, actor_id):
    from tenant_crm_queries import search_predicate
    predicate, terms = search_predicate(search, ('c.display_name', 'c.phone', 'c.email'), ('c.phone',))
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            profile = current_access(cur, tenant_id, actor_id, 'deals', 'create')
            authorize_create(cur, profile, 'deals', tenant_id, actor_id)
            where, params = scoped_sql(profile, 'customers', 'view', 'c')
            cur.execute(f'''SELECT c.id, c.display_name, c.phone FROM saas_crm_native_contacts c
                WHERE c.tenant_id=%s::uuid AND c.archived_at IS NULL AND ({where}) AND {predicate}
                ORDER BY c.display_name,c.id LIMIT 10''', [tenant_id, *params, *terms])
            return cur.fetchall()


def _client_override(value, *, phone=False):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError('invalid client details')
    value = value.strip()
    if phone:
        if value and (len(value) > 40 or not re.fullmatch(r'\+?[0-9][0-9 ()\-.]*', value)
                      or not 7 <= len(re.sub(r'[^0-9]', '', value)) <= 15):
            raise ValueError('invalid client phone')
    elif len(value) > 240 or any(ord(char) < 32 for char in value):
        raise ValueError('invalid client name')
    return value


def normalize_budget(value):
    from decimal import Decimal
    import re
    raw = str(value if value is not None else '').strip().replace(',', '.')
    if not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,2})?', raw):
        raise ValueError('invalid budget')
    return format(Decimal(raw).normalize(), 'f')


def update_deal(tenant_id, deal_id, title, pipeline_id, stage_id, *, contact_id=None, responsible_id=None,
                channel_id=None, conversation_id='', description='', actor_id=None, connection=None,
                client_name_override=None, client_phone_override=None, budget=None, allow_system_terminal=False, expected_updated_at=None):
    budget = normalize_budget(budget) if budget is not None else None
    client_name_override = _client_override(client_name_override)
    client_phone_override = _client_override(client_phone_override, phone=True)
    ident = _uuid(deal_id, 'deal id')
    fields = _fields(title,pipeline_id,stage_id,contact_id=contact_id,responsible_id=responsible_id,
                     channel_id=channel_id,conversation_id=conversation_id,description=description)
    from tenant_crm_transaction import transaction_connection
    with transaction_connection(_connect,connection) as conn:
        if connection is None:
            _ensure_schema(conn)
        with conn.cursor() as cur:
            from tenant_crm_writer_fence import lock_card
            from tenant_scoped_access import scoped_access_enabled
            if actor_id is not None and scoped_access_enabled():
                lock_card(cur, tenant_id, 'deal', ident)
            lock_admission(cur, tenant_id, actor_id)
            profile = current_access(cur, tenant_id, actor_id, 'deals', 'update')
            if actor_id is not None:
                previous = locked_resource(cur, profile, 'deals', 'update', 'saas_crm_native_deals', tenant_id, ident)
                if not previous:
                    return None
                if expected_updated_at is not None:
                    _check_deal_revision(previous, _deal_revision(expected_updated_at))
                _related(cur, tenant_id, fields, profile=profile, previous=previous)
                if (previous['pipeline_id'], previous['stage_id']) != (fields[1], fields[2]):
                    cur.execute('''SELECT system_final_outcome FROM saas_tenant_pipeline_stages
                        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s''',
                        (tenant_id, fields[1], fields[2]))
                    target = cur.fetchone()
                    if (previous.get('closure_outcome') or (target and target['system_final_outcome'])):
                        if not allow_system_terminal:
                            raise CRMAccessError('explicit_terminal_update_required', 409)
                        if expected_updated_at is None:
                            raise CRMAccessError('deal_changed', 409)
            else:
                _related(cur, tenant_id, fields)
                cur.execute("SELECT pipeline_id,stage_id,responsible_id FROM saas_crm_native_deals WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL FOR UPDATE",(tenant_id,ident))
                previous=cur.fetchone()
            if (previous and managed(profile, 'deal')
                    and client_name_override in (None, previous.get('client_name_override'))
                    and client_phone_override in (None, previous.get('client_phone_override'))
                    and budget in (None, previous.get('budget'))
                    and (previous['title'], previous['pipeline_id'], previous['stage_id'],
                         str(previous.get('contact_id') or '') or None, previous.get('responsible_id'),
                         str(previous.get('channel_id') or '') or None,
                         previous.get('conversation_id') or '', previous.get('description') or '') == fields):
                row = {key:previous[key] for key in ('id','title','pipeline_id','stage_id','contact_id',
                    'responsible_id','channel_id','conversation_id','description','created_at','updated_at')}
                row.update({field:previous.get(field) for field in ('closure_outcome','closed_at')})
                row['sync'] = queue_edit(cur,tenant_id,actor_id,profile,'deal',row,previous,
                                    **({'local_only':True} if row.get('closure_outcome') else {}))
                conn.commit()
                return row
            if allow_system_terminal and actor_id is not None:
                from tenant_native_final_stages import authorize
                authorize(cur,tenant_id,ident,fields[1],fields[2])
            stamp_sql = 'clock_timestamp()' if managed(profile, 'deal') else 'now()'
            cur.execute(f"""UPDATE saas_crm_native_deals SET title=%s,pipeline_id=%s,stage_id=%s,contact_id=%s::uuid,
                responsible_id=%s,channel_id=%s::uuid,conversation_id=%s,description=%s,client_name_override=COALESCE(%s,client_name_override),
                client_phone_override=COALESCE(%s,client_phone_override),budget=COALESCE(%s,budget),updated_at={stamp_sql}
                WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL
                RETURNING id,title,pipeline_id,stage_id,contact_id,responsible_id,channel_id,conversation_id,description,created_at,updated_at,budget,closure_outcome,closed_at""",
                (*fields[:3], fields[3],fields[4],fields[5],fields[6],fields[7],client_name_override,client_phone_override,budget,tenant_id,ident))
            row=cur.fetchone()
            if row and previous and not row.get('closure_outcome') and str(previous['stage_id']) != str(row['stage_id']):
                from tenant_crm_native_tasks import maybe_create_stage_task
                stamp=row['updated_at'].isoformat() if row.get('updated_at') else str(uuid.uuid4())
                maybe_create_stage_task(cur,tenant_id,row,event_key=f"stage-entered:{row['id']}:{previous['stage_id']}:{row['stage_id']}:{stamp}")
            if row:
                from tenant_sales_deal_events import record
                if previous:record(cur,tenant_id,actor_id,row,previous)
                sync = queue_edit(cur, tenant_id, actor_id, profile, 'deal', row, previous,
                                  **({'local_only':True} if row.get('closure_outcome') or previous.get('closure_outcome') else {}))
                if sync is not None: row = {**row, 'sync': sync}
        conn.commit()
    return row


def set_deal_contact(tenant_id, deal_id, contact_id, expected_contact_id, *, actor_id):
    """Bind an existing CRM contact without creating or copying a customer."""
    deal=_uuid(deal_id,'deal id')
    target=_uuid(contact_id,'contact id')
    expected=_uuid(expected_contact_id,'expected contact id')
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            from tenant_crm_writer_fence import lock_card
            lock_card(cur,tenant_id,'deal',deal)
            lock_admission(cur,tenant_id,actor_id)
            profile=current_access(cur,tenant_id,actor_id,'deals','update')
            row=locked_resource(cur,profile,'deals','update','saas_crm_native_deals',tenant_id,deal)
            if not row:
                return None
            if str(row.get('contact_id') or '') not in (str(expected or ''),str(target or '')):
                raise CRMAccessError('deal_contact_changed',409)
            if target and not locked_resource(cur,profile,'customers','view','saas_crm_native_contacts',tenant_id,target):
                raise CRMAccessError('contact_unavailable',404)
            cur.execute("""UPDATE saas_crm_native_deals SET contact_id=%s::uuid,updated_at=clock_timestamp()
                WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL
                RETURNING id,contact_id,updated_at""",(target,tenant_id,deal))
            result=cur.fetchone()
        conn.commit()
    return result


def archive_deal(tenant_id, deal_id, *, actor_id=None):
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            profile = current_access(cur, tenant_id, actor_id, 'deals', 'delete')
            if actor_id is not None and not locked_resource(cur, profile, 'deals', 'delete',
                    'saas_crm_native_deals', tenant_id, _uuid(deal_id, 'deal id')):
                return False
            cur.execute("UPDATE saas_crm_native_deals SET archived_at=now(),updated_at=now() WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL RETURNING id",(tenant_id,_uuid(deal_id,'deal id')))
            row=cur.fetchone()
        conn.commit()
    return row is not None


def find_chat_deal(tenant_id,channel_id,conversation_id):
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT id,title,pipeline_id,stage_id,contact_id,responsible_id,company_id,channel_id,conversation_id,description FROM saas_crm_native_deals WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id=%s AND archived_at IS NULL",(tenant_id,_uuid(channel_id,'channel id'),str(conversation_id)))
            return cur.fetchone()


def set_deal_stage(tenant_id,deal_id,stage_id):
    ident=_uuid(deal_id,'deal id'); stage=str(stage_id or '').strip()
    if not stage:raise ValueError('invalid stage')
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT pipeline_id,stage_id,closure_outcome,closed_at FROM saas_crm_native_deals WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL FOR UPDATE",(tenant_id,ident)); row=cur.fetchone()
            if not row:return None
            if row.get('closure_outcome'):raise ValueError('system final stage requires explicit deal move')
            cur.execute("SELECT 1 FROM saas_tenant_pipeline_stages s JOIN saas_tenant_pipelines p USING(tenant_id,pipeline_id) WHERE s.tenant_id=%s::uuid AND s.pipeline_id=%s AND s.stage_id=%s AND p.active=TRUE AND s.system_final_outcome IS NULL",(tenant_id,row['pipeline_id'],stage))
            if not cur.fetchone():raise ValueError('stage outside deal pipeline')
            cur.execute("UPDATE saas_crm_native_deals SET stage_id=%s,updated_at=now() WHERE tenant_id=%s::uuid AND id=%s::uuid RETURNING id,title,pipeline_id,stage_id,contact_id,responsible_id,company_id,channel_id,conversation_id,closure_outcome,closed_at",(stage,tenant_id,ident)); result=cur.fetchone()
            from tenant_sales_deal_events import record
            record(cur,tenant_id,None,result,row)
        conn.commit()
    return result


def assign_deal_responsible(tenant_id,deal_id,responsible_id):
    ident=_uuid(deal_id,'deal id')
    try:assignee=int(responsible_id)
    except (ValueError,TypeError):raise ValueError('invalid responsible') from None
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM saas_tenant_members WHERE tenant_id=%s::uuid AND telegram_id=%s AND active=TRUE",(tenant_id,assignee))
            if not cur.fetchone():raise ValueError('responsible unavailable')
            cur.execute("SELECT responsible_id FROM saas_crm_native_deals WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL FOR UPDATE",(tenant_id,ident))
            previous=cur.fetchone()
            if previous is None:return None
            cur.execute("UPDATE saas_crm_native_deals SET responsible_id=%s,updated_at=now() WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL RETURNING id,title,pipeline_id,stage_id,contact_id,responsible_id,company_id,channel_id,conversation_id",(assignee,tenant_id,ident)); row=cur.fetchone()
            from tenant_sales_deal_events import record
            record(cur,tenant_id,None,row,previous)
        conn.commit()
    return row


def set_deal_company_link(tenant_id, deal_id, company_id, *, unlink=False, actor_id):
    """Source-specific deal U authorizes only its company FK change."""
    from tenant_scoped_access import scoped_access_enabled
    if not scoped_access_enabled():
        raise CRMAccessError('scoped_relation_unavailable', 403)
    deal, company = _uuid(deal_id, 'deal id'), _uuid(company_id, 'company id')
    if not deal or not company:
        raise ValueError('deal and company required')
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            profile = current_access(cur, tenant_id, actor_id, 'deals', 'update')
            row = locked_resource(cur, profile, 'deals', 'update',
                'saas_crm_native_deals', tenant_id, deal)
            if not row or (unlink and str(row.get('company_id') or '') != company):
                return None
            # Both card directions lock deal before company. Target data and
            # target update/delete authority never pass through this route.
            cur.execute("""SELECT id FROM saas_crm_native_companies
                WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL FOR SHARE""",
                (tenant_id, company))
            if not cur.fetchone():
                return None
            require_local_relation(cur, tenant_id, 'deal')
            cur.execute("""UPDATE saas_crm_native_deals SET company_id=%s::uuid,updated_at=clock_timestamp()
                WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL""",
                (None if unlink else company, tenant_id, deal))
        conn.commit()
    return {'id': deal, 'company_id': company, 'linked': not unlink}


def _deal_revision(value):
    from datetime import datetime, timezone
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if stamp.tzinfo is not None:
            return stamp.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        pass
    raise ValueError('invalid deal revision')


def _check_deal_revision(previous, expected):
    if _deal_revision(previous['updated_at']) != expected:
        raise CRMAccessError('deal_changed', 409)


def _narrow_local_deal(row):
    return {key: row[key] for key in ('id', 'title', 'pipeline_id', 'stage_id', 'responsible_id', 'updated_at')}


def set_deal_responsible(tenant_id, deal_id, responsible_id, *, expected_updated_at, actor_id, connection=None):
    """Local-only assignment with the same row-access rules as card editing."""
    from tenant_crm_transaction import transaction_connection
    from tenant_crm_writer_fence import lock_card
    from tenant_sales_deal_events import feed_events, record
    ident = _uuid(deal_id, 'deal id')
    raw = str(responsible_id) if type(responsible_id) in (int, str) else ''
    if not actor_id or not ident or not re.fullmatch(r'[1-9][0-9]{0,18}', raw) or int(raw) > 2**63 - 1:
        raise ValueError('invalid responsible')
    target = int(raw)
    expected = _deal_revision(expected_updated_at)
    with transaction_connection(_connect, connection) as conn:
        if connection is None:
            _ensure_schema(conn)
        with conn.cursor() as cur:
            # The legacy sender uses the same lock even when scoped ACL is off.
            lock_card(cur, tenant_id, 'deal', ident)
            lock_admission(cur, tenant_id, actor_id)
            profile = current_access(cur, tenant_id, actor_id, 'deals', 'update')
            previous = locked_resource(cur, profile, 'deals', 'update',
                'saas_crm_native_deals', tenant_id, ident)
            if not previous:
                return None
            _check_deal_revision(previous, expected)
            cur.execute('''SELECT display_name FROM saas_tenant_members WHERE tenant_id=%s::uuid
                AND telegram_id=%s AND active=TRUE FOR SHARE''', (tenant_id, target))
            employee = cur.fetchone()
            if not employee:
                raise ValueError('responsible unavailable')
            result = {**_narrow_local_deal(previous), 'responsible_name': employee['display_name']}
            if previous['responsible_id'] != target:
                cur.execute('''UPDATE saas_crm_native_deals SET responsible_id=%s,updated_at=clock_timestamp()
                    WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL
                    RETURNING id,title,pipeline_id,stage_id,responsible_id,updated_at''', (target, tenant_id, ident))
                row = cur.fetchone()
                events = record(cur, tenant_id, actor_id, row, previous)
                result = {**row, 'responsible_name': employee['display_name'],
                          'sync': queue_edit(cur, tenant_id, actor_id, profile, 'deal', row, previous, local_only=True)}
                if events:
                    result['feed_events'] = feed_events(cur, tenant_id, 'native_deal', ident, event_id=events[0])
        conn.commit()
    return result


def move_deal_stage(tenant_id, deal_id, stage_id, *, expected_updated_at, actor_id,
                    connection=None, native_only=False, pipeline_id=None, local_only=False, allow_system_terminal=False):
    """Narrow user stage edit, with row-level update authority and CAS.

    An explicit destination pipeline is checked; no relationships are changed.
    Existing stage-entry automation and scoped scalar export remain authoritative.
    """
    from tenant_crm_transaction import transaction_connection
    from tenant_crm_writer_fence import lock_card
    from tenant_scoped_access import scoped_access_enabled
    ident = _uuid(deal_id, 'deal id')
    stage = str(stage_id or '').strip()
    if not stage or len(stage) > 120 or not actor_id:
        raise ValueError('invalid stage move')
    if type(local_only) is not bool or (local_only and (
            not isinstance(pipeline_id, str) or not pipeline_id.isprintable()
            or pipeline_id != pipeline_id.strip() or not isinstance(stage_id, str)
            or not stage_id.isprintable() or stage_id != stage)):
        raise ValueError('invalid stage move')
    expected = _deal_revision(expected_updated_at)
    with transaction_connection(_connect, connection) as conn:
        if connection is None:
            _ensure_schema(conn)
        with conn.cursor() as cur:
            if local_only or scoped_access_enabled():
                lock_card(cur, tenant_id, 'deal', ident)
            lock_admission(cur, tenant_id, actor_id)
            profile = current_access(cur, tenant_id, actor_id, 'deals', 'update')
            previous = locked_resource(cur, profile, 'deals', 'update',
                'saas_crm_native_deals', tenant_id, ident)
            if not previous:
                return None
            if native_only and previous.get('closure_outcome'):
                raise ValueError('system final stage requires explicit deal move')
            _check_deal_revision(previous, expected)
            pipeline = str(previous['pipeline_id'] if pipeline_id is None else pipeline_id).strip()
            if not pipeline or len(pipeline)>120 or (native_only and pipeline!=str(previous['pipeline_id'])):
                raise ValueError('invalid target pipeline')
            native_predicate = " AND p.settings->>'provider' IN ('beintaskbot','native') AND s.system_final_outcome IS NULL FOR SHARE OF p,s" if native_only else ''
            if local_only:
                from tenant_kommo_native_placement import NATIVE_PIPELINE
                native_predicate = f''' AND {NATIVE_PIPELINE}
                  AND LOWER(TRIM(s.name)) NOT IN ('неразобранное','unsorted')
                  {"AND s.system_final_outcome IS NULL" if native_only else ""} FOR SHARE OF p,s'''
            cur.execute('''SELECT 1 FROM saas_tenant_pipeline_stages s JOIN saas_tenant_pipelines p
                USING(tenant_id,pipeline_id) WHERE s.tenant_id=%s::uuid AND s.pipeline_id=%s
                AND s.stage_id=%s AND p.active=TRUE''' + native_predicate, (tenant_id, pipeline, stage))
            if not cur.fetchone():
                raise ValueError('stage outside deal pipeline')
            if str(previous['stage_id']) == stage and str(previous['pipeline_id']) == pipeline:
                return ({**_narrow_local_deal(previous),**({k:previous[k] for k in ('closure_outcome','closed_at')}
                                  if previous.get('closure_outcome') else {})} if local_only else
                        {key: previous[key] for key in ('id','title','pipeline_id','stage_id','updated_at','closure_outcome','closed_at') if key in previous})
            same_pipeline = pipeline == str(previous['pipeline_id'])
            fields, values = ('stage_id=%s', (stage,)) if same_pipeline else ('pipeline_id=%s,stage_id=%s', (pipeline,stage))
            if allow_system_terminal and not native_only:
                from tenant_native_final_stages import authorize
                authorize(cur,tenant_id,ident,pipeline,stage)
            cur.execute(f'''UPDATE saas_crm_native_deals SET {fields},updated_at=clock_timestamp()
                WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL
                RETURNING id,title,pipeline_id,stage_id,contact_id,responsible_id,channel_id,
                conversation_id,description,created_at,updated_at,closure_outcome,closed_at''', (*values, tenant_id, ident))
            row = cur.fetchone()
            if not row.get('closure_outcome'):
                from tenant_crm_native_tasks import maybe_create_stage_task
                maybe_create_stage_task(cur, tenant_id, row,
                    event_key=f"stage-entered:{ident}:{previous['stage_id']}:{stage}:{row['updated_at'].isoformat()}")
            from tenant_sales_deal_events import feed_events, record
            events=record(cur,tenant_id,actor_id,row,previous)
            if events:
                row={**row,'feed_events':feed_events(cur,tenant_id,'native_deal',ident,event_id=events[0])}
            sync = queue_edit(cur, tenant_id, actor_id, profile, 'deal', row, previous,
                              **({'local_only':True} if local_only or row.get('closure_outcome') or previous.get('closure_outcome') else {}))
            if local_only:
                closure={key:row[key] for key in ('closure_outcome','closed_at')} if (
                    row.get('closure_outcome') or previous.get('closure_outcome')) else {}
                row={**_narrow_local_deal(row),**closure,**({'feed_events':row['feed_events']} if events else {})}
            if sync is not None:
                row = {**row, 'sync': sync}
        conn.commit()
    return row
