"""Load bounded saved notes only for authorized outer deal-card pages."""
import asyncio
import json
import logging
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from test_kommo_board_provenance_postgres import board,seed,source
from test_tenant_support_inbox import A,B,PROFILE,db,database
from tenant_crm_repository import CRMRepository
from tenant_crm_native_deal_api import handler as native_handler
import tenant_crm_native_deals as native
from tenant_deal_api import DealApiContext,handlers
from tenant_deal_last_note import kommo_previews
from tenant_kommo_local_state import migrate,write
from tenant_policy import TenantPolicy


async def _request(handler,path,query):
    app=web.Application()
    app.router.add_get(path,handler)
    async with TestClient(TestServer(app)) as http:
        request=await http.get(path,params=query)
        assert request.status==200,await request.text()
        return await request.json()


def test_native_list_uses_latest_visible_exact_note_not_deleted_or_unrelated(db,monkeypatch):
    monkeypatch.setattr(native,'_connect',lambda:db)
    deal, other, blank=map(str,(uuid4(),uuid4(),uuid4()))
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s::uuid,'last-note-p')",(A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s::uuid,'last-note-p','new','New')",(A,))
    for key,title in ((deal,'First deal'),(other,'Other deal'),(blank,'No notes')):
        db.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id)
           VALUES(%s::uuid,%s::uuid,%s,'last-note-p','new')""",(key,A,title))
    events=[
        (A,deal,'crm_deal_note',{'text':'prior'},0),
        (A,deal,'crm_deal_note',{'text':'Visible updated content'+'A'*300},1),
        (A,deal,'crm_deal_note',{'text':'hidden deleted','deleted':True},2),
        (A,deal,'crm_deal_note',{'text':25},3),
        (A,deal,'crm_deal_edit_note',{'text':'not a note'},4),
        (B,deal,'crm_deal_note',{'text':'other tenant secret'},5),
        (A,other,'crm_deal_note',{'text':'Other note'},6),
    ]
    for tenant,ref,action,value,order in events:
        db.execute("""INSERT INTO saas_tenant_audit_events(id,tenant_id,action,entity_type,entity_id,payload,created_at)
           VALUES(%s::uuid,%s::uuid,%s,'native_deal',%s,%s::jsonb,
             '2026-11-27T00:00:00Z'::timestamptz+%s*interval '1 minute')""",
           (str(uuid4()),tenant,action,ref,json.dumps(value),order))
    db.commit()
    session={**PROFILE,'active':True,'role':'owner','tenant_status':'active','modules':{'deals':True}}
    route=native_handler(lambda _:session,'https://synthetic-crm.test',logging.getLogger(__name__))
    payload=asyncio.run(_request(route,'/api/platform/crm/native/deals',{'pipeline_id':'last-note-p'}))
    rows={row['id']:row['last_note'] for row in payload['deals']}
    assert rows[deal]=={'text':('Visible updated content'+'A'*300)[:240]}
    assert rows[other]['text']=='Other note'
    assert rows[blank] is None


def test_kommo_list_preview_uses_feed_acl_and_exact_saved_state(board,monkeypatch):
    import tenant_platform_core
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:board)
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','1')
    profiles={}
    for actor,pipes in ((71,['20']),(72,['21'])):
        board.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
           VALUES(%s::uuid,%s,'manager','Employee','[]')""",(A,actor))
        profiles[str(actor)]={'pipeline_ids':pipes,'access_scopes':{'deals':{'view':'all','update':'none'}}}
    board.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",
      (A,json.dumps(profiles)))
    for pipeline in ('20','21'):
        board.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
          VALUES(%s::uuid,%s,'Synthetic pipeline','{"provider":"kommo"}') ON CONFLICT DO NOTHING""",(A,pipeline))
    board.commit()
    raw,proof=seed(board,'leads',{'id':12,'name':'Retained','pipeline_id':20,'status_id':201,'updated_at':1})
    board.execute("UPDATE saas_crm_deals SET pipeline_id=20,status_id=201 WHERE tenant_id=%s::uuid AND kommo_lead_id=12",(A,))
    with board.cursor() as cur:
        migrate(cur)
        write(cur,proof.binding,'leads',12,{
          'crm_notes':{'local':{'id':'local','text':'Local record','created_at':'2026-11-27T00:01:00+00:00'}},
          'crm_imported_notes':{'10':{'id':'10','text':'Unedited imported','created_at':1795737900},
                                '11':{'id':'11','text':'Deleted imported secret','created_at':1795739000}},
          'crm_note_overrides':{'10':{'id':'10','text':'Edited import','created_at':1795737900},
                                '11':{'id':'11','deleted':True}}})
    board.commit()
    owner={**PROFILE,'role':'owner','active':True}
    staff={**owner,'role':'manager','telegram_id':71}
    denied={**staff,'telegram_id':72}
    repo=CRMRepository(lambda:board,lambda conn:None)
    row={'tenant_id':A,'kommo_lead_id':12,'pipeline_id':20,'status_id':201,'raw':raw}
    # Connected previews use only saved local notes and never fetch Kommo.
    assert kommo_previews(owner,[row])[0]['last_note']=={'text':'Local record'}
    board.execute("""UPDATE saas_tenant_integrations SET status='not_connected',connected_at=NULL,account_domain=''
       WHERE tenant_id=%s::uuid AND provider IN ('kommo','kommo_manual')""",(A,))
    board.commit()
    class ApiPolicy(TenantPolicy):
        def kommo_pipeline_scope(self):
            return [{'pipeline_id':20,'status_ids':[]}]
    context=DealApiContext(member=lambda _:owner,policy=ApiPolicy,sync_crm=None,sync_status=None,
      list_deals=repo.list_deals,get_deal=None,platform_error=RuntimeError,logger=logging.getLogger(__name__),
      last_notes=kommo_previews)
    payload=asyncio.run(_request(handlers(context)['deals'],'/api/platform/crm/deals',{}))
    found=next(row for row in payload['deals'] if row['kommo_lead_id']==12)
    assert found['last_note']['text']=='Edited import'
    assert kommo_previews(staff,[row])[0]['last_note']==found['last_note']
    assert kommo_previews(denied,[row])[0]['last_note'] is None
    assert kommo_previews(owner,[{**row,'raw':{**raw,'updated_at':2}}])[0]['last_note'] is None
    assert kommo_previews({**owner,'tenant_id':B,'telegram_id':22},[row])[0]['last_note'] is None
    assert kommo_previews(owner,[row,{**row,'tenant_id':B}])[1]['last_note'] is None


def test_native_list_self_scope_never_projects_another_accounts_note(db,monkeypatch):
    monkeypatch.setattr(native,'_connect',lambda:db)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    mine,private=map(str,(uuid4(),uuid4()))
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,81,'manager','Synthetic staff','["deals"]')""",(A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members','{"81":{"access_scopes":{"deals":{"view":"self"}}}}')
        ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,))
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s::uuid,'note-p')",(A,))
    db.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
        VALUES(%s::uuid,'note-p','new','New')""",(A,))
    for ident,actor,text in ((mine,81,'Visible note'),(private,11,'Another employee note')):
        db.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,access_responsible_id)
          VALUES(%s::uuid,%s::uuid,'Synthetic','note-p','new',%s)""",(ident,A,actor))
        db.execute("""INSERT INTO saas_tenant_audit_events(id,tenant_id,action,entity_type,entity_id,payload)
          VALUES(gen_random_uuid(),%s::uuid,'crm_deal_note','native_deal',%s,jsonb_build_object('text',%s::text))""",(A,ident,text))
    db.commit()
    rows=native.list_deals(A,actor_id=81,pipeline_id='note-p')
    assert [(str(row['id']),row['last_note']) for row in rows]==[(mine,{'text':'Visible note'})]
    assert all('last_note' not in row for row in native.list_deals(A,pipeline_id='note-p'))
