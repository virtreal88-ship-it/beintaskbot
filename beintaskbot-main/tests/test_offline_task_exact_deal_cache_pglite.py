"""Offline task reads only the exact deal cache with independent ACLs."""
import json
from uuid import uuid4
import pytest

from test_deal_dialog_links_pglite import (A,B,CA,LEAD,PROFILE,
    sale,ready,db,database,capture,gateway,pilot,managed,staged_source,active,setup,kommo_deal)
import tenant_chat_history_store as store
from tenant_crm_relation_identity import current_binding
from tenant_kommo_board_provenance import digest
from tenant_kommo_local_state import migrate
from tenant_linear_policy import TenantLinearError
from tenant_task_deal_binding import migrate as migrate_link


def test_exact_deal_cache_uses_deal_acl_not_dialog_permission_and_reproves_each_page(sale,monkeypatch):
    db,_=sale
    monkeypatch.setattr(store,'_connect',lambda:db)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    kommo_deal(db,lead='918')
    task='621'
    def relink(cur,binding,new):
        cur.execute("""INSERT INTO saas_crm_task_deal_bindings(tenant_id,task_source,task_ref,task_account,task_generation,
          revision,deal_source,deal_ref,deal_account,deal_generation,changed_by)
          VALUES(%s::uuid,'kommo',%s,%s,%s,%s::uuid,%s,%s,%s,%s,11)
          ON CONFLICT(tenant_id,task_source,task_ref,task_account,task_generation) DO UPDATE SET
          revision=EXCLUDED.revision,deal_source=EXCLUDED.deal_source,deal_ref=EXCLUDED.deal_ref,
          deal_account=EXCLUDED.deal_account,deal_generation=EXCLUDED.deal_generation""",
          (A,task,binding.account_id,binding.connection_generation,str(uuid4()),'kommo' if new else None,
           new,binding.account_id if new else None,binding.connection_generation if new else None))
    with db.cursor() as cur:
        migrate(cur); migrate_link(cur)
        binding=current_binding(cur,A)
        cur.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
           VALUES(%s::uuid,'18','Sales','{"provider":"kommo"}') ON CONFLICT DO NOTHING""",(A,))
        for actor in (71,72,73):
            cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
               VALUES(%s::uuid,%s,'manager','Synthetic employee','[]')""",(A,actor))
        scope={'tasks':{'view':'all'},'deals':{'view':'all'},'dialogs':{'view':'none'}}
        cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
          VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",
          (A,json.dumps({'71':{'pipeline_ids':['18'],'access_scopes':scope},
                        '72':{'pipeline_ids':['18'],'access_scopes':{**scope,'deals':{'view':'none'}}},
                        '73':{'pipeline_ids':['18'],'access_scopes':{**scope,'tasks':{'view':'none'}}}})))
        raw={'id':int(task),'entity_type':'leads','entity_id':918}
        cur.execute("""INSERT INTO saas_crm_tasks(tenant_id,kommo_task_id,kommo_lead_id,text,raw)
            VALUES(%s::uuid,%s,918,'Synthetic task',%s::jsonb)""",(A,int(task),json.dumps(raw)))
        stamp=digest(raw)
        cur.execute("""INSERT INTO saas_crm_board_provenance(tenant_id,resource,external_id,account_id,connection_generation,
           raw_digest,source_revision) VALUES(%s::uuid,'tasks',%s,%s,%s,%s,%s)""",(A,int(task),binding.account_id,
            binding.connection_generation,stamp,digest({'binding':vars(binding),'resource':'tasks','id':task,'raw':stamp})))
        relink(cur,binding,LEAD)
        cur.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel,body,created_at,happened_at)
           SELECT gen_random_uuid(),%s::uuid,%s,'old-cache-'||i,'incoming','TikTok','cached '||i,
             '2026-11-27T00:00:00Z'::timestamptz,'2026-11-27T00:00:00Z'::timestamptz+i*interval '1 minute'
           FROM generate_series(1,52) i""",(A,int(LEAD)))
        for tenant,lead,channel,body in ((A,LEAD,'connect:'+CA,'stray Connect'),(A,'918','Kommo','other deal'),(B,LEAD,'Kommo','other tenant')):
            cur.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel,body)
               VALUES(%s::uuid,%s::uuid,%s,%s,'incoming',%s,%s)""",
               (str(uuid4()),tenant,int(lead),body,channel,body))
        cur.execute("UPDATE saas_tenant_integrations SET status='not_connected',account_domain='',connected_at=NULL WHERE tenant_id=%s::uuid AND provider='kommo'",(A,))
    db.commit()
    actor={'tenant_id':A,'telegram_id':71}
    route=store.task_kommo_page(actor,task)['dialogs'][0]
    assert route['provider']=='kommo' and route['lead_id']==LEAD
    proof=route['task_deal_cache_key']
    first=store.task_kommo_page(actor,task,proof)
    result=store.page(actor,LEAD,limit=50)
    assert first['messages']==result['messages']
    assert first['next_cursor'] and first['dialog']==route
    older=store.task_kommo_page(actor,task,proof,first['next_cursor'])
    assert not older['has_more']
    assert all(m['body'].startswith('cached ') for m in older['messages'])
    assert len(first['messages'])+len(older['messages'])==53
    assert not any(item['body'] in ('stray Connect','other tenant','other deal') for item in first['messages'])
    for person in ({'tenant_id':A,'telegram_id':72},{'tenant_id':A,'telegram_id':73},{'tenant_id':B,'telegram_id':22}):
        with pytest.raises(TenantLinearError):
            store.task_kommo_page(person,task,proof)
    db.commit()
    with db.cursor() as cur:
        relink(cur,binding,'918')
    db.commit()
    with pytest.raises(TenantLinearError):
        store.task_kommo_page(actor,task,proof,first['next_cursor'])
    assert store.task_kommo_page(actor,task)['dialogs'][0]['lead_id']=='918'
    db.commit()
    with db.cursor() as cur:
        relink(cur,binding,None)
    db.commit()
    with pytest.raises(TenantLinearError):
        store.task_kommo_page(actor,task)
    db.commit()
    with db.cursor() as cur:
        relink(cur,binding,LEAD)
        cur.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,conversation_kind)
          VALUES(%s::uuid,%s::uuid,'conflicting-connect',%s,'contact')""",(A,CA,int(LEAD)))
    db.commit()
    with pytest.raises(TenantLinearError):
        store.task_kommo_page(actor,task)


    # The independently authorized direct archive still works after an exact
    # purge, but stale task associations/cursors must not gain that fallback.
    from tenant_retained_kommo_chat_scope import capture, migrate as migrate_archive_scope
    monkeypatch.setenv('CRM_RETAINED_KOMMO_CHAT_TENANT', A)
    db.rollback()
    with db.cursor() as cur:
        migrate_archive_scope(cur)
        cur.execute("DELETE FROM saas_connect_conversations WHERE tenant_id=%s::uuid AND conversation_id='conflicting-connect'",(A,))
        cur.execute("""SELECT account_id,raw_digest FROM saas_crm_board_provenance
            WHERE tenant_id=%s::uuid AND resource='leads' AND external_id=%s""",(A,int(LEAD)))
        source=cur.fetchone()
        revision=digest({'binding':vars(binding),'resource':'leads','id':LEAD,'raw':source['raw_digest']})
        cur.execute("""UPDATE saas_crm_board_provenance SET source_revision=%s
            WHERE tenant_id=%s::uuid AND resource='leads' AND external_id=%s""",(revision,A,int(LEAD)))
        capture(cur,A,11,lead=int(LEAD),account=source['account_id'],revision=revision)
        cur.execute("DELETE FROM saas_crm_board_provenance WHERE tenant_id=%s::uuid AND resource='leads' AND external_id=%s",(A,int(LEAD)))
        cur.execute("DELETE FROM saas_crm_deals WHERE tenant_id=%s::uuid AND kommo_lead_id=%s",(A,int(LEAD)))
    db.commit()
    assert store.page(actor,LEAD,limit=50)['messages']==first['messages']
    with pytest.raises(TenantLinearError):
        store.task_kommo_page(actor,task,proof,first['next_cursor'])
