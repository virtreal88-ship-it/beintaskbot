"""Local PostgreSQL behavior; no model or external message or action."""
from dataclasses import replace

import pytest

import tenant_comment_ai_work as work
from tenant_comment_ai_policy import Comment
from tenant_linear_policy import TenantLinearError
from test_tenant_support_inbox import A,AGENT,CA,database,db,seed_job


OBSERVED=Comment('instagram','a'*32,'34','42','Synthetic text',101,2,False)
COMMON={'actor':11,'selected':True,'authorized':True,'mode':'automatic',
        'now':102,'activated_at':100}


@pytest.fixture
def current(db):
    seed_job(db)
    with db.cursor() as cur:
        work.migrate(cur)
        cur.execute('SELECT version FROM saas_ai_agents WHERE tenant_id=%s AND id=%s',(A,AGENT))
        version=cur.fetchone()['version']
    db.commit()
    return db,(A,CA,OBSERVED,AGENT,version)


def test_staff_accepts_and_cancels_automatic_draft_before_publication(current):
    db,route=current
    with db.cursor() as cur:
        automatic=work.lease(cur,*route,trigger='incoming',**COMMON)
        assert automatic['state']=='generating'
        assert work.lease(cur,*route,trigger='incoming',**COMMON) is None
        drafted=work.finish_draft(cur,*route,automatic['request_id'],11,trigger='incoming',
            **{k:v for k,v in COMMON.items() if k!='actor'})
        assert drafted['state']=='draft'
        accepted=work.accept(cur,*route,33,authorized=True)
        assert accepted['accepted_by']==33 and accepted['request_id'] is None
        assert work.reserve_automatic_publication(cur,*route,automatic['request_id'],11,reply_text='Synthetic reply',
            **{k:v for k,v in COMMON.items() if k!='actor'}) is None
        with pytest.raises(TenantLinearError):
            work.accept(cur,*route,34,authorized=True)


def test_review_waits_for_exact_acceptance_and_never_publishes(current):
    db,route=current
    config={**COMMON,'actor':33,'mode':'review'}
    with db.cursor() as cur:
        assert work.lease(cur,*route,trigger='accepted',**config) is None
        work.accept(cur,*route,33,authorized=True)
        assert work.lease(cur,*route,trigger='button',**config) is None
        assert work.lease(cur,*route,trigger='accepted',**{**config,'actor':34}) is None
        draft=work.lease(cur,*route,trigger='accepted',**config)
        assert draft['state']=='generating' and draft['execution_mode']=='review'
        base={k:v for k,v in config.items() if k!='actor'}
        assert work.finish_draft(cur,*route,draft['request_id'],33,trigger='accepted',**base)['state']=='draft'
        assert work.reserve_automatic_publication(cur,*route,draft['request_id'],33,reply_text='Synthetic reply',**{**base,'mode':'automatic'}) is None


def test_auto_dispatch_receipt_unknown_is_terminal_and_route_bound(current):
    db,route=current
    with db.cursor() as cur:
        draft=work.lease(cur,*route,trigger='incoming',**COMMON)
        request=draft['request_id']
        auth={k:v for k,v in COMMON.items() if k!='actor'}
        work.finish_draft(cur,*route,request,11,trigger='incoming',**auth)
        assert work.reserve_automatic_publication(cur,*route,request,11,reply_text="Synthetic reply",**{**auth,'authorized':False}) is None
        assert work.reserve_automatic_publication(cur,*route,request,11,reply_text='Synthetic reply',**auth)['state']=='publishing'
        assert work.reserve_automatic_publication(cur,*route,request,11,reply_text='Synthetic reply',**auth) is None
        assert work.settle_publication(cur,A,CA,replace(OBSERVED,comment='90'),request,confirmed=True) is None
        assert work.settle_publication(cur,A,CA,OBSERVED,request,confirmed=False)['state']=='unknown'
        assert work.settle_publication(cur,A,CA,OBSERVED,request,confirmed=True) is None
        assert work.lease(cur,*route,trigger='incoming',**COMMON) is None


@pytest.mark.parametrize('mode,kind,expected',[('manual','draft','draft'),('review','accept','draft'),
    ('automatic','accept','accepted'),('review','draft','denied')])
def test_staff_paths_bind_exact_proof_and_mode_without_publication(current,monkeypatch,mode,kind,expected):
    import asyncio
    import json
    import tenant_comment_ai_source as source
    import tenant_comment_ai_staff as staff
    from test_tenant_support_inbox import PROFILE

    db,_=current
    monkeypatch.setattr(staff,'_connect',lambda:db)
    monkeypatch.setattr(source,'_target',lambda *a:None)
    route={'provider':'instagram','source_id':CA,'generation':OBSERVED.generation,
           'publication':OBSERVED.publication,'comment':OBSERVED.comment}
    scopes=[{'provider':'instagram_comments','channel_id':CA,'comment_generation':OBSERVED.generation,
             'comment_activated_at':OBSERVED.posted-2}]
    db.execute("UPDATE saas_ai_agents SET scopes=%s::jsonb,mode=%s,model='test-model' WHERE id=%s",
               (json.dumps(scopes),mode,AGENT))
    db.commit()
    reads,calls=[],[]
    async def read(profile,provider,source_id,generation,publication,comment):
        reads.append((provider,source_id,generation,publication,comment))
        assert (generation,publication,comment)==(OBSERVED.generation,OBSERVED.publication,OBSERVED.comment)
        return OBSERVED
    def generate(profile,source_id,observation,key,context,recheck):
        calls.append(key)
        assert observation==OBSERVED
        with db.cursor() as cur:
            assert context(cur)[3]['id']==AGENT
        db.commit()
        recheck()
        return {'text':'Synthetic draft'}
    monkeypatch.setattr(source,'read',read)
    monkeypatch.setattr(source,'generate_draft',generate)
    if expected=='denied':
        with pytest.raises(TenantLinearError,match='comment_ai_mode_changed'):
            asyncio.run(staff.staff(PROFILE,route,kind))
    else:
        result=asyncio.run(staff.staff(PROFILE,route,kind))
        assert result['state']==expected
        assert len(reads)==(2 if expected=='draft' else 1)
        assert len(calls)==int(expected=='draft')
        assert all(row['state']!='publishing' for row in db.execute("SELECT state FROM saas_ai_comment_work"))
        db.commit()


def test_owner_selection_persists_generation_and_nonretroactive_activation(current,monkeypatch):
    import asyncio
    import tenant_ai_agents_store as agents
    import tenant_comment_ai_source as source
    import tenant_comment_ai_selection as selection
    from test_tenant_support_inbox import PROFILE

    db,_=current
    monkeypatch.setattr(agents,'_connect',lambda:db)
    monkeypatch.setattr(source,'_target',lambda *a:None)
    monkeypatch.setattr(selection,'time',lambda:1000)
    profile={**PROFILE,'role':'owner','active':True}
    async def verified(*args):
        return {'provider':'instagram','generation':OBSERVED.generation,'connected':True,'comments_read':True,
                'comments_reply':True,'schema':1,'source_id':CA}
    monkeypatch.setattr(source,'capability',verified)
    proof=asyncio.run(selection.verify(profile,[{'provider':'instagram','id':CA}]))
    version=db.execute("SELECT version FROM saas_ai_agents WHERE id=%s",(AGENT,))[0]['version']
    db.commit()
    command={'expected_version':version,'scopes':[{'provider':'instagram_comments','channel_id':CA}]}
    with pytest.raises(TenantLinearError,match='comment_source_unavailable'):
        agents.save_agent(PROFILE,command,agent_id=AGENT,comment_proof=proof)
    monkeypatch.setattr(selection,'runtime_ready',lambda:True)
    with pytest.raises(TenantLinearError):
        agents.save_agent(PROFILE,command,agent_id=AGENT,comment_proof={'generation':OBSERVED.generation})
    row=agents.save_agent(PROFILE,command,agent_id=AGENT,comment_proof=proof)
    assert row['scopes'][0]['comment_generation']==OBSERVED.generation
    assert row['scopes'][0]['comment_activated_at']==1000
    monkeypatch.setattr(selection,'time',lambda:1003)
    saved=agents.save_agent(PROFILE,{'expected_version':row['version'],'mode':'review'},agent_id=AGENT)
    assert saved['scopes'][0]['comment_activated_at']==1003


def provision_publication(cur,route):
    draft=work.lease(cur,*route,trigger='incoming',**COMMON)
    request=draft['request_id']
    auth={k:v for k,v in COMMON.items() if k!='actor'}
    work.finish_draft(cur,*route,request,11,trigger='incoming',**auth)
    work.reserve_automatic_publication(cur,*route,request,11,reply_text='Synthetic reply',**auth)
    from hashlib import sha256
    tenant,source,comment,agent,version=route
    return {'tenant':tenant,'source_id':source,'provider':comment.provider,'generation':comment.generation,
            'publication':comment.publication,'comment':comment.comment,'proof_revision':comment.revision,
            'agent_id':agent,'agent_version':version,'request_id':request,'actor':11,
            'reply_digest':sha256(b'Synthetic reply').hexdigest(),'time':102,'provider_clear':True}


def test_dispatch_proof_is_signed_fresh_separated_and_requires_provider_clear(current):
    from tenant_comment_ai_dispatch import seal,verify_envelope
    db,route=current
    with db.cursor() as cur:
        proof=provision_publication(cur,route)
    secret='synthetic only'*4
    raw,signature=seal(secret,proof)
    assert verify_envelope(secret,raw,signature,'instagram',105)==proof
    for args in ((secret,raw,signature,'tiktok',102),(secret,raw,signature,'instagram',113),
                 (secret,raw,signature,'instagram',91),('other'*8,raw,signature,'instagram',102),
                 (secret,raw.replace(b'42',b'43'),signature,'instagram',102)):
        with pytest.raises(ValueError):
            verify_envelope(*args)
    for wrong in ({'provider_clear':False},{'provider_clear':1},{'actor':True},{'reply_digest':'abc'}):
        raw,sig=seal(secret,{**proof,**wrong})
        with pytest.raises(ValueError):
            verify_envelope(secret,raw,sig,'instagram',102)


@pytest.mark.parametrize('block',['none','takeover','expired','changed_mode','wrong_digest','scope','unverified_receipt'])
def test_one_shot_dispatch_rechecks_current_route_agent_and_takeover(current,monkeypatch,block):
    import json
    from tenant_comment_ai_dispatch import consume
    from test_tenant_support_inbox import PROFILE
    db,route=current
    monkeypatch.setenv('AI_AGENTS_ENABLED','1')
    monkeypatch.setattr('tenant_comment_ai_source._target',lambda *a:None)
    with db.cursor() as cur:
        scopes=[{'provider':'instagram_comments','channel_id':CA,'comment_generation':OBSERVED.generation,
                 'comment_activated_at':100}]
        cur.execute("UPDATE saas_ai_agents SET scopes=%s::jsonb,mode='automatic',model='test-model' WHERE id=%s",
                    (json.dumps(scopes),AGENT))
        proof=provision_publication(cur,route)
        if block=='takeover':
            assert work.accept(cur,*route,33,authorized=True)['accepted_by']==33
        if block=='expired':
            cur.execute("UPDATE saas_ai_comment_work SET dispatch_deadline=clock_timestamp()-interval '1 second'")
        if block=='changed_mode':
            cur.execute("UPDATE saas_ai_agents SET mode='review' WHERE id=%s",(AGENT,))
        if block=='wrong_digest':
            proof['reply_digest']='b'*64
        if block=='scope':
            proof['comment']='333'
        if block=='unverified_receipt':
            assert work.settle_publication(cur,A,CA,OBSERVED,proof['request_id'],confirmed=True) is None
            return
        profile={**PROFILE,'role':'owner','active':True}
        assert consume(cur,profile,proof) is (block=='none')
        assert not consume(cur,profile,proof)
        if block=='none':
            with pytest.raises(TenantLinearError):
                work.accept(cur,*route,33,authorized=True)
            assert work.settle_publication(cur,A,CA,OBSERVED,proof['request_id'],confirmed=True)['state']=='accepted'


def test_private_dispatch_endpoint_provides_only_a_boolean(monkeypatch):
    import asyncio
    from aiohttp.test_utils import make_mocked_request
    from tenant_comment_ai_dispatch import handler
    import tenant_comment_ai_dispatch as dispatch_module

    async def read_body(request,limit):
        assert limit==4096
        return b'fixture'
    monkeypatch.setattr('tenant_browser_calls_api.body',read_body)
    calls=[]
    def authorize(secret,body,signature,provider):
        calls.append((secret,body,signature,provider))
        return signature=='permit'
    monkeypatch.setattr(dispatch_module,'authorize',authorize)
    fn=handler('instagram',lambda:'secret')
    async def test():
        for method,path,proof,status in [
            ('GET','/private','permit',403),('POST','/private?browser=1','permit',403),
            ('POST','/private','denied',403),('POST','/private','permit',204),
        ]:
            response=await fn(make_mocked_request(method,path,headers={
                'Content-Type':'application/json','X-Comment-AI-Proof':proof}))
            assert response.status==status and not response.body and response.headers['Cache-Control']=='no-store'
    asyncio.run(test())
    assert calls==[('secret',b'fixture','denied','instagram'),('secret',b'fixture','permit','instagram')]
