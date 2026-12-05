"""Never project body text or infer fresh evidence from an old TikTok archive."""
import asyncio
import hashlib
from datetime import datetime, timedelta, timezone
import time

from aiohttp.test_utils import TestClient, TestServer
import pytest

from journal import Journal
from private_api import application
from test_gateway import row
from uuid import uuid4


@pytest.fixture
def setup(tmp_path):
    journal=Journal(tmp_path/'journal.sqlite')
    scope=str(uuid4()),str(uuid4())
    journal.configure(*scope,60)
    journal.observe_threads(*scope,[("thread","Synthetic","old")])
    first=row(101)
    journal.page(*scope,'thread',[first],previous=None)
    journal.bind_peer(*scope,'thread','peer')
    latest={**row(102,'private synthetic question'),'stamp':(datetime.now(timezone.utc)-timedelta(seconds=5)).isoformat()}
    journal.page(*scope,'thread',[first,latest],previous='101')
    journal.resolve_activity(*scope,'thread',True)
    journal.transition(*scope,'thread','11','accept',0)
    return journal,scope,latest


@pytest.mark.parametrize('state',[None,'foreign','pending','stale','legacy','rebind','outgoing','closed'])
def test_only_latest_current_assignment_and_verified_incoming_are_attested(setup,state):
    j,scope,latest=setup
    actor='12' if state=='foreign' else '11'
    if state=='pending':
        j.observe_threads(*scope,[("thread","Synthetic","new unread preview")])
    if state in ('stale','legacy','rebind'):
        with j.transaction() as db:
            if state=='stale': db.execute("UPDATE inbox_activity SET head_verified_at=?",(time.time()-600,))
            if state=='legacy': db.execute("UPDATE messages SET recorded_at=NULL WHERE message='102'")
            if state=='rebind': db.execute("UPDATE account_generations SET generation=?",('a'*32,))
    if state=='outgoing':
        j.page(*scope,'thread',[latest,row(103,'already answered','owner')],previous='102')
        j.resolve_activity(*scope,'thread',True)
    if state=='closed':
        j.transition(*scope,'thread','11','close',1)
    if state:
        with pytest.raises(LookupError):
            j.follow_up_proof(*scope,'thread',actor)
    else:
        evidence=j.follow_up_proof(*scope,'thread',actor)
        assert evidence['incoming_id']=='102' and evidence['operator']=='11' and evidence['revision']==1
        assert 0<evidence['incoming_us']<=evidence['first_seen_us']
        assert evidence['digest']==hashlib.sha256(latest['text'].encode()).hexdigest()
        assert latest['text'] not in str(evidence)
        assert 'first_seen_us' not in str(j.history(*scope,'thread'))


def test_private_metadata_endpoint_requires_exact_binding_and_staff(setup):
    j,scope,latest=setup
    token='synthetic-private-token'*3
    async def check():
        params={'thread':'thread','sales_follow_up_proof':'1'}
        auth={'Authorization':'Bearer '+token,'X-Tenant-Id':scope[0],'X-Account-Id':scope[1]}
        async with TestClient(TestServer(application(j,*scope,token))) as client:
            for headers,status in (({},403),(auth,403),({**auth,'X-TikTok-Operator':'12'},404),
                                   ({**auth,'X-TikTok-Operator':'11','X-Account-Id':str(uuid4())},404)):
                assert (await client.get('/v1/dialogs',params=params,headers=headers)).status==status
            result=await client.get('/v1/dialogs',params=params,headers={**auth,'X-TikTok-Operator':'11'})
            assert result.status==200 and result.headers['Cache-Control']=='no-store'
            assert latest['text'] not in await result.text()
    asyncio.run(check())
