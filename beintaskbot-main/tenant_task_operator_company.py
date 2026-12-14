"""Operator company binding on an exact task; never edits a deal, dialogue or contact."""
import asyncio
import json
import re
import uuid

from aiohttp import web
from psycopg.errors import LockNotAvailable
from worker_crm_capacity import session_io, with_capacity_response
import tenant_beinsystems_operator as operator
from tenant_beinsystems_operator_access import dialogue_chooser_enabled
import tenant_dialog_company_operator as chooser
from tenant_dialog_company_binding import normalize_company_id
from tenant_dialog_company_public_link import profile_fields, section_reader
from tenant_native_task_access import allows as task_allowed
from tenant_native_task_context import audit, current_operator_company
from tenant_policy import TenantPolicy


def _target(source, task_id):
    try:
        if source == 'native' and isinstance(task_id, str) and str(uuid.UUID(task_id)) == task_id:
            return source,task_id
        if source=='kommo' and isinstance(task_id,str) and re.fullmatch(r'[1-9][0-9]{0,18}',task_id) and int(task_id)<2**63:
            return source,task_id
    except ValueError:
        pass
    raise operator.OperatorError('Задача недоступна.', 404)


def _eligible(cur, profile, route, *, write=False):
    source, task_id = route
    if source == 'order':
        from tenant_hot_order_card import _visible
        from tenant_order_deal_links import current
        fresh, order_policy = current(cur,profile)
        tenant, actor = operator._tenant(fresh), int(fresh['telegram_id'])
        policy = TenantPolicy(fresh)
        if (not dialogue_chooser_enabled(tenant) or fresh.get('active') is not True
                or fresh.get('tenant_status') != 'active' or not policy.allows_action('operator_data','view')):
            raise operator.OperatorError('Данные компании недоступны.',403)
        row = _visible(cur,order_policy,task_id,lock=write)
        return tenant, actor, policy, row, order_policy.can_edit(row)
    if source == 'kommo':
        from tenant_task_operator_kommo import eligible
        return eligible(cur,profile,task_id,write=write)
    tenant, actor = operator._tenant(profile), int(profile['telegram_id'])
    # Native editors lock tenant/task before taking membership fences.
    from tenant_crm_native_tasks import _tenant
    _tenant(cur,tenant,lock=True)
    cur.execute("""SELECT t.id,t.tenant_id,t.deal_id,t.origin,t.responsible_id,t.created_by,
        t.access_responsible_id,t.operator_company_ref,d.pipeline_id,d.stage_id,
        m.department_id AS access_responsible_department_id
      FROM saas_crm_native_tasks t
      LEFT JOIN saas_crm_native_deals d ON d.tenant_id=t.tenant_id AND d.id=t.deal_id
      LEFT JOIN saas_tenant_members m ON m.tenant_id=t.tenant_id AND m.telegram_id=t.access_responsible_id
      WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.archived_at IS NULL""" +
        (' FOR UPDATE OF t' if write else ' FOR SHARE OF t'), (tenant, task_id))
    row = cur.fetchone()
    current = operator._current_profile(cur, tenant, actor)
    policy = TenantPolicy(current)
    if (not dialogue_chooser_enabled(tenant) or current.get('active') is not True
            or current.get('tenant_status') != 'active' or not policy.allows_action('operator_data','view')):
        raise operator.OperatorError('Данные компании недоступны.', 403)
    if not task_allowed(policy,row,actor,'view'):
        raise operator.OperatorError('Задача недоступна.', 404)
    return tenant, actor, policy, row, task_allowed(policy,row,actor,'update')


def _effective(cur, tenant, policy, row):
    value = row.get('operator_company_ref')
    if not isinstance(value,dict) or not isinstance(value.get('account'),str) or not value['account']:
        return None
    current = current_operator_company(cur,tenant,policy.profile,value)
    if current and value.get('binding_id'):
        current['binding_id'] = value['binding_id']
    return current


def _token(tenant, task_id, current):
    if not current:
        return None
    if current.get('binding_id'):
        return current['binding_id']
    value = json.dumps([tenant,task_id,current['account'],current['generation'],current['instance_id']],
                       ensure_ascii=False,separators=(',',':'))
    return str(uuid.uuid5(uuid.NAMESPACE_URL,value))


def _projection(tenant, task_id, company, can_manage):
    account = company['account'] if company else None
    return {'company_id':_token(tenant,task_id,company),'company_name':account,'operator_account':account,
            'can_manage':can_manage,'can_unlink':can_manage,'can_search_operator':can_manage}


def binding(profile, route):
    with operator._connect() as conn, conn.cursor() as cur:
        tenant, _, policy, row, can_manage = _eligible(cur,profile,route)
        return _projection(tenant,route[1],_effective(cur,tenant,policy,row),can_manage)


def _check(cur, tenant, policy, task_id, row, expected):
    current = _effective(cur,tenant,policy,row)
    if _token(tenant,task_id,current) != expected:
        raise operator.OperatorError('Компания задачи изменилась. Обновите карточку.',409)
    return current


def _save(cur,tenant,actor,route,row,value):
    source,task_id=route
    if source=='order':
        from tenant_hot_orders import audit as audit_order
        cur.execute("""UPDATE saas_hot_orders SET operator_company_ref=%s::jsonb
            WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL""",
            (json.dumps(value) if value else None,tenant,task_id))
        audit_order(cur,{'tenant_id':tenant,'telegram_id':actor},task_id,
                    'operator_company_selected' if value else 'operator_company_removed')
        return
    if source=='kommo':
        from tenant_task_operator_kommo import save
        return save(cur,tenant,actor,task_id,row,value)
    cur.execute("""UPDATE saas_crm_native_tasks SET operator_company_ref=%s::jsonb,updated_at=clock_timestamp()
         WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL""",
        (json.dumps(value) if value else None,tenant,task_id))
    audit(cur,tenant,actor,task_id,'operator_company_selected' if value else 'operator_company_removed',{})


def select(profile, route, *, term, choice=False, search=None, expected=None):
    term = chooser._term(term,exact=choice)
    if search is not None:
        search = chooser._term(search)
    if choice:
        expected = normalize_company_id(expected)

    scopes=[]

    def authorize(cur, checked, target):
        tenant, actor, policy, row, can_manage = _eligible(cur,checked,target)
        scopes.append(row.get('kommo_scope'))
        if not can_manage:
            raise operator.OperatorError('Нет доступа к изменению задачи.',403)
        return tenant, actor, policy

    tenant, actor, source, credentials, verified = chooser._read_live(
        profile,route,term,choice=choice,selection_search=search,authorize=authorize)
    with operator._connect() as conn, conn.cursor() as cur:
        # Lock order: Operator credential fencing first; final callback
        # takes the task lock directly rather than upgrading a shared lock.
        if choice:
            def final_authorize(c,p,t):
                checked_tenant, checked_actor, policy, row, manage = _eligible(c,p,t,write=True)
                if scopes and row.get('kommo_scope')!=scopes[0]:
                    raise operator.OperatorError('Подключение Kommo изменилось.',409)
                if not manage:
                    raise operator.OperatorError('Нет доступа к изменению задачи.',403)
                selected.append((policy,row))
                return checked_tenant,checked_actor,policy
            selected = []
        else:
            final_authorize = authorize
        chooser._fenced_local(cur,profile,route,tenant,actor,source,credentials,authorize=final_authorize)
        chooser._assert_fresh(cur,tenant,actor,source,credentials)
        if scopes and scopes[0]!=scopes[-1]:
            raise operator.OperatorError('Подключение Kommo изменилось.',409)
        if not choice:
            return {'accounts':[{'account':a} for a in verified]}
        policy,row=selected[0]
        current = _check(cur,tenant,policy,route[1],row,expected)
        value = dict(account=term,generation=credentials['generation'],instance_id=credentials['connection_instance_id'])
        if {k:current.get(k) if current else None for k in value} != value:
            value['binding_id'] = str(uuid.uuid4())
            _save(cur,tenant,actor,route,row,value)
        else:
            value = current
        from tenant_new_company_priority import seed_bound_operator_date
        seed_bound_operator_date(cur, tenant, term, credentials)
        conn.commit()
        return {'binding':_projection(tenant,route[1],value,True)}


def unlink(profile, route, expected):
    expected = normalize_company_id(expected)
    if not expected:
        raise operator.OperatorError('Обновите карточку перед снятием привязки.',409)
    with operator._connect() as conn, conn.cursor() as cur:
        tenant, actor, policy, row, can_manage = _eligible(cur,profile,route,write=True)
        if not can_manage:
            raise operator.OperatorError('Нет доступа к изменению задачи.',403)
        _check(cur,tenant,policy,route[1],row,expected)
        _save(cur,tenant,actor,route,row,None)
        conn.commit()
        return {'binding':_projection(tenant,route[1],None,True)}


def _snapshot(profile,route,expected):
    with operator._connect() as conn, conn.cursor() as cur:
        tenant, _, policy, row, _ = _eligible(cur,profile,route)
        company = _check(cur,tenant,policy,route[1],row,expected)
        if not company:
            raise operator.OperatorError('Компания задачи недоступна.',409)
        return tenant,company['account'],company['generation'],company['instance_id'],row.get('kommo_scope')


def read(profile,route,expected,action):
    expected = normalize_company_id(expected)
    if not expected:
        raise operator.OperatorError('Компания задачи не указана.')
    before = _snapshot(profile,route,expected)
    tenant,account,generation,instance,_ = before
    endpoint,reader = ('account_info',profile_fields) if action=='company_profile' else (action,section_reader(action))
    credentials = operator._credentials(tenant)
    if (credentials['generation'],credentials['connection_instance_id']) != (generation,instance):
        raise operator.OperatorError('Подключение Operator изменилось.',409)
    operator._record_operator_read(profile,endpoint,{'account':account})
    if _snapshot(profile,route,expected) != before:
        raise operator.OperatorError('Компания или подключение Operator изменились.',409)
    value = reader(account,token=credentials['token'],base_url=credentials['base_url'])
    if _snapshot(profile,route,expected) != before:
        raise operator.OperatorError('Компания или подключение Operator изменились.',409)
    return {'state':'available',**value} if value is not None else {'state':'not_found'}


def handler(member,origin,logger,*,order=False):
    from tenant_beinsystems_operator_api import _profile,_context,_body,_json_response
    from tenant_linear_policy import TenantLinearError
    from tenant_crm_native_tasks import NativeTaskAccessError

    from tenant_hot_orders import TenantHotOrderError

    def target(data):
        if not order:
            return _target(data.get('source'),data.get('task_id'))
        ident = _target('native',data.get('order_id'))[1]
        from tenant_hot_order_schema import ensure_hot_order_schema
        with operator._connect() as conn:
            ensure_hot_order_schema(conn)
        return 'order',ident

    @with_capacity_response
    async def endpoint(request):
        headers = {'Cache-Control':'no-store','Vary':'Cookie'}
        try:
            profile = await session_io.run(_profile,member,request)
            if not profile:
                raise operator.OperatorError('Интеграция недоступна.',404)
            fields = {'order_id'} if order else {'source','task_id'}
            if request.method=='GET':
                query = request.query
                _context(query,profile)
                exact=fields|{'expected_tenant_id','expected_user_id'}
                if set(query)!=exact or len(query)!=len(exact):
                    raise operator.OperatorError('Поля привязки задачи некорректны.')
                task_id=await asyncio.to_thread(target,query)
                return _json_response({'binding':await asyncio.to_thread(binding,profile,task_id)})
            data = await _body(request,profile,origin)
            task_id = await asyncio.to_thread(target,data)
            keys=set(data)-fields
            if keys=={'action','expected_company_id'} and data['action'] in (
                'company_profile','company_tasks','company_modules','company_history'):
                action=data['action']
                result=await asyncio.to_thread(read,profile,task_id,data['expected_company_id'],action)
                return _json_response({'company_profile' if action=='company_profile' else 'company_section':result})
            if keys=={'operator_search'}:
                return _json_response(await asyncio.to_thread(select,profile,task_id,term=data['operator_search']))
            if keys in ({'operator_account','expected_company_id'},
                        {'operator_account','expected_company_id','selection_search'}):
                return _json_response(await asyncio.to_thread(select,profile,task_id,term=data['operator_account'],
                    choice=True,expected=data['expected_company_id'],search=data.get('selection_search')))
            if keys=={'company_id','expected_company_id'} and data['company_id'] is None:
                return _json_response(await asyncio.to_thread(unlink,profile,task_id,data['expected_company_id']))
            raise operator.OperatorError('Поля привязки задачи некорректны.')
        except (operator.OperatorError,TenantLinearError,NativeTaskAccessError,TenantHotOrderError) as error:
            return web.json_response({'success':False,'error':str(error)},status=error.status,headers=headers)
        except LockNotAvailable:
            return web.json_response({'success':False,'error':'Привязка обновляется. Повторите запрос.'},status=409,headers=headers)
        except Exception:
            logger.error('Operator task company request failed')
            return web.json_response({'success':False,'error':'Данные компании задачи временно недоступны.'},
                                     status=503,headers=headers)
    return endpoint

