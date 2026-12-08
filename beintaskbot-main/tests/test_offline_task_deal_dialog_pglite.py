"""Exact retained task-to-deal dialogue on isolated PostgreSQL/WASM."""
import json
from uuid import uuid4

import pytest
from test_deal_dialog_links_pglite import (A, CA, CONTACT, LEAD, PHONE, PROFILE, TEXT,
    sale, ready, db, database, capture, gateway, pilot, managed, staged_source, active, setup, command, confirm_whatsapp, consume, kommo_deal, open_phone, phone_event)

import tenant_dialog_compose_api as api
from tenant_crm_relation_identity import current_binding
from tenant_deal_dialog_links import attach
from tenant_kommo_board_provenance import digest
from tenant_kommo_local_state import migrate
from tenant_linear_policy import TenantLinearError
from tenant_task_customer import migrate as migrate_customer
from tenant_task_deal_binding import migrate as migrate_relation


def test_linked_deal_only_no_stale_routes_after_relink(sale, monkeypatch):
    db, reference = sale
    monkeypatch.setattr(api, '_connect', lambda:db)
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    confirm_whatsapp(db)
    consume(phone_event(reference))
    page = open_phone(db)
    saved = attach(PROFILE,command(page))
    route = {key:page['dialog'][key] for key in ('lead_id','channel_id','conversation_id')}
    request = {**route, 'lead_id':str(route['lead_id'])}
    kommo_deal(db,lead='918')  # The same Kommo contact, but no linked correspondence.
    native = str(uuid4())
    task = '911'
    with db.cursor() as cur:
        migrate(cur); migrate_customer(cur); migrate_relation(cur)
        binding = current_binding(cur,A)
        cur.execute("UPDATE saas_crm_native_contacts SET phone=%s WHERE tenant_id=%s::uuid AND id=%s::uuid",('+'+PHONE,A,CONTACT))
        cur.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
          VALUES(%s::uuid,'18','Test sales','{"provider":"kommo"}'),(%s::uuid,'native-proven','Native','{}')
          ON CONFLICT DO NOTHING""",(A,A))
        cur.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
          VALUES(%s::uuid,'native-proven','new','New')""",(A,))
        cur.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,contact_id,channel_id,conversation_id)
          VALUES(%s::uuid,%s::uuid,'Exact native deal','native-proven','new',%s::uuid,%s::uuid,%s)""",
          (native,A,CONTACT,route['channel_id'],route['conversation_id']))
        for actor in (71,72):
            cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
              VALUES(%s::uuid,%s,'manager','Manager','[]')""",(A,actor))
        grants={'deals':{'view':'all'},'tasks':{'view':'all'},'dialogs':{'view':'self'},'customers':{'view':'all'}}
        cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
          VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",
          (A,json.dumps({str(i):{'pipeline_ids':['18','native-proven'],'access_scopes':grants} for i in (71,72)})))
        cur.execute("""INSERT INTO saas_dialog_source_members(tenant_id,provider,source_id,employee_id,updated_by)
          VALUES(%s::uuid,'connect',%s::uuid,71,11)""",(A,CA))
        for ident, lead in ((task, LEAD),('912','918')):
            raw={'id':int(ident),'entity_id':int(lead),'entity_type':'leads'}
            cur.execute("""INSERT INTO saas_crm_tasks(tenant_id,kommo_task_id,kommo_lead_id,text,raw)
             VALUES(%s::uuid,%s,%s,'Task',%s::jsonb)""",(A,int(ident),int(lead),json.dumps(raw)))
            stamp=digest(raw)
            cur.execute("""INSERT INTO saas_crm_board_provenance(tenant_id,resource,external_id,account_id,
             connection_generation,raw_digest,source_revision) VALUES(%s::uuid,'tasks',%s,%s,%s,%s,%s)""",
             (A,int(ident),binding.account_id,binding.connection_generation,stamp,
              digest({'binding':vars(binding),'resource':'tasks','id':ident,'raw':stamp})))
        cur.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid AND provider='kommo'",(A,))
    db.commit()
    manager={'tenant_id':A,'telegram_id':71}
    denied={'tenant_id':A,'telegram_id':72}
    listing=api._kommo_task_dialogs(manager,task)
    assert listing['compose_phone']=='' and len(listing['dialogs'])==1
    inherited=listing['dialogs'][0]
    assert inherited['deal_link_id']==saved['link_id']
    former={**request,'task_deal_history_key':inherited['task_deal_history_key']}
    assert [item['body'] for item in api._kommo_task_dialogs(manager,task,former)['messages']]==[TEXT]
    assert not api._kommo_task_dialogs(manager,'912')['dialogs']
    assert not api._kommo_task_dialogs(denied,task)['dialogs']
    with pytest.raises(TenantLinearError):
        api._kommo_task_dialogs(denied,task,former)
    db.commit()

    def relink(source, ref, scope):
        db.execute("""INSERT INTO saas_crm_task_deal_bindings(tenant_id,task_source,task_ref,task_account,task_generation,
          revision,deal_source,deal_ref,deal_account,deal_generation,changed_by)
          VALUES(%s::uuid,'kommo',%s,%s,%s,%s::uuid,%s,%s,%s,%s,11)
          ON CONFLICT(tenant_id,task_source,task_ref,task_account,task_generation) DO UPDATE
          SET revision=EXCLUDED.revision,deal_source=EXCLUDED.deal_source,deal_ref=EXCLUDED.deal_ref,
               deal_account=EXCLUDED.deal_account,deal_generation=EXCLUDED.deal_generation""",
          (A,task,binding.account_id,binding.connection_generation,str(uuid4()),source,ref,*scope))
        db.commit()

    relink(None,None,(None,None))
    assert not api._kommo_task_dialogs(manager,task)['dialogs']
    with pytest.raises(TenantLinearError):
        api._kommo_task_dialogs(manager,task,former)
    relink('kommo','918',(binding.account_id,binding.connection_generation))
    assert not api._kommo_task_dialogs(manager,task)['dialogs']

    relink('native',native,('',''))
    native_route=api._kommo_task_dialogs(manager,task)['dialogs'][0]
    assert native_route['task_deal_history_key'] != former['task_deal_history_key']
    assert not native_route.get('deal_link_id')
    with pytest.raises(TenantLinearError):
        api._kommo_task_dialogs(manager,task,former)
    native_request={**request,'task_deal_history_key':native_route['task_deal_history_key']}
    assert [item['body'] for item in api._kommo_task_dialogs(manager,task,native_request)['messages']]==[TEXT]

    with db.cursor() as cur:
        cur.execute("""INSERT INTO saas_crm_task_customer_overrides(tenant_id,source,task_ref,account_id,connection_generation,
          edit_revision,contact_selected,linked_contact_id) VALUES(%s::uuid,'kommo',%s,%s,%s,%s::uuid,TRUE,%s::uuid)""",
          (A,task,binding.account_id,binding.connection_generation,str(uuid4()),CONTACT))
        api._link_deal_dialog(cur,A,{'deal_source':'kommo_task','deal_id':task},
             (CONTACT,PHONE,binding.account_id,binding.connection_generation),route)
    db.commit()
    direct=api._kommo_task_dialogs(manager,task)['dialogs']
    assert len(direct)==1 and not direct[0].get('task_deal_history_key')
    assert api._kommo_task_dialogs(manager,task,request)['messages'][0]['body']==TEXT
    with pytest.raises(TenantLinearError):
        api._kommo_task_dialogs(manager,task,native_request)
