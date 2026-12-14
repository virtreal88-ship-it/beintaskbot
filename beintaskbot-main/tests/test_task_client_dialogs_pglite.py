"""Real PGlite checks of task/client/dialogue scoping; no external providers."""
import json
from uuid import uuid4
import pytest

from test_deal_dialog_links_pglite import (A,B,CA,CB,CONTACT,PHONE,PROFILE,
    sale,ready,db,database,capture,gateway,pilot,managed,staged_source,active,setup)
import tenant_dialog_compose_api as api
from tenant_crm_relation_identity import current_binding
from tenant_kommo_board_provenance import digest
from tenant_kommo_local_state import migrate
from tenant_linear_policy import TenantLinearError
from tenant_task_customer import migrate as migrate_customer
from tenant_task_deal_binding import migrate as migrate_deal


def test_current_native_and_retained_customer_scopes_routes(sale, monkeypatch):
    db,_=sale
    monkeypatch.setattr(api,'_connect',lambda:db)
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    native, other, duplicate, hidden, wrong_channel = (str(uuid4()) for _ in range(5))
    raw={'id':777,'entity_type':'contacts','entity_id':312}
    requested=str(raw['id'])
    with db.cursor() as cur:
        migrate(cur); migrate_customer(cur); migrate_deal(cur)
        binding=current_binding(cur,A)
        for actor in (71,72):
            cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
                VALUES(%s::uuid,%s,'manager','Employee','[]')""",(A,actor))
        grants={'tasks':{'view':'all'},'dialogs':{'view':'self'},'customers':{'view':'all'}}
        cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
          VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",
          (A,json.dumps({'71':{'kommo_user_id':55,'access_scopes':grants},'72':{'access_scopes':grants}})))
        raw.update(created_by=55)
        cur.execute("""INSERT INTO saas_dialog_source_members(tenant_id,provider,source_id,employee_id,updated_by)
          VALUES(%s::uuid,'connect',%s::uuid,71,11)""",(A,CA))
        cur.execute("""INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,phone)
          VALUES(%s::uuid,%s::uuid,'Other person','+15550000090')""",(A,other))
        cur.execute("UPDATE saas_crm_native_contacts SET phone=%s WHERE tenant_id=%s::uuid AND id=%s::uuid",
                    ('+'+PHONE,A,CONTACT))
        cur.execute("""INSERT INTO saas_crm_native_tasks(id,tenant_id,contact_id,text,responsible_id,created_by)
          VALUES(%s::uuid,%s::uuid,%s::uuid,'Local task',71,71)""",(native,A,CONTACT))
        cur.execute("""INSERT INTO saas_crm_tasks(tenant_id,kommo_task_id,text,raw)
          VALUES(%s::uuid,%s,'Old task',%s::jsonb)""",(A,raw['id'],json.dumps(raw)))
        proof=digest(raw)
        cur.execute("""INSERT INTO saas_crm_board_provenance(tenant_id,resource,external_id,account_id,
          connection_generation,raw_digest,source_revision) VALUES(%s::uuid,'tasks',%s,%s,%s,%s,%s)""",
          (A,raw['id'],binding.account_id,binding.connection_generation,proof,
           digest({'binding':vars(binding),'resource':'tasks','id':requested,'raw':proof})))
        for channel in (hidden,wrong_channel):
            cur.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name) VALUES(%s::uuid,%s::uuid,'Other source')",(A,channel))
        cur.execute("""INSERT INTO saas_dialog_source_members(tenant_id,provider,source_id,employee_id,updated_by)
          VALUES(%s::uuid,'connect',%s::uuid,71,11)""",(A,wrong_channel))
        for tenant,channel,number,lead,mapped in (
            (A,CA,PHONE,10001,None),
            (A,CA,'15550000123',10002,CONTACT),
            (A,CA,'15550000090',10003,other),
            (A,hidden,PHONE,10004,None),
            (A,wrong_channel,PHONE,10005,other),
            (B,CB,PHONE,10006,None),
        ):
            conversation=number+'@s.whatsapp.net'
            cur.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,conversation_kind,last_message_at)
              VALUES(%s::uuid,%s::uuid,%s,%s,'Synthetic','contact',now())""",(tenant,channel,conversation,lead))
            cur.execute("""INSERT INTO saas_connect_direct_identities(tenant_id,connect_channel_id,identity_key,canonical_conversation_id)
              VALUES(%s::uuid,%s::uuid,%s,%s)""",(tenant,channel,conversation,conversation))
            cur.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
              VALUES(%s::uuid,%s::uuid,%s,%s,%s,'incoming',%s)""",
              (str(uuid4()),tenant,lead,'synthetic-'+str(lead),'connect:'+channel,str(lead)))
            if mapped:
                cur.execute("""INSERT INTO saas_crm_native_contact_conversations(tenant_id,provider,channel_id,conversation_id,contact_id)
                  VALUES(%s::uuid,'connect',%s::uuid,%s,%s::uuid)""",(tenant,channel,conversation,mapped))
        cur.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid AND provider='kommo'",(A,))
    db.commit()
    actor={'tenant_id':A,'telegram_id':71}
    denied={'tenant_id':A,'telegram_id':72}
    def request(route):
        return {'channel_id':route['channel_id'],'conversation_id':route['conversation_id'],
                'lead_id':str(route['lead_id']),'task_client_history_key':route['task_client_history_key']}
    expected={10001,10002}
    import tenant_crm_native_contacts as contacts
    monkeypatch.setattr(contacts,'_connect',lambda:db)
    db.execute("""INSERT INTO saas_dialog_workflows
        (tenant_id,channel_id,conversation_id,id,state,operator_id,revision,closed_at)
        VALUES(%s::uuid,%s::uuid,'15550000123@s.whatsapp.net',%s::uuid,'closed',71,2,now())""",
        (A,CA,str(uuid4())))
    db.commit()
    for lead in range(10100, 10131):
        conversation=f'denied-{lead}'
        db.execute("""INSERT INTO saas_connect_conversations
          (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,conversation_kind,last_message_at)
          VALUES(%s,%s,%s,%s,'Synthetic','contact',now()+interval '1 minute')""", (A,hidden,conversation,lead))
        db.execute("""INSERT INTO saas_crm_native_contact_conversations
          (tenant_id,provider,channel_id,conversation_id,contact_id) VALUES(%s,'connect',%s,%s,%s)""",
          (A,hidden,conversation,CONTACT))
        db.execute("""INSERT INTO saas_crm_messages
          (id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
          VALUES(%s,%s,%s,%s,%s,'incoming','Hidden')""", (str(uuid4()),A,lead,conversation,'connect:'+hidden))
    db.commit()
    card_routes=contacts.get_contact(A,CONTACT,actor_id=71,section='dialogs')['data']
    assert sorted(r['lead_id'] for r in card_routes)==sorted(expected)
    native_routes=api._native_task_customer_dialogs(actor,native)['dialogs']
    old_routes=api._kommo_task_dialogs(actor,requested,include_client=True)['dialogs']
    assert {r['lead_id'] for r in native_routes}==expected
    assert {r['lead_id'] for r in old_routes}==expected
    assert not api._native_task_customer_dialogs(denied,native)['dialogs']
    assert not api._kommo_task_dialogs(denied,requested,include_client=True)['dialogs']
    original=request(next(row for row in native_routes if row['lead_id']==10001))
    assert [r['body'] for r in api._native_task_customer_dialogs(actor,native,original)['messages']]==['10001']
    with pytest.raises(TenantLinearError):
        api._native_task_customer_dialogs({'tenant_id':B,'telegram_id':22},native,original)
    db.commit()
    db.execute("""INSERT INTO saas_connect_identity_conflicts(tenant_id,connect_channel_id,conversation_id,event_id,evidence)
      VALUES(%s::uuid,%s::uuid,%s,'synthetic-conflict','{}')""",(A,CA,PHONE+'@s.whatsapp.net'))
    db.commit()
    assert [r['lead_id'] for r in api._native_task_customer_dialogs(actor,native)['dialogs']]==[10002]
    db.execute("""DELETE FROM saas_connect_identity_conflicts WHERE tenant_id=%s::uuid
      AND connect_channel_id=%s::uuid AND conversation_id=%s""",(A,CA,PHONE+'@s.whatsapp.net'))
    db.commit()
    db.execute("""INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,phone)
      VALUES(%s::uuid,%s::uuid,'Duplicate customer',%s)""",(A,duplicate,'00'+PHONE))
    db.commit()
    assert [r['lead_id'] for r in api._native_task_customer_dialogs(actor,native)['dialogs']]==[10002]
    with pytest.raises(TenantLinearError):
        api._native_task_customer_dialogs(actor,native,original)
    db.commit()
    db.execute("UPDATE saas_crm_native_tasks SET contact_id=%s::uuid WHERE id=%s::uuid",(other,native))
    db.execute("""INSERT INTO saas_crm_task_customer_overrides(tenant_id,source,task_ref,account_id,connection_generation,
      edit_revision,contact_selected,linked_contact_id) VALUES(%s::uuid,'kommo',%s,%s,%s,%s::uuid,TRUE,%s::uuid)""",
      (A,requested,binding.account_id,binding.connection_generation,str(uuid4()),other))
    db.commit()
    assert {r['lead_id'] for r in api._native_task_customer_dialogs(actor,native)['dialogs']}=={10003,10005}
    assert {r['lead_id'] for r in api._kommo_task_dialogs(actor,requested,include_client=True)['dialogs']}=={10003,10005}
    with pytest.raises(TenantLinearError):
        api._kommo_task_dialogs(actor,requested,request(old_routes[0]),include_client=True)
    db.commit()
    db.execute("UPDATE saas_crm_native_contacts SET archived_at=now() WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,other))
    db.commit()
    assert not api._native_task_customer_dialogs(actor,native)['dialogs']
    assert not api._kommo_task_dialogs(actor,requested,include_client=True)['dialogs']
    db.execute("UPDATE saas_crm_native_tasks SET contact_id=NULL WHERE id=%s::uuid",(native,))
    db.execute("UPDATE saas_crm_task_customer_overrides SET linked_contact_id=NULL WHERE tenant_id=%s::uuid AND task_ref=%s",(A,requested))
    db.commit()
    assert not api._native_task_customer_dialogs(actor,native)['dialogs']
    assert not api._kommo_task_dialogs(actor,requested,include_client=True)['dialogs']
