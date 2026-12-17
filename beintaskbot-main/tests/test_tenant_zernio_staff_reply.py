"""Loopback CRM staff replies with isolated database and synthetic provider."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import time
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

import tenant_zernio_outbox as o
from tenant_zernio_staff_access import apply_work
from tenant_zernio_staff_reply import ENDPOINT, FLAG, _available, can_reopen, offer, route
from tenant_zernio_staff_send_pilot import migrate_retirement
from tenant_zernio_permanent_retirement import migrate as migrate_permanent, record_verified
from tenant_zernio_webhook import configured_receiver
from test_tenant_zernio_client import Response
from test_tenant_zernio_direct_actions import ORIGIN, config
from test_tenant_zernio_staff_access import _actor, _auth, db, database, setup


@pytest.mark.parametrize("outcome,permanent,recovery",[("accepted",False,False),("unknown",False,False),("not_sent",False,False),("accepted",True,False),("accepted",False,True)])
def test_staff_reply_persists_intent_across_requests(setup,outcome,permanent,recovery):
    db, initial_scope, _=setup
    env={**config(initial_scope.incarnation),"TIKTOK_PILOT_ENABLED":"0","RAILWAY_DEPLOYMENT_ID":str(uuid4()),
         "ZERNIO_TIKTOK_DIRECT_API_KEY":"fixture-zernio-credential","ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1",
         "ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1",FLAG:"1"}
    scope=configured_receiver(env)
    thread="new"
    fence,legacy_account=uuid4(),str(uuid4())
    with db.cursor() as cur:
        o.migrate(cur);migrate_retirement(cur)
        o.enable_after_cutover(cur,*scope.scope,legacy_fence_receipt=fence,
                              archive_manifest_digest="a"*64,verify_legacy_fence=lambda *_:True)
        cur.execute("""INSERT INTO saas_zernio_tiktok_staff_retirement
                VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,'synthetic',%s,true,true,true)""",
                (str(fence),*scope.scope,scope.account_id,env["RAILWAY_DEPLOYMENT_ID"],legacy_account,datetime.now(timezone.utc)-timedelta(days=2 if permanent else 0)))
        operator=_actor(cur,scope,31)
        source_rev=operator.revision(thread)
        apply_work(cur,operator,thread,expected_revision=source_rev,action="accept",expected_work_revision=1)
        page={"thread":thread,"journal_source_revision":source_rev,"work":{"state":"accepted","revision":2}}
        if permanent:
            migrate_permanent(cur)
            exact=(*scope.scope,scope.account_id)
            verified=dict(old_account_id=legacy_account,old_generation="synthetic",
                deleted_resource_id=str(uuid4()),verification_reference="control-plane-operation:synthetic")
            assert not _available(cur,scope,env)  # old receipt is already expired
            with pytest.raises(o.OutboxError,match="unmatched"):
                record_verified(cur,exact,**{**verified,"old_generation":"another"})
            with pytest.raises(o.OutboxError,match="unmatched"):
                record_verified(cur,exact,**{**verified,"old_account_id":str(uuid4())})
            record_verified(cur,exact,**verified)
            # No dependency on the old record or deployment environment.
            cur.execute("DELETE FROM saas_zernio_tiktok_staff_retirement WHERE receipt_id=%s::uuid",(str(fence),))
            env.pop("TIKTOK_PILOT_ENABLED")
            env.pop("RAILWAY_DEPLOYMENT_ID")
            assert _available(cur,scope,{**env,"RAILWAY_DEPLOYMENT_ID":str(uuid4())})
            assert not _available(cur,scope,{**env,"TIKTOK_PILOT_ENABLED":"1"})
            assert route(member=lambda *_:None,canonical_origin=ORIGIN,connection=lambda:db,
                         env={**env,"TIKTOK_PILOT_ENABLED":"1"}) is None
            cur.execute("UPDATE saas_zernio_tiktok_send_fences SET state='stopped' WHERE legacy_fence_receipt=%s::uuid",(str(fence),))
            assert not _available(cur,scope,env)
            cur.execute("UPDATE saas_zernio_tiktok_send_fences SET state='enabled' WHERE legacy_fence_receipt=%s::uuid",(str(fence),))
        assert offer(cur,_auth(31),scope,page,env)=={"version":1,"work_revision":2}
        assert offer(cur,_auth(32),scope,page,env) is None
    db.commit()

    attempts=[]
    class Provider:
        def request(self,method,url,**kwargs):
            if method=="POST":
                attempts.append(kwargs["json"]["message"])
                if outcome=="unknown":
                    raise TimeoutError()
                if outcome=="not_sent" and len(attempts)==1:
                    return Response(status=429,body=b'{"code":"provider_rate_limit"}')
                value={"success":True,"data":{"messageId":str(len(attempts)),"conversationId":thread}}
            else:
                value={"data":{"id":thread,"accountId":scope.account_id,"platform":"tiktok",
                               "status":"active","participantId":"native-contact"}}
            return Response(body=json.dumps(value).encode())
    async def exercise():
        wires=dict(member=lambda *_args,**_opts:_auth(31),canonical_origin=ORIGIN,connection=lambda:db,session=Provider())
        assert route(**wires,env={**env,FLAG:"0"}) is None
        app=web.Application();app.router.add_route(*route(**wires,env=env))
        body={"expected_tenant_id":scope.tenant_id,"expected_user_id":"31","channel_id":scope.source_id,
              "thread":thread,"expected_source_revision":source_rev,"expected_work_revision":2,
              "request_id":str(uuid4()),"text":"Synthetic first"}
        async with TestClient(TestServer(app)) as client:
            headers={"Origin":ORIGIN}
            assert (await client.post(ENDPOINT,json=body)).status==403
            assert (await client.post(ENDPOINT,json={**body,"thread":"closed"},headers=headers)).status>=400
            stale={**body,"request_id":str(uuid4()),"expected_work_revision":1}
            rejected=await client.post(ENDPOINT,json=stale,headers=headers)
            assert rejected.status==200
            assert await rejected.json()=={"state":"not_sent","request_id":stale["request_id"]}
            assert not attempts
            for _ in range(2):
                started=await client.post(ENDPOINT,json=body,headers=headers)
                assert await started.json()=={"state":outcome,"request_id":body["request_id"],
                                              **({"provider_message_id":"1"} if outcome=="accepted" else {})}
            assert len(attempts)==1
            stale_replay=await client.post(ENDPOINT,json={**body,"expected_work_revision":1},headers=headers)
            assert stale_replay.status==409
            assert len(attempts)==1
            second={**body,"request_id":str(uuid4()),"text":"Synthetic second"}
            attempted=await client.post(ENDPOINT,json=second,headers=headers)
            assert attempted.status==(409 if outcome=="unknown" else 200)
            assert len(attempts)==(1 if outcome=="unknown" else 2)
    asyncio.run(exercise())
    with db.cursor() as cur:
        own=_actor(cur,scope,31)
        other=_actor(cur,scope,32)
        assert apply_work(cur,own,thread,expected_revision=source_rev,action="close",expected_work_revision=2)["work"]["state"]=="closed"
        if recovery:
            import tenant_zernio_automatic_history as mirror
            # Simulate pre-fix accepted replies: payload cleared, no webhook/history.
            cur.execute("DELETE FROM saas_zernio_tiktok_automatic_history")
            assert mirror.candidates(cur,scope)
            cur.execute("SELECT count(*) AS n FROM saas_zernio_tiktok_outbox WHERE body IS NOT NULL")
            assert cur.fetchone()['n']==0
            cur.execute("SELECT provider_message_id,created_at FROM saas_zernio_tiktok_outbox WHERE state='accepted'")
            receipts=list(cur.fetchall())
            class Readback:
                account_id=scope.account_id
                async def list_messages(self,selected,*,limit):
                    assert selected==thread and limit==30
                    return {'messages':[dict(id=r['provider_message_id'],accountId=scope.account_id,
                        conversationId=thread,platform='tiktok',direction='outgoing',isDeleted=False,
                        attachments=[],message='Synthetic first' if r['provider_message_id']=='1' else 'Synthetic second',
                        sentAt=r['created_at'].isoformat(),senderId='synthetic-business') for r in receipts]}
            async def transaction(callback):
                return callback(cur)
            asyncio.run(mirror.reconcile(scope,Readback(),transaction))
            asyncio.run(mirror.reconcile(scope,Readback(),transaction))
            assert mirror.candidates(cur,scope)==[]
        from tenant_zernio_dialog_read import history as owner_history,staff_history
        owner_page=owner_history(cur,_auth(11),scope.source_id,scope.account_id,scope.incarnation,thread,
                                 expected_revision=source_rev,fresh_scope=scope)
        staff_page=staff_history(cur,_auth(31),scope,thread,expected_revision=source_rev)
        for history_page in (owner_page,staff_page):
            sent=[row for row in history_page['messages'] if row['outgoing']]
            if outcome=='accepted':
                assert [(row['message'],row['body']) for row in sent]==[('1','Synthetic first'),('2','Synthetic second')]
            elif outcome=='not_sent':
                assert [(row['message'],row['body']) for row in sent]==[('2','Synthetic second')]
            else:
                assert sent==[]
        if outcome=='accepted':
            from test_tenant_zernio_projection import event,deliver,consume
            echo=event('message.sent',seq=101,native='native-second-echo',external='2',thread=thread)
            echo['message'].update(text='Synthetic second',attachments=[])
            assert deliver(cur,scope.incarnation,echo)=='accepted'
            consume(cur,scope.incarnation)
            echoed=staff_history(cur,_auth(31),scope,thread,expected_revision=source_rev)
            assert [(row['message'],row['body']) for row in echoed['messages'] if row['outgoing']]==[('1','Synthetic first'),('2','Synthetic second')]
        reopen=lambda c,a,t,w:can_reopen(c,a,scope,t,w,env)
        from tenant_linear_policy import TenantLinearError
        with pytest.raises(TenantLinearError):
            apply_work(cur,other,thread,expected_revision=source_rev,action="start",expected_work_revision=3,reopen=reopen)
        with pytest.raises(TenantLinearError):
            apply_work(cur,own,thread,expected_revision=source_rev,action="start",expected_work_revision=2,reopen=reopen)
        updated=apply_work(cur,own,thread,expected_revision=source_rev,action="start",expected_work_revision=3,reopen=reopen)
        assert updated["work"]["state"]=="accepted" and updated["work"]["revision"]==4
    assert len(attempts)==(1 if outcome=="unknown" else 2)


def _fake_draft_history_provider(ai, db, monkeypatch):
    async def page(_client, account, thread):
        assert not db.transaction
        rows = db.query("""SELECT platform_message_id,zernio_message_id,direction,body,sent_at,sender_id,attachments
            FROM saas_zernio_tiktok_messages WHERE account_id=%s AND conversation_id=%s
            ORDER BY sent_at DESC,platform_message_id DESC LIMIT 16""",(account,thread))
        return {"messages":[{"id":row["zernio_message_id"],"platformMessageId":row["platform_message_id"],
                "accountId":account,"conversationId":thread,"platform":"tiktok","direction":row["direction"],
                "sentAt":row["sent_at"],"message":row["body"],"senderId":row["sender_id"],
                "attachments":row["attachments"]} for row in rows]}
    monkeypatch.setattr(ai,"provider_page",page)


def test_zernio_ai_draft_rechecks_exact_claim_and_returns_editable_text(setup, monkeypatch):
    import tenant_zernio_staff_draft as ai
    db, initial, _=setup
    env={**config(initial.incarnation),"TIKTOK_PILOT_ENABLED":"0", "RAILWAY_DEPLOYMENT_ID":str(uuid4()),
         "ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1","ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1",
         FLAG:"1",ai.FLAG:"1"}
    scope=configured_receiver(env)
    with db.cursor() as cur:
        operator=_actor(cur,scope,31)
        rev=operator.revision("new")
        apply_work(cur,operator,"new",expected_revision=rev,action="accept",expected_work_revision=1)
    db.commit()
    monkeypatch.setattr(ai,"_available",lambda *_:True)
    _fake_draft_history_provider(ai,db,monkeypatch)
    current={"actor":31,"changes":False,"error":None,"slow":False}
    monkeypatch.setattr(ai.session_io,'deadline',0.05)
    calls=[]

    def context(cur,profile,source,*,respect_schedule,dialog_authority):
        assert respect_schedule is False
        assert dialog_authority(cur,scope.tenant_id,31,scope.source_id) is True
        assert dialog_authority(cur,scope.tenant_id,31,str(uuid4())) is False
        return scope.tenant_id,31,{"manual_text_only":True},{"id":"fixture"}

    def draft(profile,provider,source,thread,request_id,evidence,recheck,*,zernio_continuity,staff_web_shared_budget,staff_web_diagnostic):
        assert zernio_continuity and staff_web_shared_budget and staff_web_diagnostic is ai.draft_diagnostic
        if current["slow"]:
            time.sleep(0.15)  # Beyond the scaled session deadline, not the draft pool.
        calls.append((provider,source,thread))
        assert provider=="tiktok" and source==scope.source_id and thread=="new" and evidence
        with db.cursor() as cur:
            assert recheck(cur)[2]["manual_text_only"]
            if current["error"]:
                raise current["error"]
            if current["changes"]:
                operator=_actor(cur,scope,31)
                apply_work(cur,operator,"new",expected_revision=rev,action="close",expected_work_revision=2)
                db.commit()
                recheck(cur)
        return {"text":"Suggested synthetic sentence"}

    monkeypatch.setattr(ai,"_context",context)
    monkeypatch.setattr(ai,"generate_for_route",draft)
    async def exercise():
        member=lambda *_args,**_opts:_auth(current["actor"])
        args=dict(member=member,canonical_origin=ORIGIN,connection=lambda:db)
        assert ai.route(**args,env={**env,ai.FLAG:"0"}) is None
        app=web.Application();app.router.add_route(*ai.route(**args,env=env))
        body={"expected_tenant_id":scope.tenant_id,"expected_user_id":"31","channel_id":scope.source_id,
              "thread":"new","expected_source_revision":rev,"expected_work_revision":2,"request_id":str(uuid4())}
        async with TestClient(TestServer(app)) as client:
            assert (await client.post(ai.ENDPOINT,json=body)).status==403
            headers={"Origin":ORIGIN}
            assert (await client.post(ai.ENDPOINT,json={**body,"text":"user supplied"},headers=headers)).status==400
            assert (await client.post(ai.ENDPOINT,json={**body,"expected_work_revision":1},headers=headers)).status>=400
            current["actor"]=32
            assert (await client.post(ai.ENDPOINT,json={**body,"expected_user_id":"32"},headers=headers)).status>=400
            assert not calls
            current["actor"]=31
            current["slow"]=True
            result=await client.post(ai.ENDPOINT,json=body,headers=headers)
            current["slow"]=False
            assert result.status==200
            assert await result.json()=={"request_id":body["request_id"],"text":"Suggested synthetic sentence"}
            for error, code, status in (
                (ai.DraftDailyLimit("requests"),"ai_daily_requests_limit",429),
                (ai.DraftDailyLimit("tokens"),"ai_daily_tokens_limit",429),
                (ai.TenantLinearError("ai_spend_budget_exhausted",429),"ai_spend_budget_exhausted",429),
                (ai.TenantLinearError("synthetic confidential detail",429),"unavailable",429),
                (ai.TenantLinearError("ai_spend_budget_exhausted",503),"unavailable",503),
                (ai.TenantLinearError("ai_draft_unavailable",503),"draft_not_confirmed",503),
            ):
                current["error"]=error
                denied=await client.post(ai.ENDPOINT,json={**body,"request_id":str(uuid4())},headers=headers)
                assert denied.status==status and await denied.json()=={"error":code}
            current["error"]=None
            current["changes"]=True
            changed=await client.post(ai.ENDPOINT,json={**body,"request_id":str(uuid4())},headers=headers)
            assert changed.status>=400 and "text" not in await changed.json()
            assert len(calls)==8
    asyncio.run(exercise())


def test_scoped_image_reply_has_one_native_post_and_sensitive_bytes_are_not_persisted(setup):
    import base64
    from aiohttp import FormData
    from tenant_zernio_staff_reply import IMAGE_FLAG

    db, initial_scope, _=setup
    env={**config(initial_scope.incarnation),"TIKTOK_PILOT_ENABLED":"0","RAILWAY_DEPLOYMENT_ID":str(uuid4()),
         "ZERNIO_TIKTOK_DIRECT_API_KEY":"fixture-zernio-credential","ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1",
         "ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1",FLAG:"1",IMAGE_FLAG:"1"}
    scope=configured_receiver(env)
    thread="new"
    fence=uuid4()
    with db.cursor() as cur:
        o.migrate(cur);migrate_retirement(cur)
        o.enable_after_cutover(cur,*scope.scope,legacy_fence_receipt=fence,
                              archive_manifest_digest="a"*64,verify_legacy_fence=lambda *_:True)
        cur.execute("""INSERT INTO saas_zernio_tiktok_staff_retirement
                VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,'synthetic',%s,true,true,true)""",
                (str(fence),*scope.scope,scope.account_id,env["RAILWAY_DEPLOYMENT_ID"],str(uuid4()),datetime.now(timezone.utc)))
        actor=_actor(cur,scope,31)
        rev=actor.revision(thread)
        apply_work(cur,actor,thread,expected_revision=rev,action="accept",expected_work_revision=1)
        page={"thread":thread,"journal_source_revision":rev,"work":{"state":"accepted","revision":2}}
        assert offer(cur,_auth(31),scope,page,env)=={"version":1,"work_revision":2,"image":True}
    db.commit()
    attempts=[]
    image=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j2ioAAAAASUVORK5CYII=")

    class Provider:
        def request(self,method,url,**kw):
            if method=="POST":
                assert "json" not in kw
                attempts.append(kw["data"])
                val={"success":True,"data":{"messageId":"fixture-image-id","conversationId":thread}}
            else:
                val={"data":{"id":thread,"accountId":scope.account_id,"platform":"tiktok",
                             "status":"active","participantId":"native-contact"}}
            return Response(body=json.dumps(val).encode())

    request_id=str(uuid4())
    intent={"expected_tenant_id":scope.tenant_id,"expected_user_id":"31","channel_id":scope.source_id,
            "thread":thread,"expected_source_revision":rev,"expected_work_revision":2,"request_id":request_id}

    def form(data,raw=image,mime="image/png"):
        payload=FormData()
        payload.add_field("intent",json.dumps(data))
        payload.add_field("file",raw,filename="fixture.png",content_type=mime)
        return payload

    async def scenario():
        app=web.Application()
        app.router.add_route(*route(member=lambda *_args,**_opts:_auth(31),canonical_origin=ORIGIN,connection=lambda:db,
                                    session=Provider(),env=env))
        async with TestClient(TestServer(app)) as client:
            headers={"Origin":ORIGIN}
            assert (await client.post(ENDPOINT,data=form({**intent,"text":"text and image"}),headers=headers)).status==400
            assert (await client.post(ENDPOINT,data=form(intent,b"not an image"),headers=headers)).status==400
            assert (await client.post(ENDPOINT,data=form(intent,mime="image/webp"),headers=headers)).status==400
            assert (await client.post(ENDPOINT,data=form(intent,image+b"x"*3_000_000),headers=headers)).status==413
            assert not attempts
            for _ in range(2):
                response=await client.post(ENDPOINT,data=form(intent),headers=headers)
                assert await response.json()=={"request_id":request_id,"state":"accepted","provider_message_id":"fixture-image-id"}
            assert len(attempts)==1
            assert any(headers.get("name")=="file" and value==image for headers,_,value in attempts[0]._fields)
    asyncio.run(scenario())
    with db.cursor() as cur:
        result=o._row(cur,scope.scope,request_id)
        assert result["state"]=="accepted" and result["body"] is None


def test_owner_can_reply_and_reopen_only_own_claim_when_explicitly_enabled(setup):
    from tenant_zernio_staff_reply import OWNER_FLAG
    from tenant_zernio_dialog_api import worker_route as reads, ENDPOINT as READ
    from tenant_zernio_direct_work_api import worker_route as actions, ENDPOINT as WORK

    db, initial, _=setup
    env={**config(initial.incarnation),"TIKTOK_PILOT_ENABLED":"0","RAILWAY_DEPLOYMENT_ID":str(uuid4()),
         "ZERNIO_TIKTOK_DIRECT_API_KEY":"fixture-zernio-credential","ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1",
         "ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1",FLAG:"1",OWNER_FLAG:"1"}
    scope=configured_receiver(env)
    thread="new"
    fence=uuid4()
    with db.cursor() as cur:
        o.migrate(cur);migrate_retirement(cur)
        o.enable_after_cutover(cur,*scope.scope,legacy_fence_receipt=fence,
                              archive_manifest_digest="a"*64,verify_legacy_fence=lambda *_:True)
        cur.execute("""INSERT INTO saas_zernio_tiktok_staff_retirement
                VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,'synthetic',%s,true,true,true)""",
                (str(fence),*scope.scope,scope.account_id,env["RAILWAY_DEPLOYMENT_ID"],str(uuid4()),datetime.now(timezone.utc)))
        owner=_actor(cur,scope,11)
        rev=owner.revision(thread)
        apply_work(cur,owner,thread,expected_revision=rev,action="accept",expected_work_revision=1)
        page={"thread":thread,"journal_source_revision":rev,"work":{"state":"accepted","revision":2}}
        assert offer(cur,_auth(11,role="owner"),scope,page,{**env,OWNER_FLAG:"0"}) is None
        assert offer(cur,_auth(11,role="owner"),scope,page,env)["version"]==1
        assert offer(cur,_auth(11,role="owner"),scope,{**page,"thread":"assigned",
                     "journal_source_revision":owner.revision("assigned")},env) is None
    db.commit()
    sends=[]
    class Provider:
        def request(self,method,url,**kw):
            if method=="POST":
                sends.append(kw["json"]["message"])
                val={"success":True,"data":{"messageId":"synthetic-owner-send","conversationId":thread}}
            else:
                val={"data":{"id":thread,"accountId":scope.account_id,"platform":"tiktok",
                             "status":"active","participantId":"native-contact"}}
            return Response(body=json.dumps(val).encode())
    async def scenario():
        args=dict(member=lambda *_args,**_opts:_auth(11,role="owner",active=True,tenant_status="active",company_owner_id=11),
                  canonical_origin=ORIGIN,connection=lambda:db,env=env)
        app=web.Application()
        app.router.add_route(*route(**args,session=Provider()))
        app.router.add_route(*reads(**args));app.router.add_route(*actions(**args))
        base={"expected_tenant_id":scope.tenant_id,"expected_user_id":"11","channel_id":scope.source_id,"thread":thread}
        props={**base,"expected_source_revision":rev,"expected_work_revision":2}
        async with TestClient(TestServer(app)) as client:
            headers={"Origin":ORIGIN}
            def read():
                return client.get(READ,params={**base,"expected_revision":rev})
            info=await read()
            assert (await info.json())["can_reply"] is True
            sent=await client.post(ENDPOINT,json={**props,"request_id":str(uuid4()),"text":"Synthetic owner's reply"},
                                   headers=headers)
            assert (await sent.json())["state"]=="accepted" and len(sends)==1
            closed=await client.post(WORK,json={**props,"action":"close"},headers=headers)
            assert (await closed.json())["work"]["state"]=="closed"
            info=await read()
            assert (await info.json())["work_actions"]==["start"]
            opened=await client.post(WORK,json={**props,"action":"start","expected_work_revision":3},headers=headers)
            assert (await opened.json())["work"]["state"]=="accepted" and len(sends)==1
    asyncio.run(scenario())


@pytest.mark.parametrize('mode',['manual','review','automatic'])
def test_owner_draft_uses_reply_permission_and_ignores_agent_mode(setup,monkeypatch,mode):
    import tenant_zernio_staff_draft as ai
    from tenant_zernio_staff_reply import OWNER_FLAG
    from tenant_zernio_dialog_api import worker_route as reads, ENDPOINT as READ
    db,initial,_=setup
    env={**config(initial.incarnation),'TIKTOK_PILOT_ENABLED':'0','ZERNIO_TIKTOK_STAFF_WORK_ENABLED':'1',
         'ZERNIO_TIKTOK_STAFF_READ_ENABLED':'1',FLAG:'1',OWNER_FLAG:'1',ai.FLAG:'1','ZERNIO_TIKTOK_DIRECT_API_KEY':'synthetic-test-only-credential'}
    scope=configured_receiver(env)
    profile=_auth(11,role='owner')
    with db.cursor() as cur:
        owner=_actor(cur,scope,11);revision=owner.revision('new')
        apply_work(cur,owner,'new',expected_revision=revision,action='accept',expected_work_revision=1)
    db.commit()
    def context(cur,who,source,*,respect_schedule,dialog_authority):
        assert respect_schedule is False
        assert source==scope.source_id and dialog_authority(cur,scope.tenant_id,11,source)
        return scope.tenant_id,11,{'manual_text_only':True},{'id':'synthetic-agent','name':'Synthetic','mode':mode}
    monkeypatch.setattr(ai,'_context',context)
    monkeypatch.setattr('tenant_tiktok_ai_draft._credential_ready',lambda *_:True)
    monkeypatch.setattr(ai,'_available',lambda *_:True)
    _fake_draft_history_provider(ai,db,monkeypatch)
    monkeypatch.setattr('tenant_zernio_staff_reply._available',lambda *_:True)
    page={'thread':'new','journal_source_revision':revision,'manual_reply':{'work_revision':2}}
    with db.cursor() as cur:
        assert ai.offer(cur,profile,scope,page,env)
        assert not ai.offer(cur,profile,scope,page,{**env,OWNER_FLAG:'0'})
    calls=[]
    def generate(who,provider,source,thread,request,messages,recheck,*,zernio_continuity,staff_web_shared_budget,staff_web_diagnostic):
        assert zernio_continuity and staff_web_shared_budget and staff_web_diagnostic is ai.draft_diagnostic
        with db.cursor() as cur: assert recheck(cur)[3]['mode']==mode
        calls.append(thread)
        return {'text':'Synthetic editable draft'}
    monkeypatch.setattr(ai,'generate_for_route',generate)
    async def exercise():
        args=dict(member=lambda *_a,**_k:profile,canonical_origin=ORIGIN,connection=lambda:db,env=env)
        app=web.Application();app.router.add_route(*ai.route(**args));app.router.add_route(*reads(**args))
        async with TestClient(TestServer(app)) as client:
            page=await client.get(READ,params={'expected_tenant_id':scope.tenant_id,'expected_user_id':'11',
                'channel_id':scope.source_id,'thread':'new','expected_revision':revision})
            assert page.status==200
            assert (await page.json())['manual_reply']['draft'] is True
            response=await client.post(ai.ENDPOINT,headers={'Origin':ORIGIN},json={
                'expected_tenant_id':scope.tenant_id,'expected_user_id':'11','channel_id':scope.source_id,
                'thread':'new','expected_source_revision':revision,'expected_work_revision':2,'request_id':str(uuid4())})
            assert response.status==200
            assert (await response.json())['text']=='Synthetic editable draft'
    asyncio.run(exercise())
    assert calls==['new']


@pytest.mark.parametrize("field,value",[
    ("accountId","other-account"),("conversationId","other-thread"),("id","other-message"),
    ("direction","incoming"),("message","Different text"),("isDeleted",True),
    ("attachments",[{"type":"image"}]),("sentAt","2000-01-01T00:00:00Z"),
])
def test_manual_history_recovery_rejects_unproven_provider_text(field,value):
    from hashlib import sha256
    from tenant_zernio_automatic_history import verified_message
    now=datetime.now(timezone.utc)
    payload=json.dumps({'text':'Synthetic reply'},sort_keys=True,separators=(',',':'),ensure_ascii=False)
    candidate={'provider_message_id':'receipt-1','conversation_id':'thread-1',
               'payload_digest':sha256(payload.encode()).hexdigest(),
               'created_at':now-timedelta(seconds=2),'inbound_at':now-timedelta(seconds=7)}
    row={'id':'receipt-1','accountId':'synthetic-account','conversationId':'thread-1',
         'platform':'tiktok','direction':'outgoing','message':'Synthetic reply',
         'sentAt':now.isoformat(),'senderId':'synthetic-business','attachments':[],'isDeleted':False}
    assert verified_message({'messages':[row]},candidate,'synthetic-account',now=now)
    assert verified_message({'messages':[{**row,field:value}]},candidate,'synthetic-account',now=now) is None


def test_staff_draft_diagnostics_never_log_unapproved_strings(caplog):
    import tenant_zernio_staff_draft as ai
    ai.draft_diagnostic('provider','provider_http_429_rate_limit')
    ai.draft_diagnostic('provider','synthetic private prompt or API key')
    ai.draft_diagnostic('synthetic private stage','provider_timeout')
    assert [row.getMessage() for row in caplog.records]==[
        'tiktok_staff_draft stage=provider code=provider_http_429_rate_limit']
