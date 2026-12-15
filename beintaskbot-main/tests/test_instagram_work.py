"""A real isolated SQL transaction and local HTTP adapter, with synthetic Instagram events."""
import asyncio
import json
import re
import time
from uuid import UUID, uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from test_tenant_support_inbox import database, db, A, PROFILE
from tenant_linear_policy import TenantLinearError
import tenant_instagram_api as api
import tenant_instagram_inbox as inbox
import tenant_instagram_work as work

SOURCE=str(UUID(int=5043))
THREAD='thread-a'
PEER='456'
GENERATION='a'*32
STAFF={'tenant_id':A,'telegram_id':37}
OTHER={'tenant_id':A,'telegram_id':38}
VIEWER={'tenant_id':A,'telegram_id':39}


@pytest.fixture
def workspace(db,monkeypatch):
    monkeypatch.setenv('INSTAGRAM_TENANT_ID',A)
    monkeypatch.setenv('INSTAGRAM_SOURCE_ID',SOURCE)
    monkeypatch.setenv('INSTAGRAM_INBOX_ENABLED','1')
    monkeypatch.setattr(work,'_connect',lambda:db)
    with db.cursor() as cur:
        work.provision_schema(cur)
        work.provision_schema(cur)
        for member in (37,38,39):
            grants=['dialogs:view'] if member==39 else ['dialogs:view','dialogs:update']
            cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
                VALUES(%s,%s,'manager',%s,%s::jsonb)""",(A,member,'Staff '+str(member),json.dumps(grants)))
        cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
            VALUES(%s,%s,'{"employee_ids":[37,38,39]}',11)""",(A,'instagram_dialog_source_'+SOURCE))
    db.commit()
    return {'dialog':{'id':THREAD,'peer':PEER,'generation':GENERATION,'account_username':'ours',
                      'last_incoming':'m1','incoming_at':int(time.time()*1000000),'provider':'instagram'},
            'messages':[],'more':False}


def call(profile,mode,page,forward=None,**data):
    dialog=page['dialog']
    source=work.source_revision(SOURCE,dialog['generation'],dialog['peer'])
    payload={'thread':dialog['id'],'source_revision':source,**data}
    return work.operate(profile,mode,page,source,payload,forward)


def change(profile,page,action,revision,**data):
    data.setdefault('request',str(uuid4()))
    return call(profile,'work',page,action=action,revision=revision,**data)


def test_employee_card_source_grants_only_accept_and_direct_text(workspace,db,monkeypatch):
    import tenant_platform
    from tenant_dialog_access import sources
    from tenant_instagram_source import allowed
    monkeypatch.setattr(tenant_platform,'_connect',lambda:db)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    def save(profile,ids,revision,**extra):
        result=sources(profile,{'provider':'instagram','source_id':SOURCE,'employee_ids':ids,
            'expected_revision':revision,**extra})
        return next(row for row in result['sources'] if row['source_id']==SOURCE)

    assert not call(VIEWER,'history',workspace)['work']['available_actions']
    with pytest.raises(TenantLinearError):save(VIEWER,[39],0,assigned_direct_replies=True)
    first=save(PROFILE,[37,38],0,assigned_direct_replies=True)
    assert first['assigned_direct_replies'] and first['revision']==1
    audit=db.execute("SELECT actor_telegram_id,payload FROM saas_tenant_audit_events WHERE tenant_id=%s AND entity_id=%s AND action='dialog_source_members_updated'",(A,SOURCE))
    assert len(audit)==1 and audit[0]['actor_telegram_id']==PROFILE['telegram_id']
    assert audit[0]['payload']=={'employee_ids':[37,38],'provider':'instagram','revision':1,
                                 'previous_assigned_direct_replies':False,'assigned_direct_replies':True}
    db.commit()
    with pytest.raises(TenantLinearError):save(PROFILE,[37,38,39],0)
    with pytest.raises(TenantLinearError):call(VIEWER,'history',workspace)
    assert save(PROFILE,[37,38,39],1)['assigned_direct_replies']
    # An isolated legacy action can exist even when the Dialogs page is hidden.
    assert not call(VIEWER,'history',workspace)['work']['available_actions']
    db.execute("""UPDATE saas_tenant_members SET permissions='["dialogs","dialogs:view"]' WHERE tenant_id=%s AND telegram_id=39""",(A,))
    db.commit()
    page={**workspace,'dialog':{**workspace['dialog'],'capabilities':['actions','templates','media']}}
    present=call(VIEWER,'history',page)
    assert present['work']['available_actions']==['accept'] and not present['can_reply']
    sent=[]
    def forward(item):
        sent.append(item)
        return {'state':'accepted'}
    with pytest.raises(TenantLinearError):call(VIEWER,'send',page,forward,text='before accept',revision=0,request=str(uuid4()))
    assert change(VIEWER,page,'accept',0)['state']=='applied'
    present=call(VIEWER,'history',page)
    assert present['can_reply'] and not present['work']['available_actions']
    assert not any(present[k] for k in ('can_send_templates','can_message_action','can_send_media','can_comment'))
    with db.cursor() as cur:
        _,_,current=work.principal(cur,VIEWER)
        assert not allowed(current,'update') and not allowed(current,'delete')
        with pytest.raises(TenantLinearError):work.require_route(cur,current,THREAD,PEER,GENERATION,update=True)
    db.commit()
    import tenant_external_dialog_documents as documents
    from tenant_external_dialog_route import attest
    monkeypatch.setattr(documents,'_connect',lambda:db)
    route={'provider':'instagram','channel_id':SOURCE,'conversation_id':THREAD,'lead_id':0}
    proof=attest(route,{'provider':'instagram','account_id':'1000','thread':THREAD,'peer':PEER,'generation':GENERATION})
    with pytest.raises(TenantLinearError):
        documents.operate(VIEWER,proof,{'action':'create','kind':'contact','fields':{'name':'Blocked'},
            'request_id':str(uuid4()),'expected_route_revision':proof['source_revision']})
    assert not db.execute('SELECT id FROM saas_crm_native_contacts WHERE tenant_id=%s',(A,))
    db.commit()
    for extra in ({},{'reply_to':'m1'}):
        assert call(VIEWER,'send',page,forward,text='reply',revision=1,request=str(uuid4()),**extra)['state']=='accepted'
    for mode,extra in [('work',{'action':'close'}),('send',{'template':{}}),('upload',{}),('message_action',{}),
                       ('comment',{'note':'x'})]:
        with pytest.raises(TenantLinearError):call(VIEWER,mode,page,forward,text='x',revision=1,request=str(uuid4()),**extra)
    other={**page,'dialog':{**page['dialog'],'id':'other-thread'}}
    change(STAFF,other,'accept',0)
    with pytest.raises(TenantLinearError):call(VIEWER,'send',other,forward,text='other',revision=1,request=str(uuid4()))
    change(STAFF,other,'close',1)
    with pytest.raises(TenantLinearError):change(VIEWER,other,'start',2)
    fresh={**other,'dialog':{**other['dialog'],'last_incoming':'m2','incoming_at':int((time.time()+1)*1000000)}}
    reopened=call(VIEWER,'history',fresh)['work']
    assert reopened['state']=='waiting' and reopened['available_actions']==['accept']
    accepted=change(VIEWER,fresh,'accept',reopened['revision'])
    assert call(VIEWER,'send',fresh,forward,text='new reply',revision=accepted['revision'],request=str(uuid4()))['state']=='accepted'
    expired={**page,'dialog':{**page['dialog'],'incoming_at':int((time.time()-90000)*1000000)}}
    with pytest.raises(TenantLinearError):call(VIEWER,'send',expired,forward,text='late',revision=1,request=str(uuid4()))
    cold={**page,'dialog':{**page['dialog'],'id':'cold','last_incoming':None,'incoming_at':0}}
    with pytest.raises(TenantLinearError):change(VIEWER,cold,'accept',0)
    save(PROFILE,[37,38,39],2,assigned_direct_replies=False)
    assert not call(VIEWER,'history',page)['can_reply']
    save(PROFILE,[37,38],3,assigned_direct_replies=True)
    with pytest.raises(TenantLinearError):call(VIEWER,'send',page,forward,text='revoked',revision=1,request=str(uuid4()))
    assert len(sent)==3


def test_workflow_notes_retries_transfer_and_newer_inbound(workspace,db):
    page=workspace
    waiting=call(STAFF,'history',page)
    assert waiting['work']['available_actions']==['accept']
    assert not waiting['can_reply'] and not waiting['can_comment']
    assert not call(VIEWER,'history',page)['work']['available_actions']
    req=str(uuid4())
    assert change(STAFF,page,'accept',0,request=req)==change(STAFF,page,'accept',0,request=req)
    with pytest.raises(TenantLinearError):change(OTHER,page,'accept',0)
    with pytest.raises(TenantLinearError):call(OTHER,'history',page)
    owner=call(PROFILE,'history',page)
    assert not owner['can_reply'] and not owner['can_comment'] and owner['work']['available_actions']==['takeover']
    assert not call(PROFILE,'history',page)['can_comment']
    note=dict(request=str(uuid4()),note='internal only',revision=1)
    assert call(STAFF,'comment',page,**note)==call(STAFF,'comment',page,**note)
    with pytest.raises(TenantLinearError):call(STAFF,'comment',page,**{**note,'note':'changed'})
    assert change(STAFF,page,'dismiss',1,message='m1')['revision']==2
    marked=call(STAFF,'history',page)
    assert marked['work']['no_reply_marked'] and marked['work']['state']=='accepted'
    assert marked['messages']==[] and len(marked['internal_comments'])==1
    assert marked['internal_comments'][0]['employee_name']=='Staff 37'
    assert [r['action'] for r in marked['operator_events']]==['accept','dismiss']
    with pytest.raises(TenantLinearError):change(STAFF,page,'transfer',2,target='39')
    # Existing shared roster validation also enforces presence for employee transfers.
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(work,'is_transfer_online',lambda *args,**kwargs:True)
        change(STAFF,page,'transfer',2,target='38')
    with pytest.raises(TenantLinearError):call(STAFF,'send',page,revision=3,request=str(uuid4()),text='forbidden')
    seen=[]
    sent=call(OTHER,'send',page,lambda p:seen.append(p) or {'state':'accepted'},revision=3,request=str(uuid4()),text='test')
    assert sent['state']=='accepted' and seen[0]['proof']=={'peer':PEER,'generation':GENERATION}
    change(OTHER,page,'close',3)
    assert call(STAFF,'history',page)['send_block_reason']=='closed'
    change(OTHER,page,'start',4)
    expired={**page,'dialog':{**page['dialog'],'incoming_at':int((time.time()-90000)*1000000)}}
    assert call(OTHER,'history',expired)['send_block_reason']=='outside_window'
    assert call(OTHER,'history',expired)['can_comment']
    with pytest.raises(TenantLinearError):call(OTHER,'send',expired,revision=5,request=str(uuid4()),text='expired')
    change(OTHER,page,'close',5)
    assert call(OTHER,'history',page)['work']['state']=='closed'
    fresh={**page,'dialog':{**page['dialog'],'last_incoming':'m2','incoming_at':int((time.time()+1)*1000000)}}
    for _ in range(2):
        renewed=call(STAFF,'history',fresh)
        assert renewed['work']['state']=='waiting' and renewed['work']['revision']==7
    assert len(renewed['internal_comments'])==1
    assert [e['action'] for e in renewed['operator_events']].count('reopen')==1
    audit=db.execute("SELECT payload FROM saas_tenant_audit_events WHERE entity_type='instagram_dialog' AND action='dialog_no_reply'")
    assert len(audit)==1 and audit[0]['payload']['counts_as_missed'] is False


def test_exact_route_and_scope_revocation(workspace,db):
    page=workspace
    change(STAFF,page,'accept',0)
    call(STAFF,'comment',page,request=str(uuid4()),note='private',revision=1)
    for override in ({'generation':'b'*32},{'peer':'123'},{'id':'other'}):
        other={**page,'dialog':{**page['dialog'],**override}}
        result=call(PROFILE,'history',other)
        assert result['work']['revision']==0 and result['internal_comments']==[]
    snapshot={'generation':GENERATION,'provider':'instagram','account_username':'ours',
              'dialogs':[page['dialog'],{**page['dialog'],'id':'other'}]}
    assert [row['id'] for row in work.project_list(OTHER,snapshot,2,0)['dialogs']]==['other']
    assert work.project_list(OTHER,snapshot,2,0)['next_offset']==2
    db.execute('UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=37',(A,))
    db.commit()
    with pytest.raises(TenantLinearError):call(STAFF,'history',page)
    with pytest.raises(TenantLinearError):call(STAFF,'read',page,read_through='m1')


@pytest.mark.parametrize('source_only',[False,True])
def test_http_work_comment_and_send_cross_only_their_own_boundary(workspace,db,monkeypatch,source_only):
    rev=work.source_revision(SOURCE,GENERATION,PEER)
    profile={**PROFILE,'role':'owner','active':True}
    if source_only:
        from tenant_dialog_access import sources
        import tenant_platform
        monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
        monkeypatch.setattr(tenant_platform,'_connect',lambda:db)
        db.execute("""UPDATE saas_tenant_members SET permissions='["dialogs","dialogs:view"]' WHERE tenant_id=%s AND telegram_id=39""",(A,))
        db.commit()
        params={'provider':'instagram','source_id':SOURCE}
        sources(PROFILE,{**params,'expected_revision':0,'employee_ids':[],'assigned_direct_replies':True})
        sources(PROFILE,{**params,'expected_revision':1,'employee_ids':[39]})
        with db.cursor() as cur:
            _,_,profile=work.principal(cur,VIEWER)
        db.commit()
    meta_calls=[]
    async def run():
        async def gateway(request):
            d=workspace['dialog']
            if request.method=='POST':
                meta_calls.append(await request.json())
                return web.json_response({'state':'accepted','provider_id':'sent01'})
            if request.query.get('known')==THREAD:return web.json_response({**d,'thread':THREAD})
            return web.json_response(workspace)
        private=web.Application()
        private.router.add_route('*','/dialogs',gateway)
        async with TestServer(private) as server:
            monkeypatch.setattr(inbox,'target',lambda *args:(str(server.make_url('/dialogs')),{}))
            app=web.Application()
            app.router.add_route('*','/inbox',api.inbox_handler(lambda request:profile,'https://crm.test'))
            async with TestClient(TestServer(app)) as client:
                base='/inbox?expected_tenant_id='+A+'&expected_user_id='+str(profile['telegram_id'])
                headers={'Origin':'https://crm.test'}
                def data(**v):return {'thread':THREAD,'request':str(uuid4()),'source_revision':rev,**v}
                assert (await client.post(base+'&work=1',json=data(action='accept',revision=0))).status==403
                assert (await client.post(base+'&work=1',headers=headers,json=data(action='accept',revision=0))).status==200
                assert (await client.post(base+'&comment=1',headers=headers,json=data(note='internal',revision=1))).status==(404 if source_only else 200)
                assert meta_calls==[]
                row=await client.get(base+'&thread='+THREAD+'&source_revision='+rev)
                assert row.status==200 and (await row.json())['can_reply']
                assert (await client.get(base+'&thread='+THREAD+'&source_revision='+rev,headers={'If-None-Match':row.headers['ETag']})).status==304
                assert (await client.post(base,headers=headers,json=data(text='reply',revision=0))).status==409
                assert (await client.post(base,headers=headers,json=data(text='reply',revision=1,reply_to='m1'))).status==200
                assert len(meta_calls)==1 and meta_calls[0]['text']=='reply'
                assert meta_calls[0]['reply_to']=='m1'
                assert (await client.post(base,headers=headers,json=data(text='other',revision=1,thread='other'))).status!=200
                db.execute('UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=%s',(A,profile['telegram_id']))
                db.commit()
                revoked=await client.get(base+'&thread='+THREAD+'&source_revision='+rev,headers={'If-None-Match':row.headers['ETag']})
                assert revoked.status==404 and len(meta_calls)==1
    asyncio.run(run())


def test_unidentified_owner_history_has_no_previous_work_or_staff_notes(workspace):
    change(STAFF,workspace,'accept',0)
    call(STAFF,'comment',workspace,request=str(uuid4()),note='confirmed peer only',revision=1)
    unknown={**workspace,'dialog':{**workspace['dialog'],'peer':None}}
    listing=dict(generation=GENERATION,dialogs=[unknown['dialog']])
    assert work.project_list(STAFF,listing,50,0)['dialogs']==[]
    row=work.project_list(PROFILE,listing,50,0)['dialogs'][0]
    assert row['read_only'] and not row['can_comment'] and not row['work']['available_actions']
    revision=row['work']['source_revision']
    page=work.operate(PROFILE,'history',unknown,revision,{})
    assert page['send_block_reason']=='no_recipient' and page['operator_events']==page['internal_comments']==[]
    with pytest.raises(TenantLinearError):work.operate(STAFF,'history',unknown,revision,{})
    for mode in ('send','read','comment'):
        with pytest.raises(TenantLinearError):work.operate(PROFILE,mode,unknown,revision,{})


def test_close_second_reopen_requires_distinct_newly_observed_event():
    closed={'state':'closed','closed_us':50_800_000,'closed_message':'a'}
    late={'incoming_at':50_000_000,'last_incoming':'b','incoming_first_seen_us':50_900_000}
    assert work._should_reopen(closed,late)
    assert not work._should_reopen(closed,{**late,'last_incoming':'a'})
    assert not work._should_reopen(closed,{**late,'incoming_first_seen_us':50_100_000})
    assert not work._should_reopen(closed,{**late,'incoming_at':49_000_000})
    assert not work._should_reopen(closed,{k:v for k,v in late.items() if k!='incoming_first_seen_us'})


def test_owner_takeover_and_closed_archive_transfer(workspace):
    change(STAFF,workspace,'accept',0)
    with pytest.raises(TenantLinearError):change(OTHER,workspace,'takeover',1)
    change(PROFILE,workspace,'takeover',1)
    assert call(PROFILE,'history',workspace)['can_reply']
    with pytest.raises(TenantLinearError):call(STAFF,'history',workspace)
    change(PROFILE,workspace,'close',2)
    change(PROFILE,workspace,'transfer',3,target='38')
    archive=call(OTHER,'history',workspace)
    assert archive['work']['operator']=='38' and archive['work']['state']=='closed'
    assert archive['send_block_reason']=='closed'
    change(STAFF,workspace,'start',4)
    assert call(STAFF,'history',workspace)['work']['operator']=='37'


def test_queue_revision_wakes_separate_session_and_never_widens_access(workspace,db,monkeypatch):
    import tenant_instagram_queue as queue
    from tenant_instagram_notices import provision

    monkeypatch.setattr(queue,'_connect',lambda:db)
    monkeypatch.setattr(queue,'updates',queue.GroupWorkUpdates(timeout=4))
    monkeypatch.setattr(inbox,'target',lambda *_:('http://fixture',{}))
    with db.cursor() as cur:provision(cur)
    db.commit()
    proof={**workspace['dialog'],'thread':THREAD}
    async def fetch(_,__,params):
        assert params=={'known':THREAD,'proof':'1'}
        return proof
    monkeypatch.setattr(inbox,'_fetch',fetch)

    def member(request):
        # Two independent authenticated identities; URL claims never set identity.
        actor={'operator-a':STAFF,'operator-b':OTHER}.get(request.cookies.get('session'))
        return {**actor,'active':True,'role':'owner'} if actor else None

    async def run():
        app=web.Application()
        app.router.add_route('*','/inbox',api.inbox_handler(member,'https://crm.test'))
        async with TestClient(TestServer(app)) as client:
            base=lambda profile:'/inbox?expected_tenant_id='+A+'&expected_user_id='+str(profile['telegram_id'])
            own={'Cookie':'session=operator-a','Origin':'https://crm.test'}
            other={'Cookie':'session=operator-b'}
            endpoint=base(OTHER)+'&queue_revision=1'
            result=await client.get(endpoint,headers=other)
            assert result.status==200
            known=(await result.json())['revision']
            assert re.fullmatch(r'[0-9a-f]{64}',known)
            assert (await client.get(endpoint,headers=own)).status==409
            assert (await client.get(endpoint+'&known_revision=bad',headers=other)).status==400
            waiter=asyncio.create_task(client.get(endpoint+'&known_revision='+known,headers=other))
            async def subscribed():
                while not queue.updates.waiters:await asyncio.sleep(0.005)
            await asyncio.wait_for(subscribed(),2)
            assert not waiter.done()
            route=work.source_revision(SOURCE,GENERATION,PEER)
            result=await client.post(base(STAFF)+'&work=1',headers=own,
                json={'action':'accept','revision':0,'thread':THREAD,'source_revision':route,'request':str(uuid4())})
            assert result.status==200
            result=await asyncio.wait_for(waiter,1)
            changed=await result.json()
            assert result.status==200 and set(changed)=={'revision'} and changed['revision']!=known
            assert not work.project_list(OTHER,dict(generation=GENERATION,dialogs=[workspace['dialog']]),50,0)['dialogs']
            with pytest.raises(TenantLinearError):change(OTHER,workspace,'accept',0)
            rev=changed['revision']
            db.execute("INSERT INTO saas_instagram_notice_cursor VALUES(%s,%s,%s,4,20)",(A,SOURCE,GENERATION))
            db.commit()
            future=await client.get(endpoint+'&known_revision='+rev,headers=other)
            assert future.status==200 and (await future.json())['revision']!=rev
            db.execute("UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=%s",(A,OTHER['telegram_id']))
            db.commit()
            denied=await client.get(endpoint,headers=other)
            assert denied.status==404
    asyncio.run(run())



def test_list_needs_employee_is_current_handoff_for_exact_visible_route(workspace,db):
    dialog=workspace['dialog']
    revision=work.source_revision(SOURCE,GENERATION,PEER)
    def listed(profile=PROFILE, generation=GENERATION):
        page={'dialogs':[{**dialog,'needs_employee':True}],'generation':generation}
        return work.project_list(profile,page,30,0)['dialogs']
    assert listed()[0]['needs_employee'] is False  # Gateway cannot assert CRM status.
    db.execute("""INSERT INTO saas_ai_conversation_state
        (tenant_id,provider,channel_id,conversation_id,state,reason)
        VALUES(%s,'instagram',%s,%s,'human','trigger_reply_sent_then_handoff')""",(A,revision,THREAD))
    db.commit()
    assert listed()[0]['needs_employee'] is True
    assert listed(STAFF)[0]['needs_employee'] is True
    assert listed(generation='b'*32)[0]['needs_employee'] is False
    change(STAFF,workspace,'accept',0)
    assert listed(OTHER)==[]
    assert listed(STAFF)[0]['needs_employee'] is False  # Staff accepted after the handoff.
    db.execute("""UPDATE saas_ai_conversation_state SET updated_at=clock_timestamp()
        WHERE tenant_id=%s AND channel_id=%s""",(A,revision));db.commit()
    assert listed(STAFF)[0]['needs_employee'] is True  # A later AI handoff still needs attention.
    db.execute("""UPDATE saas_ai_conversation_state SET reason='instagram_staff_accepted'
        WHERE tenant_id=%s AND channel_id=%s""",(A,revision));db.commit()
    assert listed(STAFF)[0]['needs_employee'] is False
    db.execute("""UPDATE saas_ai_conversation_state SET state='active',reason=''
        WHERE tenant_id=%s AND channel_id=%s""",(A,revision));db.commit()
    assert listed()[0]['needs_employee'] is False
    db.execute("""UPDATE saas_ai_conversation_state SET state='human',reason='customer_requested_manager'
        WHERE tenant_id=%s AND channel_id=%s""",(A,revision));db.commit()
    change(STAFF,workspace,'close',1)
    assert listed()[0]['needs_employee'] is False

def test_owner_journal_http_redacts_and_revalidates_exact_dialog(workspace,db,monkeypatch):
    import tenant_instagram_ai_journal as journal
    from tenant_instagram_automatic_queue import provision
    from tenant_ai_dialog_activity import record
    monkeypatch.setattr(journal,'_connect',lambda:db)
    generation=GENERATION
    revision=work.source_revision(SOURCE,generation,PEER)
    epoch=str(uuid4())
    stamp=int(time.time()*1_000_000)
    with db.cursor() as cur:
        provision(cur)
        for thread, peer, gen, rev, fingerprint, reason in [
            (THREAD,PEER,generation,revision,'first','agent_configuration_changed'),
            (THREAD,PEER,generation,revision,'second','PRIVATE_FAILURE_MARKER'),
            ('wrong-thread',PEER,generation,revision,'other','customer_handoff'),
            (THREAD,PEER,'b'*32,work.source_revision(SOURCE,'b'*32,PEER),'old','model_no_reply'),
            (THREAD,'789',generation,work.source_revision(SOURCE,generation,'789'),'another','model_no_reply'),
        ]:
            cur.execute("""INSERT INTO saas_instagram_automatic_arrivals
                (tenant_id,source_id,epoch,generation,peer,thread,source_revision,fingerprint,
                  message_id,ts_us,seen_us,status,stop_reason)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'PRIVATE_MESSAGE_ID',%s,%s,'skipped',%s)""",
                (A,SOURCE,epoch,gen,peer,thread,rev,fingerprint,stamp,stamp,reason))
        record(cur,A,'instagram',SOURCE,THREAD,'ai_agent_handoff',revision=revision)
    db.commit()
    reads=[]
    proof={**workspace['dialog'],'thread':THREAD}
    account={'role':'owner','active':True,**PROFILE}

    def member(request):
        if request.cookies.get('session')=='staff':
            return {**STAFF,'role':'manager','active':True}
        return account

    async def gateway(url,headers,params):
        reads.append(params)
        if len(reads)==3:
            db.execute("UPDATE saas_tenant_members SET role='manager' WHERE tenant_id=%s AND telegram_id=%s",(A,PROFILE['telegram_id']))
            db.commit()
        return proof

    monkeypatch.setattr(inbox,'target',lambda *_:('http://fixture',{}))
    monkeypatch.setattr(inbox,'_fetch',gateway)
    async def run():
        app=web.Application()
        app.router.add_get('/inbox',api.inbox_handler(member,'https://crm.test'))
        async with TestClient(TestServer(app)) as client:
            base='/inbox?journal=1&thread='+THREAD+'&expected_tenant_id='+A
            route=base+'&expected_user_id='+str(PROFILE['telegram_id'])+'&source_revision='
            staff=base+'&expected_user_id='+str(STAFF['telegram_id'])+'&source_revision='+revision
            assert (await client.get(staff,headers={'Cookie':'session=staff'})).status==404
            assert not reads
            allowed=await client.get(route+revision)
            assert allowed.status==200 and 'no-store' in allowed.headers['Cache-Control']
            result=await allowed.json()
            assert result.keys()=={'entries'}
            assert sorted(x['reason'] for x in result['entries'] if x['kind']=='attempt')==['other','settings_changed']
            assert [x['kind'] for x in result['entries']].count('ai_agent_handoff')==1
            assert all(set(x)<={'kind','status','at','reason','model_started'} for x in result['entries'])
            assert 'PRIVATE' not in json.dumps(result)
            assert (await client.get(route+'f'*64)).status in (404,409)
            assert (await client.get(route+revision)).status==404  # role revoked during proof read
            assert reads==[{'known':THREAD,'proof':'1'}]*3
    asyncio.run(run())


def test_generic_company_badge_is_exact_to_instagram_peer_generation(workspace, db):
    from tenant_external_dialog_schema import migrate

    profile=PROFILE
    dialog=dict(workspace['dialog'],updated=int(time.time()*1000000))
    revision=work.source_revision(SOURCE,GENERATION,PEER)
    tenant=A
    contact,company,route,witness=(str(uuid4()) for _ in range(4))
    with db.cursor() as cur:
        migrate(cur)
        cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
            VALUES(%s,'new_company_priority','{"enabled":true,"days":30,"queues":[]}'::jsonb,11)""",(tenant,))
        cur.execute("""INSERT INTO saas_crm_native_companies(tenant_id,id,name,work_started_on)
            VALUES(%s,%s,'PRIVATE COMPANY',timezone('UTC',now())::date-1)""",(tenant,company))
        cur.execute("""INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,company_id)
            VALUES(%s,%s,'PRIVATE CONTACT',%s)""",(tenant,contact,company))
        cur.execute("""INSERT INTO saas_external_dialog_routes(tenant_id,id,provider,account_id,thread_id,peer_id,source_revision)
            VALUES(%s,%s,'instagram',%s,%s,%s,%s),(%s,%s,'instagram',%s,%s,%s,%s)""",
            (tenant,route,SOURCE,THREAD,PEER,revision,tenant,witness,SOURCE,'unlinked-thread',PEER,revision))
        cur.execute("""INSERT INTO saas_external_dialog_documents(tenant_id,route_id,kind,id,created_by)
            VALUES(%s,%s,'contact',%s,11)""",(tenant,route,contact))
    db.commit()
    visible_page={'generation':GENERATION,'dialogs':[dialog,dict(dialog,id='unlinked-thread')]}
    result=work.project_list(profile,visible_page,2,0)
    current, other=result['dialogs']
    badge,=current['new_companies']
    assert badge['id']=='new-company-status' and badge['name']==''
    assert 'PRIVATE COMPANY' not in json.dumps(result)
    assert not other.get('new_companies') and result['next_offset']==2
    detail=work.operate(profile,'history',workspace,revision,{})
    assert detail['new_companies']==[badge]
    changed={'generation':'b'*32,'dialogs':[dialog]}
    assert not work.project_list(profile,changed,2,0)['dialogs'][0].get('new_companies')
    # The gateway bounds the raw page. A miss on a full page must never
    # erase its continuation or imply there are no matches later.
    first=work.project_list(profile,{'generation':GENERATION,'dialogs':[dict(dialog,id='unlinked-thread')]},1,0,'new')
    assert first['dialogs']==[] and first['next_offset']==1
    second=work.project_list(profile,{'generation':GENERATION,'dialogs':[dialog]},1,first['next_offset'],'new')
    assert [row['id'] for row in second['dialogs']]==[THREAD]
    assert work.project_list(profile,changed,1,0,'new')['dialogs']==[]
    assert work.project_list(profile,visible_page,2,0,'old')['dialogs']==[]
    ordinary=work.project_list(profile,visible_page,2,0,'all',True)
    assert [row['company_age'] for row in ordinary['dialogs']]==['new',None]
    assert all('company_age' not in row for row in result['dialogs'])
    db.execute("UPDATE saas_crm_native_companies SET work_started_on=timezone('UTC',now())::date-30 WHERE tenant_id=%s AND id=%s",(tenant,company))
    db.commit()
    old=work.project_list(profile,visible_page,2,0,'old')
    assert [row['id'] for row in old['dialogs']]==[THREAD] and not old['dialogs'][0].get('new_companies')
    db.execute("UPDATE saas_crm_native_companies SET work_started_on=timezone('UTC',now())::date+1 WHERE tenant_id=%s AND id=%s",(tenant,company))
    db.commit()
    assert work.project_list(profile,visible_page,2,0,'old')['dialogs']==[]
    assert work.project_list(profile,visible_page,2,0,'new')['dialogs']==[]
