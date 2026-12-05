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
