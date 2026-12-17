"""Native HTTP public comments: fake provider, real serializers and route fences."""
from types import SimpleNamespace
from contextlib import contextmanager
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import asyncio

import tenant_mobile_a01_comments as native
import tenant_mobile_a01_login as login

SCOPE=login.Scope('00000000-0000-4000-8000-000000000001')
TOKEN='B'*43
SESSION={'tenant_id':'synthetic-tenant','telegram_id':20}
IG='synthetic-source'
GEN='b'*32
ACCOUNT='987012398'
TT=SimpleNamespace(source_id='synthetic-tiktok',account_id='synthetic-account',incarnation='synthetic-generation')


@contextmanager
def connect():
    cur=SimpleNamespace(execute=lambda *_:None)
    @contextmanager
    def cursor():
        yield cur
    yield SimpleNamespace(cursor=cursor)


def test_public_comment_http_branch_badge_rebind_and_disabled_write(monkeypatch):
    state={'generation':GEN,'through':0,'head':3,'enabled':{'instagram','tiktok'}}
    collected=[]
    monkeypatch.setattr(login,'configured',lambda:SCOPE)
    def member(*args):
        if args[-1]==TOKEN:
            return SESSION
        raise login.Denied(401)
    monkeypatch.setattr(native,'_validated_member',member)
    def current(cur,scope,token,source):
        member(token)
        if source not in state['enabled']:
            raise login.Denied(404)
        return SESSION,IG if source=='instagram' else TT,{'role':'owner'}
    monkeypatch.setattr(native,'current',current)
    monkeypatch.setattr(native,'target',lambda *args:('local.fake',{}))
    def stats():
        return {'head':state['head'],'unread':state['head']-state['through']}
    async def fetch(url, headers, params):
        collected.append(params)
        row={'id':'44','parent':'33','body':'synthetic answer'} if params.get('parent')=='33' else {
            'id':'33','parent':None,'body':'synthetic question','username':'Tester','private_used':True}
        return {'provider':'instagram','generation':state['generation'],'account_id':ACCOUNT,
                'items':[row],'summary':stats(),'next':'33' if not params else None}
    monkeypatch.setattr(native,'_fetch',fetch)
    def send(*args,**kwargs):
        raise AssertionError('public send is not admitted')
    def mark(session,data,*,connect,native_guard):
        native_guard(None)
        assert session==SESSION and data['action']=='mark_read'
        if data['generation']!=state['generation']:
            raise login.Denied(404)
        state['through']=max(state['through'],data['through'])
        return {'state':'read','summary':stats()}
    monkeypatch.setattr(native,'dispatch',mark)
    def read_tiktok(cur, profile, cfg, reader, kwargs, env):
        assert cfg is TT
        if reader==native.posts:
            return {'posts':[{'video':'99','source_revision':'a'*64}],'coverage':'observed_only'},None
        assert kwargs['post']=='99' and kwargs['expected_revision']=='a'*64
        ident='36' if kwargs['parent'] else '35'
        return {'comments':[{'comment':ident,'text':f'comment {ident}','own':False,'ad':False,
                    'public_reply_revision':'should-never-expose'}]},None
    monkeypatch.setattr(native,'read_authorized',read_tiktok)
    app=web.Application()
    login.register(app,origin=login.ORIGIN,connect=connect,browser_source=send)
    route=login.PREFIX+'/comments'
    b={'Authorization':'Bearer '+TOKEN}

    async def check():
        async with TestClient(TestServer(app)) as client:
            assert (await client.get(route+'/capabilities')).status==401
            assert (await (await client.get(route+'/capabilities',headers=b)).json())['sources']==['instagram','tiktok']
            ig=await (await client.get(route+'/instagram',headers=b)).json()
            assert ig['unread']==3 and ig['read_only'] and state['through']==0
            assert 'private_used' not in ig['items'][0] and ACCOUNT not in str(ig)
            thread=route+'/instagram/threads/'+ig['items'][0]['branch']
            branch=await (await client.get(thread,headers=b)).json()
            assert branch['items'][0]['parent']==ig['items'][0]['id'] and branch['items'][0]['text']=='synthetic answer'
            branch_cursor=await client.get(thread,headers=b,params={'after':ig['next']})
            assert branch_cursor.status==404
            assert (await client.post(thread,headers=b,json={'text':'no send'})).status==405
            state['head']=4
            for _ in range(2):
                read=await client.post(route+'/instagram/read',headers=b,json={'through':ig['read_through']})
                assert await read.json()=={'unread':1} and state['through']==3
            state['generation']='c'*32
            assert (await client.get(thread,headers=b)).status==404
            assert (await client.post(route+'/instagram/read',headers=b,json={'through':ig['read_through']})).status==404
            tt=await (await client.get(route+'/tiktok',headers=b)).json()
            assert tt['unread'] is None and tt['read_through'] is None and tt['items'][0]['kind']=='publication'
            tt_base=route+'/tiktok/threads/'
            tt_page=await (await client.get(tt_base+tt['items'][0]['branch'],headers=b)).json()
            assert tt_page['items'][0]['text']=='comment 35' and 'should-never-expose' not in str(tt_page)
            reply=await (await client.get(tt_base+tt_page['items'][0]['branch'],headers=b)).json()
            assert reply['items'][0]['parent']==tt_page['items'][0]['id']
            assert (await client.get(tt_base+ig['items'][0]['branch'],headers=b)).status==404
            state['enabled'].remove('tiktok')
            assert (await client.get(tt_base+tt['items'][0]['branch'],headers=b)).status==404
            assert (await (await client.get(route+'/capabilities',headers=b)).json())['sources']==['instagram']
    asyncio.run(check())


def test_ig_public_commands_use_live_rights_and_existing_receipts(monkeypatch):
    import tenant_mobile_a01_comment_actions as actions
    from uuid import uuid4

    state={'rights':{'update'},'during_dispatch_revoke':False}
    receipts={}
    calls=[]
    profile={'role':'owner'}
    key=[IG,ACCOUNT,GEN,'33']
    replies=actions.IG
    monkeypatch.setattr(actions,'allowed',lambda p,right:right in state['rights'])
    monkeypatch.setattr(login,'configured',lambda:SCOPE)
    def current(cur,scope,token,source):
        if token!=TOKEN:
            raise login.Denied(401)
        return SESSION,IG,profile
    monkeypatch.setattr(native,'current',current)
    def dispatch(session,command,*,connect,native_guard):
        if state['during_dispatch_revoke']:
            state['rights'].clear()
        native_guard(None)
        assert session==SESSION and command['id']=='33' and command['generation']==GEN
        ident=command['request']
        if command['action']=='reconcile':
            assert command['target_action']=='public_reply'
            return receipts[ident][1]
        if ident in receipts:
            original,result=receipts[ident]
            assert original==command
            return result
        calls.append(command)
        result={'state':'unknown' if command.get('text')=='uncertain' else 'accepted','receipt':'synthetic-private-marker'}
        receipts[ident]=command,result
        return result
    monkeypatch.setattr(actions,'instagram_dispatch',dispatch)
    app=web.Application()
    login.register(app,origin=login.ORIGIN,connect=connect,browser_source=None)
    endpoint=login.PREFIX+'/comments/instagram'
    b={'Authorization':'Bearer '+TOKEN}
    async def check():
        async with TestClient(TestServer(app)) as client:
            items=actions.ig_actions(SCOPE,TOKEN,key,False,profile)
            assert set(items)=={'public_reply','hide'} and 'private_reply' not in replies
            request_id=str(uuid4())
            payload={'request_id':request_id,'target':items['public_reply'],'text':'uncertain'}
            for _ in range(2):
                response=await client.post(endpoint+'/action',headers=b,json=payload)
                assert await response.json()=={'request_id':request_id,'state':'unknown'}
            assert len(calls)==1
            reflect=await client.post(endpoint+'/reconcile',headers=b,json={k:v for k,v in payload.items() if k!='text'})
            assert (await reflect.json())['state']=='unknown' and len(calls)==1
            assert (await client.post(endpoint+'/action',headers=b,json={**payload,'target':items['hide']})).status==400
            assert (await client.post(endpoint+'/action',headers={'Authorization':'Bearer '+'C'*43},json=payload)).status==404
            state['during_dispatch_revoke']=True
            assert (await client.post(endpoint+'/action',headers=b,json={**payload,'request_id':str(uuid4())})).status==404
            assert len(calls)==1
    asyncio.run(check())


def test_tiktok_public_command_verifies_target_then_enqueues_once_and_reuses_receipt(monkeypatch):
    import tenant_mobile_a01_comment_actions as actions
    from uuid import uuid4

    cfg=SimpleNamespace(tenant_id='tenant',source_id='source',account_id='account',incarnation='generation')
    subject=SimpleNamespace(actor=20)
    hit={'author_id':'23','first_event_id':'signed-current','ad':False}
    records={}
    calls=[]
    state={'revoked':False,'enabled':True,'proof':True}
    monkeypatch.setattr(login,'configured',lambda:SCOPE)
    monkeypatch.setattr(actions,'tt_ready',lambda cur,exact:state['enabled'])
    def current(cur,scope,token,source):
        if token!=TOKEN or state['revoked']:
            raise login.Denied(401)
        return SESSION,cfg,{'role':'owner'}
    monkeypatch.setattr(native,'current',current)
    def inspect(cur,scope,profile,post,comment,revision):
        assert (scope,post,comment,revision)==(cfg,'55','66','f'*64)
        return ('tenant','source','account'),'generation',subject,hit
    monkeypatch.setattr(actions.queue,'inspect_target',inspect)
    monkeypatch.setattr(actions,'capability_for',lambda *args:lambda *args:True)
    monkeypatch.setattr(actions.queue,'_row',lambda cur,key,req:records.get(req))
    async def verify(cfg,*,post,comment,target,**kwargs):
        calls.append(('verify',post,comment))
        assert target==hit
        return state['proof']
    monkeypatch.setattr(actions,'verify_target',verify)
    def enqueue(cur,cfg,session,**kwargs):
        assert kwargs['ownership']('55','66',hit) and kwargs['capability'](None)
        records[kwargs['request_id']]={
            'incarnation':'generation','actor':20,'post':'55','comment':'66','author_id':'23','first_event_id':'signed-current',
            'revision':'f'*64,'reply_text':kwargs['text'],'state':'queued'}
        calls.append(('enqueue',))
        return 'queued'
    monkeypatch.setattr(actions.queue,'enqueue',enqueue)
    async def send(cfg,request_id,*,capability,ownership,**rest):
        assert capability(None) and ownership('55','66',hit)
        records[request_id]['state']='confirmed'
        calls.append(('send',))
        return 'confirmed'
    monkeypatch.setattr(actions,'dispatch',send)
    app=web.Application()
    login.register(app,origin=login.ORIGIN,connect=connect,browser_source=None)
    endpoint=login.PREFIX+'/comments/tiktok/action'
    b={'Authorization':'Bearer '+TOKEN}
    async def check():
        async with TestClient(TestServer(app)) as client:
            key=['source','account','generation','55','a'*64,'66']
            handle=native._seal(SCOPE,TOKEN,'tiktok','comments-action',[key,'f'*64])
            request_id=str(uuid4())
            command={'target':handle,'request_id':request_id,'text':'explicit public answer'}
            assert (await client.post(endpoint,headers=b,json={**command,'target':native._seal(SCOPE,TOKEN,'instagram','comments-action',[key,'public_reply'])})).status==404
            assert (await client.post(endpoint,headers=b,json={**command,'text':'  '})).status==400
            assert (await (await client.post(endpoint,headers=b,json=command)).json())['state']=='confirmed'
            assert (await (await client.post(endpoint,headers=b,json=command)).json())['state']=='confirmed'
            assert calls==[('verify','55','66'),('enqueue',),('send',)]
            assert (await client.post(endpoint,headers=b,json={**command,'text':'different message'})).status==409
            state['proof']=False
            assert (await client.post(endpoint,headers=b,json={**command,'request_id':str(uuid4())})).status==404
            assert calls[-1]==('verify','55','66')
            state['revoked']=True
            assert (await client.post(endpoint,headers=b,json=command)).status==401
    asyncio.run(check())
