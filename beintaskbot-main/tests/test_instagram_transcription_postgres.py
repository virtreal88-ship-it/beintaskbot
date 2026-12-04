"""Use the existing PostgreSQL concurrency suite to prove one ASR dispatch."""
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
import pytest

from test_connect_channel_multiprocess import database
from test_instagram_transcription import clip
from test_instagram_ai import db,workspace,direct
from tenant_linear_policy import TenantLinearError
import tenant_instagram_transcription as asr
import tenant_ai_spend_budget as budget


def test_parallel_distinct_request_ids_for_same_clip_dispatch_once(clip,workspace,monkeypatch):
    profile,proof,data,_,provider,_=clip
    def connection():
        return psycopg.connect(workspace.dsn,row_factory=dict_row)
    monkeypatch.setattr(asr,'_connect',connection)
    monkeypatch.setattr(budget,'_connect',connection)
    entered=threading.Event()
    release=threading.Event()
    def wait_at_provider(*args,**kwargs):
        entered.set()
        assert release.wait(15)
        return 'Synthetic transcript',{}
    provider.side_effect=wait_at_provider
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(asr.execute,profile,proof,data)
        try:
            assert entered.wait(10)
            second=pool.submit(asr.execute,profile,proof,{**data,'request':str(uuid4())})
            with pytest.raises(TenantLinearError,match='unknown'):
                second.result(10)
        finally:
            release.set()
        assert first.result(10)['state']=='ready'
    assert provider.call_count==1
    assert workspace.execute("SELECT count(*) AS n FROM saas_ai_spend_reservations")[0]['n']==1
