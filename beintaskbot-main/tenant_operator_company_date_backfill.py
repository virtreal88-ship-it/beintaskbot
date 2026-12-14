"""One-time, date-only backfill from the active Operator account catalogue."""
from collections import Counter, defaultdict
import hashlib
import json

import tenant_beinsystems_operator as operator
from tenant_new_company_priority import operator_start_date


def account_dates(response):
    if (not isinstance(response, dict) or response.get('status') != 'success'
            or not isinstance(response.get('data'), list)
            or len(response['data']) > operator.ACCOUNTS_REQUEST_LIMIT):
        raise operator.OperatorError('Operator не вернул корректный список аккаунтов.', 409)
    rows = defaultdict(list)
    for entry in response['data']:
        account = entry.get('account') if isinstance(entry, dict) else None
        if (not isinstance(account, str) or not account or account != account.strip()
                or len(account) > 240 or any(ord(char) < 32 or ord(char) == 127 for char in account)):
            raise operator.OperatorError('Operator вернул некорректный идентификатор аккаунта.', 409)
        rows[account.casefold()].append((account, operator_start_date(entry)))
    return rows


def load_targets(cur, tenant, credentials):
    # The preview can run before the additive date migration is deployed.
    # Only active, exact canonical links from the current binding qualify.
    cur.execute("""WITH active_links AS MATERIALIZED (
        SELECT local_entity_id AS company_id,external_id AS account,connection_instance_id,connection_generation
        FROM saas_beinsystems_operator_links WHERE tenant_id=%s::uuid AND revoked_at IS NULL
          AND local_entity_type='company' AND external_entity_type='account' AND external_scope_id=''
      ), identities AS MATERIALIZED (
        SELECT company_id,account FROM active_links
        UNION
        SELECT company_id,external_account FROM saas_beinsystems_operator_company_imports
          WHERE tenant_id=%s::uuid
      )
      SELECT c.id::text AS company_id,l.account,
        to_jsonb(c)->>'work_started_on' AS work_started_on,
        COALESCE((to_jsonb(c)->>'work_started_on_set')::boolean,FALSE) AS work_started_on_set,
        EXISTS (SELECT 1 FROM identities i
          WHERE (lower(i.account)=lower(l.account) AND (i.account<>l.account OR i.company_id<>l.company_id))
            OR (i.company_id=l.company_id AND i.account<>l.account)) AS conflicting
      FROM active_links l
      JOIN saas_crm_native_companies c ON c.id=l.company_id AND c.tenant_id=%s::uuid
      WHERE l.connection_instance_id=%s::uuid AND l.connection_generation=%s AND c.archived_at IS NULL
      ORDER BY c.id,l.account""",
      (tenant, tenant, tenant, credentials['connection_instance_id'], credentials['generation']))
    return cur.fetchall()


def preview(cur, tenant, credentials, response):
    found = account_dates(response)
    by_company = defaultdict(list)
    for row in load_targets(cur, tenant, credentials):
        by_company[row['company_id']].append(row)

    counts = Counter(eligible=0, already_set=0, already_cleared=0, no_reliable_date=0,
                     not_in_list=0, invalid_date=0, ambiguous=0)
    updates = []
    for ident, entries in by_company.items():
        first = entries[0]
        if first['work_started_on']:
            counts['already_set'] += 1
            continue
        if first['work_started_on_set']:
            counts['already_cleared'] += 1
            continue
        account = first['account']
        candidates = found.get(account.casefold(), [])
        if len(entries) != 1 or first['conflicting'] or len(candidates) > 1:
            reason = 'ambiguous'
        elif not candidates or candidates[0][0] != account:
            reason = 'not_in_list'
        elif candidates[0][1] is None:
            reason = 'invalid_date'
        else:
            counts['eligible'] += 1
            updates.append((ident, account, candidates[0][1].isoformat()))
            continue
        counts['no_reliable_date'] += 1
        counts[reason] += 1

    fingerprint = hashlib.sha256(json.dumps(
        [str(tenant), credentials['connection_instance_id'], credentials['generation'], sorted(updates)],
        separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()
    return {'confirmed_companies': len(by_company), 'operator_accounts': len(response['data']),
            **counts, 'preview_id': fingerprint}, updates


def apply(cur, tenant, credentials, response, expected_preview):
    summary, choices = preview(cur, tenant, credentials, response)
    if summary['preview_id'] != expected_preview:
        raise operator.OperatorError('План заполнения изменился. Проверьте новый предпросмотр.', 409)
    if not choices:
        return {**summary, 'written': 0}
    ids, accounts, dates = map(list, zip(*choices))
    cur.execute("""UPDATE saas_crm_native_companies c
       SET work_started_on=seed.start_date,work_started_on_set=TRUE
       FROM unnest(%s::uuid[],%s::text[],%s::date[]) AS seed(id,account,start_date)
       WHERE c.tenant_id=%s::uuid AND c.id=seed.id AND c.archived_at IS NULL
         AND c.work_started_on IS NULL AND NOT c.work_started_on_set
         AND EXISTS (SELECT 1 FROM saas_beinsystems_operator_links l
           WHERE l.tenant_id=c.tenant_id AND l.local_entity_id=c.id AND l.local_entity_type='company'
             AND l.external_entity_type='account' AND l.external_scope_id='' AND l.external_id=seed.account
             AND l.connection_instance_id=%s::uuid AND l.connection_generation=%s AND l.revoked_at IS NULL)
       RETURNING c.id""",
      (ids, accounts, dates, tenant, credentials['connection_instance_id'], credentials['generation']))
    return {**summary, 'written': len(cur.fetchall())}


def run(tenant, actor, *, expected_preview=None):
    from tenant_beinsystems_operator_company_import import _lock_and_check_selected_source, _same_credentials
    from tenant_operator_company_name_guard import lock_name_writes
    from tenant_scoped_access_store import read_access_profile

    tenant = operator._tenant({'tenant_id': tenant, 'telegram_id': actor})

    def owner(cur, *, lock=False):
        profile = read_access_profile(cur, tenant, actor, lock=lock) or {}
        if profile.get('tenant_status') != 'active' or profile.get('role') != 'owner':
            raise operator.OperatorError('Заполнение дат доступно владельцу организации.', 403)

    with operator._connect() as conn, conn.cursor() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        owner(cur)
    credentials = operator._credentials(tenant, ensure_schema=False)
    response = operator._request_operator('accounts',
        {'search': '', 'limit': operator.ACCOUNTS_REQUEST_LIMIT}, first_batch_accounts=True,
        token=credentials['token'], base_url=credentials['base_url'])
    fresh = operator._credentials(tenant, ensure_schema=False)
    if not _same_credentials(credentials, fresh):
        raise operator.OperatorError('Подключение Operator изменилось. Повторите предпросмотр.', 409)
    with operator._connect() as conn, conn.cursor() as cur:
        if expected_preview is None:
            cur.execute('SET TRANSACTION READ ONLY')
        cur.execute("SET LOCAL lock_timeout='3s'")
        cur.execute("SET LOCAL statement_timeout='20s'")
        if expected_preview is None:
            owner(cur)
            return preview(cur, tenant, fresh, response)[0]
        lock_name_writes(cur, tenant, wait=True)
        operator._lock_accounts_capability_scope(cur, tenant)
        _lock_and_check_selected_source(cur, tenant, actor, 'active', fresh)
        owner(cur, lock=True)
        return apply(cur, tenant, fresh, response, expected_preview)
