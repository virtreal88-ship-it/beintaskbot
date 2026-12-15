"""ERP order integration through the real local SQL and a fake ERP provider."""
import asyncio
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from test_crm_native_companies import company_db
from test_tenant_support_inbox import A,B,database,db
from tenant_bein_crm import BeinCrm
from tenant_crm_provider import CrmProviderError
from tenant_hot_orders import TenantHotOrderError
import tenant_hot_order_erp as erp
import tenant_hot_order_schema as schema


@pytest.fixture
def isolated(company_db, monkeypatch):
    monkeypatch.setattr(schema,'_ready',False)
    monkeypatch.setattr(erp,'_connect',lambda:company_db)
    schema.ensure_hot_order_schema(company_db)
    ident,branch,customer,stock,product = [str(uuid4()) for _ in range(5)]
    with company_db.cursor() as cur:
        cur.execute("""UPDATE saas_tenants SET modules=modules||'{"hot_orders":true}'::jsonb WHERE id IN (%s,%s)""",(A,B))
        cur.execute("""INSERT INTO saas_hot_orders(tenant_id,id,request_id,fingerprint,status,service_id,client_name,description,created_by)
            VALUES(%s,%s,%s,'test','open','repair','PRIVATE CLIENT','PRIVATE DESCRIPTION',11)""",
            (A,ident,str(uuid4())))
        cur.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,account_domain,metadata,secrets)
            VALUES(%s,'beinsystems','connected','https://erp.example.invalid',%s::jsonb,%s)""",
            (A,json.dumps({'branch_id':branch}),b'fake-ciphertext'))
    company_db.commit()
    fake=AsyncMock()
    def client(tenant,row):
        assert tenant==A
        result=BeinCrm(row['account_domain'],'bei_int_synthetic.token-very-long',row['metadata'].get('branch_id',''))
        object.__setattr__(result,'request',fake)
        return result
    monkeypatch.setattr(erp,'client_from_credential_row',client)
    profile={'tenant_id':A,'telegram_id':11}
    data={'order_id':ident,'expected_version':0,'customer_id':customer,'stock_id':stock,
          'customer_name':'Customer label','stock_name':'Stock label',
          'lines':[{'product_id':product,'quantity':'1.20','price':'0.95','product_name':'Widget'}]}
    return company_db,profile, data,branch,fake


def test_real_order_receipt_deduplicates_timeout_retry_and_replay(isolated):
    db,profile,data,branch,provider=isolated
    ident=data['order_id']
    assert erp.detail(profile,ident)['version']==0
    saved=erp.save(profile,data)
    assert saved['can_export'] and saved['version']==1 and saved['lines'][0]['quantity']=='1.2'
    assert saved['customer_name']=='Customer label' and saved['lines'][0]['product_name']=='Widget'
    with pytest.raises(TenantHotOrderError) as error:
        erp.save(profile,data)
    assert error.value.status==409
    command={'order_id':ident,'expected_version':1}
    provider.side_effect=[CrmProviderError('Timeout',status=503),
        {'data':{'id':str(uuid4()),'state':'draft','name':'SO-TEST'}}]
    first=asyncio.run(erp.export(profile,command))
    assert first['status']=='unknown' and first['can_export'] and not first['can_edit']
    with pytest.raises(TenantHotOrderError):
        erp.save(profile,{**data,'expected_version':1})
    second=asyncio.run(erp.export(profile,command))
    assert second['status']=='exported' and second['external_number']=='SO-TEST'
    assert asyncio.run(erp.export(profile,command))['external_id']==second['external_id']
    assert provider.await_count==2
    requests=[call for call in provider.await_args_list]
    assert requests[0]==requests[1]
    assert requests[0].args==('POST','sale-orders')
    assert json.dumps(requests[0].kwargs)==json.dumps(requests[1].kwargs)
    assert requests[0].kwargs['json_body']=={'branch_id':branch,'state':'draft',
          'customer_id':data['customer_id'],'stock_id':data['stock_id'],
          'items':[{'product_id':data['lines'][0]['product_id'],'quantity':1.2,'price':0.95}]}
    assert len(requests[0].kwargs['idempotency_key'])==36
    assert 'PRIVATE' not in str(requests)
    with pytest.raises(TenantHotOrderError) as forbidden:
        erp.detail({'tenant_id':B,'telegram_id':22},ident)
    assert forbidden.value.status==404


def test_after_ambiguous_send_reconnect_cannot_repeat_to_different_branch(isolated):
    db,profile,data,branch,provider=isolated
    saved=erp.save(profile,data)
    command={'order_id':data['order_id'],'expected_version':saved['version']}
    provider.side_effect=CrmProviderError('Lost reply',status=503)
    assert asyncio.run(erp.export(profile,command))['status']=='unknown'
    db.execute("""UPDATE saas_tenant_integrations SET metadata=jsonb_set(metadata,'{branch_id}',to_jsonb(%s::text))
        WHERE (tenant_id,provider)=(%s,'beinsystems')""",(str(uuid4()),A)); db.commit()
    view=erp.detail(profile,data['order_id'])
    assert view['configured'] and not view['can_export'] and not view['connection_matches']
    with pytest.raises(erp.OrderErpError) as caught:
        asyncio.run(erp.export(profile,command))
    assert caught.value.code=='erp_connection_changed'
    assert provider.await_count==1


def test_definite_rejection_allows_new_version_but_unknown_followed_by_422_does_not(isolated):
    db,profile,data,branch,provider=isolated
    ident=data['order_id']
    erp.save(profile,data)
    provider.side_effect=[CrmProviderError('Invalid',status=422),CrmProviderError('Timeout',status=503),
                          CrmProviderError('Invalid',status=422)]
    rejected=asyncio.run(erp.export(profile,{'order_id':ident,'expected_version':1}))
    assert rejected['status']=='rejected' and rejected['can_edit'] and not rejected['can_export']
    assert erp.save(profile,{**data,'expected_version':1})['version']==2
    edit={'order_id':ident,'expected_version':2}
    assert asyncio.run(erp.export(profile,edit))['status']=='unknown'
    assert asyncio.run(erp.export(profile,edit))['status']=='unknown'
    a,b,c=provider.await_args_list
    assert a.kwargs['idempotency_key']!=b.kwargs['idempotency_key']==c.kwargs['idempotency_key']
    assert b.kwargs==c.kwargs


def test_catalog_branch_paging_and_product_projection(isolated):
    db,profile,data,branch,provider=isolated
    selected=data['lines'][0]['product_id']
    available={'id':selected,'name':'Widget','price':'99.00','buy_price':'2.50',
               'resolved_price':'0.95','stock_available':'0','stock_on_hand':'8','default_code':'SKU'}
    provider.side_effect=[{'data':[available,{'id':str(uuid4()),'name':'No branch price','price':'9.0'},
                                   {'id':str(uuid4()),'name':'Hidden','branch_pricing':{'is_available':False}}],
                           'links':{'next':'https://untrusted.invalid/not-followed'}},
                          {'data':available}]
    page=asyncio.run(erp.catalog(profile,{'relation':'erp_catalog','page':'2','q':'Widget'}))
    assert page=={'products':[{'id':selected,'name':'Widget','price':'0.95','stock_available':'0','sku':'SKU','barcode':'','unit_name':''},
        {'id':page['products'][1]['id'],'name':'No branch price','price':None,'stock_available':None,
         'sku':'','barcode':'','unit_name':''}],'has_next':True}
    p=asyncio.run(erp.catalog(profile,{'relation':'erp_product','product_id':selected}))
    assert p['product']==page['products'][0]
    assert provider.await_args_list[0].args==('GET','products')
    assert provider.await_args_list[0].kwargs['params']=={'filter[branch_id]':branch,'page':2,'per_page':25,'query':'Widget'}
    with pytest.raises(erp.OrderErpError):
        asyncio.run(erp.catalog(profile,{'relation':'erp_partners'}))
    assert provider.await_count==2


@pytest.mark.parametrize('values',[[],[{'unexpected':'field'}],[{'product_id':str(uuid4()),'price':'1','quantity':'0'}],
    [{'product_id':str(uuid4()),'price':True,'quantity':'1'}],[{'product_id':str(uuid4()),'price':'1.11111','quantity':'1'}]])
def test_strict_line_payload(values):
    with pytest.raises(TenantHotOrderError):
        erp._lines(values)


def test_old_unknown_send_cannot_repeat_past_local_retry_window(isolated):
    db,profile,data,branch,provider=isolated
    erp.save(profile,data)
    command={'order_id':data['order_id'],'expected_version':1}
    provider.side_effect=CrmProviderError('Lost reply',status=503)
    assert asyncio.run(erp.export(profile,command))['can_export']
    db.execute("UPDATE saas_hot_order_erp SET first_attempt_at=now()-interval '16 minutes' WHERE order_id=%s", (data['order_id'],))
    db.commit()
    view=erp.detail(profile,data['order_id'])
    assert view['status']=='unknown' and not view['can_export'] and view['retry_expired']
    with pytest.raises(erp.OrderErpError) as exc:
        asyncio.run(erp.export(profile,command))
    assert exc.value.code=='erp_retry_expired'
    assert provider.await_count==1


@pytest.mark.parametrize('branch_known', [True, False])
def test_without_configured_branch_uses_authoritative_warehouse_or_omits_branch(isolated, branch_known):
    db,profile,data,_,provider=isolated
    branch = str(uuid4()) if branch_known else None
    db.execute("""UPDATE saas_tenant_integrations SET metadata='{}'::jsonb
      WHERE tenant_id=%s AND provider='beinsystems'""", (profile['tenant_id'],))
    assert erp.detail(profile,data['order_id'])['requires_warehouse']
    stock_id = data['stock_id']
    product_id = data['lines'][0]['product_id']
    warehouse = {'id':stock_id,'name':'Warehouse 2','branch_id':branch,'branch_name':'Branch 2'}
    other = {'id':str(uuid4()),'name':'Warehouse 1','branch_id':str(uuid4()),'branch_name':'Branch 1'}
    sent_id = str(uuid4())
    provider.side_effect = [
        {'data':[other,warehouse]},
        {'data':warehouse},
        {'data':[{'id':product_id,'name':'Item','resolved_price':'22'}]},
        {'data':warehouse},
        CrmProviderError('timed out',status=503),
        {'data':{'id':sent_id,'name':'SO2','state':'draft'}},
    ]
    choices=asyncio.run(erp.catalog(profile,{'relation':'erp_stocks','order_id':data['order_id']}))
    assert len(choices['stocks'])==2 and choices['stocks'][1]['branch_name']=='Branch 2'
    assert 'filter[branch_id]' not in provider.await_args_list[0].kwargs['params']
    page=asyncio.run(erp.catalog(profile,{'relation':'erp_catalog','order_id':data['order_id'],'stock_id':stock_id}))
    assert page['products'][0]['price']=='22'
    params=provider.await_args_list[2].kwargs['params']
    assert params.get('filter[branch_id]')==branch
    order=erp.save(profile,{**data,'branch_id':other['branch_id']})
    assert order['requires_warehouse']
    command={'order_id':data['order_id'],'expected_version':1}
    assert asyncio.run(erp.export(profile,command))['status']=='unknown'
    assert asyncio.run(erp.export(profile,command))['status']=='exported'
    first,last=provider.await_args_list[-2:]
    assert first==last
    body=last.kwargs['json_body']
    assert body['stock_id']==stock_id and body['customer_id']==data['customer_id'] and body['state']=='draft'
    assert body.get('branch_id')==branch
    assert ('branch_id' in body)==branch_known


def test_warehouse_outside_scope_does_not_save_or_send(isolated):
    db,profile,data,_,provider=isolated
    db.execute("""UPDATE saas_tenant_integrations SET metadata='{}'::jsonb
      WHERE tenant_id=%s AND provider='beinsystems'""", (profile['tenant_id'],))
    provider.side_effect = CrmProviderError('not accessible',status=403)
    with pytest.raises(erp.OrderErpError,match='anbarı'):
        erp.save(profile,data)
    assert erp.detail(profile,data['order_id'])['version']==0
    assert provider.await_args.args==('GET','stocks/'+data['stock_id'])
