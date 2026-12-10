from uuid import uuid4

import pytest

import tenant_hot_order_card as card
import tenant_hot_orders as orders
from tenant_scoped_access_store import read_access_profile
from test_order_deal_links import command, deal_workspace
from test_tenant_support_inbox import A, B, CA, PROFILE, database, db


def records(db):
    contact, company, outsider = [str(uuid4()) for _ in range(3)]
    db.execute("""INSERT INTO saas_crm_native_companies(id,tenant_id,name)
        VALUES(%s,%s,'Operator company'),(%s,%s,'Other company')""",(company,A,outsider,B))
    db.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,company_id)
        VALUES(%s,%s,'CRM client',%s)""",(contact,A,company))
    db.commit()
    with db.cursor() as cur:
        owner=read_access_profile(cur,A,11)
    return owner,{'contact_id':contact,'company_id':company},outsider


def test_card_uses_real_references_and_separate_price(deal_workspace, db, monkeypatch):
    monkeypatch.setattr(card,'_connect',lambda:db)
    owner,customer,outsider=records(db)
    deal=deal_workspace[0]
    db.execute("UPDATE saas_crm_native_deals SET budget='259.10' WHERE tenant_id=%s AND id=%s",(A,deal['id']))
    db.commit()
    inherited=orders.create_order(owner,command(deal=deal,customer=customer))
    assert inherited['price']=='259.10'
    db.execute("UPDATE saas_crm_native_deals SET budget='300' WHERE tenant_id=%s AND id=%s",(A,deal['id']))
    db.commit()
    assert card.detail(PROFILE,inherited['id'])['order']['price']=='259.10'
    order=orders.create_order(owner,command(deal=deal,customer=customer,price='42.80',client_name='Wrong name'))
    detail=card.detail(PROFILE,order['id'])
    assert detail['contact']=={'id':customer['contact_id'],'label':'CRM client'}
    assert detail['company']['id']==customer['company_id'] and detail['deal']['id']==deal['id']
    assert detail['order']['client_name']=='CRM client'
    assert detail['order']['price']=='42.80' and detail['order']['reward_amount']=='0.00'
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
             'customer':customer,'deal':deal_workspace[0]}
    first=card.update(PROFILE,payload)
    assert first==card.update(PROFILE,payload)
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
