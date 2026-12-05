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
        assert work.reserve_automatic_publication(cur,*route,automatic['request_id'],11,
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
        assert work.reserve_automatic_publication(cur,*route,draft['request_id'],33,**{**base,'mode':'automatic'}) is None


def test_auto_dispatch_receipt_unknown_is_terminal_and_route_bound(current):
    db,route=current
    with db.cursor() as cur:
        draft=work.lease(cur,*route,trigger='incoming',**COMMON)
        request=draft['request_id']
        auth={k:v for k,v in COMMON.items() if k!='actor'}
        work.finish_draft(cur,*route,request,11,trigger='incoming',**auth)
        assert work.reserve_automatic_publication(cur,*route,request,11,**{**auth,'authorized':False}) is None
        assert work.reserve_automatic_publication(cur,*route,request,11,**auth)['state']=='publishing'
        with pytest.raises(TenantLinearError,match='comment_already_handled'):
            work.accept(cur,*route,33,authorized=True)
        assert work.reserve_automatic_publication(cur,*route,request,11,**auth) is None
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
