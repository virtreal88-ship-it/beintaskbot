"""Choose a verified Operator account for one exact BeinSystems dialogue."""
import hashlib
import uuid

import tenant_beinsystems_operator as operator
import tenant_beinsystems_operator_company_import as imports
import tenant_dialog_company_binding as dialogue
from tenant_beinsystems_operator_access import dialogue_chooser_enabled
import tenant_dialog_operator_account as accounts
from tenant_linear_policy import TenantLinearError
from tenant_operator_access import access
from tenant_operator_company_name_guard import lock_name_writes, require_unreserved_account_pair
from tenant_crm_native_access import CRMAccessError


_LIMIT = 5


def _term(value, *, exact=False):
    if not isinstance(value,str) or any(ord(ch)<32 or ord(ch)==127 for ch in value):
        raise operator.OperatorError('Некорректный запрос Operator.')
    term=value.strip()
    if not 2<=len(term)<=120 or (exact and term!=value):
        raise operator.OperatorError('Укажите от 2 до 120 символов аккаунта Operator.')
    return term


def _enumerate(response, limit):
    if (not isinstance(response,dict) or set(response)!={'status','data'} or response['status']!='success'
            or not isinstance(response['data'],list) or len(response['data'])>limit):
        raise operator.OperatorError('Operator не вернул подтверждённый список аккаунтов.',502)
    accounts=[]
    for item in response['data']:
        value=item.get('account') if isinstance(item,dict) else None
        if (not isinstance(value,str) or not value or value.strip()!=value or len(value)>240
                or any(ord(ch)<32 or ord(ch)==127 for ch in value)):
            raise operator.OperatorError('Operator вернул некорректный идентификатор аккаунта.',502)
        if 2<=len(value)<=120 and value not in accounts:
            accounts.append(value)
    return accounts


def _authorized(cur,profile,route):
    tenant,actor,policy=access(cur,profile,'dialogs','view')
    if not dialogue_chooser_enabled(tenant):
        raise operator.OperatorError('Выбор аккаунта Operator пока недоступен.',404)
    if policy.profile.get('tenant_status')!='active' or not policy.allows_action('operator_data','view'):
        raise operator.OperatorError('Нет доступа к аккаунтам Operator.',403)
    access(cur,profile,'dialogs','update')
    if not dialogue._operator_choice_allowed(cur,tenant,policy,route,enforce=True):
        raise operator.OperatorError('Нет доступа к выбору аккаунта в этом диалоге.',403)
    dialogue._prove(cur,tenant,policy,route)
    if not accounts.ready(cur):
        raise operator.OperatorError('Привязка компании для этого источника недоступна.',503)
    return tenant,actor,policy


def _read_live(profile, route, term, *, choice, selection_search=None, authorize=None):
    # Do not disclose provider data or spend upstream calls for a forged route.
    with dialogue._connect() as conn:
        with conn.cursor() as cur:
            expected_tenant, expected_actor, policy = (authorize or _authorized)(cur,profile,route)
    owner = policy.profile.get('role') == 'owner'
    if owner:
        tenant,actor,source,credentials=imports._selected_source_credentials(profile)
    else:
        tenant,actor,source=expected_tenant,expected_actor,'active'
        credentials=operator._credentials(tenant)
    if ((tenant,actor)!=(expected_tenant,expected_actor)
            or source not in {'active','accounts_only'}
            or (source=='active' and credentials.get('status')!='connected')):
        raise operator.OperatorError('Сначала подтвердите действующий доступ к аккаунтам Operator.',409)
    if owner:
        imports._verify_selected_identity(profile,tenant,actor,source,credentials)
    operator._record_operator_read(profile,'accounts',{'account':term} if choice else {})
    if owner:
        imports._selected_source_fence(profile,tenant,actor,source,credentials)
    # The search can rank similar accounts first. Re-run the bounded search
    # that exposed the choice and require the unchanged account ID in it.
    query = selection_search if choice and selection_search is not None else term
    try:
        response=operator._request_operator('accounts',{'search':query,'limit':_LIMIT},
            token=credentials['token'],base_url=credentials['base_url'])
    except operator.OperatorError as error:
        if error.upstream_http_status in (401,403):
            raise operator.OperatorError('Operator не разрешил поиск аккаунтов.',424) from None
        raise
    accounts=_enumerate(response,_LIMIT)
    if choice and term not in accounts:
        raise operator.OperatorError('Operator не подтвердил точное совпадение выбранного аккаунта.',409)
    if choice:
        from tenant_new_company_priority import operator_start_date
        exact = [item for item in response['data'] if item['account'] == term]
        if len(exact) != 1:
            raise operator.OperatorError('Operator вернул неоднозначный аккаунт. Нужна ручная проверка.',409)
        if source == 'active':
            credentials = {**credentials, 'company_start_date': operator_start_date(exact[0])}
    return tenant,actor,source,credentials,accounts


def _fenced_local(cur,profile,route,tenant,actor,source,credentials, *, authorize=None):
    # Same source/row ordering as the authorized single-account import. The
    # dialogue, credential, and identity are not trusted from the earlier read.
    operator._lock_accounts_capability_scope(cur,tenant)
    if source=='accounts_only':
        imports._owner(profile,operator._current_profile(cur,tenant,actor))
    imports._lock_and_check_selected_source(cur,tenant,actor,source,credentials)
    if source=='active':
        row=operator._operator_row(cur,tenant,lock=True)
        if not row or row.get('status')!='connected':
            raise operator.OperatorError('Доступ к аккаунтам Operator изменился. Повторите поиск.',409)
    checked_tenant,checked_actor,policy=(authorize or _authorized)(cur,profile,route)
    if (checked_tenant,checked_actor)!=(tenant,actor):
        raise operator.OperatorError('Контекст сотрудника изменился. Обновите страницу.',409)
    return policy


def _assert_fresh(cur,tenant,actor,source,credentials):
    if source=='accounts_only':
        cur.execute("""SELECT 1 FROM saas_beinsystems_operator_accounts_capabilities
          WHERE tenant_id=%s::uuid AND owner_telegram_id=%s AND expires_at>clock_timestamp()""",(tenant,actor))
        if not cur.fetchone():
            raise operator.OperatorError('Доступ к аккаунтам Operator истёк. Подтвердите его заново.',409)


def _ensure_catalogue_company(cur, tenant, actor, account, credentials, *, confirm_link):
    """Resolve the verified account under the shared company-identity lock."""
    mappings, reserved = imports._first_batch_prior_identity(cur, tenant, [account])
    confirmed = set(imports._catalogue_links(cur, tenant, [account], credentials).get(account, ()))
    known = confirmed | ({mappings[account]} if account in mappings else set())
    if set(reserved.get(account, ())) - known or len(known) > 1:
        return 'manual_review'
    company_id = next(iter(known), None)
    if company_id:
        cur.execute("""SELECT id FROM saas_crm_native_companies
          WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL FOR UPDATE""",
          (tenant, company_id))
        if not cur.fetchone():
            return 'manual_review'
        try:
            require_unreserved_account_pair(cur, tenant, account, company_id)
        except CRMAccessError:
            return 'manual_review'
        result = 'reuse' if account in mappings else 'bind'
    else:
        cur.execute("""SELECT id FROM saas_crm_native_companies
          WHERE tenant_id=%s::uuid AND lower(name)=lower(%s) LIMIT 1""", (tenant, account))
        if cur.fetchone():
            return 'manual_review'
        company_id = str(uuid.uuid4())
        result = 'create'

    cur.execute("SAVEPOINT operator_dialogue_company")
    try:
        if result == 'create':
            imports._require_import_name(cur, tenant, account, company_id)
            cur.execute("""INSERT INTO saas_crm_native_companies
              (id,tenant_id,name,phone,email,description,responsible_id,access_responsible_id)
              VALUES(%s::uuid,%s::uuid,%s,'','','',NULL,%s)""",
              (company_id, tenant, account, actor))
        # A current provider proof refreshes an exact existing import pair as
        # well. Account-only setup retains its existing import/route behavior.
        if (confirm_link or result != 'reuse') and not imports._put_mapping(
                cur, tenant, account, company_id, actor, credentials):
            raise operator.OperatorError('Конфликт связи с Operator.',409)
        if confirm_link and company_id not in confirmed:
            cur.execute("""INSERT INTO saas_beinsystems_operator_links
              (id,tenant_id,connection_instance_id,connection_generation,local_entity_type,local_entity_id,
               external_entity_type,external_id,verification_basis,evidence_summary,verified_by)
              VALUES(%s::uuid,%s::uuid,%s::uuid,%s,'company',%s::uuid,'account',%s,
                     'operator_dialogue_exact_account','Exact account verified in the active Operator account list',%s)
              ON CONFLICT DO NOTHING RETURNING id""",
              (str(uuid.uuid4()),tenant,credentials['connection_instance_id'],credentials['generation'],
               company_id,account,actor))
            if not cur.fetchone():
                raise operator.OperatorError('Конфликт связи с Operator.',409)
            if result == 'reuse':
                result = 'bind'
        if confirm_link:
            from tenant_new_company_priority import initialize_operator_date
            initialize_operator_date(cur, tenant, company_id, credentials.get('company_start_date'))
        cur.execute("RELEASE SAVEPOINT operator_dialogue_company")
        return result
    except operator.OperatorError as error:
        if error.status != 409:
            raise
        cur.execute("ROLLBACK TO SAVEPOINT operator_dialogue_company")
        cur.execute("RELEASE SAVEPOINT operator_dialogue_company")
        return 'manual_review'


def chooser(profile, *, provider, lead_id, channel_id, conversation_id, term, choice=False,
            expected_company_id=dialogue._UNCHECKED, selection_search=None, company_set=False, tiktok_verified=False,
            zernio_access=None):
    route=dialogue._key(provider,lead_id,channel_id,conversation_id)
    term=_term(term,exact=choice)
    if selection_search is not None:
        if not choice:
            raise operator.OperatorError('Некорректный запрос Operator.')
        selection_search=_term(selection_search)
    if expected_company_id is not dialogue._UNCHECKED:
        dialogue.normalize_company_id(expected_company_id)
    authorize = None
    if provider == 'tiktok':
        if not company_set or not (tiktok_verified or callable(zernio_access)):
            raise operator.OperatorError('Диалог TikTok недоступен.', 404)
        from tenant_dialog_company_set import _access, _can_edit

        def authorize(cur, profile, route):
            tenant, actor, policy = _access(cur, profile, route, write=True,tiktok_verified=tiktok_verified,zernio_access=zernio_access)
            if not dialogue_chooser_enabled(tenant):
                raise operator.OperatorError('Выбор аккаунта Operator пока недоступен.', 404)
            _can_edit(cur, tenant, actor, policy, route, write=True,zernio_access=zernio_access)
            return tenant, actor, policy
    try:
        tenant,actor,source,credentials,verified=_read_live(profile,route,term,choice=choice,
                                                            selection_search=selection_search,authorize=authorize)
        with dialogue._connect() as conn, conn.cursor() as cur:
            if company_set:
                from tenant_dialog_company_set import budget
                budget(cur)
            if choice:
                lock_name_writes(cur,tenant,wait=True)
            policy=_fenced_local(cur,profile,route,tenant,actor,source,credentials,authorize=authorize)
            _assert_fresh(cur,tenant,actor,source,credentials)
            if not choice:
                rows = [{'account': account} for account in verified]
                if company_set:
                    from tenant_dialog_company_set import operator_company
                    for row in rows:
                        row['id'] = operator_company(tenant, row['account'], credentials['generation'],
                                                     credentials['connection_instance_id']).id
                return {'accounts': rows}
            if company_set:
                from tenant_dialog_company_set import add_verified_account, mark_changed, snapshot as set_snapshot
                changed = add_verified_account(cur, tenant, actor, policy, route, term, credentials)
            else:
                current=accounts.row(cur,tenant,route,lock=True)
                actual=current['id'] if current and current['account'] else None
                if expected_company_id is dialogue._UNCHECKED:
                    if policy.profile.get('role')!='owner' or (actual and current['account']!=term):
                        raise operator.OperatorError('Обновите диалог перед выбором компании.',409)
                else:
                    dialogue.assert_expected_company(actual,expected_company_id)
                saved=accounts.save(cur,tenant,actor,route,current,term,
                                    credentials['generation'],credentials['connection_instance_id'])
                changed = not current or current['id']!=saved['id']
            materialized=_ensure_catalogue_company(cur,tenant,actor,term,credentials,confirm_link=source=='active')
            if source=='active' and materialized=='manual_review':
                raise operator.OperatorError('Привязка компании не сохранена. Нужна ручная проверка связи Operator.',409)
            if changed or materialized in {'create','bind'}:
                account_hash=hashlib.sha256(term.encode('utf-8')).hexdigest()
                cur.execute("""INSERT INTO saas_tenant_audit_events
                  (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
                  VALUES(%s,%s::uuid,%s,'operator_dialog_company_selected','operator_endpoint',%s,%s::jsonb)""",
                  (str(uuid.uuid4()),tenant,actor,account_hash,
                   operator._json({'account_hash':account_hash,'source':source,'catalogue_result':materialized})))
            if company_set:
                result = {'company_set': set_snapshot(cur, tenant, actor, policy, route, write=True,zernio_access=zernio_access)}
                if changed or materialized in {'create', 'bind'}:
                    mark_changed(cur, tenant)
            else:
                result = {'binding': accounts.snapshot(cur,tenant,policy,route,True,record=saved)}
            conn.commit()
            return result
    except TenantLinearError as error:
        raise operator.OperatorError(str(error),error.status) from error


def unlink(profile, *, provider, lead_id, channel_id, conversation_id, expected_company_id):
    route=dialogue._key(provider,lead_id,channel_id,conversation_id)
    expected=dialogue.normalize_company_id(expected_company_id)
    if not expected:
        raise operator.OperatorError('Обновите диалог перед снятием привязки.',409)
    try:
        with dialogue._connect() as conn, conn.cursor() as cur:
            tenant,actor,policy=_authorized(cur,profile,route)
            current=accounts.row(cur,tenant,route,lock=True)
            dialogue.assert_expected_company(current['id'] if current and current['account'] else None,expected)
            saved=accounts.save(cur,tenant,actor,route,current,None)
            result=accounts.snapshot(cur,tenant,policy,route,True,record=saved)
            conn.commit()
            return result
    except TenantLinearError as error:
        raise operator.OperatorError(str(error),error.status) from error
