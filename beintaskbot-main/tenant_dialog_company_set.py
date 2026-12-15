"""Companies of an exact dialogue, verified phone or visible WhatsApp group.

The original bindings are evidence, not a replace-all snapshot. Explicit
membership changes override that evidence and leave a durable removal marker.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
import json
import uuid

import tenant_beinsystems_operator as operator
import tenant_dialog_company_binding as dialogue
from tenant_beinsystems_operator_access import dialogue_chooser_enabled
from tenant_ai_group_coordination import group_jid
from tenant_crm_native_access import CRMAccessError, current_access, locked_resource
from tenant_dialog_company_identity import (phone_subject, proven_phones, route_arrays,
                                            route_subject, routes_by_phone, same_phone_routes)
from tenant_linear_policy import TenantLinearError
from tenant_operator_access import access


_LINKS = 'saas_dialog_company_memberships'
_CHOICES = 'saas_dialog_company_choices'
_ACTIVE = 'saas_dialog_company_active'
_REVISION = 'saas_dialog_company_revision'
_OPERATOR_ID_NAMESPACE = uuid.UUID('0a64ab7e-fe0e-402f-84e0-76ea97dda797')


def migrate(cur):
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {_LINKS} (
      tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
      subject TEXT NOT NULL,
      company_id UUID NOT NULL,
      origin TEXT NOT NULL,
      account TEXT CHECK(length(account) BETWEEN 2 AND 120),
      generation TEXT,
      instance_id UUID,
      linked BOOLEAN NOT NULL,
      revision UUID NOT NULL,
      updated_by BIGINT NOT NULL,
      PRIMARY KEY(tenant_id,subject,company_id),
      CHECK((account IS NULL AND generation IS NULL AND instance_id IS NULL) OR
            (account IS NOT NULL AND generation IS NOT NULL AND instance_id IS NOT NULL))
    )""")
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {_CHOICES} (
      tenant_id UUID NOT NULL,
      actor_id BIGINT NOT NULL,
      route TEXT NOT NULL,
      company_id UUID NOT NULL,
      PRIMARY KEY(tenant_id,actor_id,route),
      FOREIGN KEY(tenant_id,actor_id) REFERENCES saas_tenant_members(tenant_id,telegram_id) ON DELETE CASCADE
    )""")
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {_ACTIVE} (
      tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
      subject TEXT NOT NULL,
      company_id UUID,
      selected_at TIMESTAMPTZ NOT NULL,
      PRIMARY KEY(tenant_id,subject)
    )""")
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {_REVISION} (
      tenant_id UUID PRIMARY KEY REFERENCES saas_tenants(id) ON DELETE CASCADE,
      revision UUID NOT NULL
    )""")
    cur.execute(f"""CREATE INDEX IF NOT EXISTS saas_dialog_company_choices_company_idx
      ON {_CHOICES}(tenant_id,company_id,route)""")
    cur.execute(f"""CREATE INDEX IF NOT EXISTS saas_dialog_company_choices_route_idx
      ON {_CHOICES}(tenant_id,route,company_id)""")
    cur.execute(f"""CREATE INDEX IF NOT EXISTS saas_dialog_company_removed_idx
      ON {_LINKS}(tenant_id,company_id,subject) WHERE NOT linked""")


def revision_for_viewer(cur, tenant, policy):
    if not dialogue.feature_for(policy.profile):
        return None
    if dialogue_chooser_enabled(tenant) and not policy.allows_action('operator_data', 'view'):
        return None
    cur.execute(f"SELECT revision::text FROM {_REVISION} WHERE tenant_id=%s::uuid", (tenant,))
    return (cur.fetchone() or {}).get('revision', '0')


def mark_changed(cur, tenant):
    # Send only a generic signal. The list and panel authorize their own reads.
    cur.execute(f"""INSERT INTO {_REVISION}(tenant_id,revision)
      VALUES(%s::uuid,%s::uuid) ON CONFLICT(tenant_id)
      DO UPDATE SET revision=EXCLUDED.revision""", (tenant, str(uuid.uuid4())))


def budget(cur):
    cur.execute("SET LOCAL lock_timeout='750ms'")
    cur.execute("SET LOCAL statement_timeout='4000ms'")


def _id(tenant, account, instance):
    # An exact, verified account in one connection instance is a single company.
    # A credential-generation change still fences Operator reads and writes.
    return str(uuid.uuid5(_OPERATOR_ID_NAMESPACE,
                         json.dumps([str(tenant), instance, account], separators=(',', ':'))))


def operator_company(tenant, account, generation, instance):
    return Company(_id(tenant, account, instance), account, account, generation, instance)


@dataclass(frozen=True)
class Company:
    id: str
    name: str
    account: str | None = None
    generation: str | None = None
    instance: str | None = None


@dataclass
class Membership:
    company: Company
    proofs: set[str] = field(default_factory=set)
    origins: set[str] = field(default_factory=set)

    @property
    def revision(self):
        return sha256(json.dumps(sorted(self.proofs)).encode()).hexdigest()


@dataclass
class CompanySet:
    subject: str
    origin: str
    routes: list
    companies: dict
    active: Membership | None
    legacy: dict
    active_from_source: bool = False


def _lock(cur, tenant, key, *, write=False):
    clause = 'pg_advisory_xact_lock' if write else 'pg_advisory_xact_lock_shared'
    cur.execute(f'SELECT {clause}(hashtextextended(%s,0))',
                (f'dialog-companies:{tenant}:{key}',))


def _subjects(cur, tenant, route, *, write=False):
    origin = route_subject(route)
    if route[0] == 'tiktok':
        _lock(cur, tenant, origin, write=write)
        return origin, origin, [route]
    phone = proven_phones(cur, tenant, [route]).get(route)
    subject = phone_subject(phone) if phone else origin
    _lock(cur, tenant, subject, write=write)
    if subject != origin:
        _lock(cur, tenant, origin, write=write)
    routes = same_phone_routes(cur, tenant, route, phone)
    if route not in routes or (not phone and proven_phones(cur, tenant, [route]).get(route)):
        raise operator.OperatorError('Подтверждённый номер изменился. Обновите диалог.', 409)
    return subject, origin, routes


def _group_subject(jid):
    return 'group:' + sha256(jid.encode('ascii')).hexdigest()


def _group_id(route):
    return group_jid(route[3]) if route[0] == 'connect' else None


def _visible_group_routes(cur, tenant, policy, jids, *, case_company_read=False):
    from tenant_dialog_access import sql_filter
    from tenant_dialog_lifecycle import visibility_sql
    from tenant_operator_dialog_removal import CONNECT_VISIBLE_SQL

    provider, channel, conversation = "'connect'", 'c.connect_channel_id::text', 'c.conversation_id'
    source_right = 'TRUE' if case_company_read else sql_filter(policy, provider, channel)
    owner = policy.profile.get('role') == 'owner'
    dialogue_right = ('TRUE' if case_company_read else
                      visibility_sql(cur, policy, provider, channel, conversation,
                                     owner_overview=owner, allow_closed_archive=owner))
    cur.execute(f"""SELECT {provider} AS provider,c.lead_id,{channel} AS channel_id,c.conversation_id
      FROM saas_connect_conversations c JOIN saas_connect_channels ch
        ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id
      WHERE c.tenant_id=%s::uuid AND c.conversation_id=ANY(%s::text[])
        AND ({source_right}) AND ({dialogue_right}) AND ({CONNECT_VISIBLE_SQL})
      ORDER BY c.connect_channel_id,c.lead_id""", (tenant, sorted(jids)))
    groups = defaultdict(list)
    for row in cur.fetchall():
        groups[row['conversation_id']].append(_row_route(row))
    return groups


def legacy_member_removed(cur, tenant, route, company_id):
    # An older surface can still have an exact row after a resync. Fence its
    # Operator reads and actions without joining the company set on chat load.
    cur.execute(f"""SELECT subject FROM {_LINKS}
      WHERE tenant_id=%s::uuid AND company_id=%s::uuid AND NOT linked""", (tenant, company_id))
    removed = {row['subject'] for row in cur.fetchall()}
    if route_subject(route) in removed:
        return True
    if any(key.startswith('phone:') for key in removed):
        phone = proven_phones(cur, tenant, [route]).get(route)
        return bool(phone and phone_subject(phone) in removed)
    return False


def _access(cur, profile, route, *, write=False, tiktok_verified=False, zernio_access=None):
    tenant, actor, policy = access(cur, profile, 'dialogs', 'view')
    if not dialogue.feature_for(policy.profile):
        raise operator.OperatorError('Компании диалога недоступны.', 404)
    chooser = dialogue_chooser_enabled(tenant)
    if chooser and not policy.allows_action('operator_data', 'view'):
        raise operator.OperatorError('Нет доступа к аккаунтам Operator.', 403)
    if route[0] == 'tiktok':
        from tenant_tiktok_source import source_access, source_for
        if callable(zernio_access):
            if zernio_access(cur, policy.profile, route, write=write) is not True:
                raise operator.OperatorError('Диалог TikTok недоступен.', 404)
        elif (not tiktok_verified or route[2] != source_for(tenant)
              or not source_access(policy.profile, 'update' if write else 'view')):
            raise operator.OperatorError('Диалог TikTok недоступен.', 404)
    else:
        dialogue._prove(cur, tenant, policy, route, owner_overview=not write)
    return tenant, actor, policy


def _can_edit(cur, tenant, actor, policy, route, *, write=False, zernio_access=None):
    if route[0] == 'tiktok':
        from tenant_tiktok_source import source_access
        is_editor = (zernio_access(cur,policy.profile,route,write=True) is True
                     if callable(zernio_access) else source_access(policy.profile,'update'))
        allowed = is_editor and (policy.allows_action('operator_data','view') if dialogue_chooser_enabled(tenant)
                                 else policy.allows_action('companies','update'))
    elif dialogue_chooser_enabled(tenant):
        allowed = dialogue._operator_choice_allowed(cur, tenant, policy, route, enforce=write)
    else:
        allowed = dialogue._manage(cur, tenant, actor, policy, route, write=write)
    if write and not allowed:
        raise operator.OperatorError('Нет доступа к привязкам этого диалога.', 403)
    return bool(allowed)


def _legacy_rows(cur, tenant, routes, chooser):
    selects = []
    if chooser:
        selects.append("""SELECT r.*,a.id::text AS original_id,a.account,a.generation,
                 a.instance_id::text AS instance_id,a.updated_at
          FROM routes r JOIN saas_operator_dialog_accounts a
            USING(provider,lead_id,channel_id,conversation_id)
          WHERE a.tenant_id=%s::uuid AND a.account IS NOT NULL""")
    for provider, table, match in (
        ('connect', dialogue.CONNECT, "b.channel_id=CASE WHEN r.provider='connect' THEN r.channel_id::uuid END"),
        ('kommo', dialogue.KOMMO, 'b.lead_id=r.lead_id AND b.channel_id=r.channel_id'),
    ):
        if any(r[0] == provider for r in routes) and dialogue._ready(cur, table):
            selects.append(f"""SELECT r.*,b.company_id::text,NULL,NULL,NULL,b.updated_at
              FROM routes r JOIN {table} b ON {match} AND b.conversation_id=r.conversation_id
              WHERE b.tenant_id=%s::uuid AND r.provider='{provider}'""")
    if not selects:
        return []
    cur.execute("""WITH routes(provider,lead_id,channel_id,conversation_id) AS (
      SELECT * FROM unnest(%s::text[],%s::bigint[],%s::text[],%s::text[])
    ), inherited(provider,lead_id,channel_id,conversation_id,original_id,account,generation,instance_id,updated_at)
      AS (""" + ' UNION ALL '.join(selects) + """)
      SELECT * FROM inherited ORDER BY updated_at, original_id""",
                (*route_arrays(routes), *([tenant] * len(selects))))
    return cur.fetchall()


def _names(cur, tenant, ids):
    if not ids:
        return {}
    cur.execute("""SELECT id::text,name FROM saas_crm_native_companies
      WHERE tenant_id=%s::uuid AND id=ANY(%s::uuid[]) AND archived_at IS NULL""", (tenant, sorted(ids)))
    return {r['id']: r['name'] for r in cur.fetchall()}


def _operator_catalogue(cur, tenant, ids, chooser):
    """Bridge legacy CRM bindings using the existing verified identity, never names."""
    if not ids or not chooser:
        return {}
    from tenant_dialog_company_public_link import linked_accounts
    # An ordinary snapshot must not wait for an integration write while
    # holding a membership lock. Operations separately fence credentials.
    cur.execute("""SELECT status,metadata FROM saas_tenant_integrations
      WHERE tenant_id=%s::uuid AND provider=%s""", (tenant, operator.PROVIDER))
    integration = cur.fetchone() or {}
    generation, instance = operator._link_connection_scope(integration)
    if not generation or integration.get('status') != 'connected':
        return {}
    return {ident: operator_company(tenant, account, generation, instance)
            for ident, account in linked_accounts(cur, tenant, ids, generation, instance).items()
            if 2 <= len(account) <= 120}


def _membership_changes(cur, tenant, keys):
    cur.execute(f"""SELECT subject,company_id::text,origin,account,generation,
        instance_id::text,linked,revision::text
      FROM {_LINKS} WHERE tenant_id=%s::uuid AND subject=ANY(%s::text[])""", (tenant, keys))
    return cur.fetchall()


def _company_catalogue(cur, tenant, chooser, old, changes):
    names = _names(cur, tenant, {r['original_id'] for r in old if not r['account']}
                   | {r['company_id'] for r in changes if not r['account']})
    return names, _operator_catalogue(cur, tenant, set(names), chooser)


def _row_route(row):
    return tuple(row[key] for key in ('provider', 'lead_id', 'channel_id', 'conversation_id'))


def _stored_choices(cur, tenant, keys):
    # Keep timestamped selections on exact routes when phone proof appears
    # later. The newest selection wins among the currently proven routes.
    cur.execute(f"""SELECT subject AS key,company_id::text,selected_at
      FROM {_ACTIVE} WHERE tenant_id=%s::uuid AND subject=ANY(%s::text[])
      UNION ALL
      SELECT DISTINCT route,company_id::text,NULL::timestamptz
      FROM {_CHOICES} WHERE tenant_id=%s::uuid AND route=ANY(%s::text[])""",
                (tenant, keys, tenant, keys))
    by_key = defaultdict(list)
    for row in cur.fetchall():
        by_key[row['key']].append(row)
    return by_key


def _save_choice(cur, tenant, subject, company_id):
    cur.execute(f"""INSERT INTO {_ACTIVE}(tenant_id,subject,company_id,selected_at)
      VALUES(%s::uuid,%s,%s::uuid,clock_timestamp()) ON CONFLICT(tenant_id,subject)
      DO UPDATE SET company_id=EXCLUDED.company_id,selected_at=EXCLUDED.selected_at""",
                (tenant, subject, company_id))


def _resolve_set(tenant, chooser, subject, origin, routes, route_keys, old, changes, names, mapped, saved):
    def describe(ident, row):
        if row['account']:
            if not chooser:
                return None
            return operator_company(tenant, row['account'], row['generation'], row['instance_id'])
        if ident in names:
            return mapped.get(ident) or Company(ident, names[ident])
        return None

    overlays = {key: {} for key in set(route_keys.values()) | {subject}}
    # Keep the old raw UUID as a tombstone key even when the native
    # identity obtains a newly verified Operator mapping later.
    for row in changes:
        company = describe(row['company_id'], row)
        key = company.id if company else row['company_id']
        existing = overlays[row['subject']].get(key)
        if not existing or row['company_id'] == key:
            overlays[row['subject']][key] = (row, company)

    members = {}
    direct = {'operator': set(), 'crm': set()}
    legacy = {}

    def include(company, proof, source):
        entry = members.setdefault(company.id, Membership(company))
        entry.company = company
        entry.proofs.add(proof)
        entry.origins.add(source)

    for row in old:
        source_route = _row_route(row)
        key = route_keys[source_route]
        company = describe(row['original_id'], row)
        if company is None:
            continue
        legacy.setdefault(company.id, []).append((source_route, row['original_id'], bool(row['account'])))
        if company.id in overlays[key] or row['original_id'] in overlays[key]:
            continue
        include(company, key + ':' + row['original_id'] + ':' + row['updated_at'].isoformat(), key)
        direct['operator' if row['account'] else 'crm'].add(company.id)

    for key in sorted(set(route_keys.values()) - {subject}):
        for row, company in overlays[key].values():
            if row['linked'] and company:
                include(company, row['revision'], row['origin'])

    for ident, (row, company) in overlays[subject].items():
        if not row['linked']:
            members.pop(ident, None)
        elif company:
            members[ident] = Membership(company, {row['revision']}, {row['origin']})

    if len(members) == 1:
        choice = next(iter(members))
    else:
        shared = [row for row in saved if row['selected_at'] is not None
                  and (not subject.startswith('group:') or row['company_id'] in members)]
        if shared:
            latest = max(shared, key=lambda row: (row['selected_at'], row['key'] == subject, row['key']))
            choice = latest['company_id']
        else:
            # The old per-employee table has no timestamps. Keep a choice
            # only if the remaining saved preferences agree.
            historical = {row['company_id'] for row in saved if row['company_id'] in members}
            choice = next(iter(historical)) if len(historical) == 1 else None
            if len(historical) > 1:
                return CompanySet(subject, origin, routes, members, None, legacy)
            if not historical and subject.startswith('phone:'):
                # A shared phone can have different bindings on different routes.
                # Only a saved selection should override the opened route.
                local = [entry for entry in members.values() if origin in entry.origins]
                if len(local) == 1:
                    return CompanySet(subject, origin, routes, members, local[0], legacy, active_from_source=True)
                return CompanySet(subject, origin, routes, members, None, legacy)
        if choice not in members:
            prior = (direct['operator'] & members.keys()) or (direct['crm'] & members.keys())
            if not prior and subject == origin:
                prior = {ident for ident, entry in members.items() if origin in entry.origins}
            choice = next(iter(prior)) if len(prior) == 1 else None
    return CompanySet(subject, origin, routes, members, members.get(choice), legacy)


def read_set(cur, tenant, route, *, write=False, policy=None):
    jid = _group_id(route)
    if jid:
        origin = route_subject(route)
        group = _group_subject(jid)
        _lock(cur, tenant, group, write=write)
        _lock(cur, tenant, origin, write=write)
        # Group reads combine source records. Writes remain attributable to
        # the exact source so a restricted reader never inherits a binding.
        subject, routes = origin, [route]
        if policy is not None:
            subject = group
            routes = sorted({route, *_visible_group_routes(cur, tenant, policy, {jid})[jid]})
    else:
        subject, origin, routes = _subjects(cur, tenant, route, write=write)
    route_keys = {item: route_subject(item) for item in routes}
    keys = sorted(set(route_keys.values()) | {subject})
    chooser = dialogue_chooser_enabled(tenant)
    old = _legacy_rows(cur, tenant, routes, chooser)
    changes = _membership_changes(cur, tenant, keys)
    names, mapped = _company_catalogue(cur, tenant, chooser, old, changes)
    if route[0] == 'tiktok' and not chooser and names and policy:
        from tenant_crm_native_access import scoped_sql
        where, args = scoped_sql(policy.profile, 'companies', 'view', 'c')
        cur.execute(f"""SELECT c.id::text FROM {dialogue.COMPANIES} c WHERE c.tenant_id=%s::uuid
            AND c.id=ANY(%s::uuid[]) AND ({where})""", (tenant, list(names), *args))
        names = {row['id']: names[row['id']] for row in cur.fetchall()}
    stored = _stored_choices(cur, tenant, keys)
    saved = [row for rows in stored.values() for row in rows]
    return _resolve_set(tenant, chooser, subject, origin, routes, route_keys, old, changes, names, mapped, saved)


def _visible_connect_company_routes(cur, tenant, policy, routes):
    from tenant_dialog_access import sql_filter
    from tenant_dialog_lifecycle import visibility_sql
    from tenant_operator_dialog_removal import CONNECT_VISIBLE_SQL

    connect = sorted(route[1:] for route in routes if route[0] == 'connect')
    if not connect:
        return set()
    leads, channels, peers = map(list, zip(*connect))
    provider, channel = "'connect'", "c.connect_channel_id::text"
    source_filter = sql_filter(policy, provider, channel)
    owner = policy.profile.get('role') == 'owner'
    dialog_filter = visibility_sql(cur, policy, provider, channel, 'c.conversation_id',
                                   owner_overview=owner, allow_closed_archive=owner)
    cur.execute(f"""SELECT 'connect' AS provider,c.lead_id,{channel} AS channel_id,c.conversation_id
      FROM unnest(%s::bigint[],%s::uuid[],%s::text[]) r(lead_id,channel_id,conversation_id)
      JOIN saas_connect_conversations c ON c.tenant_id=%s::uuid AND c.lead_id=r.lead_id
        AND c.connect_channel_id=r.channel_id AND c.conversation_id=r.conversation_id
      WHERE ({source_filter}) AND ({dialog_filter}) AND ({CONNECT_VISIBLE_SQL})""",
                (leads, channels, peers, tenant))
    return {_row_route(row) for row in cur.fetchall()}


def active_list_companies(cur, tenant, routes, *, chooser, policy=None):
    """Read only the active company of each already-authorized card route."""
    return {route: (current.active.company.id, current.active.company.name)
            for route, current in _listed_sets(cur, tenant, routes, chooser=chooser, policy=policy)
            if current.active}


def new_company_badges(cur, tenant, routes, *, policy, authorized_cases=False, catalogue_ids=False, status_only_fallback=False):
    """Use the same verified company memberships and visible sources as the panel."""
    from tenant_new_company_priority import settings

    config = settings(policy.profile)
    if not config['enabled'] or not routes:
        return {}
    chooser = dialogue_chooser_enabled(tenant)
    operator_allowed = not chooser or policy.allows_action('operator_data', 'view')
    status_only_fallback = status_only_fallback and not authorized_cases and not catalogue_ids
    if not operator_allowed and not status_only_fallback:
        return {}
    if str(policy.profile.get('tenant_id')) != str(tenant):
        return {}
    if authorized_cases:
        from tenant_beinsystems_operator_access import operator_api_allowed
        if (policy.action_scope('support', 'view') != 'all'
                or not operator_api_allowed(policy.profile)):
            return {}
    else:
        connect = {route for route in routes if route[0] == 'connect'}
        routes = (routes - connect) | _visible_connect_company_routes(cur, tenant, policy, connect)
    memberships = {route: {entry.company for entry in current.companies.values()}
                   for route, current in _listed_sets(
                       cur, tenant, routes, chooser=chooser, policy=policy,
                       restrict_sources=True, case_company_read=authorized_cases)}
    return _priority_for_memberships(
        cur, tenant, policy, memberships, config['days'], catalogue_ids=catalogue_ids,
        status_only_fallback=status_only_fallback, operator_allowed=operator_allowed,
    )


def classify_connect_company_routes(cur, tenant, routes, *, policy):
    """Filter projection: report only age for already-authorized WhatsApp routes."""
    from tenant_new_company_priority import settings

    if str(policy.profile.get('tenant_id')) != str(tenant):
        return {}
    routes = _visible_connect_company_routes(cur, tenant, policy,
        {route for route in routes if route[0] == 'connect'})
    memberships = {
        route: ({current.active.company} if current.active else
                {entry.company for entry in current.companies.values()})
        for route, current in _listed_sets(
            cur, tenant, routes, chooser=dialogue_chooser_enabled(tenant), policy=policy,
            restrict_sources=True)
    }
    return _priority_for_memberships(cur, tenant, policy, memberships,
        settings(policy.profile)['days'], classify_only=True)


def _priority_for_memberships(cur, tenant, policy, memberships, days, *, catalogue_ids=False,
                              status_only_fallback=False, operator_allowed=True, classify_only=False,
                              generic_providers=('connect',), current_operator=False):
    from tenant_new_company_priority import company_payload, window_sql
    from tenant_crm_native_access import related_scope_sql

    companies = set().union(*memberships.values())
    local = [company.id for company in companies if not company.account]
    external = sorted({(company.account, company.instance, company.generation)
                       for company in companies if company.account and company.instance and company.generation})
    if not local and not external:
        return {}
    accounts, instances, generations = map(list, zip(*external)) if external else ([], [], [])
    # Exempt only the display status from the company row scope, never identity.
    scope, args = related_scope_sql(policy.profile, 'companies', 'np')
    if not operator_allowed:
        scope, args = 'FALSE', []
    if classify_only:
        scope, args = 'TRUE', []
    visibility = f'({scope})' if status_only_fallback else 'TRUE'
    date_window = window_sql('np', days)
    valid_date = "np.work_started_on <= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date" if classify_only else date_window
    result_fields = (f"CASE WHEN {date_window} THEN 'new' ELSE 'old' END AS status" if classify_only else
                     f"{company_payload('np', days)} AS badge, {visibility} AS can_show_company")
    restriction = 'TRUE' if status_only_fallback else f'({scope})'
    connection_proof = ''
    if current_operator:
        from tenant_beinsystems_operator_access import PROVIDER
        connection_proof = f'''AND EXISTS (
          SELECT 1 FROM saas_tenant_integrations connection
          WHERE connection.tenant_id=m.tenant_id AND connection.provider='{PROVIDER}'
            AND connection.status='connected'
            AND connection.metadata->>'connection_instance_id'=r.instance::text
            AND connection.metadata->>'generation'=r.generation)'''
    cur.execute(f"""WITH exact_accounts AS (
      SELECT * FROM unnest(%s::text[],%s::uuid[],%s::text[]) r(account,instance,generation)
    ), company_ids AS (
      SELECT x.id, NULL::text AS account,NULL::text AS instance,NULL::text AS generation
      FROM unnest(%s::uuid[]) x(id)
      UNION ALL
      SELECT m.company_id,r.account,r.instance::text,r.generation
      FROM exact_accounts r JOIN saas_beinsystems_operator_company_imports m
        ON m.tenant_id=%s::uuid AND m.external_account=r.account
        AND m.last_seen_connection_instance_id=r.instance AND m.last_seen_generation=r.generation {connection_proof}
    )
    SELECT np.id::text,k.account,k.instance,k.generation,{result_fields}
    FROM company_ids k JOIN saas_crm_native_companies np ON np.id=k.id
    WHERE np.tenant_id=%s::uuid AND np.archived_at IS NULL AND {restriction}
      AND ({valid_date})""", (accounts, instances, generations, local, tenant,
        *(args if status_only_fallback else ()), tenant, *(args if not status_only_fallback else ())))
    def row_key(row):
        return (row['account'], row['instance'], row['generation']) if row['account'] else row['id']

    def company_key(company):
        return (company.account, company.instance, company.generation) if company.account else company.id

    data = cur.fetchall()
    if classify_only:
        statuses = {row_key(row): row['status'] for row in data}
        result = {}
        for route, linked in memberships.items():
            found = {statuses.get(company_key(company)) for company in linked}
            if 'new' in found:
                result[route] = 'new'
            elif 'old' in found:
                result[route] = 'old'
        return result
    by_key = {row_key(row): (row['badge'], row['can_show_company']) for row in data}
    result = {}
    for route, linked in memberships.items():
        badges = {}
        for company in linked:
            key = company_key(company)
            if value := by_key.get(key):
                badge, can_show_company = value
                if not can_show_company:
                    if route[0] not in generic_providers:
                        continue
                    current = badges.get('new-company-status')
                    if current is None or badge['expires_on'] > current['expires_on']:
                        badges['new-company-status'] = {
                            'id': 'new-company-status', 'name': '', 'expires_on': badge['expires_on'],
                        }
                else:
                    badges[badge['id']] = {**badge, 'id': badge['id'] if catalogue_ids else company.id, 'name': company.name}
        if badges:
            result[route] = sorted(badges.values(), key=lambda badge: (badge['name'].casefold(), badge['id']))
    return result


def list_company_badges(cur, tenant, routes, *, policy, authorized_cases=False):
    """Project labels for visible WhatsApp routes without granting directory access."""
    if authorized_cases:
        from tenant_beinsystems_operator_access import operator_api_allowed
        if (str(policy.profile.get('tenant_id')) != str(tenant)
                or policy.action_scope('support', 'view') != 'all'
                or not operator_api_allowed(policy.profile)):
            return {}
    chooser = dialogue_chooser_enabled(tenant)
    if chooser and not policy.allows_action('operator_data', 'view'):
        return {}
    # Case callers must supply routes from an already authorized ticket query.
    # This grants only the company label projection, never dialog or write access.
    if not authorized_cases:
        routes = _visible_connect_company_routes(cur, tenant, policy, routes)
    result = {}
    for route, current in _listed_sets(cur, tenant, routes, chooser=chooser, policy=policy,
                                       restrict_sources=True, case_company_read=authorized_cases):
        active = current.active.company.id if current.active else None
        companies = sorted((m.company for m in current.companies.values()),
                           key=lambda company: (company.id != active, company.name.casefold(), company.id))
        if companies:
            result[route] = [{'name': company.name, 'active': company.id == active} for company in companies]
    return result


def _listed_sets(cur, tenant, routes, *, chooser, policy, restrict_sources=False, case_company_read=False):
    if not routes:
        return
    phones = proven_phones(cur, tenant, sorted(routes))
    related = routes_by_phone(cur, tenant, phones)
    if restrict_sources and related:
        visible = (set().union(*related.values()) - routes if case_company_read else
                   _visible_connect_company_routes(cur, tenant, policy, set().union(*related.values()) - routes))
        for route, companions in related.items():
            related[route] = [item for item in companions if item in routes or item in visible]
    related.update({route: [route] for route in routes - phones.keys()})
    # A conflicting proof observed during lookup must not admit another route.
    related = {route: group for route, group in related.items() if route in group}
    if not related:
        return
    group_ids = {route: jid for route in related if (jid := _group_id(route))}
    if policy is not None and group_ids:
        groups = _visible_group_routes(cur, tenant, policy, set(group_ids.values()),
                                       case_company_read=case_company_read)
        for route, jid in group_ids.items():
            related[route] = sorted({route, *groups[jid]})
    route_keys = {route: route_subject(route) for route in set().union(*related.values())}
    subjects = {route: phone_subject(phones[route]) if route in phones else route_keys[route]
                for route in related}
    if policy is not None:
        subjects.update({route: _group_subject(jid) for route, jid in group_ids.items()})
    old = _legacy_rows(cur, tenant, sorted(route_keys), chooser)
    scope_keys = sorted(set(route_keys.values()) | set(subjects.values()))
    changes = _membership_changes(cur, tenant, scope_keys)
    names, mapped = _company_catalogue(cur, tenant, chooser, old, changes)
    choices = _stored_choices(cur, tenant, scope_keys)
    old_by_route, changes_by_subject = defaultdict(list), defaultdict(list)
    for row in old:
        old_by_route[_row_route(row)].append(row)
    for row in changes:
        changes_by_subject[row['subject']].append(row)

    for route, group in related.items():
        subject, origin = subjects[route], route_keys[route]
        keys = {item: route_keys[item] for item in group}
        origins = set(keys.values())
        set_keys = origins | {subject}
        # A removal still applies if the employee cannot see its originating source.
        changes = [row for key in set_keys for row in changes_by_subject[key]
                   if not restrict_sources or not row['linked'] or row['origin'] in origins]
        yield route, _resolve_set(tenant, chooser, subject, origin, group, keys,
            [row for item in group for row in old_by_route[item]], changes, names, mapped,
            [row for key in set_keys for row in choices[key]])


def _projection(cur, tenant, actor, policy, route, current, *, zernio_access=None):
    editable = _can_edit(cur, tenant, actor, policy, route, zernio_access=zernio_access)
    companies = [{'id': m.company.id, 'name': m.company.name, 'revision': m.revision}
                 for m in sorted(current.companies.values(),
                                 key=lambda m: (m.company.name.casefold(), m.company.id))]
    if _group_id(route):
        for entry in companies:
            entry['linked_on_source'] = current.origin in current.companies[entry['id']].origins
    active = current.active.company if current.active else None
    return {'companies': companies, 'active_company_id': active.id if active else None,
            'can_manage': editable, 'can_search_operator': editable and dialogue_chooser_enabled(tenant)}


def _save(cur, tenant, actor, current, company, *, linked, subjects=None):
    subject = current.origin if current.subject.startswith('group:') else current.subject
    if linked and not current.active_from_source and (current.active or not current.companies):
        active_id = current.active.company.id if current.active else company.id
        _save_choice(cur, tenant, subject, active_id)
    cur.execute(f"""INSERT INTO {_LINKS}
      (tenant_id,subject,company_id,origin,account,generation,instance_id,linked,revision,updated_by)
      SELECT %s::uuid,s,%s::uuid,%s,%s,%s,%s::uuid,%s,%s::uuid,%s FROM unnest(%s::text[]) AS s
      ON CONFLICT(tenant_id,subject,company_id) DO UPDATE SET
        origin=EXCLUDED.origin,account=EXCLUDED.account,generation=EXCLUDED.generation,
        instance_id=EXCLUDED.instance_id,linked=EXCLUDED.linked,
        revision=EXCLUDED.revision,updated_by=EXCLUDED.updated_by""",
                (tenant, company.id, current.origin, company.account, company.generation,
                   company.instance, linked, str(uuid.uuid4()), actor, subjects or [subject]))


def _remove(cur, tenant, actor, current, entry):
    company = entry.company
    by_kind = {'operator': [], 'connect': [], 'kommo': []}
    for route, ident, external in current.legacy.get(company.id, ()):
        by_kind['operator' if external else route[0]].append((*route, ident))
    # Clear the original exact labels in existing conversation views. The
    # tombstones also fence future reads of any older or resynchronized row.
    for kind, rows in by_kind.items():
        if not rows:
            continue
        routes, identifiers = zip(*[(row[:4], row[4]) for row in rows])
        table = {'operator': 'saas_operator_dialog_accounts',
                 'connect': dialogue.CONNECT, 'kommo': dialogue.KOMMO}[kind]
        match = {'operator': 'b.provider=r.provider AND b.lead_id=r.lead_id AND b.channel_id=r.channel_id AND b.id=r.id',
                 'connect': 'b.channel_id::text=r.channel_id AND b.company_id=r.id',
                 'kommo': 'b.lead_id=r.lead_id AND b.channel_id=r.channel_id AND b.company_id=r.id'}[kind]
        cur.execute(f"""DELETE FROM {table} b USING
          unnest(%s::text[],%s::bigint[],%s::text[],%s::text[],%s::uuid[])
          AS r(provider,lead_id,channel_id,conversation_id,id)
          WHERE b.tenant_id=%s::uuid AND {match} AND b.conversation_id=r.conversation_id""",
                    (*route_arrays(routes), list(identifiers), tenant))
    routes = sorted({route_subject(route) for route in current.routes})
    _save(cur, tenant, actor, current, company, linked=False, subjects=sorted(set(routes) | {current.subject}))
    old_ids = {ident for _, ident, external in current.legacy.get(company.id, ())
               if not external and ident != company.id}
    for ident in sorted(old_ids):
        _save(cur, tenant, actor, current, Company(ident, ''), linked=False,
              subjects=sorted(set(routes) | {current.subject}))
    cur.execute(f"""DELETE FROM {_CHOICES} WHERE tenant_id=%s::uuid
      AND route=ANY(%s::text[]) AND company_id=%s::uuid""", (tenant, routes, company.id))
    if current.active and not current.active_from_source and current.active.company.id == company.id:
        _save_choice(cur, tenant, current.subject, None)


def add_verified_account(cur, tenant, actor, policy, route, account, credentials):
    current = read_set(cur, tenant, route, write=True, policy=policy)
    company = operator_company(tenant, account, credentials['generation'], credentials['connection_instance_id'])
    previous = current.companies.get(company.id)
    if previous and previous.company == company:
        return False
    _save(cur, tenant, actor, current, company, linked=True)
    return True


def snapshot(cur, tenant, actor, policy, route, *, write=False, zernio_access=None):
    current = read_set(cur, tenant, route, write=write, policy=policy)
    return _projection(cur, tenant, actor, policy, route, current, zernio_access=zernio_access)


def case_read_set(cur, profile, route, case_id):
    """Read company bindings only for an exact case with explicit broad access."""
    from tenant_support_access import require
    from tenant_beinsystems_operator_access import operator_api_allowed
    tenant, actor, policy = require(cur, profile, case_id)
    if (policy.action_scope('support', 'view') != 'all'
            or not operator_api_allowed(policy.profile)
            or not dialogue_chooser_enabled(tenant) or route[0] != 'connect'):
        raise operator.OperatorError('Нет доступа к данным компании обращения.', 403)
    cur.execute('''SELECT 1 FROM saas_support_tickets t JOIN saas_connect_conversations c
      ON c.tenant_id=t.tenant_id AND c.connect_channel_id=t.channel_id
         AND c.conversation_id=t.conversation_id
      WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.deleted_at IS NULL
        AND c.lead_id=%s AND c.connect_channel_id::text=%s AND c.conversation_id=%s''',
                (tenant, case_id, route[1], route[2], route[3]))
    if not cur.fetchone():
        raise operator.OperatorError('Обращение или источник изменились.', 404)
    result = dict(_listed_sets(cur, tenant, {route}, chooser=True, policy=policy,
                               restrict_sources=True, case_company_read=True))
    if route not in result:
        raise operator.OperatorError('Компания обращения недоступна.', 404)
    return tenant, actor, policy, result[route]


def case_endpoint(profile, *, provider, lead_id, channel_id, conversation_id, case_id):
    route = dialogue._key(provider, lead_id, channel_id, conversation_id)
    try:
        with dialogue._connect() as conn, conn.cursor() as cur:
            budget(cur)
            _, _, _, current = case_read_set(cur, profile, route, case_id)
            companies = [{'id': m.company.id, 'name': m.company.name, 'revision': m.revision}
                         for m in sorted(current.companies.values(), key=lambda m: m.company.name.casefold())]
            return {'company_set': {'companies': companies,
                    'active_company_id': current.active.company.id if current.active else None,
                    'can_manage': False, 'can_search_operator': False, 'case_read_only': True}}
    except (TenantLinearError, CRMAccessError) as error:
        raise operator.OperatorError(str(error), error.status) from error


def endpoint(profile, *, provider, lead_id, channel_id, conversation_id, action='list',
             company_id=None, revision=None, search=None, tiktok_verified=False, zernio_access=None):
    route = dialogue._key(provider, lead_id, channel_id, conversation_id)
    writing = action in {'remove_company', 'add_crm_company', 'select_company'}
    requires_editor = writing or action == 'search_companies'
    try:
        with dialogue._connect() as conn, conn.cursor() as cur:
            budget(cur)
            tenant, actor, policy = _access(cur, profile, route, write=requires_editor, tiktok_verified=tiktok_verified,zernio_access=zernio_access)
            if requires_editor:
                _can_edit(cur, tenant, actor, policy, route, write=True,zernio_access=zernio_access)
            if action == 'search_companies':
                if provider == 'tiktok':
                    from tenant_crm_native_access import scoped_sql
                    if not isinstance(search, str) or not 2 <= len(search.strip()) <= 120:
                        raise operator.OperatorError('Некорректный поиск компании.', 400)
                    view = current_access(cur, tenant, actor, 'companies', 'view')
                    where, args = scoped_sql(view, 'companies', 'view', 'c')
                    cur.execute(f"""SELECT c.id::text AS id,c.name
                        FROM {dialogue.COMPANIES} c WHERE c.tenant_id=%s::uuid AND c.archived_at IS NULL
                        AND ({where}) AND strpos(lower(c.name),lower(%s))>0 ORDER BY c.name,c.id LIMIT 20""",
                                (tenant, *args, search.strip()))
                    return {'companies': cur.fetchall()}
                return {'companies': dialogue._company_choices(cur, tenant, search)}
            if action == 'list':
                return {'company_set': snapshot(cur, tenant, actor, policy, route,zernio_access=zernio_access)}
            current = read_set(cur, tenant, route, write=writing, policy=policy)
            if action != 'list':
                ident = dialogue.normalize_company_id(company_id)
                selected = current.companies.get(ident)
                if action == 'add_crm_company':
                    if not ident or dialogue_chooser_enabled(tenant):
                        raise operator.OperatorError('Выберите аккаунт Operator в поиске диалога.')
                    view = current_access(cur, tenant, actor, 'companies', 'view')
                    company = locked_resource(cur, view, 'companies', 'view', dialogue.COMPANIES, tenant, ident)
                    if not company:
                        raise operator.OperatorError('Компания недоступна для привязки.', 403)
                    if not selected:
                        _save(cur, tenant, actor, current, Company(ident, company['name']), linked=True)
                elif not selected:
                    raise operator.OperatorError('Компания диалога изменилась. Обновите список.', 409)
                elif action == 'remove_company':
                    if selected.revision != revision:
                        raise operator.OperatorError('Компания диалога изменилась. Обновите список.', 409)
                    if _group_id(route):
                        local = read_set(cur, tenant, route, write=True)
                        selected = local.companies.get(ident)
                        if not selected:
                            raise operator.OperatorError('Отвязать компанию можно только через её источник.', 403)
                        current = local
                    if not selected.company.account:
                        view = current_access(cur, tenant, actor, 'companies', 'view')
                        if not locked_resource(cur, view, 'companies', 'view', dialogue.COMPANIES, tenant, ident):
                            raise operator.OperatorError('Компания недоступна для отвязки.', 403)
                    _remove(cur, tenant, actor, current, selected)
                elif action == 'select_company':
                    subject = current.origin if _group_id(route) else current.subject
                    _save_choice(cur, tenant, subject, ident)
            result = {'company_set': snapshot(cur, tenant, actor, policy, route, write=writing,zernio_access=zernio_access)}
            if writing:
                mark_changed(cur, tenant)
            return result
    except (TenantLinearError, CRMAccessError) as error:
        raise operator.OperatorError(str(error), error.status) from error


def active_operator_scope(cur, tenant, actor, policy, route, expected, integration, *, for_write=False):
    from tenant_beinsystems_operator_access import operator_api_allowed
    from tenant_dialog_company_public_link import _linked_account
    current = read_set(cur, tenant, route, policy=policy)
    active = current.active
    if not active or active.company.id != expected:
        raise operator.OperatorError('Активная компания изменилась. Обновите панель.', 409)
    local_binding = not _group_id(route) or current.origin in active.origins
    if for_write and not local_binding:
        raise operator.OperatorError('Это действие доступно через источник привязки компании.', 403)
    company = active.company
    generation, instance = operator._link_connection_scope(integration)
    if not generation or not instance or integration.get('status') != 'connected':
        return 'not_connected'
    if company.account:
        account = company.account if (company.generation, company.instance) == (generation, instance) else None
    else:
        if not operator_api_allowed(policy.profile):
            try:
                view = current_access(cur, tenant, actor, 'companies', 'view')
                allowed = locked_resource(cur, view, 'companies', 'view', dialogue.COMPANIES, tenant, expected)
            except CRMAccessError as error:
                raise operator.OperatorError('Компания недоступна.', error.status) from error
            if not allowed:
                raise operator.OperatorError('Компания недоступна.', 403)
        account = _linked_account(cur, tenant, expected, generation, instance)
    return (tenant, account, generation, instance, current.subject, active.revision, local_binding) if account else 'not_linked'
