"""Two independent PostgreSQL connections serialize an Instagram reply against close."""
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
import pytest

from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import db
from test_instagram_work import workspace, STAFF, OTHER, call, change
import tenant_instagram_work as work
from tenant_linear_policy import TenantLinearError


def test_simultaneous_claim_and_close_during_confirmed_dispatch(db,workspace,monkeypatch):
    monkeypatch.setattr(work,'_connect',lambda:psycopg.connect(db.dsn,row_factory=dict_row))
    start=threading.Barrier(2)
    def claim(member):
        start.wait(5)
        try:
            change(member,workspace,'accept',0)
            return member
        except TenantLinearError:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(claim,(STAFF,OTHER)))
        assert results.count(None)==1
        winner=next(m for m in results if m is not None)
        send_entered=threading.Event()
        release_send=threading.Event()
        def forwarded(payload):
            send_entered.set()
            assert release_send.wait(6)
            return {'state':'accepted'}
        send=pool.submit(call,winner,'send',workspace,forwarded,request=str(uuid4()),revision=1,text='synthetic')
        assert send_entered.wait(5)
        close=pool.submit(change,winner,workspace,'close',1)
        try:
            with pytest.raises(TimeoutError):close.result(timeout=.3)
        finally:
            release_send.set()
        assert send.result(timeout=6)=={'state':'accepted'}
        assert close.result(timeout=6)['revision']==2
        with pytest.raises(TenantLinearError):
            call(winner,'send',workspace,lambda _:pytest.fail('closed send dispatched'),
                 request=str(uuid4()),revision=2,text='stale tab')
