"""Exact TikTok Native acceptance/head windows; no live browser or messages."""
import time
from datetime import datetime,timezone
from pathlib import Path
import sys

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from journal import Conflict,Journal
import training_window


def stamp(seconds):
    return datetime.fromtimestamp(seconds,timezone.utc).isoformat()


@pytest.fixture
def conversation(tmp_path,monkeypatch):
    tenant='00000000-0000-4000-8000-000000000101'
    account='00000000-0000-4000-8000-000000000201'
    scope=tenant,account,'thread'
    t=int(time.time())-20
    clock=[t]
    monkeypatch.setattr(time,'time_ns',lambda:clock[0]*1_000_000_000)
    j=Journal(tmp_path/'synthetic.sqlite')
    j.configure(tenant,account,60)
    j.observe_threads(tenant,account,[('thread','Test','latest fixture')])
    def row(mid,after,sender='peer',**kw):
        return {'id':str(mid),'text':f'Fixture body {mid}','sender':sender,
                'outgoing':sender=='owner','stamp':stamp(t+after),**kw}
    base=row(10,-10)
    # Initial import alone cannot prove earlier history or acceptance.
    j.page(*scope,[base],previous=None,training_observation=('peer',(t-1)*1_000_000))
    j.bind_peer(*scope,'peer')
    def page(rows,previous,after,*,authoritative=True):
        clock[0]=t+after
        j.page(*scope,rows,previous=str(previous),training_observation=(
            ('peer',(t+after)*1_000_000) if authoritative else None))
    return j,scope,t,clock,base,row,page


@pytest.mark.parametrize('case',['exact','no_accept_proof','unwitnessed','late','transfer','rebind','attachment','pending'])
def test_training_fences_real_acceptance_overlap_generation_and_cutoff(conversation,case):
    j,scope,t,clock,base,row,page=conversation
    if case!='no_accept_proof':
        page([base],10,1)
    clock[0]=t+2
    assert j.transition(*scope,'7','accept',0)['revision']==1
    one=row(11,3)
    two=row(12,4,'owner')
    if case=='attachment':
        one['kind']='audio'
    cutoff=(t+6)*1_000_000
    page([base,one,two],10,8 if case=='late' else 5,authoritative=case!='unwitnessed')
    clock[0]=t+7
    if case=='exact':
        with pytest.raises(Conflict,match='head not witnessed'):
            training_window.read(j,*scope,'7',cutoff)
    tail=row(13,8)
    page([two,tail],12,9)
    clock[0]=t+11
    if case=='transfer':
        j.transition(*scope,'7','transfer',1,target='8')
        subject='8'
    else:
        subject='7'
    if case=='rebind':
        with j.transaction() as db:
            db.execute("UPDATE account_generations SET generation='other'")
    if case=='pending':
        j.observe_threads(*scope[:2],[('thread','New unread','changed since snapshot')],enqueue_new=True)
    if case=='exact':
        result=training_window.read(j,*scope,subject,cutoff)
        assert [row['id'] for row in result['messages']]==['11','12']
        assert [row['role'] for row in result['messages']]==['customer','unverified']
        assert result['accepted_us']==(t+2)*1_000_000
        with pytest.raises(LookupError):
            training_window.read(j,*scope,'8',cutoff)
        # Replay excludes the after-cutoff row and cannot update first seen.
        page([tail],13,12)
        assert training_window.read(j,*scope,subject,cutoff)==result
    else:
        with pytest.raises((Conflict,LookupError)):
            training_window.read(j,*scope,subject,cutoff)


def test_private_gateway_requires_scope_operator_and_exact_cutoff(conversation):
    import asyncio
    from aiohttp.test_utils import TestClient, TestServer
    from private_api import application

    j,scope,t,clock,base,row,page=conversation
    page([base],10,1)
    clock[0]=t+2
    j.transition(*scope,'7','accept',0)
    one=row(11,3)
    page([base,one],10,5)
    page([one],11,8)
    cutoff=(t+6)*1_000_000
    clock[0]=t+9
    token='synthetic-token-'*3
    h={'Authorization':'Bearer '+token,'X-Tenant-Id':scope[0],'X-Account-Id':scope[1],'X-TikTok-Operator':'7'}
    query={'training_window':'thread','cutoff_us':str(cutoff)}
    async def check():
        async with TestClient(TestServer(application(j,*scope[:2],token))) as client:
            path='/v1/dialogs'
            wrong=await client.get(path,params=query,headers={**h,'X-TikTok-Operator':'8'})
            assert wrong.status==404 and 'Fixture body' not in await wrong.text()
            foreign=await client.get(path,params=query,headers={**h,'X-Account-Id':'other'})
            assert foreign.status==404 and 'Fixture body' not in await foreign.text()
            over=await client.get(path,params={**query,'cutoff_us':str((t+30)*1_000_000)},headers=h)
            assert over.status==400
            valid=await client.get(path,params=query,headers=h)
            assert valid.status==200,await valid.text()
            assert [value['id'] for value in (await valid.json())['messages']]==['11']
    asyncio.run(check())


def test_private_assignment_exposes_only_current_original_employee(conversation):
    j,scope,t,clock,base,row,page=conversation
    with pytest.raises(LookupError):
        training_window.accepted_route(j,*scope,'7')
    page([base],10,1)
    clock[0]=t+2
    j.transition(*scope,'7','accept',0)
    exact=training_window.accepted_route(j,*scope,'7')
    assert set(exact)=={'thread','generation','peer','work_revision','accepted_us'}
    assert exact['work_revision']==1 and exact['accepted_us']==(t+2)*1_000_000
    assert exact['peer']=='peer'
    with pytest.raises(LookupError):
        training_window.accepted_route(j,*scope,'9')
    j.transition(*scope,'7','transfer',1,target='9')
    for actor in ('7','9'):
        with pytest.raises(LookupError):
            training_window.accepted_route(j,*scope,actor)


def test_private_pending_can_request_only_accepted_latest_head(conversation):
    import asyncio
    from types import SimpleNamespace
    from aiohttp.test_utils import TestClient,TestServer
    from private_api import application

    j,scope,t,clock,base,row,page=conversation
    page([base],10,1)
    clock[0]=t+2
    j.transition(*scope,'7','accept',0)
    clock[0]=t+5
    token='synthetic-token-'*3
    headers={'Authorization':'Bearer '+token,'X-Tenant-Id':scope[0],'X-Account-Id':scope[1],'X-TikTok-Operator':'7'}
    query={'training_window':'thread','cutoff_us':str((t+4)*1_000_000)}
    runtime=SimpleNamespace(state='connected',requested_history='unrelated')
    async def check():
        async with TestClient(TestServer(application(j,*scope[:2],token,runtime=runtime))) as client:
            route='/v1/dialogs'
            wrong=await client.get(route,params=query,headers={**headers,'X-TikTok-Operator':'8'})
            assert wrong.status==404 and runtime.requested_history=='unrelated'
            pending=await client.get(route,params=query,headers=headers)
            assert pending.status==409 and await pending.json()=={'error':'training_waiting_for_history'}
            assert runtime.requested_history=='unrelated'
            runtime.requested_history=None
            pending=await client.get(route,params=query,headers=headers)
            assert pending.status==409 and runtime.requested_history=='thread'
            runtime.requested_history=None
            pending=await client.get(route,params=query,headers=headers)
            assert pending.status==409 and runtime.requested_history is None
    asyncio.run(check())
