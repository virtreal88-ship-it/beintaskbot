"""Sales draft only. The local order lifecycle never posts or confirms an ERP sale."""
import asyncio
from collections.abc import Mapping
from decimal import Decimal
import hashlib
import json
import re
from uuid import uuid4

from tenant_bein_integration import PROVIDER, client_from_credential_row
from tenant_crm_provider import CrmProviderError
from tenant_hot_order_card import _visible
from tenant_hot_order_schema import ensure_hot_order_schema
from tenant_hot_orders import TenantHotOrderError, identity
from tenant_order_deal_links import current
from tenant_platform_core import TenantPlatformError, _connect


class OrderErpError(TenantHotOrderError):
    def __init__(self, message, status=400, code='erp_invalid'):
        super().__init__(message, status)
        self.code = code


def _expect_version(data):
    version = data.get('expected_version')
    if type(version) is not int or not 0 <= version < 2**31-1:
        raise OrderErpError('Məhsul siyahısının versiyası düzgün deyil.')
    return version


def _number(value, *, positive=False):
    if type(value) not in (str, int, float, Decimal) or not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,4})?', str(value)):
        raise OrderErpError('Miqdar və qiyməti düzgün daxil edin.')
    amount = Decimal(str(value))
    if positive and not amount:
        raise OrderErpError('Miqdar sıfırdan böyük olmalıdır.')
    return format(amount.normalize(), 'f')


def _lines(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 50:
        raise OrderErpError('Sifarişdə 1–50 məhsul sətri olmalıdır.')
    items = []
    seen = set()
    for row in values:
        if not isinstance(row, dict) or not {'product_id','quantity','price'} <= row.keys() <= {'product_id','quantity','price','product_name'}:
            raise OrderErpError('Məhsul sətri düzgün deyil.')
        product = identity(row['product_id'])
        if product in seen:
            raise OrderErpError('Eyni məhsulu təkrar əlavə etməyin.')
        seen.add(product)
        items.append({'product_id': product, 'quantity': _number(row['quantity'], positive=True),
                      'price': _number(row['price']), 'product_name': _clean_name(row.get('product_name'))})
    return items


def _read_config(cur, tenant):
    cur.execute("""SELECT status,account_domain,metadata,secrets
      FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider=%s FOR SHARE""", (tenant,PROVIDER))
    row = cur.fetchone()
    if not row or row['status']!='connected' or not row.get('secrets') or not row.get('account_domain'):
        return None
    return row


def _connection(tenant,row):
    try:
        client = client_from_credential_row(tenant, row) if row else None
        branch = identity(client.branch_id) if client and client.branch_id else None
    except (TenantPlatformError, TenantHotOrderError, CrmProviderError, TypeError):
        client = branch = None
    if not client:
        raise OrderErpError('BeinSystems ERP bağlantısını qoşun.',409,'erp_not_connected')
    # Only a digest of the encrypted credential is stored; it is not a bearer secret.
    scope = hashlib.sha256(bytes(row['secrets'])+b'\x00'+client.base_url.encode()+b'\x00'+(branch or '').encode()).hexdigest()
    return client, branch, scope


def _config(cur, tenant):
    return _connection(tenant, _read_config(cur, tenant))


def _order_state(cur, tenant, order, *, lock=False):
    cur.execute("""SELECT *, attempted_at>now()-interval '90 seconds' AS active_attempt,
      first_attempt_at>now()-interval '15 minutes' AS retry_fresh
      FROM saas_hot_order_erp WHERE tenant_id=%s::uuid AND order_id=%s::uuid""" +
      (' FOR UPDATE' if lock else ''), (tenant,order))
    return cur.fetchone()


def _public(row, local_order, policy, configured, scope=None, requires_warehouse=False):
    status = (row or {}).get('status') or 'local'
    if status=='sending' and not row.get('active_attempt'):
        status='unknown'
    editable = policy.can_edit(local_order) and configured and status in ('local','rejected')
    same_connection = not row or scope == row['connection_scope']
    may_export = (configured and row and same_connection and policy.can_edit(local_order)
                  and (status=='local' or status=='unknown' and row.get('retry_fresh') is True) and bool(row['lines']))
    return {'version': (row or {}).get('version',0), 'status':status,'configured':configured,
            'requires_warehouse':requires_warehouse,'connection_matches': bool(same_connection),'can_edit':bool(editable),'can_export':bool(may_export),
            'retry_expired':bool(status=='unknown' and not row.get('retry_fresh')),
            'lines':(row or {}).get('lines') or [], 'customer_id':str((row or {}).get('customer_id') or ''),
            'customer_name':(row or {}).get('customer_name') or '', 'stock_name':(row or {}).get('stock_name') or '',
            'stock_id':str((row or {}).get('stock_id') or ''), 'external_id':str((row or {}).get('external_id') or ''),
            'external_number':(row or {}).get('external_number') or ''}


def detail(profile, order_id):
    ident=identity(order_id)
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh, policy=current(cur,profile)
            local=_visible(cur,policy,ident)
            row=_order_state(cur,str(fresh['tenant_id']),ident)
            try:
                _, branch, scope=_config(cur,str(fresh['tenant_id']))
            except OrderErpError as error:
                if error.code!='erp_not_connected':
                    raise
                scope=branch=None
            return _public(row,local,policy,scope is not None, scope, scope is not None and not branch)


def _prepare_save_scope(profile, ident, stock):
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh,policy=current(cur,profile,action='update')
            local=_visible(cur,policy,ident)
            if not policy.can_edit(local):
                raise OrderErpError('Bu sifarişi dəyişmək mümkün deyil.',409,'erp_order_locked')
            client, branch, scope=_config(cur,str(fresh['tenant_id']))
    if branch:
        return branch, scope
    # Revalidate the configuration at commit, without holding a DB lock
    # while ERP resolves the selected warehouse.
    return asyncio.run(_warehouse(client,stock)).get('branch_id'), scope


def save(profile,data):
    version, ident = _expect_version(data), identity(data.get('order_id'))
    items = _lines(data.get('lines'))
    customer, stock = identity(data.get('customer_id')), identity(data.get('stock_id'))
    order_branch, expected_scope = _prepare_save_scope(profile, ident, stock)
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh,policy=current(cur,profile,action='update')
            tenant=str(fresh['tenant_id'])
            local=_visible(cur,policy,ident,lock=True)
            if not policy.can_edit(local):
                raise OrderErpError('Bu sifarişi dəyişmək mümkün deyil.',409,'erp_order_locked')
            row=_order_state(cur,tenant,ident,lock=True)
            if (row or {}).get('version',0)!=version:
                raise OrderErpError('Sifariş dəyişib. Yenidən açın.',409,'erp_version_conflict')
            if row and row['status'] not in ('local','rejected'):
                raise OrderErpError('ERP-yə göndərilən sifarişin məhsulları kilidlidir.',409,'erp_order_locked')
            _, branch, scope=_config(cur,tenant)
            requires_warehouse = not branch
            if scope != expected_scope:
                raise OrderErpError('ERP bağlantısı dəyişib. Yenidən seçin.',409,'erp_connection_changed')
            cur.execute("""INSERT INTO saas_hot_order_erp(tenant_id,order_id,version,connection_scope,branch_id,
              customer_id,stock_id,customer_name,stock_name,lines,idempotency_key)
              VALUES(%s::uuid,%s::uuid,%s,%s,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s::jsonb,%s::uuid)
              ON CONFLICT(tenant_id,order_id) DO UPDATE SET version=EXCLUDED.version,
                connection_scope=EXCLUDED.connection_scope,branch_id=EXCLUDED.branch_id,customer_id=EXCLUDED.customer_id,
                stock_id=EXCLUDED.stock_id,customer_name=EXCLUDED.customer_name,stock_name=EXCLUDED.stock_name,lines=EXCLUDED.lines,idempotency_key=EXCLUDED.idempotency_key,
                status='local',frozen_body=NULL,attempt_id=NULL,attempted_at=NULL,first_attempt_at=NULL,had_uncertainty=FALSE,
                provider_request_id=NULL,provider_error_code=NULL,updated_at=now()
              RETURNING *""", (tenant,ident,version+1,scope,order_branch,customer,stock,_clean_name(data.get('customer_name')),
                               _clean_name(data.get('stock_name')),json.dumps(items),str(uuid4())))
            answer=_public(cur.fetchone(),local,policy,True,scope,requires_warehouse)
        conn.commit()
    return answer


def _clean_name(value):
    return ' '.join(value.split())[:180] if isinstance(value,str) else ''


def _catalog_row(kind, raw):
    if not isinstance(raw, Mapping):
        return None
    try:
        ident=identity(raw.get('id'))
    except TenantHotOrderError:
        return None
    name=_clean_name(raw.get('name'))
    if not name or raw.get('active') is False:
        return None
    result={'id':ident,'name':name}
    if kind=='erp_stocks':
        branch = raw.get('branch_id')
        if branch:
            try:
                result['branch_id'] = identity(branch)
            except TenantHotOrderError:
                return None
        result['branch_name'] = _clean_name(raw.get('branch_name'))
    if kind=='erp_catalog':
        branch=raw.get('branch_pricing')
        branch=branch if isinstance(branch,Mapping) else {}
        if branch.get('is_available') is False:
            return None
        price=raw.get('resolved_price')
        if price is None:
            price=branch.get('sale_price')
        # The plain price is not known to include the selected branch override.
        try:
            price=_number(price)
        except OrderErpError:
            price=None
        result.update(price=price,sku=_clean_name(raw.get('default_code')),
                      barcode=_clean_name(raw.get('barcode')),unit_name=_clean_name(raw.get('unit_name')))
        try:
            result['stock_available']=_number(raw.get('stock_available'))
        except OrderErpError:
            result['stock_available']=None
    return result


async def _warehouse(client, stock):
    try:
        response = await client.request('GET', 'stocks/'+stock)
    except CrmProviderError as exc:
        raise OrderErpError('ERP anbarı əlçatan deyil.', 502, 'erp_provider_read_failed') from exc
    result = _catalog_row('erp_stocks', response.get('data'))
    if not result or result['id'] != stock:
        raise OrderErpError('ERP anbarı əlçatan deyil.', 404, 'erp_provider_read_failed')
    return result


def _branch_param(branch):
    return {'filter[branch_id]':branch} if branch else {}


def _catalog_scope(profile, kind, order_id):
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh,policy=current(cur,profile)
            if order_id:
                _visible(cur,policy,identity(order_id))
            elif kind not in ('erp_catalog','erp_product'):
                raise OrderErpError('Sifarişi seçin.')
            client,branch,_=_config(cur,str(fresh['tenant_id']))
    return client,branch


async def catalog(profile, query):
    kind=query.get('relation')
    stock = query.get('stock_id') if query.get('order_id') and kind in ('erp_catalog','erp_product') else None
    if kind=='erp_product':
        product_id=identity(query.get('product_id'))
        client,branch=await asyncio.to_thread(_catalog_scope,profile,kind,query.get('order_id'))
        if stock and not branch:
            branch = (await _warehouse(client, identity(stock))).get('branch_id')
        try:
            response=await client.request('GET','products/'+product_id,params=_branch_param(branch))
        except CrmProviderError as error:
            raise OrderErpError('ERP məhsulu əlçatan deyil.',502,'erp_provider_read_failed') from error
        product=_catalog_row('erp_catalog',response.get('data'))
        if not product or product['id']!=product_id:
            raise OrderErpError('ERP məhsulu əlçatan deyil.',404,'erp_provider_read_failed')
        return {'product':product}
    path,key,search_param={
        'erp_catalog':('products','products','query'),
        'erp_stocks':('stocks','stocks','query'),
        'erp_partners':('partners','partners','query'),
    }[kind]
    search=str(query.get('q') or '').strip()
    try:
        page=int(query.get('page','1'))
    except (ValueError,TypeError):
        page=0
    if len(search)>100 or not 1<=page<=100000:
        raise OrderErpError('Axtarış parametrləri düzgün deyil.')
    client, branch=await asyncio.to_thread(_catalog_scope,profile,kind,query.get('order_id'))
    if stock and not branch:
        branch = (await _warehouse(client, identity(stock))).get('branch_id')
    params={'page':page,'per_page':25,**_branch_param(branch)}
    if search:
        params[search_param]=search
    try:
        response=await client.request('GET',path,params=params)
    except CrmProviderError as error:
        raise OrderErpError('ERP məlumatlarını yükləmək mümkün olmadı.',502,'erp_provider_read_failed') from error
    records=response.get('data')
    if not isinstance(records,list):
        raise OrderErpError('ERP kataloq cavabı düzgün deyil.',502,'erp_provider_read_failed')
    rows=[row for raw in records[:25] if (row:=_catalog_row(kind,raw))]
    links=response.get('links') or {}
    return {key:rows,'has_next':bool(isinstance(links,dict) and links.get('next'))}


def _numeric_wire(value):
    # Bounded input above has at most 14 digits, round-tripping through JSON numbers.
    return int(value) if '.' not in value else float(value)


def _begin(profile,data):
    version, ident=_expect_version(data), identity(data.get('order_id'))
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh,policy=current(cur,profile,action='update')
            tenant=str(fresh['tenant_id'])
            local=_visible(cur,policy,ident,lock=True)
            row=_order_state(cur,tenant,ident,lock=True)
            if not row:
                raise OrderErpError('Əvvəlcə ERP məhsullarını yadda saxlayın.',409,'erp_lines_required')
            if row['status']=='exported':
                return _public(row,local,policy,True,row['connection_scope']), None
            if row['version']!=version:
                raise OrderErpError('Sifariş dəyişib. Yenidən açın.',409,'erp_version_conflict')
            if not policy.can_edit(local) or row['status']=='rejected' or (row['status']=='sending' and row['active_attempt']):
                raise OrderErpError('ERP göndərişi hazırda əlçatan deyil.',409,'erp_order_locked')
            if row['status'] in ('unknown','sending') and row['retry_fresh'] is not True:
                raise OrderErpError('ERP-də əvvəlki göndərişi yoxlayın.',409,'erp_retry_expired')
            _,_,scope=_config(cur,tenant)
            if row['connection_scope']!=scope:
                raise OrderErpError('ERP bağlantısı dəyişib. Əvvəlki sifarişi ERP-də yoxlayın.',409,'erp_connection_changed')
            order_branch = str(row['branch_id']) if row['branch_id'] else None
            body=row['frozen_body'] or {**({'branch_id':order_branch} if order_branch else {}),'customer_id':str(row['customer_id']),
                'stock_id':str(row['stock_id']),'state':'draft','items':[
                    {'product_id':line['product_id'],'quantity':_numeric_wire(line['quantity']),
                     'price':_numeric_wire(line['price'])} for line in row['lines']]}
            # The same serialized request follows both states (JSONB key order can differ).
            body=json.loads(json.dumps(body,sort_keys=True))
            attempt=str(uuid4())
            uncertain=row['had_uncertainty'] or row['status'] in ('unknown','sending')
            cur.execute("""UPDATE saas_hot_order_erp SET status='sending',frozen_body=%s::jsonb,
              attempt_id=%s::uuid,attempted_at=now(),first_attempt_at=COALESCE(first_attempt_at,now()),
              had_uncertainty=%s,updated_at=now()
              WHERE tenant_id=%s::uuid AND order_id=%s::uuid""",
                (json.dumps(body),attempt,uncertain,tenant,ident))
            ticket={'tenant':tenant,'order':ident,'attempt':attempt,'uncertain':uncertain,
                    'body':body,'key':str(row['idempotency_key']),'scope':scope}
        conn.commit()
    return None,ticket


def _finish(profile,ticket,status,out,request_id='',code=''):
    tenant,ident=ticket['tenant'],ticket['order']
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            # Reconcile a provider response even if membership or order access changed mid-flight.
            cur.execute("""UPDATE saas_hot_order_erp SET status=%s,external_id=%s::uuid,
               external_number=%s,provider_request_id=%s,provider_error_code=%s,updated_at=now()
             WHERE tenant_id=%s::uuid AND order_id=%s::uuid AND attempt_id=%s::uuid AND status='sending'""",
                (status,out.get('id'),out.get('number'),request_id[:100],code[:100],tenant,ident,ticket['attempt']))
        conn.commit()
    return detail(profile,ident)


def _send(profile,ticket):
    tenant,ident=ticket['tenant'],ticket['order']
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh,policy=current(cur,profile,action='update')
            local=_visible(cur,policy,ident,lock=True)
            row=_order_state(cur,tenant,ident,lock=True)
            if (not row or str(row['attempt_id'])!=ticket['attempt'] or row['status']!='sending'
                    or not policy.can_edit(local)):
                raise OrderErpError('ERP göndərişi artıq cari deyil.',409,'erp_order_locked')
            client,_,scope=_config(cur,tenant)
            if ticket['scope']!=scope or ticket['body'].get('branch_id') != (str(row['branch_id']) if row['branch_id'] else None):
                raise OrderErpError('ERP bağlantısı dəyişib.',409,'erp_connection_changed')
            # A tenant/order/connection change cannot race past this short,
            # bounded provider write. The claim transaction is already durable.
            return asyncio.run(client.request('POST','sale-orders',json_body=ticket['body'],
                                              idempotency_key=ticket['key']))


async def export(profile,data):
    answer,ticket=await asyncio.to_thread(_begin,profile,data)
    if ticket is None:
        return answer
    out={}
    request_id=code=''
    try:
        payload=await asyncio.to_thread(_send,profile,ticket)
        result=payload.get('data')
        if not isinstance(result,dict) or result.get('state')!='draft':
            raise OrderErpError('ERP cavabı təsdiqlənmədi.',502,'erp_unknown')
        out={'id':identity(result.get('id')),'number':_clean_name(result.get('name'))}
        status='exported'
    except CrmProviderError as error:
        request_id,code=error.request_id,error.code
        # After any unknown outcome, even a later rejection cannot prove no creation.
        status='rejected' if error.status==422 and not ticket['uncertain'] else 'unknown'
    except (TenantHotOrderError, KeyError, TypeError, ValueError):
        status='unknown'
    return await asyncio.to_thread(_finish,profile,ticket,status,out,request_id,code)
