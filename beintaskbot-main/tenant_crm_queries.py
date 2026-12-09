"""Pure PostgreSQL filters for tenant CRM snapshots; no DB or provider calls.

Values always remain separate from SQL. Explicit empty/unknown scopes deny
access; a missing scope preserves the existing trusted caller contract.
"""
import re
from uuid import UUID

from crm_stage_labels import stage_display_name


def public_crm_row(row: dict) -> dict:
    """Serialize a snapshot without modifying the original database row."""
    result = dict(row)
    for key, value in result.items():
        if isinstance(value, UUID):
            result[key] = str(value)
    if 'stage_name' in result:
        result['stage_name'] = stage_display_name(result.get('status_id'), result['stage_name'])
    for key in ('last_message_at', 'source_updated_at', 'synced_at', 'due_at', 'happened_at', 'created_at'):
        if result.get(key):
            result[key] = result[key].isoformat()
    if not isinstance(result.get('raw'), dict):
        result['raw'] = {}
    return result


def phone_search(query, phones):
    from tenant_phone_format import NOTATION, az_national_number
    if not phones or not NOTATION.fullmatch(query):
        return [], [], False
    digits = re.sub(r'[^0-9]', '', query)
    if not digits:
        return [], [], False
    national=az_national_number(query)
    if national:
        bound=['994'+national,'0'+national,national]
        op='='
    else:
        # Preserve formatted substring search for incomplete/other numbers.
        variants=[digits]
        if digits.startswith('0') and len(digits)>=3:
            variants.append('994'+digits[1:])
        elif digits.startswith('994') and len(digits)>3:
            variants.append('0'+digits[3:])
        bound=['%'+v+'%' for v in variants]
        op='LIKE'
    return ([f"regexp_replace({field}, '[^0-9]', '', 'g') {op} ANY(%s)" for field in phones],
            [bound for _ in phones],bool(national))


def search_predicate(search, fields, phones=()):
    """Field expressions are constants supplied by the caller, never user input."""
    query = str(search or '').strip()[:160]
    escaped = query.replace(chr(92), chr(92)*2).replace('%', chr(92)+'%').replace('_', chr(92)+'_')
    phone_terms,phone_values,exact=phone_search(query,phones)
    if exact:
        fields=tuple(field for field in fields if field not in phones)
    terms = [f"{field} ILIKE %s ESCAPE '{chr(92)}'" for field in fields]
    values = ['%' + escaped + '%'] * len(terms)
    terms.extend(phone_terms);values.extend(phone_values)
    return '(' + ' OR '.join(terms) + ')', values


def kommo_company_search(raw):
    # Search every linked company in the provider snapshot.
    return f"jsonb_path_query_array({raw}, '$._embedded.companies[*].name')"


def deal_filters(*, tenant_id: str, search: str = '', pipeline_ids: list[int] | None = None,
                 status_ids: list[int] | None = None, scope: list[dict] | None = None,
                 creator_id: int | None = None, linked_ids=()) -> tuple[str, list]:
    clauses = ['tenant_id = %s::uuid', 'deleted_at IS NULL']
    values: list = [tenant_id]
    if scope is not None:
        scope_clauses = []
        for rule in scope:
            clause = 'pipeline_id = %s'
            values.append(int(rule['pipeline_id']))
            if rule.get('status_ids'):
                clause += ' AND status_id = ANY(%s)'
                values.append([int(sid) for sid in rule['status_ids']])
            scope_clauses.append('(' + clause + ')')
        scope_sql = '(' + ' OR '.join(scope_clauses) + ')' if scope_clauses else 'FALSE'
        if creator_id:
            scope_sql = '(' + scope_sql + " OR raw->>'created_by_id'=%s OR raw->>'created_by'=%s)"
            values.extend([str(int(creator_id)), str(int(creator_id))])
        clauses.append(scope_sql)
    needle = str(search or '').strip()[:160]
    if needle:
        predicate, params = search_predicate(needle, ('name', 'contact_name', 'phone', 'stage_name'), ('phone',))
        company, company_params = search_predicate(needle, ('company.name',))
        linked = " OR kommo_lead_id=ANY(%s::bigint[])" if linked_ids else ""
        clauses.append(f"({predicate} OR EXISTS (SELECT 1 FROM jsonb_array_elements_text("
                       f"{kommo_company_search('raw')}) AS company(name) WHERE {company}){linked})")
        values.extend([*params, *company_params])
        if linked_ids:
            values.append(linked_ids)
    normalized_pipelines = [int(value) for value in (pipeline_ids or []) if str(value).isdigit()]
    normalized_statuses = [int(value) for value in (status_ids or []) if str(value).isdigit()]
    if normalized_pipelines:
        clauses.append('pipeline_id = ANY(%s)')
        values.append(normalized_pipelines)
    if normalized_statuses:
        clauses.append('status_id = ANY(%s)')
        values.append(normalized_statuses)
    return ' AND '.join(clauses), values


def kommo_task_actor_filter(scope, verified_task_ids=()):
    values = []
    branches = []
    if scope.get('marker'):
        branches.append('strpos(saas_crm_tasks.text, %s) > 0')
        values.append(str(scope['marker']))
    if scope.get('kommo_user_id'):
        branches.append("saas_crm_tasks.raw->>'created_by'=%s")
        values.append(str(int(scope['kommo_user_id'])))
    pipeline_clauses = []
    for item in scope.get('pipelines', []):
        clause = '(d.pipeline_id = %s'
        values.append(int(item['pipeline_id']))
        if item.get('status_ids'):
            clause += ' AND d.status_id = ANY(%s)'
            values.append(item['status_ids'])
        pipeline_clauses.append(clause + ')')
    deal_clauses = list(pipeline_clauses)
    if scope.get('kommo_user_id'):
        deal_clauses.append("d.raw->>'created_by_id'=%s")
        deal_clauses.append("d.raw->>'created_by'=%s")
        values.extend([str(int(scope['kommo_user_id'])), str(int(scope['kommo_user_id']))])
    if deal_clauses:
        branches.append('EXISTS (SELECT 1 FROM saas_crm_deals d WHERE d.tenant_id=saas_crm_tasks.tenant_id '
            'AND d.kommo_lead_id=saas_crm_tasks.kommo_lead_id AND ('+' OR '.join(deal_clauses)+'))')
    if verified_task_ids:
        branches.append('saas_crm_tasks.kommo_task_id=ANY(%s::bigint[])')
        values.append(list(verified_task_ids))
    return ('('+' OR '.join(branches)+')' if branches else 'FALSE'), values


def task_filters(*, tenant_id: str, responsible_id: int | None = None,
                 scope: dict | None = None, verified_task_ids=()) -> tuple[str, list]:
    from tenant_kommo_task_offline_archive import visible_sql

    clauses = ['tenant_id = %s::uuid']
    clauses.append(visible_sql())
    clauses.append('NOT EXISTS (SELECT 1 FROM saas_crm_deals deleted WHERE deleted.tenant_id=saas_crm_tasks.tenant_id '
                   'AND deleted.kommo_lead_id=saas_crm_tasks.kommo_lead_id AND deleted.deleted_at IS NOT NULL)')
    values: list = [tenant_id]
    if scope is not None:
        kind = scope.get('kind')
        if kind == 'pipelines':
            pipeline_clauses = []
            for item in scope.get('pipelines', []):
                pipeline_clauses.append('(d.pipeline_id = %s' + (' AND d.status_id = ANY(%s)' if item.get('status_ids') else '') + ')')
                values.append(int(item['pipeline_id']))
                if item.get('status_ids'):
                    values.append(item['status_ids'])
            clauses.append('EXISTS (SELECT 1 FROM saas_crm_deals d WHERE d.tenant_id = saas_crm_tasks.tenant_id '
                           'AND d.kommo_lead_id = saas_crm_tasks.kommo_lead_id AND ('
                           + (' OR '.join(pipeline_clauses) or 'FALSE') + '))')
        elif kind == 'marker' and scope.get('marker'):
            clauses.append('strpos(text, %s) > 0')
            values.append(str(scope['marker']))
        elif kind == 'kommo':
            predicate, parameters = kommo_task_actor_filter(scope, verified_task_ids)
            clauses.append(predicate)
            values.extend(parameters)
        elif kind != 'all':
            clauses.append('FALSE')
    if responsible_id is not None:
        clauses.append('responsible_id = %s')
        values.append(int(responsible_id))
    return ' AND '.join(clauses), values
