from datetime import timedelta
from uuid import uuid4

from test_crm_native_companies import company_db
from test_new_company_priority import _configure, _today
from test_tenant_support_inbox import A, B, database, db
from tenant_crm_native_companies import create_company
from tenant_crm_native_contacts import create_contact, change_contact_company_membership
from tenant_new_company_activity_store import TENANT_ENV, enqueue_crm_event, migrate


def test_native_deal_capture_exact_dedup_and_explicit_company_precedence(company_db, monkeypatch):
    monkeypatch.setenv(TENANT_ENV, A)
    _configure(company_db, A, [])
    today = _today(company_db)
    young = create_company(A, 'New', work_started_on=today.isoformat())
    old = create_company(A, 'Expired', work_started_on=(today-timedelta(days=30)).isoformat())
    person = create_contact(A, 'Linked without a conversation')
    change_contact_company_membership(A, person['id'], old['id'], unlink=False, actor_id=11)
    change_contact_company_membership(A, person['id'], young['id'], unlink=False, actor_id=11)
    ident = str(uuid4())
    with company_db.cursor() as cur:
        migrate(cur)
        cur.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name) VALUES(%s,'p','Pipeline')", (A,))
        cur.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s,'p','s','Stage')", (A,))
        cur.execute("""INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id,contact_id,company_id)
            VALUES(%s,%s,'Local only','p','s',%s,%s)
            RETURNING id,updated_at,stage_id,responsible_id""", (A,ident,person['id'],old['id']))
        row = cur.fetchone()
        enqueue_crm_event(cur,A,'deal',None,row,created=True)
        cur.execute("SELECT count(*) AS n FROM saas_new_company_activity_events")
        assert cur.fetchone()['n'] == 0
        cur.execute("""UPDATE saas_crm_native_deals SET company_id=NULL,updated_at=clock_timestamp()
                      WHERE tenant_id=%s AND id=%s RETURNING id,updated_at,stage_id,responsible_id""",(A,ident))
        row = cur.fetchone()
        enqueue_crm_event(cur,A,'deal',None,row,created=True)
        enqueue_crm_event(cur,A,'deal',None,row,created=True)
        enqueue_crm_event(cur,B,'deal',None,row,created=True)
        enqueue_crm_event(cur,A,'deal',row,{**row,'text':'Not a material change'})
        cur.execute("SELECT recipient_id,kind,changes,bell_state,telegram_state FROM saas_new_company_activity_events")
        assert cur.fetchall() == [{'recipient_id':11,'kind':'deal','changes':['created'],
                                  'bell_state':'pending','telegram_state':'pending'}]


def test_bell_and_only_verified_private_telegram_claim(company_db, monkeypatch):
    import tenant_notification_center as center
    import tenant_platform_core
    from tenant_new_company_activity_delivery import finish, next_event
    from tenant_telegram_binding import _schema

    monkeypatch.setenv(TENANT_ENV,A)
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:company_db)
    monkeypatch.setattr(center,'_connect',lambda:company_db)
    _configure(company_db,A,[])
    young=create_company(A,'Synthetic young',work_started_on=_today(company_db).isoformat())
    ident=str(uuid4())
    with company_db.cursor() as cur:
        migrate(cur)
        _schema(cur)
        cur.execute("UPDATE saas_tenants SET modules=modules||'{\"deals\":true}'::jsonb WHERE id=%s", (A,))
        cur.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name) VALUES(%s,'p','Pipeline')", (A,))
        cur.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s,'p','s','Stage')", (A,))
        cur.execute("""INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id,company_id)
          VALUES(%s,%s,'PRIVATE DO NOT SEND','p','s',%s) RETURNING id,updated_at""",(A,ident,young['id']))
        row=cur.fetchone()
        enqueue_crm_event(cur,A,'deal',None,row,created=True)
        cur.execute("""INSERT INTO saas_tenant_telegram_bindings(tenant_id,actor_id,chat_id)
          VALUES(%s,11,41001)""", (A,))
    company_db.commit()
    item=next_event(A)
    assert item['send'] is True and item['recipient_id']==41001
    assert 'PRIVATE' not in item['text']
    finish(item,'unknown')
    assert next_event(A) is None
    profile={'tenant_id':A,'telegram_id':11}
    listing=center.listing(profile,'new_company')
    assert listing['priority_available'] is True
    assert listing['unread_count']==1
    notice,=listing['notifications']
    assert 'PRIVATE' not in notice['title']+notice['body']
    assert center.listing({'tenant_id':B,'telegram_id':22},'new_company')['notifications']==[]
    with company_db.cursor() as cur:
        cur.execute("UPDATE saas_crm_native_deals SET archived_at=now() WHERE tenant_id=%s AND id=%s",(A,ident))
    company_db.commit()
    assert center.listing(profile,'new_company')['notifications']==[]
