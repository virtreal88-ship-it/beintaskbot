"""The explicit recovery work unit is exercised without a live provider."""
import asyncio
import json
from dataclasses import replace

import pytest

from tenant_linear_policy import TenantLinearError
from tenant_zernio_client import API, APIError, ProtocolError
import tenant_zernio_comment_recovery_store as store
import tenant_zernio_comment_recovery_worker as runner
import tenant_zernio_inbox as inbox
from test_tenant_support_inbox import database, db
from test_tenant_zernio_comment_read import ACCOUNT, VIDEO, post, post_page, branch_page, entry
from test_tenant_zernio_comment_recovery_store import A, CA, OWNER, STAFF, bound, count

READ = "synthetic-comments-read-key"
ACCOUNTS = "synthetic-accounts-only-key"


def config(scope):
    return {"ZERNIO_TIKTOK_WEBHOOK_ENABLED":"1","ZERNIO_TIKTOK_WEBHOOK_RECEIVER_ID":"a"*64,
            "ZERNIO_TIKTOK_WEBHOOK_SECRET":"s"*48,"ZERNIO_TIKTOK_TENANT_ID":A,
            "ZERNIO_TIKTOK_SOURCE_ID":CA,"ZERNIO_TIKTOK_ACCOUNT_ID":ACCOUNT,
            "ZERNIO_TIKTOK_INCARNATION":scope.incarnation,runner.ENABLED:"1",
            runner.READ_CREDENTIAL:READ,"ZERNIO_API_KEY":ACCOUNTS}


class SyntheticResponse:
    def __init__(self, owner, code, payload):
        self.status,self.payload,self.owner=code,payload,owner
        self.content=self
        self.headers={}

    async def iter_chunked(self,_):
        yield json.dumps(self.payload).encode()

    async def __aenter__(self):
        if self.owner.on_get is not None:
            response=self.owner.on_get()
            if asyncio.iscoroutine(response):
                await response
        return self

    async def __aexit__(self,*_):
        return None


class Transport:
    def __init__(self, db, *responses, on_get=None):
        self.db=db
        self.responses=iter(responses)
        self.on_get=on_get
        self.calls=[]
        self.sessions=0
        self._retry_connection=True

    def __call__(self,*,trust_env):
        assert trust_env is False
        self.sessions+=1
        return self

    async def __aenter__(self):
        assert not self.db.transaction
        return self

    async def __aexit__(self,*_):
        assert not self.db.transaction

    def request(self, method, url, **kwargs):
        assert not self.db.transaction
        assert method=="GET" and kwargs["allow_redirects"] is False and self._retry_connection is False
        assert kwargs["headers"]["Authorization"]=="Bearer "+READ
        # Test logs never contain authorization values or provider payloads.
        self.calls.append((url,kwargs["params"].copy()))
        return SyntheticResponse(self,*next(self.responses))


async def db_inline(operation,*args):
    return operation(*args)


def work(db,env,wire):
    return runner.CommentRecoveryWorker(connection=lambda:db,env=env,db_runner=db_inline,
                                        session_factory=wire)


def do(worker,scope,profile=OWNER,**args):
    return asyncio.run(worker.run_unit(scope,profile,collection="external",**args))


def test_default_off_read_only_separate_key_and_exact_receiver_before_io(bound):
    db,scope=bound
    env=config(scope)
    wire=Transport(db)
    worker=work(db,env,wire)
    other=replace(scope,account_id="b"*24)
    assert do(worker,other)=="disabled"
    assert do(worker,replace(scope,incarnation=CA))=="disabled"
    env.pop(runner.ENABLED)
    assert do(worker,scope)=="disabled"
    env[runner.ENABLED]="1"
    env.pop(runner.READ_CREDENTIAL)
    assert do(worker,scope)=="disabled"
    env[runner.READ_CREDENTIAL]=ACCOUNTS
    assert do(worker,scope)=="disabled"
    assert not wire.calls and not wire.sessions
    assert count(db,store.TABLE)==0


def test_one_get_per_work_unit_resume_then_exhausted_without_new_get(bound):
    db,scope=bound
    env=config(scope)
    wire=Transport(db,(200,post_page(1,post(account=ACCOUNT),more=True)),(200,post_page(2,more=False)),
                   (200,branch_page(entry("x"),accountId=ACCOUNT)))
    worker=work(db,env,wire)
    assert do(worker,scope)=="applied"
    assert len(wire.calls)==1
    assert do(worker,scope)=="applied"
    assert [params["page"] for _,params in wire.calls]==["1","2"]
    assert do(worker,scope)=="exhausted"
    assert len(wire.calls)==2
    assert do(worker,scope,video=VIDEO)=="applied"
    assert wire.calls[-1]==(API+"/inbox/comments/"+VIDEO,{"accountId":ACCOUNT,"limit":"25"})
    assert count(db,store.TABLE)==3
    assert count(db,"saas_zernio_tiktok_inbox")==0
    assert count(db,"saas_zernio_tiktok_comments")==0


def test_live_authority_rechecked_after_get_and_no_false_success_on_provider_403(bound):
    db,scope=bound
    env=config(scope)
    wire=Transport(db,(403,{"code":"insufficient_permissions"}))
    with pytest.raises(APIError) as denied:
        do(work(db,env,wire),scope)
    assert denied.value.status==403 and denied.value.code=="insufficient_permissions"
    assert len(wire.calls)==1 and count(db,store.TABLE)==0
    wire=Transport(db)
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        do(work(db,env,wire),scope,profile={**STAFF,"role":"owner"})
    assert not wire.calls and not wire.sessions

    def rotate():
        with db,db.cursor() as cur:
            epoch=inbox.prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=scope.incarnation)
            inbox.set_active(cur,A,CA,epoch,active=True)
    wire=Transport(db,(200,post_page(1,post(account=ACCOUNT),more=False)),on_get=rotate)
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        do(work(db,env,wire),scope)
    assert len(wire.calls)==1 and count(db,store.TABLE)==0


def test_config_change_and_parallel_attempt_do_not_write_stale_pages_or_repeat_get(bound):
    db,scope=bound
    env=config(scope)

    async def scenario():
        begun, finish=asyncio.Event(),asyncio.Event()
        async def pause():
            begun.set()
            await finish.wait()
        wire=Transport(db,(200,post_page(1,post(account=ACCOUNT),more=False)),on_get=pause)
        worker=work(db,env,wire)
        running=asyncio.create_task(worker.run_unit(scope,OWNER,collection="external"))
        await begun.wait()
        assert await worker.run_unit(scope,OWNER,collection="external")=="busy"
        env[runner.READ_CREDENTIAL]="synthetic-rotated-read-key"
        finish.set()
        assert await running=="stale"
        assert len(wire.calls)==1

    asyncio.run(scenario())
    assert count(db,store.TABLE)==0


def test_get_only_wire_rejects_write_and_wrong_endpoint_before_session_request(bound):
    db,scope=bound
    wire=Transport(db)
    client=runner._GetOnlyZernioClient(wire,READ,ACCOUNT)
    for operation in (lambda:client.reply_comment(VIDEO,"parent",text="x",key="synthetic"),
                      lambda:client.list_accounts(),
                      lambda:client._request("GET","/posts",params={"accountId":"different"}),
                      lambda:client._request("GET","/posts",params={"accountId":ACCOUNT,"platform":"instagram"}),
                      lambda:client._request("GET","/inbox/comments/a",params={"accountId":ACCOUNT})):
        with pytest.raises(ProtocolError,match="comment_recovery_get_only"):
            asyncio.run(operation())
    assert not wire.calls
