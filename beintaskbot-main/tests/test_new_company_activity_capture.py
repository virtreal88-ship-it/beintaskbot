from datetime import timedelta
import json
from uuid import uuid4

from test_crm_native_companies import company_db
from test_new_company_priority import _configure, _today
from test_tenant_support_inbox import A, B, database, db
from tenant_crm_native_companies import create_company
from tenant_crm_native_contacts import create_contact, change_contact_company_membership
from tenant_new_company_activity_store import TENANT_ENV, enqueue_crm_event, migrate


def test_native_task_capture_exact_dedup_and_explicit_company_precedence(company_db, monkeypatch):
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
        cur.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,contact_id,company_id)
            VALUES(%s,%s,'Local only',11,%s,%s)
            RETURNING id,updated_at,status,responsible_id""", (A,ident,person['id'],old['id']))
        row = cur.fetchone()
        enqueue_crm_event(cur,A,'task',None,row,created=True)
        cur.execute("SELECT count(*) AS n FROM saas_new_company_activity_events")
        assert cur.fetchone()['n'] == 0
        cur.execute("""UPDATE saas_crm_native_tasks SET company_id=NULL,updated_at=clock_timestamp()
                      WHERE tenant_id=%s AND id=%s RETURNING id,updated_at,status,responsible_id""",(A,ident))
        row = cur.fetchone()
        enqueue_crm_event(cur,A,'task',None,row,created=True)
        enqueue_crm_event(cur,A,'task',None,row,created=True)
        enqueue_crm_event(cur,B,'task',None,row,created=True)
        enqueue_crm_event(cur,A,'task',row,{**row,'status':'completed'},completed=True)
        enqueue_crm_event(cur,A,'deal',None,row,created=True)
        cur.execute("SELECT recipient_id,kind,changes,bell_state,telegram_state FROM saas_new_company_activity_events")
        assert cur.fetchall() == [{'recipient_id':11,'kind':'task','changes':['created'],
                                  'bell_state':'pending','telegram_state':'pending'}]


def test_bell_and_only_verified_private_telegram_claim(company_db, monkeypatch):
    import tenant_notification_center as center
    import tenant_platform_core
    from tenant_new_company_activity_delivery import finish, next_event
    from tenant_telegram_binding import _schema
    from tenant_proactive_risk_schema import ensure_schema
    ensure_schema(company_db)

    monkeypatch.setenv(TENANT_ENV,A)
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:company_db)
    monkeypatch.setattr(center,'_connect',lambda:company_db)
    _configure(company_db,A,[])
    young=create_company(A,'Synthetic young',work_started_on=_today(company_db).isoformat())
    ident=str(uuid4())
    with company_db.cursor() as cur:
        migrate(cur)
        _schema(cur)
        cur.execute("UPDATE saas_tenants SET modules=modules||'{\"tasks\":true}'::jsonb WHERE id=%s", (A,))
        cur.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name) VALUES(%s,'p','Pipeline')", (A,))
        cur.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s,'p','s','Stage')", (A,))
        cur.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,company_id)
          VALUES(%s,%s,'PRIVATE DO NOT SEND',11,%s) RETURNING id,updated_at""",(A,ident,young['id']))
        row=cur.fetchone()
        enqueue_crm_event(cur,A,'task',None,row,created=True)
        risks=[str(uuid4()),str(uuid4()),str(uuid4())]
        for risk, source_kind, source_id in zip(risks, ('crm_task','crm_task','linear'), (ident,str(uuid4()),str(uuid4()))):
            cur.execute("""INSERT INTO saas_proactive_risk_alert_events
              (id,tenant_id,recipient_id,source_kind,source_id,rule_id,source_scope,source_version,alert_fingerprint)
              VALUES(%s,%s,11,%s,%s,'fixture','scope','v1',%s)""",(risk,A,source_kind,source_id,risk))
            cur.execute("""INSERT INTO saas_tenant_notifications(id,tenant_id,telegram_id,event_key,title,body)
              VALUES(%s,%s,11,%s,'Risk fixture','')""",(str(uuid4()),A,'proactive_risk:'+risk))
        cur.execute("""INSERT INTO saas_tenant_notifications(id,tenant_id,telegram_id,event_key,title,body)
            VALUES(%s,%s,11,'ai_handoff:old','Excluded fixture','')""",(str(uuid4()),A))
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
    assert listing['unread_count']==2
    all_rows=center.listing(profile,'all')['notifications']
    assert sorted(x['event_key'].split(':',1)[0] for x in all_rows)==['new_company_activity','proactive_risk']
    assert any(x['event_key']=='proactive_risk:'+risks[0] for x in all_rows)
    notice,=listing['notifications']
    assert 'PRIVATE' not in notice['title']+notice['body']
    assert center.listing({'tenant_id':B,'telegram_id':22},'new_company')['notifications']==[]
    with company_db.cursor() as cur:
        cur.execute("UPDATE saas_crm_native_tasks SET archived_at=now() WHERE tenant_id=%s AND id=%s",(A,ident))
    company_db.commit()
    assert center.listing(profile,'all')['notifications']==[]



def test_operator_only_new_company_enqueues_with_current_generation(company_db, monkeypatch):
    from tenant_beinsystems_operator_access import PROVIDER

    monkeypatch.setenv(TENANT_ENV, A)
    _configure(company_db, A, [])
    young = create_company(A, 'New Operator company', work_started_on=_today(company_db).isoformat())
    person = create_contact(A, 'Existing customer')
    change_contact_company_membership(A, person['id'], young['id'], unlink=False, actor_id=11)
    instance = str(uuid4())
    ref = {'account': 'synthetic-young', 'instance_id': instance, 'generation': 'live'}
    with company_db.cursor() as cur:
        migrate(cur)
        cur.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata)
          VALUES(%s,%s,'connected',%s::jsonb)""",
                    (A, PROVIDER, json.dumps({'connection_instance_id':instance,'generation':'live'})))
        cur.execute("""INSERT INTO saas_beinsystems_operator_company_imports
          (tenant_id,external_account,company_id,created_by,updated_by,last_seen_connection_instance_id,last_seen_generation)
          VALUES(%s,%s,%s,11,11,%s,'live')""",(A, ref['account'], young['id'], instance))
        variants = [ref, {**ref,'generation':'stale'}, {**ref,'account':'unknown'},
                    {**ref,'instance_id':str(uuid4())}]
        expected = None
        for pos, item in enumerate(variants):
            ident = str(uuid4())
            cur.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,contact_id,operator_company_ref)
                VALUES(%s,%s,'Synthetic Operator task',11,%s,%s::jsonb) RETURNING id,updated_at""",
                        (A, ident, person['id'], json.dumps(item)))
            enqueue_crm_event(cur, A, 'task', None, cur.fetchone(), created=True)
            if pos == 0:
                expected = ident
        cur.execute("SELECT record_id::text AS record_id FROM saas_new_company_activity_events")
        assert cur.fetchall() == [{'record_id':expected}]


def test_real_native_risk_producer_revalidates_and_delivers_only_owner_bell(company_db, monkeypatch):
    import tenant_notification_center as center
    import tenant_platform_core
    import tenant_proactive_risk_delivery as delivery
    import tenant_proactive_risk_store as risk_store
    from tenant_new_company_risks import migrate as risk_migrate, SCOPE
    from tenant_proactive_risk_schema import ensure_schema

    monkeypatch.setenv(TENANT_ENV,A)
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:company_db)
    monkeypatch.setattr(center,'_connect',lambda:company_db)
    monkeypatch.setattr(delivery,'_connect',lambda:company_db)
    monkeypatch.setattr(risk_store,'_connect',lambda:company_db)
    ensure_schema(company_db)
    _configure(company_db,A,[])
    young=create_company(A,'New risk company',work_started_on=_today(company_db).isoformat())
    old=create_company(A,'Old risk company',work_started_on=(_today(company_db)-timedelta(days=30)).isoformat())
    ids=[str(uuid4()) for _ in range(6)]
    with company_db.cursor() as cur:
        migrate(cur)
        risk_migrate(cur)
        cur.execute("""UPDATE saas_tenants SET modules=modules||'{"tasks":true}'::jsonb WHERE id=%s""",(A,))
        cur.execute("""INSERT INTO saas_new_company_risk_scan(tenant_id,baseline)
          VALUES(%s,now()-interval '1 hour')""",(A,))
        for i,ident in enumerate(ids):
            cur.execute("""INSERT INTO saas_crm_native_tasks
                (tenant_id,id,text,responsible_id,company_id,due_at,status,updated_at)
                VALUES(%s,%s,%s,11,%s,now()+interval '1 hour',%s,now()-%s::interval)""",
                (A,ident,'PRIVATE outage example' if i != 5 else 'routine status text',
                 (old if i==1 else young)['id'],'completed' if i==2 else 'open','2 hours' if i==3 else '0 seconds'))
    company_db.commit()
    assert delivery.expand_events() == 2
    assert delivery.expand_events() == 0
    with company_db.cursor() as cur:
        cur.execute("""SELECT source_id,recipient_id FROM saas_proactive_risk_alert_events WHERE source_scope=%s""",(SCOPE,))
        assert {(row['source_id'],row['recipient_id']) for row in cur.fetchall()} == {(ids[0],11),(ids[4],11)}
        cur.execute("SELECT channel,status FROM saas_proactive_risk_alert_deliveries")
        assert cur.fetchall()==[{'channel':'internal','status':'delivered'}]*2
        cur.execute("SELECT * FROM saas_proactive_risk_alert_events WHERE source_scope=%s AND source_id=%s",(SCOPE,ids[4]))
        event=cur.fetchone()
        owner=delivery._owner_profile(cur,A,11)
        assert delivery.current_finding(cur,event,owner)
        assert risk_store.alert_detail(owner,str(event['id']))['source_id']==ids[4]
        cur.execute("UPDATE saas_crm_native_tasks SET status='completed' WHERE tenant_id=%s AND id=%s",(A,ids[4]))
        assert delivery.current_finding(cur,event,owner) is None
    company_db.commit()
    rows=center.listing({'tenant_id':A,'telegram_id':11},'all')['notifications']
    notice,=rows
    assert notice['event_key'].startswith('proactive_risk:') and 'PRIVATE' not in notice['body']
    assert not center.listing({'tenant_id':B,'telegram_id':22},'all')['notifications']
