"""End-to-end synthetic TikTok Direct auto path. No provider/model traffic."""
import asyncio
from datetime import datetime,timedelta,timezone
import json
from uuid import uuid4

import pytest
from test_tenant_support_inbox import AGENT
from test_tenant_zernio_projection import A,CA,db,database,deliver,event
from test_zernio_automatic_queue import setup
from tenant_zernio_projection_worker import batch
import tenant_zernio_outbox as outbox
import tenant_zernio_automatic_worker as worker
import tenant_zernio_automatic_model as modeling
import tenant_zernio_automatic_history as mirror
import tenant_zernio_dialog_read as reader
from unittest.mock import patch
from types import SimpleNamespace
from tenant_linear_policy import TenantLinearError


@pytest.mark.parametrize("takeover,handoff", [(False,False),(True,False),(False,True)])
def test_signed_tiktok_arrival_can_send_once_or_stop_after_takeover(db,monkeypatch,takeover,handoff):
    with db.cursor() as cur:
        epoch,scope=setup(cur)
        now=datetime.now(timezone.utc)
        since=now-timedelta(seconds=45)
        cur.execute("""INSERT INTO saas_ai_agent_settings
          (tenant_id,enabled,auto_send_enabled,operating_mode,updated_at)
          VALUES(%s::uuid,true,true,'active',%s)
          ON CONFLICT(tenant_id) DO UPDATE SET enabled=true,auto_send_enabled=true,operating_mode='active',
               emergency_stop=false,updated_at=excluded.updated_at""",(A,since))
        cur.execute("""INSERT INTO saas_ai_agents
          (tenant_id,id,name,created_by,enabled,mode,role,scopes,model,delay_seconds,updated_at)
          VALUES(%s::uuid,%s::uuid,'Synthetic agent',11,true,'automatic','primary',%s::jsonb,
              'synthetic-model',0,%s)
          ON CONFLICT(tenant_id,id) DO UPDATE SET enabled=true,mode='automatic',role='primary',
              scopes=excluded.scopes,model=excluded.model,delay_seconds=0,updated_at=excluded.updated_at""",
            (A,AGENT,json.dumps([{"provider":"tiktok","channel_id":CA}]),since))
        if handoff:
            cur.execute("""INSERT INTO saas_ai_agent_triggers
              (tenant_id,id,agent_id,trigger_type,name,condition,actions,enabled,updated_at)
              VALUES(%s::uuid,%s::uuid,%s::uuid,'phrase','Synthetic handoff',%s::jsonb,
               '["handoff_after_reply"]'::jsonb,true,%s)""",
              (A,uuid4(),AGENT,json.dumps({"phrase":"Synthetic"}),since))
        outbox.migrate(cur)
        mirror.provision(cur)
        outbox.enable_after_cutover(cur,*scope.scope,legacy_fence_receipt=uuid4(),archive_manifest_digest='a'*64,
            verify_legacy_fence=lambda *_:True)
        inbound=event(native="message-1",external="external-1")
        inbound["message"]["attachments"]=[]
        assert deliver(cur,epoch,inbound)=="accepted"
    db.commit()
    assert batch(lambda:db,scope,direct_work=True,automatic=since)["projected"]==1
    monkeypatch.setattr(worker,"runtime",lambda _env:(scope,since))
    monkeypatch.setattr(worker,"is_permanently_retired",lambda _cur, route:route==(*scope.scope,scope.account_id))
    monkeypatch.setattr("tenant_zernio_automatic_send.is_permanently_retired",
        lambda _cur, route:route==(*scope.scope,scope.account_id))
    calls=[]
    monkeypatch.setattr(modeling,"choose_api_credential",lambda *_:("fixture-key","company"))
    reserved=[]
    monkeypatch.setattr(modeling,"reserve",lambda _cur,*args,**kwargs:reserved.append(args) or "fixture-reservation")
    charged=[]
    monkeypatch.setattr(modeling,"settle",lambda *args,**kwargs:charged.append(args))
    def fake_generate(_key,_model,_mode,lines,*_args,**kw):
        assert lines[-1]["text"]=="Synthetic message"
        assert kw["strict_usage"] is True and "virtual assistant" in kw["instructions"]
        calls.append("model")
        return "Synthetic reply",{"input_tokens":20,"output_tokens":6,"total_tokens":26}
    monkeypatch.setattr(modeling,"generate",fake_generate)

    async def transaction(fn):
        try:
            with db.cursor() as cur:
                result=fn(cur)
            db.commit()
            return result
        except BaseException:
            db.rollback()
            raise

    async def model(scope_arg,job,snapshot,*,transaction,admit_model):
        assert scope_arg==scope and snapshot["agent"]["id"]==AGENT
        assert await transaction(admit_model) is not None
        reply=await modeling.model_turn(scope_arg,job,snapshot,transaction=transaction,admit_model=admit_model)
        if takeover:
            def claim(cur):
                cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET state='accepted',operator_id=11
                  WHERE tenant_id=%s::uuid AND source_id=%s::uuid""",(A,CA))
            await transaction(claim)
        return reply

    class Provider:
        account_id=scope.account_id
        async def get_conversation(self,thread):
            assert thread=="one"
            return {"status":"active","participantId":"native-contact"}
        async def send_message(self,thread,*,key,text):
            assert thread=="one" and key and text=="Synthetic reply" and not db.transaction
            calls.append("send")
            return {"success":True,"data":{"conversationId":"one","messageId":"confirmed-native"}}
    async def run():
        outcome=await worker.process_one(env={},transaction=transaction,model=model,client=Provider())
        retry=await worker.process_one(env={},transaction=transaction,model=model,client=Provider())
        return outcome,retry
    assert asyncio.run(run())==("skipped" if takeover else "sent",None)
    assert calls==(["model"] if takeover else ["model","send"])
    rows=db.execute("SELECT state,agent_ref::text AS agent FROM saas_zernio_tiktok_outbox")
    assert rows==([] if takeover else [{"state":"accepted","agent":AGENT}])
    assert len(reserved)==len(charged)==1
    rows=db.execute("SELECT state FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='tiktok'",(A,))
    assert rows==([{"state":"human"}] if handoff else [])

    if takeover:
        return

    class Readback:
        account_id=scope.account_id
        async def list_messages(self,thread,*,limit):
            assert thread=="one" and limit==30 and not db.transaction
            calls.append("read")
            return {"messages":[{
                "id":"confirmed-native","accountId":scope.account_id,"conversationId":"one",
                "platform":"tiktok","direction":"outgoing","message":"Synthetic reply",
                "senderId":"synthetic-business","sentAt":datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "attachments":[],"isDeleted":False,
            }]}

    async def recover():
        for _ in range(2):
            await mirror.reconcile(scope,Readback(),transaction)
    asyncio.run(recover())
    assert calls==["model","send","read"]
    profile={"tenant_id":A,"telegram_id":11,"role":"owner","active":True,"tenant_status":"active"}
    with db.cursor() as cur, patch("tenant_scoped_access_store.read_access_profile",return_value=profile):
        page=reader.history(cur,profile,CA,scope.account_id,epoch,"one",fresh_scope=scope,limit=1)
        message=page["messages"][0]
        assert message["message"]=="confirmed-native" and message["outgoing"]==1
        assert message["body"]=="Synthetic reply"
        older=reader.history(cur,profile,CA,scope.account_id,epoch,"one",fresh_scope=scope,before=page["next_before"])
        assert [m["message"] for m in older["messages"]]==["message-1"]
        tail=reader.history(cur,profile,CA,scope.account_id,epoch,"one",fresh_scope=scope,after=older["next_after"])
        assert tail["messages"]==[message]
        subject=SimpleNamespace(route=(A,CA,scope.account_id,epoch),incarnation=epoch,
                                revision=lambda _thread:"revision")
        with patch.object(reader,"_staff",return_value=subject), patch(
                "tenant_zernio_staff_access.route_work",return_value={"state":"waiting"}):
            staff=reader.staff_history(cur,profile,scope,"one",limit=1)
            assert staff["messages"]==[message]
        with patch.object(reader,"_staff",return_value=subject), patch(
                "tenant_zernio_staff_access.route_work",side_effect=TenantLinearError("unavailable",404)):
            with pytest.raises(TenantLinearError):
                reader.staff_history(cur,profile,scope,"one")
        # Later canonical provider projection with a distinct platform key wins
        # by the exact receipt's Zernio ID. The reply is not displayed twice.
        cur.execute("""INSERT INTO saas_zernio_tiktok_messages
            (tenant_id,source_id,account_id,conversation_id,platform_message_id,zernio_message_id,
             direction,sent_at,body,sender_id,standby,attachments,first_event_id,first_observed_at)
            VALUES(%s::uuid,%s::uuid,%s,'one','real-platform','confirmed-native','outgoing',
                   %s,'Synthetic reply','synthetic-business',false,'[]','fixture',now())""",
            (A,CA,scope.account_id,message["sent_at"]))
        result=reader.history(cur,profile,CA,scope.account_id,epoch,"one",fresh_scope=scope)
        assert [m["message"] for m in result["messages"]]==["message-1","confirmed-native"]
        assert reader.history(cur,profile,CA,scope.account_id,epoch,"one",fresh_scope=scope,after=page["next_after"])["messages"]==[]
