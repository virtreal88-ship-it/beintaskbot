"""Owner-only order compensation plan and final approval accrual."""
import json
import re
from decimal import Decimal, ROUND_HALF_UP

from tenant_hot_orders import TenantHotOrderError, identity
from tenant_hot_order_reward_policy import format_reward


def _entries(raw, price):
    if not isinstance(raw,list) or len(raw)>30:
        raise TenantHotOrderError('Əməkdaşların siyahısı düzgün deyil.',400)
    result={}
    for item in raw:
        if not isinstance(item,dict) or set(item)!={'employee_id','mode','value'}:
            raise TenantHotOrderError('Mükafat məlumatı düzgün deyil.',400)
        actor=str(item['employee_id'])
        mode,value=item['mode'],item['value']
        if not re.fullmatch(r'[1-9][0-9]{0,18}',actor) or int(actor)>=2**63 or actor in result or mode not in ('fixed','percent') or not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,2})?',value):
            raise TenantHotOrderError('Mükafat məlumatı düzgün deyil.',400)
        value=Decimal(value)
        if value<=0 or mode=='percent' and value>100:
            raise TenantHotOrderError('Mükafat məbləği düzgün deyil.',400)
        amount=int(value*100) if mode=='fixed' else (None if price is None else int((Decimal(price)*value/100).quantize(Decimal(1),rounding=ROUND_HALF_UP)))
        result[actor]={'employee_id':actor,'mode':mode,'value':format(value,'.2f'),
                       'amount':None if amount is None else format_reward(amount)}
    return [result[k] for k in sorted(result,key=int)]


def _paid(cur,row):
    cur.execute('''SELECT 1 FROM saas_finance_entries WHERE tenant_id=%s AND hot_order_id=%s
                   UNION ALL SELECT 1 FROM saas_hot_order_plan_credits WHERE tenant_id=%s AND order_id=%s LIMIT 1''',
                (row['tenant_id'],row['id'],row['tenant_id'],row['id']))
    return bool(cur.fetchone()) or bool(row.get('reward_entry_id') or row.get('installation_reward_entry_id'))


def _editable(row,policy,paid):
    return policy.allowed('update') and row['status'] in ('open','claimed','submitted') and not row.get('completed_at') and not paid


def _view(cur,row,policy,paid):
    editable=_editable(row,policy,paid)
    employees=[]
    if editable:
        cur.execute("""SELECT telegram_id, display_name FROM saas_tenant_members
                       WHERE tenant_id=%s AND active ORDER BY display_name,telegram_id""",(row['tenant_id'],))
        employees=[{'id':str(r['telegram_id']),'name':r['display_name'] or str(r['telegram_id'])} for r in cur.fetchall()]
    plan=row.get('compensation_plan')
    items=plan if paid and plan else _entries([{k:r[k] for k in ('employee_id','mode','value')} for r in plan or []],row.get('price_minor'))
    return {'editable':editable,'explicit':bool(plan),'status':row['status'],
            'revision':row['updated_at'].isoformat(),'entries':items,'employees':employees,
            'recorded':paid}


def access(profile,order_id,data=None):
    from tenant_hot_order_card import _visible
    from tenant_hot_order_schema import ensure_hot_order_schema
    from tenant_order_deal_links import current
    from tenant_platform import _connect
    ident=identity(order_id)
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            _fresh,policy=current(cur,profile,action='view' if data is None else 'update')
            if not policy.is_company_owner():
                raise TenantHotOrderError('İcazə yoxdur.',403)
            row=_visible(cur,policy,ident,lock=data is not None)
            paid=_paid(cur,row)
            if data is not None:
                if not _editable(row,policy,paid) or data.get('expected_revision')!=row['updated_at'].isoformat():
                    raise TenantHotOrderError('Sifariş dəyişib. Siyahını yeniləyin.',409)
                items=_entries(data.get('entries'),row.get('price_minor'))
                if any(x['amount'] is None or Decimal(x['amount'])<=0 for x in items):
                    raise TenantHotOrderError('Sifarişin qiymətini və mükafatı yoxlayın.',400)
                actors=[int(x['employee_id']) for x in items]
                cur.execute('SELECT telegram_id FROM saas_tenant_members WHERE tenant_id=%s AND active AND telegram_id=ANY(%s::bigint[]) FOR SHARE',(row['tenant_id'],actors))
                if len(cur.fetchall())!=len(actors):
                    raise TenantHotOrderError('Əməkdaş əlçatan deyil.',400)
                cur.execute('UPDATE saas_hot_orders SET compensation_plan=%s::jsonb,updated_at=clock_timestamp() WHERE tenant_id=%s AND id=%s RETURNING *',
                            (json.dumps(items) if items else None,row['tenant_id'],row['id']))
                row=cur.fetchone()
                from tenant_hot_orders import audit
                audit(cur,_fresh,ident,'hot_order_compensation_saved',{'entries_count':len(items)})
            return _view(cur,row,policy,paid)


def accrue(cur,profile,row):
    from tenant_hot_order_rewards import _credit
    if _paid(cur,row):
        raise TenantHotOrderError('Sifariş üzrə mükafat artıq hesablanıb.',409)
    entries=_entries(
        [{k:r[k] for k in ('employee_id','mode','value')} for r in row['compensation_plan']],row.get('price_minor'))
    for item in entries:
        if item['amount'] is None or Decimal(item['amount'])<=0:
            raise TenantHotOrderError('Sifarişin qiymətini və mükafatı yoxlayın.',409)
        _credit(cur,profile,row,int(Decimal(item['amount'])*100),item['employee_id'],'Sifariş mükafatı · ',plan=True)
    cur.execute('UPDATE saas_hot_orders SET compensation_plan=%s::jsonb WHERE tenant_id=%s AND id=%s',
                (json.dumps(entries),row['tenant_id'],row['id']))
    row['compensation_plan']=entries
