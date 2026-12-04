from uuid import uuid4

import pytest

import tenant_instagram_automatic_queue as auto
from test_instagram_work import A,SOURCE,GENERATION,THREAD,PEER,workspace,db,database


def test_automatic_requires_explicit_epoch_global_flags_source_and_nonstaging(monkeypatch):
    for key,value in {'INSTAGRAM_TENANT_ID':A,'INSTAGRAM_SOURCE_ID':SOURCE,'INSTAGRAM_INBOX_ENABLED':'1',
                      'AI_AGENTS_ENABLED':'1','AI_AGENTS_AUTO_SEND_ENABLED':'1'}.items():
        monkeypatch.setenv(key,value)
    monkeypatch.delenv('INSTAGRAM_AUTOMATIC_WORKER_ENABLED',raising=False)
    monkeypatch.delenv('STAGING_MODE',raising=False)
    assert auto.scope() is None
    monkeypatch.setenv('INSTAGRAM_AUTOMATIC_WORKER_ENABLED','1')
    monkeypatch.setenv('INSTAGRAM_AUTOMATIC_EPOCH','invalid')
    assert auto.scope() is None
    epoch=str(uuid4())
    monkeypatch.setenv('INSTAGRAM_AUTOMATIC_EPOCH',epoch)
    assert auto.scope()==(A,SOURCE,epoch)
    monkeypatch.setenv('STAGING_MODE','1')
    assert auto.scope() is None


def test_replay_baseline_dedupe_resume_and_no_payload_storage(workspace,db):
    active=(A,SOURCE,str(uuid4()))
    now=2_000_000_000
    since=now-1_000_000
    start={'generation':GENERATION,'after':100,'since':since,'events':[]}
    stub={'thread':THREAD,'peer':PEER,'mid':'new','ts':now-10,'seen':now-1}
    envelope={**start,'after':101,'events':[stub,{**stub,'mid':'old','ts':since-1},
                         {**stub,'mid':'hostile-with-content','body':'cannot persist'}]}
    with db.cursor() as cur:
        auto.provision(cur)
        assert auto.checkpoint(cur,active)==('',0,0)
        with pytest.raises(ValueError):
            auto.admit_page(cur,active,('',0,0),envelope,now_us=now)
        auto.admit_page(cur,active,('',0,0),start,now_us=now)
        previous=auto.checkpoint(cur,active)
        auto.admit_page(cur,active,previous,envelope,now_us=now)
        auto.admit_page(cur,active,previous,envelope,now_us=now)
        auto.admit_page(cur,active,auto.checkpoint(cur,active),{**envelope,'after':102},now_us=now)
        assert db.execute("SELECT message_id,status FROM saas_instagram_automatic_arrivals")==[
            {'message_id':'new','status':'queued'}]
        renewed=(A,SOURCE,str(uuid4()))
        assert auto.checkpoint(cur,renewed)==('',0,0)
        auto.admit_page(cur,renewed,('',0,0),{**start,'after':102,'since':now},now_us=now)
        assert db.execute("SELECT message_id,status FROM saas_instagram_automatic_arrivals")==[
            {'message_id':'new','status':'skipped'}]
