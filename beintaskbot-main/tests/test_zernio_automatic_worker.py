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


@pytest.mark.parametrize("takeover,handoff,repeat_mode", [(False,False,None),(False,False,"continued"),(False,False,"stale_after"),(False,False,"history_unavailable"),(True,False,None),(False,True,None),(False,True,"immediate"),(False,True,"model_declines"),(False,False,"accepted"),(False,False,"staff"),(False,False,"incoming"),(False,False,"unknown"),(False,False,"builder_multi"),(False,False,"builder_takeover"),(False,False,"builder_stage"),(False,False,"builder_closed"),(False,False,"builder_closed_incoming"),(False,False,"builder_closed_staff_reply"),(False,False,"builder_dismissed")])
def test_signed_tiktok_arrival_can_send_once_or_stop_after_takeover(db,monkeypatch,takeover,handoff,repeat_mode):
    if repeat_mode=='builder_stage':
        from tenant_platform_core import _ensure_schema
        _ensure_schema(db)
        db.commit()
    context_mode=repeat_mode if repeat_mode in {'continued','stale_after','history_unavailable','immediate','model_declines'} else None
    if context_mode:
        repeat_mode=None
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
               %s::jsonb,true,%s)""",
              (A,uuid4(),AGENT,json.dumps({"phrase":"Synthetic"}),
               json.dumps(["handoff" if context_mode=="immediate" else "handoff_after_reply"]),since))
        if repeat_mode:
            from tenant_zernio_direct_work import provision_repeat_close
            provision_repeat_close(cur)
            from tenant_ai_follow_up_store import provision_schema
            from tenant_ai_follow_up_live import provision
            provision_schema(cur)
            provision(cur)
            config=dict(enabled=True,automatic_on_silence=True,
                steps=[dict(kind='fixed_message',delay=24,unit='hours',content='Synthetic reminder')])
            if repeat_mode.startswith('builder_'):
                fixed=dict(kind='fixed_message',content='Synthetic reminder')
                step=dict(delay=24,unit='hours',condition='unanswered',actions=[fixed,dict(kind='dialog.close')])
                steps=[{**step,'actions':[fixed]},step] if repeat_mode=='builder_multi' else [step]
                if repeat_mode=='builder_stage':
                    from tenant_external_dialog_schema import migrate
                    from tenant_zernio_dialog_read import _rev
                    migrate(cur)
                    thread_route=uuid4()
                    deal_id=uuid4()
                    cur.execute("INSERT INTO saas_tenant_pipelines (tenant_id,pipeline_id,name) VALUES (%s,'local','Synthetic')",(A,))
                    cur.execute("INSERT INTO saas_tenant_pipeline_stages (tenant_id,pipeline_id,stage_id,name) VALUES (%s,'local','old','Old'),(%s,'local','next','Next')",(A,A))
                    cur.execute("""INSERT INTO saas_crm_native_deals (tenant_id,id,title,pipeline_id,stage_id)
                         VALUES (%s,%s,'Synthetic deal','local','old')""",(A,deal_id))
                    cur.execute("""INSERT INTO saas_external_dialog_routes
                         (tenant_id,id,provider,account_id,thread_id,peer_id,source_revision)
                         VALUES (%s,%s,'tiktok',%s,'one','native-contact',%s)""",
                         (A,thread_route,CA,_rev((A,CA,scope.account_id),scope.incarnation,'one')))
                    cur.execute("""INSERT INTO saas_external_dialog_documents
                         (tenant_id,route_id,kind,id,created_by) VALUES (%s,%s,'deal',%s,11)""",(A,thread_route,deal_id))
                    steps[0]['actions'].insert(1,dict(kind='deal.move',content='',parameters={'stage_id':'next'}))
                config=dict(schema_version=2,enabled=True,work_hours=None,message_limit=len(steps),
                            name='synthetic builder',steps=steps)
            cur.execute("""INSERT INTO saas_ai_follow_up_scenarios
              (tenant_id,agent_id,id,config,created_by) VALUES(%s,%s,%s,%s::jsonb,11)""",
              (A,AGENT,uuid4(),json.dumps(config)))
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
    env={'AI_REPEAT_CONTACT_LIVE_ENABLED':'1','AI_REPEAT_CONTACT_TENANT':A} if repeat_mode else {}
    if repeat_mode:
        import tenant_ai_repeat_contact_live as live_repeat
        import tenant_ai_repeat_contact_policy as repeat_policy
        import tenant_zernio_repeat_contact as direct_repeat
        monkeypatch.setattr(live_repeat,'DELAY',timedelta())
        monkeypatch.setattr(repeat_policy,'DELAY',timedelta())
        if repeat_mode.startswith('builder_'):
            monkeypatch.setattr(live_repeat,'delay_for',lambda *_:timedelta())
            monkeypatch.setattr(direct_repeat,'delay_for',lambda *_:timedelta())
        monkeypatch.setattr(direct_repeat,'is_permanently_retired',lambda *_:True)
    monkeypatch.setattr(modeling,"choose_api_credential",lambda *_:("fixture-key","company"))
    reserved=[]
    monkeypatch.setattr(modeling,"reserve",lambda _cur,*args,**kwargs:reserved.append(args) or "fixture-reservation")
    charged=[]
    monkeypatch.setattr(modeling,"settle",lambda *args,**kwargs:charged.append(args))
    def fake_generate(_key,_model,_mode,lines,*_args,**kw):
        assert lines[-1]["text"]=="Synthetic message"
        assert kw["strict_usage"] is True and "virtual assistant" in kw["instructions"]
        assert "Continue the existing conversation" in kw["instructions"]
        assert kw["extra_context"]["greeting_context"]["start_index"]==(2 if context_mode=='continued' else 0)
        if context_mode=='continued':
            assert lines[:-1]==[{"speaker":"customer","text":"Hello"},
                               {"speaker":"operator","text":"Do you have a printer?"}]
        calls.append("model")
        return ("[NO_REPLY]" if context_mode=="model_declines" else "Synthetic reply"),{"input_tokens":20,"output_tokens":6,"total_tokens":26}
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
        reply=await modeling.model_turn(scope_arg,job,snapshot,transaction=transaction,admit_model=admit_model,client=Provider())
        if takeover:
            def claim(cur):
                cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET state='accepted',operator_id=11
                  WHERE tenant_id=%s::uuid AND source_id=%s::uuid""",(A,CA))
            await transaction(claim)
        return reply

    provider_reads=[]
    class Provider:
        account_id=scope.account_id
        async def get_conversation(self,thread):
            assert thread=="one"
            return {"status":"active","participantId":"native-contact"}
        async def list_messages(self,thread,*,limit):
            assert thread=="one" and limit==16 and not db.transaction
            provider_reads.append(thread)
            if context_mode=='history_unavailable':
                raise TimeoutError
            latest = {
                "id":"external-1","accountId":scope.account_id,"conversationId":"one","platform":"tiktok",
                "direction":"incoming","senderId":"native-contact","message":"Synthetic message",
                "sentAt":inbound["message"]["sentAt"],"attachments":[]
            }
            when=datetime.fromisoformat(latest["sentAt"])
            rows=[latest]
            if context_mode=='continued':
                rows += [{**latest,"id":"sent-on-native","direction":"outgoing","senderId":"business",
                          "message":"Do you have a printer?","sentAt":(when-timedelta(seconds=1)).isoformat()},
                         {**latest,"id":"first-inbound","message":"Hello",
                          "sentAt":(when-timedelta(seconds=2)).isoformat()}]
            if context_mode=='stale_after' and len(provider_reads)>1:
                rows.insert(0,{**latest,"id":"manual-reply","direction":"outgoing","senderId":"business",
                               "message":"An employee replied","sentAt":(when+timedelta(seconds=1)).isoformat()})
            return {"messages":rows}
        async def send_message(self,thread,*,key,text):
            assert thread=="one" and key and text=="Synthetic reply" and not db.transaction
            calls.append("send")
            return {"success":True,"data":{"conversationId":"one","messageId":"confirmed-native"}}
    async def run():
        outcome=await worker.process_one(env=env,transaction=transaction,model=model,client=Provider())
        retry=await worker.process_one(env=env,transaction=transaction,model=model,client=Provider())
        return outcome,retry
    skipped=takeover or context_mode in {'stale_after','history_unavailable','immediate','model_declines'}
    assert asyncio.run(run())==("skipped" if skipped else "sent",None)
    expected=[] if context_mode in {'history_unavailable','immediate'} else (["model"] if skipped else ["model","send"])
    assert calls==expected
    rows=db.execute("SELECT state,agent_ref::text AS agent FROM saas_zernio_tiktok_outbox")
    assert rows==([] if skipped else [{"state":"accepted","agent":AGENT}])
    assert len(reserved)==len(charged)==int('model' in expected)
    rows=db.execute("SELECT state FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='tiktok'",(A,))
    assert rows==([{"state":"human"}] if handoff else [])

    events=db.execute("SELECT timeline_event FROM saas_zernio_tiktok_automatic_turns WHERE timeline_event IS NOT NULL")
    if handoff:
        assert len(events)==1
        assert events[0]["timeline_event"]["trigger_name"]=="Synthetic handoff"
        assert events[0]["timeline_event"]["reason"]=={
            "immediate":"trigger_handoff",
            "model_declines":"trigger_handoff_without_reply",
        }.get(context_mode,"trigger_reply_sent_then_handoff")
    else:
        assert events==[]

    if repeat_mode:
        first_at=datetime.now(timezone.utc)-timedelta(milliseconds=50)
        def receipt(ident,text,when,direction='outgoing'):
            return {'id':ident,'accountId':scope.account_id,'conversationId':'one','platform':'tiktok',
                'direction':direction,'message':text,'senderId':'synthetic-business',
                'sentAt':when.isoformat(timespec='milliseconds'),'attachments':[],'isDeleted':False}
        provider_replies=[]
        class RepeatProvider(Provider):
            async def list_messages(self,thread,*,limit):
                rows=[receipt('confirmed-native','Synthetic reply',first_at),*provider_replies]
                if repeat_mode in {'incoming','builder_closed_incoming'}:
                    rows.append(receipt('new-customer','Thanks',datetime.now(timezone.utc),'incoming'))
                if repeat_mode=='builder_closed_staff_reply':
                    rows.append(receipt('staff-reply','Synthetic staff reply',datetime.now(timezone.utc)))
                return {'messages':rows}
            async def send_message(self,thread,*,key,text):
                assert thread=='one' and key and text=='Synthetic reminder' and not db.transaction
                calls.append('repeat')
                if repeat_mode=='unknown':
                    raise TimeoutError
                if repeat_mode=='builder_takeover':
                    db.execute("UPDATE saas_zernio_tiktok_direct_work SET state='accepted',operator_id=11,revision=revision+1")
                    db.commit()
                pid='confirmed-repeat-'+str(len(provider_replies))
                provider_replies.append(receipt(pid,text,datetime.now(timezone.utc)))
                return {'success':True,'data':{'conversationId':'one','messageId':pid}}
        if repeat_mode=='staff':
            db.execute("UPDATE saas_zernio_tiktok_direct_work SET state='accepted',operator_id=11,revision=revision+1")
            db.commit()
        closed_snapshot=None
        if repeat_mode.startswith('builder_closed') or repeat_mode=='builder_dismissed':
            from tenant_zernio_direct_work import transition
            with db.cursor() as cur:
                actor={'tenant_id':A,'telegram_id':11,'role':'owner'}
                if repeat_mode=='builder_dismissed':
                    transition(cur,actor,scope,'one','dismiss',1)
                else:
                    accepted=transition(cur,actor,scope,'one','accept',1)
                    transition(cur,actor,scope,'one','close',accepted['revision'])
            db.commit()
            closed_snapshot=db.execute("SELECT state,ended_at,revision FROM saas_zernio_tiktok_direct_work")
        async def follow():
            return [await direct_repeat.process_one(env=env,scope=scope,transaction=transaction,client=RepeatProvider())
                    for _ in range(3 if repeat_mode=='builder_multi' else 2)]
        result=asyncio.run(follow())
        expected={'accepted':['complete',None],'builder_takeover':['complete',None],
                  'builder_multi':['complete','complete',None],'builder_stage':['complete',None],
                  'builder_closed':['complete',None]}.get(repeat_mode,['stopped',None])
        assert result==expected, db.execute("SELECT reason,context FROM saas_ai_follow_up_live")
        assert calls.count('repeat')=={'accepted':1,'unknown':1,'builder_multi':2,'builder_takeover':1,'builder_stage':1,'builder_closed':1}.get(repeat_mode,0)
        assert db.execute("SELECT state FROM saas_zernio_tiktok_direct_work")==[
            {'state':{'accepted':'closed','staff':'accepted','incoming':'waiting','unknown':'waiting',
                      'builder_multi':'closed','builder_takeover':'accepted','builder_stage':'closed',
                      'builder_closed':'closed','builder_closed_incoming':'closed',
                      'builder_closed_staff_reply':'closed','builder_dismissed':'dismissed'}[repeat_mode]}]
        if closed_snapshot is not None:
            assert db.execute("SELECT state,ended_at,revision FROM saas_zernio_tiktok_direct_work")==closed_snapshot
        if repeat_mode=='builder_closed':
            assert db.execute("SELECT reason,context->'effects' AS effects FROM saas_ai_follow_up_live")==[
                {'reason':'repeat_sent_dialog_already_closed','effects':['message_sent','dialog_already_closed']}]
        if repeat_mode=='builder_stage':
            assert db.execute("SELECT stage_id FROM saas_crm_native_deals WHERE id=%s",(deal_id,))==[{'stage_id':'next'}]
            assert db.execute("SELECT context->'effects' AS effects FROM saas_ai_follow_up_live")==[
                {'effects':['message_sent','stage_changed','dialog_closed']}]
        if repeat_mode in {'accepted','builder_multi','builder_stage'}:
            class RepeatReadback(RepeatProvider):
                async def list_messages(self,thread,*,limit):
                    return {'messages':[receipt('confirmed-native','Synthetic reply',first_at),
                        *provider_replies]}
            asyncio.run(mirror.reconcile(scope,RepeatReadback(),transaction))
            assert len(db.execute("SELECT request_id FROM saas_zernio_tiktok_automatic_history"))==(3 if repeat_mode=='builder_multi' else 2)
            repeats={item["id"] for item in provider_replies}
            profile={"tenant_id":A,"telegram_id":11,"role":"owner","active":True,"tenant_status":"active"}
            with db.cursor() as cur, patch("tenant_scoped_access_store.read_access_profile",return_value=profile):
                def history():
                    return reader.history(cur,profile,CA,scope.account_id,epoch,"one",fresh_scope=scope)["messages"]

                def assert_attribution(messages):
                    assert {m["message"] for m in messages if m.get("automation_kind")=="repeat_contact"}==repeats
                    assert all(m["author_type"]=="ai" for m in messages if m["message"] in repeats)
                    assert all("author_type" not in m for m in messages if m["message"] not in repeats)
                    assert len({m["message"] for m in messages})==len(messages)

                initial=history()
                assert_attribution(initial)
                subject=SimpleNamespace(route=(A,CA,scope.account_id,epoch),incarnation=epoch,
                                        revision=lambda _thread:"revision")
                with patch.object(reader,"_staff",return_value=subject), patch(
                    "tenant_zernio_staff_access.route_work",return_value={"state":"closed"}):
                    assert_attribution(reader.staff_history(cur,profile,scope,"one")["messages"])

                # Existing webhook history may be present before recovery.
                # It keeps its own paging key while using the accepted receipt's attribution.
                for i in range(len(provider_replies)):
                    reply=provider_replies[i]
                    cur.execute("""INSERT INTO saas_zernio_tiktok_messages
                        (tenant_id,source_id,account_id,conversation_id,platform_message_id,zernio_message_id,
                         direction,sent_at,body,sender_id,standby,attachments,first_event_id,first_observed_at)
                        VALUES(%s::uuid,%s::uuid,%s,'one',%s,%s,'outgoing',%s,%s,'synthetic-business',
                               false,'[]','fixture',now())""",
                        (A,CA,scope.account_id,"platform-repeat-"+str(i),reply["id"],reply["sentAt"],reply["message"]))
                assert_attribution(history())  # existing recovery keys stay stable
                cur.execute("""INSERT INTO saas_zernio_tiktok_messages
                    (tenant_id,source_id,account_id,conversation_id,platform_message_id,zernio_message_id,
                     direction,sent_at,body,sender_id,standby,attachments,first_event_id,first_observed_at)
                    VALUES(%s::uuid,%s::uuid,%s,'one','manual-like','manual-like','outgoing',%s,%s,
                           'synthetic-business',false,'[]','fixture',now())""",
                    (A,CA,scope.account_id,provider_replies[0]["sentAt"],provider_replies[0]["message"]))
                cur.execute("""DELETE FROM saas_zernio_tiktok_automatic_history h
                    USING saas_zernio_tiktok_outbox o WHERE
                    (h.tenant_id,h.source_id,h.request_id)=(o.tenant_id,o.source_id,o.request_id)
                    AND o.provider_message_id=ANY(%s::text[])""",(sorted(repeats),))
                repeats={"platform-repeat-"+str(i) for i in range(len(provider_replies))}
                assert_attribution(history())
        return

    if skipped:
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
