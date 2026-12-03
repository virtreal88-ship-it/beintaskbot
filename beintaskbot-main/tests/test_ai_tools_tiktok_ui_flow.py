"""Real browser -> ordinary approval API -> synthetic SQL; no provider/AI calls."""
import asyncio
import json
import logging
import os
from pathlib import Path
from uuid import uuid4

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from test_internal_ai_tools import database, db, workspace, A, AGENT, PROFILE, runtime, live, grant, task_count
from test_ai_crm_tools_sources import configure, seed_trigger, proposals
from tenant_ai_tool_source import tiktok_evidence

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('mode',['proposal','follow-up','reply','phone','existing-deal','existing-deal-stale','existing-deal-denied'])
def test_tiktok_ui_approval_without_deal_and_customer_reply(workspace,monkeypatch,mode):
    from tenant_external_dialog_schema import migrate
    import tenant_ai_agents_api as api
    import tenant_ai_follow_up_store as scenarios
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur:migrate(cur)
    configure(workspace,'tiktok',source)
    existing=mode.startswith('existing-deal')
    if existing:
        from tenant_ai_tool_grants import settings
        settings(PROFILE,AGENT,{'expected_version':0,'grants':{'deal.assign':'approval'}})
        workspace.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s,33,'manager','Synthetic assignee')",(A,))
        workspace.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings) VALUES(%s,'native:sales','{\"provider\":\"beintaskbot\"}')",(A,))
        workspace.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s,'native:sales','open')",(A,))
    elif mode=='phone':
        from tenant_dialog_internal_comments import provision_schema
        from tenant_ai_tool_grants import settings
        with workspace.cursor() as cur:provision_schema(cur)
        workspace.execute('DELETE FROM saas_dialog_internal_comments')
        settings(PROFILE,AGENT,{'expected_version':0,'grants':{'customer.save_phone':'approval'}})
    else:grant()
    route={'kind':'dialog','provider':'tiktok','channel_id':source,'conversation_id':'synthetic.thread'}
    proof={**route,'lead_id':0,'peer_id':'synthetic-peer','source_revision':'synthetic-generation','confirmed_phone':''}
    history={'work':{'state':'accepted','operator':11,'revision':4},
             'messages':[{'message':'m1','body':'Synthetic phone +994700000001' if mode=='phone' else 'Synthetic support request','outgoing':False}]}
    remote={'value':tiktok_evidence(PROFILE,route,history,proof)}
    async def attest(profile,current):
        assert profile['tenant_id']==A and current['conversation_id']==route['conversation_id']
        return remote['value']
    monkeypatch.setattr('tenant_ai_tool_source.read_remote_source',attest)
    monkeypatch.setattr(live,'read_remote_source',attest)
    request_route={**route,'lead_id':0};request_route.pop('kind')
    sequence=None
    deals=[]
    if existing:
        from tenant_crm_native_deals import create_deal
        from tenant_external_dialog_documents import admit_task_route,_link
        for title in ('Synthetic first deal','Synthetic second deal'):
            deal=create_deal(A,title,'native:sales','open',responsible_id=11,actor_id=11,connection=workspace)
            deals.append(str(deal['id']))
            with workspace.cursor() as cur:
                route_row=admit_task_route(cur,A,11,proof)
                _link(cur,A,11,route_row,('deal',str(deal['id'])))
        workspace.commit()
    if mode in ('proposal','phone') or existing:
        trigger=seed_trigger(workspace,['crm_assign_deal' if existing else 'crm_capture_phone' if mode=='phone' else 'crm_create_task'],
                             **({'native_responsible_id':33,'crm_deal_target':'existing'} if existing else {}))
        workspace.commit()
        operations=proposals(workspace,route,'m1',trigger,remote['value'])
        if mode=='phone':assert len(operations)==1 and operations[0]['tool_id']=='customer.save_phone'
    else:
        scenario=str(uuid4())
        scenarios.execute(PROFILE,AGENT,{'action':'save','id':scenario,'expected_version':0,'config':{
            'name':'Synthetic reminder','condition':'Client still waiting','enabled':True,
            'steps':[{'kind':'task.create','delay':1,'unit':'minutes','content':'Synthetic support task'}]}})
        sequence=live.execute(PROFILE,{**request_route,'action':'start','scenario_id':scenario,'scenario_version':1},evidence=remote['value'])['sequences'][0]['id']
        workspace.execute("UPDATE saas_ai_follow_up_live SET last_step_at=now()-interval '2 minutes'")
        workspace.commit()
        live._due_row(workspace,(A,AGENT,sequence,route),evidence=remote['value']);workspace.commit()
        operations=[]
    assert task_count(workspace)==0
    contacts_before=workspace.execute('SELECT id,phone FROM saas_crm_native_contacts ORDER BY id')
    identities_before=workspace.execute('SELECT * FROM saas_connect_direct_identities ORDER BY identity_key')
    workspace.commit()

    async def run():
        origin={}
        app=web.Application()
        async def resource(request):
            kind='tool_operation' if 'operation_id' in request.match_info else 'live_follow_ups'
            return await api.handler(lambda _:PROFILE,origin['url'],logging.getLogger(__name__),kind)(request)
        async def page(_):
            data=json.dumps({'member':PROFILE,'route':request_route,'operations':operations,'mode':mode})
            return web.Response(text='''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>body{max-width:700px;margin:12px;overflow-wrap:anywhere}button,select{min-height:40px;max-width:100%}</style><div id="anchor"></div><button id="reply">Ответ клиента</button><script>window.tenantI18n={language:'ru'};</script><script src="/tools.js"></script><script>
const fixture='''+data+''';const anchor=document.getElementById('anchor');
const request=(path,method,data)=>tenantAITools.dialogRequest(fixture.member,path,method,data);
if(['proposal','phone'].includes(fixture.mode)||fixture.mode.startsWith('existing-deal'))tenantAITools.showOperations(anchor,fixture.operations,request,()=>true);
else tenantAITools.showFollowUps(anchor,fixture.route,request,()=>true);
document.getElementById('reply').onclick=async()=>{await fetch('/fixture/reply',{method:'POST'});tenantAITools.dialogChanged(anchor);};
</script></html>''',content_type='text/html')
        async def reply(_):
            history['messages'].append({'message':'m2','body':'Synthetic reply','outgoing':False})
            remote['value']=tiktok_evidence(PROFILE,route,history,proof)
            workspace.execute('UPDATE saas_ai_follow_up_live SET check_at=now()');workspace.commit()
            live._due_row(workspace,(A,AGENT,sequence,route),evidence=remote['value']);workspace.commit()
            return web.json_response({'success':True})
        async def change_deal(_):
            if mode=='existing-deal-denied':
                from tenant_ai_tool_grants import settings
                settings(PROFILE,AGENT,{'expected_version':1,'grants':{'deal.assign':'denied'}})
            else:
                workspace.execute('UPDATE saas_crm_native_deals SET title=%s WHERE tenant_id=%s AND id=%s',('Synthetic changed deal',A,deals[1]))
                workspace.commit()
            return web.json_response({'success':True})
        app.router.add_post('/fixture/change-deal',change_deal)
        app.router.add_get('/',page)
        app.router.add_get('/tools.js',lambda _:web.FileResponse(ROOT/'docs/tenant-ai-tools.js'))
        app.router.add_post('/api/platform/ai/tool-operations/{operation_id}',resource)
        app.router.add_post('/api/platform/ai/dialogs/follow-ups',resource)
        app.router.add_post('/fixture/reply',reply)
        async with TestServer(app) as server:
            origin['url']=str(server.make_url('/')).rstrip('/')
            env={**os.environ,'AI_TOOLS_FLOW_URL':origin['url'],'AI_TOOLS_FLOW_MODE':mode}
            process=await asyncio.create_subprocess_exec('node',str(ROOT/'tests/ai_tools_tiktok_ui_flow.cjs'),
                cwd=ROOT,env=env,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            stdout,stderr=await asyncio.wait_for(process.communicate(),90)
            assert process.returncode==0,(stdout+stderr).decode(errors='replace')
    asyncio.run(run())
    if existing:
        assert task_count(workspace)==0
        saved=workspace.execute('SELECT id::text,responsible_id FROM saas_crm_native_deals')
        assert len(saved)==2
        assert {row['id']:row['responsible_id'] for row in saved}=={deals[0]:11,deals[1]:33 if mode=='existing-deal' else 11}
        assert workspace.execute('SELECT id,phone FROM saas_crm_native_contacts ORDER BY id')==contacts_before
    elif mode=='phone':
        assert task_count(workspace)==0
        # TikTok notes use the generation-bound external route ID as their
        # internal channel key, rather than pretending the account is Connect.
        note,=workspace.execute('''SELECT n.provider,n.conversation_id,n.note,r.account_id,r.peer_id,r.source_revision,r.confirmed_phone
          FROM saas_dialog_internal_comments n JOIN saas_external_dialog_routes r
            ON n.tenant_id=r.tenant_id AND n.channel_id=r.id::text WHERE n.tenant_id=%s''',(A,))
        assert str(note['account_id'])==source and note['provider']=='tiktok' and note['conversation_id']=='synthetic.thread'
        assert note['peer_id']==proof['peer_id'] and note['source_revision']==proof['source_revision']
        assert note['confirmed_phone']==''
        assert note['note']=='Номер со слов клиента (не подтверждён): +994700000001'
        import tenant_external_dialog_documents as documents
        monkeypatch.setattr(documents,'_connect',lambda:workspace)
        assert [row['note'] for row in documents.operate(PROFILE,proof,{'action':'notes'})['notes']]==[note['note']]
        assert workspace.execute('SELECT id,phone FROM saas_crm_native_contacts ORDER BY id')==contacts_before
        assert workspace.execute('SELECT * FROM saas_connect_direct_identities ORDER BY identity_key')==identities_before
        assert '+994700000001' not in json.dumps(workspace.execute('SELECT arguments,context,result FROM saas_ai_tool_operations'),default=str)
    elif mode!='reply':
        row,=workspace.execute('SELECT origin,deal_id FROM saas_crm_native_tasks')
        assert row['origin']==route and row['deal_id'] is None
        assert task_count(workspace)==1
    else:
        assert task_count(workspace)==0
        row,=workspace.execute('SELECT state,reason FROM saas_ai_follow_up_live')
        assert row=={'state':'stopped','reason':'customer_replied'}
        assert workspace.execute('SELECT state FROM saas_ai_tool_operations')==[{'state':'cancelled'}]

