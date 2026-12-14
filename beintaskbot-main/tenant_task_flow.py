"""Read the existing native and cached CRM tasks without syncing or repairing DBs."""
from __future__ import annotations

from datetime import date, datetime
import json
import re
from uuid import UUID
from moderation_demo import reviewer_actor_matches, reviewer_profile_allowed

from psycopg.errors import SerializationFailure

from tenant_platform_core import _connect
from tenant_policy import TenantPolicy
from tenant_scoped_access import scoped_access_enabled, ACTIVE_TENANT_STATUSES
from tenant_workflow_store import _read_tenant_workflow
from tenant_crm_queries import task_filters, deal_filters
from tenant_crm_native_access import related_scope_sql, scoped_sql
from tenant_native_task_access import read_where, capabilities as task_capabilities


class TaskFlowError(ValueError):
    def __init__(self, code, status=400):
        super().__init__(code)
        self.code, self.status = code, status


def public(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {key: public(item) for key, item in value.items()
                if key not in {'access_responsible_id','access_responsible_department_id'}}
    if isinstance(value, (list, tuple)):
        return [public(item) for item in value]
    return value


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise TaskFlowError('task_invalid_query') from None


def _positive(value):
    if not re.fullmatch(r'[1-9][0-9]{0,18}', str(value)) or int(value) > 9223372036854775807:
        raise TaskFlowError('task_invalid_query')
    return str(value)


def _actor(value, profile):
    # Resource IDs remain positive; only the verified reviewer actor is signed.
    return str(value) if reviewer_actor_matches(value, profile) else _positive(value)


def query(request, profile, *, required=False):
    """Browser intent is a deny-only check; the cookie remains authority."""
    result = {}
    params = request.query if hasattr(request, 'query') else request.rel_url.query
    for key in ('flow', 'source', 'task_id', 'request_id', 'deal_filter', 'offset', 'order', 'filter_match', 'expected_tenant_id', 'expected_user_id'):
        values = params.getall(key, []) if hasattr(params, 'getall') else (
            [params[key]] if key in params else [])
        if len(values) > 1 or (values and not str(values[0])):
            raise TaskFlowError('task_invalid_query')
        if values:
            result[key] = values[0]
    expected = ('expected_tenant_id', 'expected_user_id')
    if required or any(key in result for key in expected):
        if not profile:
            raise TaskFlowError('task_forbidden', 403)
        if not all(key in result for key in expected):
            raise TaskFlowError('task_invalid_query')
        tenant, actor = _uuid(result[expected[0]]), _actor(result[expected[1]], profile)
        if tenant != _uuid(profile.get('tenant_id')) or int(actor) != int(profile.get('telegram_id') or 0):
            raise TaskFlowError('task_context_changed', 409)
    if result.get('flow') not in (None, '1') or result.get('source') not in (None, 'native', 'kommo'):
        raise TaskFlowError('task_invalid_query')
    if result.get('task_id') and result.get('request_id'):
        raise TaskFlowError('task_invalid_query')
    if 'filter_match' in result and (result['filter_match'] != '1' or result.get('flow') != '1'
            or result.get('source') != 'native' or not result.get('task_id')):
        raise TaskFlowError('task_invalid_query')
    if 'request_id' in result:
        result['request_id'] = _uuid(result['request_id'])
    if 'deal_filter' in result:
        source = result.get('source')
        if result.get('flow') != '1' or source not in ('native', 'kommo') or result.keys() & {'task_id', 'request_id'}:
            raise TaskFlowError('task_invalid_query')
        result['deal_filter'] = (_uuid if source == 'native' else _positive)(result['deal_filter'])
    if ('offset' in result or 'order' in result) and (
            result.get('flow') != '1' or 'task_id' in result or 'request_id' in result):
        raise TaskFlowError('task_invalid_query')
    if result.get('order') not in (None, 'recent'):
        raise TaskFlowError('task_invalid_query')
    if 'offset' in result:
        raw = result['offset']
        if (not raw.isascii() or not raw.isdecimal() or len(raw) > 10 or int(raw) > 2_147_483_647):
            raise TaskFlowError('task_invalid_query')
        result['offset'] = int(raw)
    return result


def _require_schema(conn):
    with conn.cursor() as cur:
        cur.execute('''SELECT bool_and(to_regclass(name) IS NOT NULL) AS ready
          FROM unnest(%s::text[]) AS required(name)''', ([
            'saas_tenants', 'saas_tenant_members', 'saas_tenant_workflow_policies',
            'saas_tenant_pipelines', 'saas_tenant_pipeline_stages',
            'saas_crm_native_tasks', 'saas_crm_native_deals', 'saas_crm_native_contacts',
            'saas_crm_tasks', 'saas_crm_deals', 'saas_task_commands'],))
        if not (cur.fetchone() or {}).get('ready'):
            raise TaskFlowError('task_unavailable', 503)


def _profiles(cur, tenant, actor, *, everyone=False):
    # Match current task/member writers; do not lock pipelines after memberships.
    cur.execute('SELECT id,modules,onboarding,status FROM saas_tenants WHERE id=%s::uuid FOR SHARE', (tenant,))
    company = cur.fetchone()
    if not company or company.get('status','active') not in ACTIVE_TENANT_STATUSES:
        raise TaskFlowError('task_forbidden', 403)
    cur.execute('''SELECT policy_key FROM saas_tenant_workflow_policies
      WHERE tenant_id=%s::uuid AND policy_key=ANY(%s::text[])
      ORDER BY policy_key FOR SHARE''', (tenant, ['members', 'modules']))
    cur.fetchall()
    cur.execute('''SELECT tenant_id,telegram_id,display_name,role,permissions,active,department_id
      FROM saas_tenant_members WHERE tenant_id=%s::uuid'''+('' if everyone else ' AND telegram_id=%s')+
      ' ORDER BY telegram_id FOR SHARE', (tenant,) if everyone else (tenant, actor))
    members = cur.fetchall()
    workflow = _read_tenant_workflow(cur, tenant)
    profiles = {int(row['telegram_id']): {**dict(row), 'tenant_id': tenant,
        'permissions': row['permissions'] if isinstance(row['permissions'], list) else [],
        'modules': company.get('modules') or {}, 'onboarding': company.get('onboarding') or {},
        'tenant_status': company.get('status','active'),
        'workflow': workflow} for row in members}
    profile = profiles.get(actor)
    if not profile or profile.get('active') is not True:
        raise TaskFlowError('task_forbidden', 403)
    return profile, profiles


def _attempt(profile, operation, *, everyone=False, lock_tenant=False, lock_binding=False):
    tenant, actor = _uuid(profile.get('tenant_id')), int(_actor(profile.get('telegram_id'), profile))
    for attempt in range(2):
        try:
            with _connect() as conn:
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                _require_schema(conn)
                with conn.cursor() as cur:
                    if lock_binding:
                        from tenant_crm_relation_identity import current_binding
                        current_binding(cur, tenant)
                    elif lock_tenant:
                        from tenant_crm_scalar_store import lock_admission
                        lock_admission(cur,tenant,actor)
                    current, profiles = _profiles(cur, tenant, actor, everyone=everyone)
                    if actor < 0 and not reviewer_profile_allowed(current):
                        raise TaskFlowError('task_forbidden', 403)
                    return operation(cur, current, profiles)
        except SerializationFailure:
            if attempt:
                raise TaskFlowError('task_unavailable', 503) from None


def current_profile(profile):
    return _attempt(profile, lambda _cur, current, _profiles: current)


def execution_profiles(profile, executor_id=None):
    """Capture only the actor/executor authority used by one external command."""
    def operation(_cur, current, profiles):
        policy = TenantPolicy(current)
        if not policy.allows('tasks'):
            raise TaskFlowError('task_forbidden', 403)
        executor = int(_actor(executor_id or current['telegram_id'], current))
        selected = profiles.get(executor)
        if (not selected or not TenantPolicy(selected).allows('tasks') or
                (not policy.privileged and executor != int(current['telegram_id']))):
            raise TaskFlowError('task_forbidden', 403)
        return current, selected
    return _attempt(profile, operation, everyone=True)


def authority_key(profile):
    return json.dumps({key: profile.get(key) for key in (
        'tenant_id', 'telegram_id', 'role', 'permissions', 'active', 'department_id', 'modules', 'onboarding', 'workflow')},
        sort_keys=True, default=str)


def _sources(policy):
    from tenant_kommo_local_state import enabled
    native = policy.profile.get('active') is not False if scoped_access_enabled() else policy.allows_action('tasks','view')
    external = policy.kommo_task_access()
    external_write = external and policy.allows('tasks')
    return [dict(source='native', view=native,
        create=policy.allows_action('tasks', 'create'), update=policy.allows_action('tasks', 'update'),
        complete=native if scoped_access_enabled() else policy.allows_action('tasks','update'), archive=policy.allows_action('tasks', 'delete'), sync=False),
        dict(source='kommo', view=external, create=external_write, update=False, edit_text=external, reschedule=external,
            complete=external_write, archive=False, sync=external_write and policy.privileged,
            **({'local_completion': True} if enabled(policy.profile.get('tenant_id')) else {}))]


def _native_where(profile):
    return read_where(profile)


def _rows(cur, profile, source, *, task_id=None, request_id=None, limit=None, search=None, status=None, type_ids=(), offset=0, recent=False, deal_filter=None, native_deal_filter=None, historical_binding=None, retained_deal_feed=False, follow_current_deal=False, include_filter_match=False):
    if retained_deal_feed and (
        source != 'kommo' or not historical_binding or not deal_filter
        or native_deal_filter or task_id or request_id or search
        or limit != 201 or str(historical_binding.tenant_id) != str(profile['tenant_id'])
    ):
        raise ValueError('retained deal feed requires an exact verified deal and bounded historical binding')
    binding=None
    additional_read_ids=set()
    from tenant_new_company_priority import priority_order, settings as company_priority_settings
    kommo_badges = {}
    if source == 'native':
        where, args = _native_where(profile)
        if task_id:
            where += ' AND t.id=%s::uuid'; args.append(_uuid(task_id))
        if deal_filter:
            where += ' AND t.deal_id=%s::uuid'
            args.append(_uuid(deal_filter))
        if request_id:
            where += ' AND t.idempotency_key=%s AND t.created_by=%s'
            args.extend(['manual:'+request_id, profile['telegram_id']])
        from tenant_new_company_priority import badge_join, contact_company_sql, record_company_sql
        contact_access, contact_priority_args = related_scope_sql(profile, 'customers', 'c')
        linked, linked_args = contact_company_sql(cur, profile, 'c')
        company_ref = record_company_sql(profile, 't', f'''EXISTS (
          SELECT 1 FROM saas_crm_native_contacts c
          WHERE c.tenant_id=t.tenant_id AND c.id=t.contact_id AND c.archived_at IS NULL
            AND ({contact_access}) AND ({linked})
        )''')
        priority_join, priority_args = badge_join(
            profile, 't.tenant_id', company_ref, [*contact_priority_args, *linked_args])
        company_join = ''
        company_params = []
        filter_clauses, filter_params = [], []
        if status:
            filter_clauses.append('t.status=%s')
            filter_params.append(status)
        if search:
            from tenant_crm_queries import search_predicate
            title, terms = search_predicate(search, ('t.text','m.display_name'))
            contact_scope, contact_args = scoped_sql(profile, 'customers', 'view', 'c')
            contact, contact_terms = search_predicate(search, ('c.display_name','c.phone'), ('c.phone',))
            deal_scope, deal_args = scoped_sql(profile, 'deals', 'view', 'd')
            company_scope, company_params = related_scope_sql(profile, 'companies', 'co')
            company_join = (' LEFT JOIN saas_crm_native_companies co ON co.tenant_id=d.tenant_id '
                            f'AND co.id=d.company_id AND co.archived_at IS NULL AND ({company_scope}) ')
            deal, deal_terms = search_predicate(search, ('d.title','co.name','co.phone'), ('co.phone',))
            filter_clauses.append(f"""({title} OR EXISTS (SELECT 1 FROM saas_crm_native_contacts c
                WHERE c.tenant_id=t.tenant_id AND (c.id=t.contact_id OR (c.id=d.contact_id AND d.archived_at IS NULL AND ({deal_scope}))) AND c.archived_at IS NULL
                AND ({contact_scope}) AND {contact}) OR (d.archived_at IS NULL AND ({deal_scope})
                AND {deal}))""")
            filter_params.extend([*terms,*deal_args,*contact_args,*contact_terms,*deal_args,*deal_terms])
        predicate = ' AND '.join(filter_clauses) or 'TRUE'
        filter_column = ''
        if include_filter_match:
            # Keep exact-row authorization in WHERE; a non-matching filter
            # must not turn an otherwise authorized detail into a 404.
            filter_column = f'COALESCE({predicate},FALSE) AS matches_filters,'
            args = [*filter_params, *company_params, *priority_args, *args]
        else:
            where += f' AND ({predicate})' if filter_clauses else ''
            args = [*company_params, *priority_args, *args, *filter_params]
        sales=('t.sales_handoff,t.sales_outcome,d.id IS NOT NULL AND d.archived_at IS NULL AS linked_deal_active'
            if task_id else 'NULL AS sales_handoff')
        sql = '''SELECT t.id,t.deal_id,d.title AS deal_title,t.contact_id,
          t.channel_id,t.conversation_id,t.text,t.due_at,t.responsible_id,m.display_name AS responsible_name,author.display_name AS created_by_name,
          t.status,t.completed_at,t.created_by,t.created_at,t.updated_at,d.pipeline_id,d.stage_id,
          priority.companies AS new_companies,t.priority,t.origin,t.creation_reason,t.resolution,t.company_id,t.operator_company_ref,
          '''+sales+''', '''+filter_column+'''
          t.tenant_id,t.access_responsible_id,owner.department_id AS access_responsible_department_id
          FROM saas_crm_native_tasks t
          LEFT JOIN saas_crm_native_deals d ON d.tenant_id=t.tenant_id AND d.id=t.deal_id
          LEFT JOIN saas_tenant_members m ON m.tenant_id=t.tenant_id AND m.telegram_id=t.responsible_id
          LEFT JOIN saas_tenant_members owner ON owner.tenant_id=t.tenant_id AND owner.telegram_id=t.access_responsible_id
          LEFT JOIN saas_tenant_members author ON author.tenant_id=t.tenant_id AND author.telegram_id=t.created_by
          '''+company_join+priority_join+' WHERE '+where
        order = ('t.created_at DESC,t.id DESC' if recent else
                 "(t.status='open') DESC,t.due_at ASC NULLS LAST,t.created_at DESC,t.id")
        if not task_id and not recent and not deal_filter:
            order = priority_order(profile, 'tasks', 'priority.companies') + order
    else:
        from tenant_crm_relation_identity import current_binding
        from tenant_kommo_local_state import enabled, join
        # Deal feed summaries and ordinary task reads have separate authority.
        scope = None if retained_deal_feed else TenantPolicy(profile).kommo_task_scope()
        where, args = task_filters(tenant_id=profile['tenant_id'], scope=scope)
        completed, local_join, local_columns = 'saas_crm_tasks.completed', '', ''
        binding = historical_binding or current_binding(cur, profile['tenant_id'], lock=False)
        if follow_current_deal and not binding and scope and scope['kind']=='kommo':
            from tenant_crm_queries import kommo_task_actor_filter
            from tenant_retained_task_pipeline_read import visible_ids
            legacy_where, legacy_args = kommo_task_actor_filter(scope)
            extra_ids = visible_ids(cur, TenantPolicy(profile), legacy_where, legacy_args,
                                    task_id=_positive(task_id) if task_id else None,
                                    deal_id=_positive(deal_filter) if deal_filter else None)
            if extra_ids:
                additional_read_ids = set(extra_ids)
                where, args = task_filters(tenant_id=profile['tenant_id'],scope=scope,verified_task_ids=extra_ids)
        if historical_binding:
            where += ''' AND EXISTS (SELECT 1 FROM saas_crm_board_provenance proof
              WHERE proof.tenant_id=saas_crm_tasks.tenant_id AND proof.resource='tasks'
                AND proof.external_id=saas_crm_tasks.kommo_task_id AND proof.account_id=%s AND proof.connection_generation=%s)'''
            args.extend([binding.account_id,binding.connection_generation])
        if binding and enabled(profile['tenant_id']):
            local_join, local_args = join('tasks', binding, 'saas_crm_tasks')
            args = [*local_args, *args]
            where = 'saas_crm_tasks.' + where
            completed = "(saas_crm_tasks.completed OR COALESCE(local_kommo.value->'completed' = 'true'::jsonb,FALSE))"
            local_columns = ", local_kommo.value->>'result_text' AS local_result_text, local_kommo.value->>'text' AS local_task_text"
        elif not binding and enabled(profile['tenant_id']):
            from tenant_kommo_task_offline import _ready
            from tenant_crm_relation_identity import kommo_connected
            if _ready(cur) and not kommo_connected(cur, profile['tenant_id']):
                # A verified detached completion must participate in filters
                # before limits/offsets, without trusting an ID-only join.
                from tenant_kommo_retained_task_completion import projection_join
                local_join = projection_join()
                completed = "(saas_crm_tasks.completed OR retained_completion.value IS NOT NULL)"
                local_columns = ", retained_completion.value->>'result_text' AS local_result_text"
        if task_id:
            where += ' AND kommo_task_id=%s'; args.append(_positive(task_id))
        if deal_filter or native_deal_filter:
            from tenant_task_deal_binding import feed_match
            if native_deal_filter:
                if not binding:
                    return []
                match,values=feed_match(cur,'kommo','native',_uuid(native_deal_filter),binding,'FALSE',[])
            elif binding:
                ident=_positive(deal_filter)
                match,values=feed_match(cur,'kommo','kommo',ident,binding,'saas_crm_tasks.kommo_lead_id=%s',[ident])
            else:
                match,values='saas_crm_tasks.kommo_lead_id=%s',[_positive(deal_filter)]
            where += f' AND ({match})'
            args.extend(values)
        if status:
            where += f' AND {completed}=%s'
            args.append(status == 'completed')
        if search:
            from tenant_crm_queries import search_predicate
            policy = TenantPolicy(profile)
            deals, deal_args = deal_filters(tenant_id=profile['tenant_id'], search=search,
                scope=None if policy.privileged else policy.kommo_pipeline_scope(),
                creator_id=policy.kommo_user_id())
            text_match, terms = search_predicate(search, ('text',))
            if type_ids:
                text_match = f"({text_match} OR raw->>'task_type_id'=ANY(%s))"
                terms.append(type_ids)
            from tenant_retained_client_search import tasks as linked_customer_tasks
            linked_ids = linked_customer_tasks(cur, profile, search)
            linked = " OR saas_crm_tasks.kommo_task_id=ANY(%s::bigint[])" if linked_ids else ""
            where += f""" AND ({text_match} OR EXISTS (SELECT 1 FROM saas_crm_deals
                WHERE kommo_lead_id=saas_crm_tasks.kommo_lead_id AND {deals}){linked})"""
            args.extend([*terms,*deal_args])
            if linked_ids:
                args.append(linked_ids)
        sql = f'''SELECT kommo_task_id,kommo_lead_id,text,due_at,responsible_id,
          {completed} AS completed,synced_at,raw{local_columns}
          FROM saas_crm_tasks {local_join} WHERE '''+where
        if recent:
            order = """
              CASE WHEN raw->>'created_at' ~ '^[0-9]{1,12}$'
                   THEN (raw->>'created_at')::bigint END DESC NULLS LAST,kommo_task_id DESC
            """
        else:
            order = 'completed,due_at ASC NULLS LAST,synced_at DESC,kommo_task_id'
        if company_priority_settings(profile)['enabled']:
            from tenant_kommo_company_priority import task_badges
            kommo_badges = task_badges(cur, profile, binding, task_id=_positive(task_id) if task_id else None)
            if kommo_badges and not recent and not deal_filter and not native_deal_filter and priority_order(profile, 'tasks'):
                order = '(kommo_task_id=ANY(%s::bigint[])) DESC,' + order
                args.append(list(map(int, kommo_badges)))
    sql += ' ORDER BY ' + order
    if limit is not None:
        sql += ' LIMIT %s'
        args.append(limit)
    if offset:
        sql += ' OFFSET %s'
        args.append(offset)
    cur.execute(sql, args)
    selected_rows = cur.fetchall()
    from tenant_kommo_board_provenance import revisions
    proof = revisions(cur,profile['tenant_id'],'tasks',[row['kommo_task_id'] for row in selected_rows],binding=binding,expected_raw={str(row['kommo_task_id']):row.get('raw') for row in selected_rows}) if source=='kommo' and binding else {}
    offline = {}
    if source == 'kommo' and (not binding or historical_binding):
        from tenant_kommo_task_offline import lookup
        ordinary = [row for row in selected_rows if row['kommo_task_id'] not in additional_read_ids]
        extra_read = [row for row in selected_rows if row['kommo_task_id'] in additional_read_ids]
        offline = lookup(cur, profile, ordinary, detail=bool(task_id or limit and not retained_deal_feed))
        if extra_read:
            offline.update(lookup(cur, profile, extra_read, detail=False))
    result = []
    companies=_task_company_names(cur,profile,source,selected_rows,proof,binding=binding)
    creator_names = _kommo_task_creator_names(cur, profile, selected_rows, proof) if source == 'kommo' else {}
    for row in selected_rows:
        row = dict(row)
        row['company_name']=companies.get(str(row.get('id') if source=='native' else row.get('kommo_task_id')),'')
        if source == 'kommo':
            row.update(id=str(row['kommo_task_id']), status='completed' if row['completed'] else 'open')
            if row.get('local_result_text'):
                row['completed_locally'] = True
            if not task_id:
                row.pop('local_result_text', None)
            row['kommo_task_id'] = str(row['kommo_task_id'])
            row['source_revision'] = proof.get(row['kommo_task_id'])
            if not row['source_revision'] and (historical_binding or native_deal_filter or (deal_filter and str(row.get('kommo_lead_id')) != str(deal_filter))):
                continue
            if deal_filter:
                row['feed_deal_id'] = str(deal_filter)
            local_text = row.pop('local_task_text', None)
            raw = row.get('raw') or {}
            if local_text is not None and row['source_revision']:
                row['text'] = local_text
            cached_text = row.get('text') or ''
            row['description'] = row['text'] if local_text is not None and row['source_revision'] else (
                raw.get('text') or raw.get('description') or (cached_text if cached_text != str(raw.get('complete_till_at') or '') else ''))
            row['created_by_name'] = creator_names.get(str(raw.get('created_by') or ''), '') if row['source_revision'] else ''
            from tenant_task_titles import task_title_fields
            from tenant_crm_sync_data import timestamp
            row['created_at'] = timestamp((row.get('raw') or {}).get('created_at'))
            task_title_fields(row)
            # Catalog labels are presentation only. Both readers use the same confirmed text.
            row['text']=str(row['description'] or '')[:4000]
            if info := offline.get(row['kommo_task_id']):
                from tenant_kommo_task_offline import project
                project(row, info)
                if (task_id and not binding and not historical_binding and not retained_deal_feed
                        and int(row['kommo_task_id']) not in additional_read_ids):
                    from tenant_kommo_retained_task_completion import project_completion
                    project_completion(cur, profile, row, info)
                    from tenant_kommo_task_offline_archive import archive_revision
                    revision = archive_revision(cur, profile, row, info)
                    if revision:
                        row['offline_archive_revision'] = revision
            row.pop('raw',None)
            row['kommo_lead_id'] = str(row['kommo_lead_id']) if row.get('kommo_lead_id') else None
        if source == 'native':
            row['capabilities'] = task_capabilities(TenantPolicy(profile), row, profile['telegram_id'])
        if source=='native':
            if row.get('new_companies') and priority_order(profile, 'tasks'):
                row['new_company_queue_priority'] = True
            if task_id:
                from tenant_native_task_context import visible_context, redact_context
                visible_context(cur,profile,row)
                from tenant_sales_outcome import project
                project(row)
                redact_context(row,detail=True)
            else:
                row.update(channel_id=None,conversation_id='')
            for key in ('origin','operator_company_ref','company_id'):row.pop(key,None)
        if source == 'kommo' and (ident := str(row['kommo_task_id'])) in kommo_badges:
            row['new_companies'] = kommo_badges[ident]
            if priority_order(profile, 'tasks'):
                row['new_company_queue_priority'] = True
        row['source'] = source
        result.append(public(row))
    _task_customers(cur, profile, source, result)
    from tenant_task_customer import project as project_customer
    project_customer(cur,profile,source,result,detail=bool(task_id),retained=offline,
                     raw_tasks={str(row['kommo_task_id']):row['raw'] for row in selected_rows} if offline else None)
    if task_id and result:
        from tenant_task_deal_binding import project as project_deal_binding
        view = result[0]
        project_deal_binding(cur,profile,view,binding=binding)
        if info := offline.get(view['id']):
            from tenant_kommo_task_unlink import project as project_contact_unlink
            project_contact_unlink(cur,profile,view,info,selected_rows[0].get("raw"))
    return result


def _kommo_task_creator_names(cur, profile, rows, proof):
    external_ids = {str((row.get('raw') or {}).get('created_by') or '') for row in rows
                    if str(row['kommo_task_id']) in proof}
    if not external_ids - {''}:
        return {}
    settings = TenantPolicy(profile).policies.get('members') or {}
    by_external = {}
    for member_id, config in settings.items():
        if not isinstance(config, dict):
            continue
        external = str(config.get('kommo_user_id') or '')
        if external in external_ids and external and str(member_id).isdigit():
            by_external.setdefault(external, []).append(int(member_id))
    unique = {external: ids[0] for external, ids in by_external.items() if len(ids) == 1}
    if not unique:
        return {}
    cur.execute("""SELECT telegram_id,display_name FROM saas_tenant_members
        WHERE tenant_id=%s::uuid AND telegram_id=ANY(%s::bigint[])""",
        (profile['tenant_id'], list(unique.values())))
    names = {row['telegram_id']: row['display_name'] for row in cur.fetchall()}
    return {external: names[member] for external, member in unique.items() if names.get(member)}


def _task_company_names(cur, profile, source, rows, proof, *, binding=None):
    if not rows:
        return {}
    tenant=profile['tenant_id']
    refs={}
    names={}
    if source=='native':
        ids=list({row['company_id'] for row in rows if row.get('company_id')})
        if ids:
            predicate,args=scoped_sql(profile,'companies','view','c')
            cur.execute(f'''SELECT c.id,c.name FROM saas_crm_native_companies c
              WHERE c.tenant_id=%s::uuid AND c.id=ANY(%s::uuid[]) AND c.archived_at IS NULL AND ({predicate})''',
              [tenant,ids,*args])
            local={str(company['id']):company['name'] for company in cur.fetchall()}
            names={str(row['id']):local[str(row['company_id'])] for row in rows if str(row.get('company_id')) in local}
        refs={str(row['id']):row['operator_company_ref'] for row in rows if row.get('operator_company_ref')}
        if not refs:
            return names
    elif not proof:
        return names
    from tenant_native_task_context import operator_company_scope,operator_company_projection
    scope=operator_company_scope(cur,tenant,profile)
    if not scope:
        return names
    if source=='kommo':
        from tenant_crm_relation_identity import current_binding
        if not binding or current_binding(cur,tenant,lock=False)!=binding:
            return names
        cur.execute("SELECT to_regclass('saas_operator_kommo_task_accounts') AS table_name")
        if not (cur.fetchone() or {}).get('table_name'):
            return names
        cur.execute('''SELECT kommo_task_id,company_ref FROM saas_operator_kommo_task_accounts
          WHERE tenant_id=%s::uuid AND account_id=%s AND connection_generation=%s AND kommo_task_id=ANY(%s::bigint[])''',
          [tenant,binding.account_id,binding.connection_generation,[int(key) for key in proof]])
        refs={str(row['kommo_task_id']):row['company_ref'] for row in cur.fetchall()}
        if current_binding(cur,tenant,lock=False)!=binding:
            return names
    for ident,ref in refs.items():
        company=operator_company_projection(ref,scope)
        if company:
            names[ident]=company['account']
    return names


def _task_customers(cur, profile, source, rows):
    """One bounded snapshot lookup; task visibility never grants contact/deal access.

    Marker/creator-owned Kommo tasks may reference deals outside the employee's
    pipelines. Keep those tasks visible but do not disclose that deal's client.
    Native customer fields use the exact same scope as the contact directory.
    """
    for row in rows:
        row['contact_name'] = ''
        row['phone'] = ''
        row['deal_readable'] = False
    if source == 'native':
        deal_ids = list({row['deal_id'] for row in rows if row.get('deal_id')})
        if deal_ids:
            predicate, args = scoped_sql(profile, 'deals', 'view', 'd')
            cur.execute(f"""SELECT d.id FROM saas_crm_native_deals d
              WHERE d.tenant_id=%s::uuid AND d.id=ANY(%s::uuid[])
              AND d.archived_at IS NULL AND ({predicate})""",
              [profile['tenant_id'], deal_ids, *args])
            readable = {str(item['id']) for item in cur.fetchall()}
            for row in rows:
                row['deal_readable'] = str(row.get('deal_id')) in readable
    key = 'contact_id' if source == 'native' else 'kommo_lead_id'
    ids = list({row[key] for row in rows if row.get(key)})
    if not ids:
        return
    if source == 'native':
        predicate, args = scoped_sql(profile, 'customers', 'view', 'c')
        cur.execute(f"""SELECT c.id,c.display_name AS contact_name,c.phone
          FROM saas_crm_native_contacts c WHERE c.tenant_id=%s::uuid
          AND c.id=ANY(%s::uuid[]) AND c.archived_at IS NULL AND ({predicate})""",
          [profile['tenant_id'], ids, *args])
    else:
        policy = TenantPolicy(profile)
        predicate, args = deal_filters(tenant_id=profile['tenant_id'],
            scope=None if policy.privileged else policy.kommo_pipeline_scope(),
            creator_id=policy.kommo_user_id())
        cur.execute("""SELECT kommo_lead_id AS id,contact_name,phone,name AS deal_title
          FROM saas_crm_deals WHERE """+predicate+' AND kommo_lead_id=ANY(%s::bigint[])',
          [*args, ids])
    customers = {str(item['id']): dict(item) for item in cur.fetchall()}
    for row in rows:
        customer = customers.get(str(row.get(key)))
        if customer:
            row['contact_name'] = customer.get('contact_name') or ''
            row['phone'] = customer.get('phone') or ''
            if source == 'native':
                row['contact_card_id'] = str(customer['id'])
                row['contact_card_phone'] = customer.get('phone') or ''
            if source == 'kommo':
                row['deal_readable'] = True
                row['deal_title'] = customer.get('deal_title') or ''


def _command(cur, profile, source, request_id):
    result = dict(request_id=request_id, source=source, state='not_confirmed', task_id=None,
                  task=None, cache_state='not_applicable')
    if source == 'native':
        tasks = _rows(cur, profile, source, request_id=request_id)
        if tasks:
            result.update(state='created', task_id=tasks[0]['id'], task=tasks[0], cache_state='available')
        return result
    cur.execute('''SELECT state FROM saas_task_commands
      WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid''',
      (profile['tenant_id'], profile['telegram_id'], request_id))
    row = cur.fetchone()
    if not row:
        return result
    state = row.get('state') or {}
    # Completion commands are a separate existing operation, not task creation.
    if not isinstance(state, dict) or state.get('completion_input'):
        return result
    step = state.get('step')
    if step == 'rejected':
        result['state'] = 'rejected'
    elif step == 'waiting_approval':
        result['state'] = 'approval_pending'
    elif step == 'done':
        saved = state.get('result') or {}
        try:
            task_id = _positive(saved.get('task_id'))
        except TaskFlowError:
            result['state'] = 'unknown'
            return result
        tasks = _rows(cur, profile, source, task_id=task_id)
        result.update(state='created', task_id=task_id, task=tasks[0] if tasks else None,
                      cache_state='available' if tasks else 'unavailable')
    else:
        result['state'] = 'unknown'
    return result


def read(profile, *, source=None, task_id=None, request_id=None, search=None, status=None, type_ids=(), offset=0, recent=False, deal_filter=None, include_filter_match=False):
    if status not in (None, "all", "open", "completed"):
        raise TaskFlowError("task_invalid_query")
    if source not in (None, 'native', 'kommo') or (task_id and request_id):
        raise TaskFlowError('task_invalid_query')
    if include_filter_match and (source!='native' or not task_id):
        raise TaskFlowError('task_invalid_query')
    if deal_filter is not None and (source is None or task_id or request_id):
        raise TaskFlowError('task_invalid_query')
    if request_id:
        request_id = _uuid(request_id)
    def operation(cur, current, _profiles):
        policy = TenantPolicy(current)
        sources = _sources(policy)
        selected = source or ('native' if sources[0]['view'] else 'kommo')
        if not next(item for item in sources if item['source'] == selected)['view']:
            raise TaskFlowError('task_forbidden', 403)
        scope = (policy.action_scope('tasks','view') or ('tenant' if policy.privileged else 'personal')) if selected == 'native' else (
            'tenant' if policy.kommo_task_scope()['kind'] == 'all' else policy.kommo_task_scope()['kind'])
        page_size = 10 if recent else (100 if selected == 'native' else 200)
        result = dict(source=selected, sources=sources, scope=scope, limit=page_size)
        if request_id:
            result['command'] = _command(cur, current, selected, request_id)
        elif task_id:
            rows = _rows(cur, current, selected, task_id=task_id, search=search, status=None if status=="all" else status, type_ids=type_ids, follow_current_deal=True, include_filter_match=include_filter_match)
            if not rows:
                raise TaskFlowError('task_not_found', 404)
            result['task'] = rows[0]
            if include_filter_match:
                result['matches_filters'] = result['task'].pop('matches_filters') is True
        else:
            limit = result['limit']
            rows = _rows(cur, current, selected, limit=limit + 1, search=search,
                         status=None if status == 'all' else status, type_ids=type_ids, offset=offset,
                         recent=recent, deal_filter=deal_filter, follow_current_deal=True)
            has_more = len(rows) > limit
            result.update(tasks=rows[:limit], shown=min(len(rows), limit), has_more=has_more,
                          next_offset=offset + limit if has_more else None, state='ready' if rows else 'empty')
        return result
    return _attempt(profile, operation)


def external_options(profile):
    def operation(cur, current, profiles):
        policy = TenantPolicy(current)
        if not policy.allows('tasks'):
            raise TaskFlowError('task_forbidden', 403)
        people = profiles.values() if policy.privileged else [current]
        executors = []
        for person in people:
            if not TenantPolicy(person).allows('tasks'):
                continue
            personal = TenantPolicy(person).kommo_pipeline_scope()
            names = {str(item['pipeline_id']): item.get('name') or ''
                     for item in current['workflow'].get('pipelines', [])}
            executors.append(dict(id=str(person['telegram_id']), name=person.get('display_name') or 'Employee',
                role=person['role'], pipelines=[{**item, 'name': names.get(str(item['pipeline_id']), '')}
                  for item in personal] if person['role'] in {'manager', 'owner', 'admin'} else []))
        if policy.legacy_crm_view_restricted():
            # Arbitrary deal selection is not assigned-task context. Keep task
            # executors/operations, but never expose unfiltered deal snapshots.
            return dict(executors=public(executors), deals=[])
        parts, args = [], [current['tenant_id']]
        for item in policy.kommo_pipeline_scope():
            part = 'pipeline_id=%s'; args.append(item['pipeline_id'])
            if item['status_ids']:
                part += ' AND status_id=ANY(%s::bigint[])'; args.append(item['status_ids'])
            parts.append('('+part+')')
        deal_scope = '('+(' OR '.join(parts) or 'FALSE')+')'
        kommo_user_id = policy.kommo_user_id()
        if kommo_user_id:
            deal_scope = '('+deal_scope+" OR raw->>'created_by_id'=%s OR raw->>'created_by'=%s)"
            args.extend([str(kommo_user_id), str(kommo_user_id)])
        cur.execute('''SELECT kommo_lead_id::text AS id,name,pipeline_id
          FROM saas_crm_deals WHERE tenant_id=%s::uuid AND deleted_at IS NULL AND '''+
          deal_scope+' ORDER BY synced_at DESC,kommo_lead_id LIMIT 200', args)
        return dict(executors=public(executors), deals=public(cur.fetchall()))
    return _attempt(profile, operation, everyone=True)
