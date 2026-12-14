import json
from uuid import uuid4

import pytest

import tenant_hot_order_card as card
import tenant_hot_orders as orders
from tenant_crm_relation_identity import current_binding
from tenant_kommo_board_provenance import digest
from tenant_scoped_access_store import read_access_profile
from test_order_deal_links import command, deal_workspace
from test_tenant_support_inbox import A, B, CA, PROFILE, database, db


def records(db):
    contact, company, outsider = [str(uuid4()) for _ in range(3)]
    db.execute("""INSERT INTO saas_crm_native_companies(id,tenant_id,name)
        VALUES(%s,%s,'Operator company'),(%s,%s,'Other company')""",(company,A,outsider,B))
    db.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,company_id,phone)
        VALUES(%s,%s,'CRM client',%s,'+994501234567')""",(contact,A,company))
    db.commit()
    with db.cursor() as cur:
        owner=read_access_profile(cur,A,11)
    return owner,{'contact_id':contact,'company_id':company},outsider


def test_card_uses_real_references_and_separate_price(deal_workspace, db, monkeypatch):
    monkeypatch.setattr(card,'_connect',lambda:db)
    owner,customer,outsider=records(db)
    deal=deal_workspace[0]
    db.execute("UPDATE saas_crm_native_deals SET budget='259.10',contact_id=%s WHERE tenant_id=%s AND id=%s",
               (customer['contact_id'],A,deal['id']))
    db.commit()
    inherited=orders.create_order(owner,command(deal=deal))
    assert inherited['price']=='259.10'
    assert inherited['client_name']=='CRM client'
    with db.cursor() as cur:
        cur.execute('SELECT contact_id::text,company_id::text FROM saas_hot_orders WHERE id=%s',(inherited['id'],))
        assert cur.fetchone()==customer
    db.execute("UPDATE saas_crm_native_deals SET budget='300' WHERE tenant_id=%s AND id=%s",(A,deal['id']))
    db.commit()
    assert card.detail(PROFILE,inherited['id'])['order']['price']=='259.10'
    order=orders.create_order(owner,command(deal=deal,customer=customer,price='42.80',client_name='Wrong name',phone='+12223334444',due_date='2026-12-31'))
    detail=card.detail(PROFILE,order['id'])
    assert detail['contact']=={'id':customer['contact_id'],'label':'CRM client'}
    assert detail['company']['id']==customer['company_id'] and detail['deal']['id']==deal['id']
    assert detail['order']['client_name']=='CRM client'
    assert detail['order']['price']=='42.80' and detail['order']['reward_amount']=='0.00'
    assert detail['order']['phone']=='+994501234567'
    assert detail['order']['due_date']=='2026-12-31'
    assert 'contact_id' not in detail['order'] and 'company_id' not in detail['order']
    db.execute("""INSERT INTO saas_crm_native_contact_conversations(tenant_id,provider,channel_id,conversation_id,contact_id)
        VALUES(%s,'connect',%s,'client',%s)""",(A,CA,customer['contact_id']))
    db.commit()
    assert [row['conversation_id'] for row in card.customer_dialogs(PROFILE,order['id'])]==['client']
    with pytest.raises(orders.TenantHotOrderError) as rejected:
        orders.create_order(owner,command(customer={'company_id':outsider},price='15'))
    assert rejected.value.status==404
    assert orders.list_orders(owner)['total']==2


def test_edit_legacy_order_checks_version_and_rights(deal_workspace, db, monkeypatch):
    monkeypatch.setattr(card,'_connect',lambda:db)
    owner,customer,_=records(db)
    legacy=orders.create_order(owner,command())
    assert 'price' not in card.detail(PROFILE,legacy['id'])['order']
    payload={'order_id':legacy['id'],'request_id':str(uuid4()),'expected_updated_at':legacy['updated_at'],
             'description':'Edited','address':'','phone':'','priority':'urgent','price':'123.45',
             'customer':customer,'deal':deal_workspace[0],'due_date':'2026-12-31'}
    first=card.update(PROFILE,payload)
    assert first==card.update(PROFILE,payload)
    assert first['due_date']=='2026-12-31'
    assert first['price']=='123.45' and first['reward_amount']==legacy['reward_amount']
    assert card.detail(PROFILE,legacy['id'])['deal']['id']==deal_workspace[0]['id']
    with pytest.raises(orders.TenantHotOrderError) as conflict:
        card.update(PROFILE,{**payload,'request_id':str(uuid4()),'price':'90'})
    assert conflict.value.status==409
    with pytest.raises(orders.TenantHotOrderError) as foreign:
        card.detail({'tenant_id':B,'telegram_id':22},legacy['id'])
    assert foreign.value.status==404
    db.execute("UPDATE saas_hot_orders SET status='completed' WHERE tenant_id=%s AND id=%s",(A,legacy['id']))
    db.commit()
    with pytest.raises(orders.TenantHotOrderError) as denied:
        card.update(PROFILE,{**payload,'expected_updated_at':first['updated_at']})
    assert denied.value.status==403


def test_kommo_inherits_only_verified_current_mappings(deal_workspace, db, monkeypatch):
    monkeypatch.setattr(card,'_connect',lambda:db)
    owner, customer, _ = records(db)
    deal = {'source':'kommo','id':'1234'}
    raw = {'_embedded':{'contacts':[{'id':11},{'id':12,'is_main':True}],'companies':[{'id':13}]}}
    db.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,account_domain,connected_at)
        VALUES(%s,'kommo_manual','connected','orders.kommo.com',now())""", (A,))
    db.execute("INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,name,raw) VALUES(%s,1234,'Kommo deal',%s::jsonb)",
               (A,json.dumps(raw)))
    with db.cursor() as cur:
        binding = current_binding(cur,A)
    db.execute("""INSERT INTO saas_crm_board_provenance
        (tenant_id,resource,external_id,account_id,connection_generation,raw_digest,source_revision)
        VALUES(%s,'leads',1234,%s,%s,%s,'revision')""",(A,binding.account_id,binding.connection_generation,digest(raw)))
    for kind,external_id in (('contact','12'),('company','13')):
        db.execute("""INSERT INTO saas_crm_relation_identities
            (tenant_id,provider,account_id,connection_generation,entity_type,internal_id,external_id,provenance,evidence_id)
            VALUES(%s,'kommo',%s,%s,%s,%s,%s,'imported','fixture')""",
            (A,binding.account_id,binding.connection_generation,kind,customer[kind+'_id'],external_id))
    db.commit()
    saved = orders.create_order(owner,command(deal=deal,customer={}))
    assert saved['client_name']=='CRM client'
    db.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
        VALUES(gen_random_uuid(),%s,1234,'exact','Kommo','incoming','Direct history'),
              (gen_random_uuid(),%s,1234,'connect','Connect:synthetic','incoming','Wrong source'),
              (gen_random_uuid(),%s,1234,'other','Kommo','incoming','Other tenant')""", (A,A,B))
    db.commit()
    query={'order_id':saved['id'],'deal_id':deal['id']}
    assert [m['external_id'] for m in card.kommo_history(PROFILE,query)['messages']]==['exact']
    with pytest.raises(orders.TenantHotOrderError) as mismatch:
        card.kommo_history(PROFILE,{**query,'deal_id':'1235'})
    assert mismatch.value.status==404
    with pytest.raises(orders.TenantHotOrderError) as foreign:
        card.kommo_history({'tenant_id':B,'telegram_id':22},query)
    assert foreign.value.status in (403,404)
    with db.cursor() as cur:
        cur.execute('SELECT contact_id::text,company_id::text FROM saas_hot_orders WHERE id=%s',(saved['id'],))
        assert cur.fetchone()==customer
    db.execute("UPDATE saas_crm_board_provenance SET connection_generation='older' WHERE tenant_id=%s",(A,))
    db.commit()
    unlinked = orders.create_order(owner,command(deal=deal,customer={},client_name=''))
    standalone = orders.create_order(owner,command(customer={},client_name=''))
    for order in (unlinked,standalone):
        assert order['client_name'].startswith('Sifariş #')
        with db.cursor() as cur:
            cur.execute('SELECT contact_id,company_id FROM saas_hot_orders WHERE id=%s',(order['id'],))
            assert cur.fetchone()=={'contact_id':None,'company_id':None}

def test_order_links_operator_account_without_creating_crm_company(deal_workspace, db, monkeypatch):
    import tenant_task_operator_company as company

    owner, _, _ = records(db)
    order = orders.create_order(owner,command())
    route = ('order',order['id'])
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    monkeypatch.setenv('BEINSYSTEMS_DIALOG_OPERATOR_CHOOSER_ENABLED','true')
    monkeypatch.setattr(company.operator,'_connect',lambda:db)
    monkeypatch.setattr(company,'current_operator_company',lambda cur,tenant,profile,value:value)
    credentials = {'generation':'test','connection_instance_id':str(uuid4())}

    def live(profile,target,term,*,authorize,**options):
        with db.cursor() as cur:
            authorize(cur,profile,target)
        return A,11,'active',credentials,[term]

    def fence(cur,profile,target,*args,authorize):
        authorize(cur,profile,target)

    monkeypatch.setattr(company.chooser,'_read_live',live)
    monkeypatch.setattr(company.chooser,'_fenced_local',fence)
    monkeypatch.setattr(company.chooser,'_assert_fresh',lambda *args:None)
    assert company.binding(PROFILE,route)['company_id'] is None
    assert company.select(PROFILE,route,term='account-1')['accounts']==[{'account':'account-1'}]
    saved = company.select(PROFILE,route,term='account-1',choice=True)['binding']
    assert company.binding(PROFILE,route)==saved
    assert saved['operator_account']=='account-1'
    with db.cursor() as cur:
        cur.execute("SELECT count(*) AS total FROM saas_crm_native_companies WHERE tenant_id=%s",(A,))
        assert cur.fetchone()['total']==1
    with pytest.raises(company.operator.OperatorError):
        company.select(PROFILE,route,term='other',choice=True,expected=None)
    assert company.unlink(PROFILE,route,saved['company_id'])['binding']['company_id'] is None

def test_responsible_choice_persists_and_rejects_foreign_member(deal_workspace, db, monkeypatch):
    monkeypatch.setattr(card,'_connect',lambda:db)
    owner, _, _ = records(db)
    order = orders.create_order(owner,command(responsible_id='11'))
    assert order['responsible_id']=='11'
    assignee=card.detail(PROFILE,order['id'])['order']
    assert assignee['responsible_id']=='11'
    assert assignee['responsible_name']
    assert orders.list_orders(owner,order_id=order['id'])['orders'][0]['responsible_name']==assignee['responsible_name']
    assert any(person['id']=='11' for person in card.assignees(PROFILE,order['id']))
    data={'order_id':order['id'],'request_id':str(uuid4()),'expected_updated_at':order['updated_at'],
          'description':'Assignment update','address':'','price':'','responsible_id':'22'}
    with pytest.raises(orders.TenantHotOrderError) as foreign:
        card.update(PROFILE,data)
    assert foreign.value.status==409
    assert card.detail(PROFILE,order['id'])['order']['responsible_id']=='11'
    saved = card.update(PROFILE,{**data,'responsible_id':''})
    assert saved['responsible_id'] is None
    assert saved['priority']==order['priority']
