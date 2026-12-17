"""Synthetic provider only: the mounted app coordinates with real Instagram SQL access."""
import asyncio
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer

from tenant_mobile_a01_login import Denied, PREFIX
import tenant_mobile_a01_source_actions as actions
import tenant_mobile_a01_sources as sources
from test_tenant_mobile_a01_sources import BEARER, SCOPE
from test_tenant_zernio_staff_access import setup
from test_instagram_automatic_worker import pilot
from test_instagram_work import database, db, workspace, STAFF, OTHER, SOURCE, THREAD, PEER, GENERATION
import tenant_instagram_work as instagram


def test_mounted_instagram_actions_respect_assignment_revision_and_live_bearer(db,workspace,monkeypatch):
    import tenant_instagram_inbox as inbox
    token_other='D'*43
    tokens={BEARER:STAFF,token_other:OTHER}
    rev=instagram.source_revision(SOURCE,GENERATION,PEER)
    posted=[]
    admitted={}
    reads=[]
    workspace['messages']=[{'id':'m1','direction':'incoming','kind':'text','body':'Synthetic latest'}]

    def lock(cur,scope,token):
        assert scope==SCOPE
        if token in tokens:
            return tokens[token]
        raise Denied(401)

    async def raw_page(session,params):
        assert params['thread']==THREAD
        return workspace

    async def account_proof(url,headers,params):
        assert url=='http://fake.invalid' and params=={'known':THREAD,'proof':'1'}
        return {**workspace['dialog'],'thread':THREAD}

    def send(url,headers,cmd):
        assert cmd['thread']==THREAD and cmd['proof']=={'generation':GENERATION,'peer':PEER}
        if cmd.get('read_through'):
            reads.append(cmd['read_through'])
            return {'state':'read'}
        if cmd['request'] not in admitted:
            posted.append(cmd['text'])
            admitted[cmd['request']]=True
        return {'state':'accepted','provider_message_id':'must-not-leak'}

    monkeypatch.setattr(sources,'lock_session',lock)
    monkeypatch.setattr(actions,'lock_session',lock)
    monkeypatch.setattr(sources,'_instagram_request',raw_page)
    monkeypatch.setattr('tenant_instagram_api.target',lambda *a:('http://fake.invalid',{}))
    monkeypatch.setattr(inbox,'_fetch',account_proof)
    monkeypatch.setattr(inbox,'_forward',send)
    monkeypatch.setattr('tenant_instagram_queue.updates.publish',lambda *a:None)
    monkeypatch.setattr(instagram,'is_transfer_online',lambda *a,**kw:True)
    monkeypatch.delenv(actions.enabled.__globals__['WRITE_FLAG'],raising=False)
    import tenant_mobile_a01_work as wa
    connect=lambda:db
    from functools import wraps
    from aiohttp import web
    from tenant_linear_policy import TenantLinearError
    app=web.Application()
    def gate(fn):
        @wraps(fn)
        async def handle(request):
            try:
                return await fn(request,SCOPE)
            except (Denied,TenantLinearError) as exc:
                return web.json_response({'error':'unavailable'},status=exc.status)
        return handle
    sources.register_sources(app,gate=gate,connect=connect)

    def handle(token):
        return sources._seal(SCOPE,token,'instagram','dialog',[SOURCE,THREAD,rev])
    async def exercise():
        async with TestClient(TestServer(app)) as client:
            async def call(kind,payload=None,*,status=200,token=BEARER,path_token=None,extra=None):
                h={'Authorization':'Bearer '+token} if token else {}
                h.update(extra or {})
                p=f"{PREFIX}/sources/instagram/dialogs/{handle(path_token or token or BEARER)}/{kind}"
                if kind=='history':
                    response=await client.get(p,headers=h)
                else:
                    response=await client.post(p,json=payload,headers=h)
                assert response.status==status,await response.text()
                info=await response.json()
                assert 'must-not-leak' not in repr(info)
                return info

            assert 'work' not in await call('history')
            await call('work',{},status=404)
            monkeypatch.setenv(wa.WRITE_FLAG,'true')
            page=await call('history')
            state=page['work']
            assert not reads, 'history must not mark by itself'
            assert (await call('read',{'receipt':page['read_receipt']}))['status']=='read'
            await call('read',{'receipt':page['read_receipt']},token=token_other,status=404)
            assert reads==['m1']
            assert state['can_accept'] and not state['can_reply'] and 'draft_scope' not in state
            first={'request_id':str(uuid4()),'revision':state['revision']}
            await call('work',{**first,'action':'accept'},token=None,status=401)
            await call('work',{**first,'action':'accept'},extra={'Origin':'https://outside.invalid'},status=403)
            await call('work',{**first,'action':'accept'},token=token_other,path_token=BEARER,status=404)
            await call('reply',{**first,'text':'Before accepting'},status=409)
            accepted={**first,'action':'accept'}
            assert (await call('work',accepted))['status']=='ok'
            assert (await call('work',accepted))['status']=='ok'
            assert not posted
            await call('history',token=token_other,status=404)
            await call('reply',{**first,'text':'Stale'},status=409)
            owned=(await call('history'))['work']
            assert owned['can_close'] and owned['can_reply'] and owned['can_dismiss'] and len(owned['draft_scope'])==64
            stale={**workspace['dialog'],'thread':THREAD,'last_incoming':'replacement'}
            async def new_message(*_):
                return stale
            monkeypatch.setattr(inbox,'_fetch',new_message)
            dismiss={'request_id':str(uuid4()),'revision':owned['revision'],'action':'dismiss'}
            await call('work',dismiss,status=409)
            monkeypatch.setattr(inbox,'_fetch',account_proof)
            assert (await call('work',dismiss))['status']=='ok'
            own=(await call('history'))['work']
            assert not own['can_dismiss'] and own['can_reply'] and own['draft_scope']==owned['draft_scope']
            owned=own
            intent={'request_id':str(uuid4()),'revision':owned['revision'],'text':'Synthetic answer'}
            assert (await call('reply',intent))['status']=='sent'
            assert (await call('reply',intent))['status']=='sent'
            assert posted==['Synthetic answer']
            assert (await call('work',{'request_id':str(uuid4()),'revision':own['revision'],'action':'close'}))['status']=='ok'
            closed=(await call('history'))['work']
            assert 'draft_scope' not in closed and closed['can_start']
            assert (await call('work',{'request_id':str(uuid4()),'revision':closed['revision'],'action':'start'}))['status']=='ok'
            restarted=(await call('history'))['work']
            assert restarted['draft_scope']!=own['draft_scope']
            intent['revision']=restarted['revision']
            async def revoke(url,headers,params):
                tokens.pop(BEARER)
                return await account_proof(url,headers,params)
            monkeypatch.setattr(inbox,'_fetch',revoke)
            await call('reply',{**intent,'request_id':str(uuid4())},status=401)
            assert posted==['Synthetic answer']
            tokens[BEARER]=STAFF
            monkeypatch.setattr(inbox,'_fetch',account_proof)
            assert restarted['can_transfer']
            options=await call('transfer-targets',{'revision':restarted['revision']})
            recipient=next(t for t in options['targets'] if t['name']=='Staff 38')
            transfer={'request_id':str(uuid4()),'revision':restarted['revision'],'action':'transfer',
                      'target':recipient['id']}
            await call('work',{**transfer,'revision':owned['revision']},status=409)
            assert (await call('work',transfer))['status']=='ok'
            await call('history',status=404)
            new_owner=(await call('history',token=token_other))['work']
            assert new_owner['can_reply'] and new_owner['draft_scope']!=restarted['draft_scope']
    asyncio.run(exercise())


def test_native_tiktok_reuses_exact_pwa_outbox_and_rejects_revoked_bearer(setup,monkeypatch):
    import json
    from aiohttp import web
    from datetime import datetime, timezone
    import tenant_zernio_staff_reply as staff
    import tenant_zernio_outbox as outbox
    from tenant_zernio_staff_send_pilot import migrate_retirement
    from tenant_zernio_unread import provision
    from tenant_zernio_staff_access import apply_work
    from test_tenant_zernio_client import Response
    from test_tenant_zernio_direct_actions import config
    from test_tenant_zernio_staff_access import _actor, _auth
    from test_tenant_mobile_a01_sources import _register
    from tenant_mobile_a01_work import WRITE_FLAG
    from test_tenant_zernio_review import AGENT, DDL
    import tenant_zernio_review_api as review
    import tenant_zernio_review_state as review_state

    db,receiver,_=setup
    env={**config(receiver.incarnation),'TIKTOK_PILOT_ENABLED':'0','RAILWAY_DEPLOYMENT_ID':str(uuid4()),
         'ZERNIO_TIKTOK_DIRECT_API_KEY':'synthetic-credential','ZERNIO_TIKTOK_STAFF_WORK_ENABLED':'1',
         'ZERNIO_TIKTOK_STAFF_READ_ENABLED':'1',staff.FLAG:'1',staff.IMAGE_FLAG:'1',WRITE_FLAG:'true'}
    for k,v in env.items():
        monkeypatch.setenv(k,v)
    scope=staff.configured_scope(env)
    monkeypatch.setenv('BEINONE_A01_DRAFT_ENABLED','true')
    monkeypatch.setenv('AI_AGENTS_ENABLED','1')
    monkeypatch.setenv(review_state.FLAG,'1')
    monkeypatch.setenv(review.SCOPE_PIN,review.scope_sha256(scope))
    monkeypatch.setattr('tenant_ai_crm_tool_runtime.plans_enabled',lambda *a:False)
    def review_authority(cur,profile,cfg,thread,rev,work_rev,env):
        subject,latest,when=staff._claim(cur,profile,cfg,thread,rev,work_rev)
        return (scope.tenant_id,subject.actor,{'manual_text_only':True},AGENT),latest['platform_message_id'],when
    monkeypatch.setattr(review,'_authority',review_authority)
    thread='new'
    fence=str(uuid4())
    actor=_auth(31)
    with db.cursor() as cur:
        outbox.migrate(cur);migrate_retirement(cur);provision(cur);cur.execute(DDL.read_text())
        outbox.enable_after_cutover(cur,*scope.scope,legacy_fence_receipt=fence,
                                    archive_manifest_digest='a'*64,verify_legacy_fence=lambda *_:True)
        cur.execute("""INSERT INTO saas_zernio_tiktok_staff_retirement
                VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,'synthetic',%s,true,true,true)""",
                    (fence,*scope.scope,scope.account_id,env['RAILWAY_DEPLOYMENT_ID'],str(uuid4()),datetime.now(timezone.utc)))
        principal=_actor(cur,scope,31)
        revision=principal.revision(thread)
        apply_work(cur,principal,thread,expected_revision=revision,action='accept',expected_work_revision=1)
    db.commit()
    key=[scope.source_id,scope.incarnation,thread,revision]
    path=sources._seal(SCOPE,BEARER,'tiktok','dialog',key)
    state=sources._seal(SCOPE,BEARER,'tiktok','work',[sources._marker(SCOPE,BEARER,'tiktok',key),2,revision])
    sent=[]
    images=[]
    revoked=False
    revoke_on_identity=False
    def lock(cur,a01,token):
        if revoked or token!=BEARER:
            raise Denied(401)
        return actor
    monkeypatch.setattr(sources,'lock_session',lock)
    monkeypatch.setattr(actions,'lock_session',lock)
    def context(connect,a01,token,source):
        assert source=='tiktok'
        return lock(None,a01,token), key[:2]
    monkeypatch.setattr(actions,'_context',context)
    monkeypatch.setattr(sources,'_context',context)
    import tenant_mobile_a01_source_reads as reads
    monkeypatch.setattr(reads,'_context',context)
    original=staff.route
    class Provider:
        def request(self,method,url,**kwargs):
            nonlocal revoked
            if method=='POST':
                if 'json' in kwargs:
                    sent.append(kwargs['json']['message'])
                else:
                    images.append(kwargs['data'])
                value={'success':True,'data':{'messageId':f'sensitive-id-{len(sent)+len(images)}','conversationId':thread}}
            else:
                if revoke_on_identity:
                    revoked=True
                value={'data':{'id':thread,'accountId':scope.account_id,'platform':'tiktok',
                               'status':'active','participantId':'native-contact'}}
            return Response(body=json.dumps(value).encode())
    monkeypatch.setattr(staff,'route',lambda **kwargs:original(**{**kwargs,'connection':lambda:db,
                                                              'session':Provider()}))
    async def exercise():
        nonlocal revoke_on_identity
        async with TestClient(TestServer(_register(connect=lambda:db))) as client:
            endpoint=f'{PREFIX}/sources/tiktok/dialogs/{path}/reply'
            headers={'Authorization':'Bearer '+BEARER}
            page=await client.get(endpoint.replace('/reply','/history'),headers=headers)
            assert page.status==200,await page.text()
            report=await page.json()
            assert report['work']['can_reply'] and len(report['work']['draft_scope'])==64
            assert report['work']['can_attach'] and report['work']['attachment_types']==['image/jpeg','image/png']
            assert report['work']['ai_state_action']=='enable'
            review_endpoint=endpoint.replace('/reply','/ai-state')
            change={'revision':report['work']['ai_state_revision'],'action':'enable'}
            assert (await client.post(review_endpoint,json={**change,'action':'draft'},headers=headers)).status==400
            assert (await client.post(review_endpoint,json={**change,'action':'pause'},headers=headers)).status==409
            enabled_review=await client.post(review_endpoint,json=change,headers=headers)
            assert enabled_review.status==200,await enabled_review.text()
            assert await enabled_review.json()=={'status':'ok','active':True}
            again=await client.post(review_endpoint,json=change,headers=headers)
            assert again.status==409,await again.text()
            refreshed=await (await client.get(endpoint.replace('/reply','/history'),headers=headers)).json()
            assert refreshed['work']['ai_state_action']=='pause'
            paused=await client.post(review_endpoint,json={'revision':refreshed['work']['ai_state_revision'],
                                    'action':'pause'},headers=headers)
            assert paused.status==200,await paused.text()
            assert await paused.json()=={'status':'ok','active':False}
            assert sent==[]
            assert not db.execute('SELECT 1 FROM saas_zernio_tiktok_dialog_reads')
            read=await client.post(endpoint.replace('/reply','/read'),json={'receipt':report['read_receipt']},headers=headers)
            assert read.status==200,await read.text()
            assert await read.json()=={'status':'read','unread_count':0}
            data={'request_id':str(uuid4()),'revision':state,'text':'Synthetic signed TikTok reply'}
            assert (await client.post(endpoint,json=data)).status==401
            for _ in range(2):
                result=await client.post(endpoint,json=data,headers=headers)
                assert result.status==200,await result.text()
                assert await result.json()=={'status':'sent','request_id':data['request_id']}
            assert sent==[data['text']]
            from aiohttp import FormData
            upload_id=str(uuid4())
            def form(blob, mime='image/png', **extra):
                f=FormData()
                f.add_field('intent',json.dumps({'request_id':upload_id,'revision':state,**extra}))
                f.add_field('file',blob,filename='demo.png',content_type=mime)
                return f
            upload=endpoint.replace('/reply','/media')
            assert (await client.post(upload,headers=headers,data=form(b'fake-image'))).status==400
            assert (await client.post(upload,headers=headers,data=form(b'text',text='caption'))).status==400
            assert not images
            img=b'\x89PNG\r\n\x1a\nexact sample'
            for _ in range(2):
                result=await client.post(upload,headers=headers,data=form(img))
                assert result.status==200,await result.text()
                assert await result.json()=={'status':'sent','request_id':upload_id}
            assert len(images)==1
            assert any(h.get('name')=='file' and value==img for h,_,value in images[0]._fields)
            monkeypatch.setenv(staff.IMAGE_FLAG,'0')
            assert (await client.post(upload,headers=headers,data=form(img))).status==404
            assert len(images)==1
            revoke_on_identity=True
            denied=await client.post(endpoint,json={**data,'request_id':str(uuid4())},headers=headers)
            assert denied.status==401,await denied.text()
            assert sent==[data['text']]
    asyncio.run(exercise())


def test_native_site_actions_use_widget_lifecycle_and_confirmed_provider_route(db,monkeypatch):
    import json
    from datetime import datetime, timezone
    from aiohttp import web
    from functools import wraps
    import tenant_operator_widget as widget
    import tenant_beinsystems_operator as op
    import tenant_operator_widget_queue as queue
    import tenant_operator_widget_sync as sync
    import tenant_operator_widget_transport as provider
    import tenant_dialog_lifecycle as lifecycle
    import tenant_dialog_internal_comments as comments
    from tenant_mobile_a01_work import WRITE_FLAG
    from tenant_linear_policy import TenantLinearError
    from test_operator_widget import CHAT, CREDENTIALS, PROFILE
    from test_tenant_support_inbox import A

    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    monkeypatch.setenv('BEINSYSTEMS_WIDGET_QUEUE_ENABLED','true')
    monkeypatch.setenv(WRITE_FLAG,'true')
    monkeypatch.setattr(op,'_connect',lambda:db)
    monkeypatch.setattr(op,'_credentials',lambda tenant:CREDENTIALS)
    monkeypatch.setattr(queue,'widget_allowed',lambda profile,*args,**kwargs:profile['tenant_id']==A)
    monkeypatch.setattr(queue,'_reply_block',lambda *a,**kw:'')
    monkeypatch.setattr(widget,'_post',lambda path,body,credentials:[CHAT])
    monkeypatch.setattr(widget,'widget_sender',lambda cur,tenant,creds:{**creds,'widget_login':'fixture'})
    sent=[]
    def fake_send(credential,row,text,req_id):
        assert row['id']==15
        sent.append(text)
        return {'state':'saved','message_id':'synthetic-only'}
    monkeypatch.setattr(provider,'send_reply',fake_send)

    session={'tenant_id':A,'telegram_id':11}
    def lock(cur,scope,token):
        if token!=BEARER:
            raise Denied(401)
        return session
    monkeypatch.setattr(sources,'lock_session',lock)
    monkeypatch.setattr(actions,'lock_session',lock)
    instance=CREDENTIALS['connection_instance_id']
    ident=widget._hash([CHAT['client_id']])
    key=[instance,15,ident]
    cur=db.cursor()
    cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name)
                   VALUES(%s,47,'operator','Widget recipient')""",(A,))
    lifecycle.migrate(cur)
    comments.provision_schema(cur)
    cur.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
        VALUES(%s,'active',now(),true,1)""",(A,))
    cur.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata)
        VALUES(%s,'beinsystems_operator','connected',%s::jsonb)""",
        (A,json.dumps({k:v for k,v in CREDENTIALS.items() if k!='token'})))
    sync.snapshot(cur,A,CREDENTIALS,widget._routes([CHAT],CREDENTIALS),'integration')
    cur.execute("SELECT * FROM saas_widget_dialogs WHERE "+sync.KEY,(A,*key))
    sync.ingest(cur,cur.fetchone(),[{'id':'1','name':'','sender':'client','text':'Synthetic',
             'created_at':datetime.now(timezone.utc).isoformat(),'attachment':False}],False)
    db.commit()
    app=web.Application()
    def gate(fn):
        @wraps(fn)
        async def wrapped(request):
            try:
                return await fn(request,SCOPE)
            except (Denied,TenantLinearError) as exc:
                return web.json_response({'error':'unavailable'},status=exc.status)
        return wrapped
    sources.register_sources(app,gate=gate,connect=lambda:db)
    path=sources._seal(SCOPE,BEARER,'site','dialog',key)
    p=f'{PREFIX}/sources/site/dialogs/{path}'
    async def exercise():
        async with TestClient(TestServer(app)) as http:
            headers={'Authorization':'Bearer '+BEARER}
            async def get():
                result=await http.get(p+'/history',headers=headers)
                assert result.status==200,await result.text()
                return (await result.json())['work']
            page=await http.get(p+'/history',headers=headers)
            payload=await page.json(); waiting=payload['work']
            assert not db.execute('SELECT through_id FROM saas_widget_reads')
            seen=await http.post(p+'/read',headers=headers,json={'receipt':payload['read_receipt']})
            assert seen.status==200,await seen.text()
            assert db.execute('SELECT through_id FROM saas_widget_reads')==[{'through_id':1}]
            assert waiting['can_accept'] and not waiting['can_reply'] and 'draft_scope' not in waiting
            data={'request_id':str(uuid4()),'revision':waiting['revision'],'action':'accept'}
            for _ in range(2):
                result=await http.post(p+'/work',json=data,headers=headers)
                assert result.status==200,await result.text()
                assert (await result.json())['status']=='ok'
            own=await get()
            assert own['can_close'] and own['can_reply'] and own['can_dismiss']
            draft_scope=own['draft_scope']
            dismiss=await http.post(p+'/work',json={'request_id':str(uuid4()),'revision':own['revision'],'action':'dismiss'},headers=headers)
            assert dismiss.status==200,await dismiss.text()
            own=await get()
            assert not own['can_dismiss'] and own['draft_scope']==draft_scope
            import tenant_mobile_a01_source_ai as native_ai
            import tenant_tiktok_ai_draft as model
            import tenant_dialog_reply_draft as pwa_ai
            monkeypatch.setenv('BEINONE_A01_DRAFT_ENABLED','true')
            monkeypatch.setattr('tenant_platform._connect',lambda:db)
            monkeypatch.setattr(pwa_ai,'_route_context',
                lambda *a,**kw:(A,11,{}, {'id':str(uuid4())}))
            monkeypatch.setattr(native_ai,'_available_for_text',lambda *a:True)
            monkeypatch.setattr('tenant_ai_crm_tool_runtime.plans_enabled',lambda *a:False)
            generated=[]
            def editable(profile,provider,source,thread,request,messages,context,**opts):
                assert opts.get('tool_route') is None and not opts.get('review')
                with db.cursor() as cur:
                    assert context(cur)[2]['manual_text_only']
                assert messages[-1]['body']=='Synthetic'
                generated.append(request)
                return {'text':'Editable fixture'}
            monkeypatch.setattr(model,'generate_for_route',editable)
            own=await get()
            assert own['can_ai_draft']
            prompt={'revision':own['ai_draft_revision'],'request_id':str(uuid4())}
            result=await http.post(p+'/ai-draft',json=prompt,headers=headers)
            assert result.status==200,await result.text()
            assert await result.json()=={'status':'ready','request_id':prompt['request_id'],'text':'Editable fixture'}
            assert generated==[prompt['request_id']] and sent==[]
            monkeypatch.setattr('tenant_ai_crm_tool_runtime.plans_enabled',lambda *a:True)
            denied=await http.post(p+'/ai-draft',json={**prompt,'request_id':str(uuid4())},headers=headers)
            assert denied.status==409
            assert generated==[prompt['request_id']] and sent==[]
            intent={'request_id':str(uuid4()),'revision':own['revision'],'text':'Synthetic widget reply'}
            for _ in range(2):
                outcome=await http.post(p+'/reply',json=intent,headers=headers)
                assert outcome.status==200,await outcome.text()
                assert await outcome.json()=={'status':'sent','request_id':intent['request_id']}
            assert sent==[intent['text']]
            result=await http.post(p+'/transfer-targets',json={'revision':own['revision']},headers=headers)
            assert result.status==200,await result.text()
            options=await result.json()
            assert options['allow_offline']
            picked=next(t['id'] for t in options['targets'] if t['name']=='Widget recipient')
            result=await http.post(p+'/work',json={'request_id':str(uuid4()),'revision':own['revision'],
                                                'action':'transfer','target':picked},headers=headers)
            assert result.status==200,await result.text()
            denied=await http.post(p+'/reply',json={**intent,'request_id':str(uuid4())},headers=headers)
            assert denied.status==403,await denied.text()
            row=db.execute('SELECT operator_id FROM saas_widget_dialogs WHERE chat_id=15')[0]
            assert row['operator_id']==47 and sent==[intent['text']]
    asyncio.run(exercise())


def test_instagram_native_manual_draft_rechecks_and_never_passes_tools(monkeypatch):
    import pytest
    import tenant_instagram_ai as ai
    import tenant_tiktok_ai_draft as pd
    from tenant_linear_policy import TenantLinearError

    route={'source_revision':'a'*64}
    evidence={'proof':route,'work_revision':1,'revision':'same-accepted-proof',
              'last_incoming':'m','incoming_body':'Synthetic question',
              'message':{'id':'m','direction':'incoming'}}
    history=[{'id':'m','body':'Synthetic question','direction':'incoming','message_type':'text'}]
    async def read(*_):
        return evidence,history
    async def proof(*_):
        return evidence
    monkeypatch.setattr(ai,'_read',read)
    monkeypatch.setattr(ai,'read_evidence',proof)
    monkeypatch.setattr(ai,'_bind',lambda *a:evidence)
    monkeypatch.setattr(ai,'require_live',lambda *a:None)
    monkeypatch.setattr(ai,'source_for',lambda tenant:SOURCE)
    monkeypatch.setattr(pd,'_context',lambda *a,**kw:(STAFF['tenant_id'],STAFF['telegram_id'],{}, {'id':SOURCE}))
    calls=[]
    tools=False
    monkeypatch.setattr('tenant_ai_crm_tool_runtime.plans_enabled',lambda *a:tools)
    def guard(cur):
        calls.append('bearer')
    def generate(profile,provider,source,thread,request,messages,context,**options):
        assert options['review'] is False
        assert 'tool_route' not in options and 'tool_evidence' not in options
        assert context(None)[2]['manual_text_only'] is True
        assert context(None)[2]['manual_text_only'] is True
        assert messages==history
        return {'text':'Editable fixture'}
    monkeypatch.setattr(pd,'generate_for_route',generate)
    command={'thread':THREAD,'source_revision':'a'*64,'revision':1,'source_message_id':'m','request':str(uuid4())}
    async def exercise():
        nonlocal tools
        assert (await ai.draft(STAFF,'reply',command,native_guard=guard))['text']=='Editable fixture'
        assert calls==['bearer','bearer']
        tools=True
        with pytest.raises(TenantLinearError,match='ai_native_tools_require_browser'):
            await ai.draft(STAFF,'reply',command,native_guard=guard)
        with pytest.raises(TenantLinearError,match='ai_permission_required'):
            await ai.draft(STAFF,'review',command,native_guard=guard)
    asyncio.run(exercise())


def test_native_instagram_resume_is_actor_bound_and_never_dispatches(pilot,db,monkeypatch):
    from tenant_mobile_a01_work import WRITE_FLAG
    from test_instagram_work import change
    from test_tenant_mobile_a01_sources import _register
    import tenant_instagram_inbox as inbox
    page,_,model,send=pilot
    monkeypatch.setenv(WRITE_FLAG,'true')
    monkeypatch.setattr('tenant_instagram_api.target',lambda *a:('http://fixture.invalid',{}))
    async def history(*a):
        return page
    async def proof(*a):
        return {**page['dialog'],'thread':THREAD}
    monkeypatch.setattr(sources,'_instagram_request',history)
    monkeypatch.setattr(inbox,'_fetch',proof)
    monkeypatch.setattr('tenant_instagram_queue.updates.publish',lambda *a:None)
    def lock(cur,scope,token):
        return STAFF if token==BEARER else OTHER
    monkeypatch.setattr(sources,'lock_session',lock)
    monkeypatch.setattr(actions,'lock_session',lock)
    change(STAFF,page,'accept',0)
    revision=instagram.source_revision(SOURCE,GENERATION,PEER)
    path=sources._seal(SCOPE,BEARER,'instagram','dialog',[SOURCE,THREAD,revision])
    base=f'{PREFIX}/sources/instagram/dialogs/{path}'
    async def exercise():
        async with TestClient(TestServer(_register(connect=lambda:db))) as client:
            h={'Authorization':'Bearer '+BEARER}
            result=await client.get(base+'/history',headers=h)
            assert result.status==200,await result.text()
            current=(await result.json())['work']
            assert current['can_resume_ai']
            cmd={'revision':current['revision'],'request_id':str(uuid4()),'action':'resume_ai'}
            wrong=await client.post(base+'/work',json=cmd,headers={'Authorization':'Bearer '+'D'*43})
            assert wrong.status==404
            resumed=await client.post(base+'/work',json=cmd,headers=h)
            assert resumed.status==200,await resumed.text()
            assert (await resumed.json())['status']=='ok'
            after=await client.get(base+'/history',headers=h)
            assert not (await after.json())['work']['can_resume_ai']
            rows=db.execute("SELECT state FROM saas_ai_conversation_state WHERE provider='instagram'")
            assert rows==[{'state':'active'}]
    asyncio.run(exercise())
    model.assert_not_called();send.assert_not_called()
