"""Consumer, queue, lifecycle locks and gateway envelope, with no external calls."""
import asyncio
import time
from unittest.mock import Mock
from uuid import uuid4

from cryptography.fernet import Fernet
import pytest

import tenant_instagram_automatic_worker as worker
from test_instagram_work import A,SOURCE,GENERATION,THREAD,PEER,STAFF,workspace,db,database,change,call
from test_tenant_support_inbox import AGENT,PROFILE


@pytest.fixture
def pilot(workspace,db,monkeypatch):
    for k,v in {'AI_AGENTS_ENABLED':'1','AI_AGENTS_AUTO_SEND_ENABLED':'1','INSTAGRAM_AUTOMATIC_WORKER_ENABLED':'1',
                'INSTAGRAM_AUTOMATIC_EPOCH':str(uuid4())}.items():
        monkeypatch.setenv(k,v)
    monkeypatch.delenv('STAGING_MODE',raising=False)
    monkeypatch.setattr(worker,'_connect',lambda:db)
    db.execute("""INSERT INTO saas_ai_agent_settings(tenant_id,enabled,auto_send_enabled,operating_mode,updated_at)
        VALUES(%s,TRUE,TRUE,'active',now()-interval '1 hour') ON CONFLICT(tenant_id) DO UPDATE SET enabled=TRUE,
        auto_send_enabled=TRUE,operating_mode='active',updated_at=excluded.updated_at""",(A,))
    db.execute("""INSERT INTO saas_ai_agents(id,tenant_id,model,enabled,role,mode,delay_seconds,scopes,updated_at,created_by,name)
        VALUES(%s,%s,'gpt-4.1',TRUE,'primary','automatic',0,%s::jsonb,now()-interval '1 hour',11,'Synthetic agent')""",
        (AGENT,A,'[{"provider":"instagram","channel_id":"'+SOURCE+'"}]'))
    fernet=Fernet(Fernet.generate_key())
    secret=fernet.encrypt(('{"tenant_id":"'+A+'","provider":"chat_ai","api_key":"fixture"}').encode())
    db.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata,updated_at)
        VALUES(%s,'chat_ai','connected',%s,'{"enabled":true,"consent":true}',now()-interval '1 hour')""",(A,secret))
    db.commit()
    now=time.time_ns()//1000
    first={'generation':GENERATION,'after':5,'since':now-5_000_000,'events':[]}
    item={'thread':THREAD,'peer':PEER,'mid':'fresh','ts':now-1_000_000,'seen':now-500_000}
    payload={**first,'after':6,'events':[item]}
    workspace['dialog'].update(account_id='999',last_incoming=item['mid'],incoming_at=item['ts'],incoming_first_seen_us=item['seen'])
    workspace['messages']=[{'thread':THREAD,'id':item['mid'],'direction':'incoming','sender':PEER,
                            'kind':'text','body':'Synthetic inquiry'}]
    model=Mock(return_value=('I’m the AI assistant. How can I help?',{'input_tokens':10,'output_tokens':12,'total_tokens':22}))
    send=Mock(return_value='sent')
    monkeypatch.setattr(worker,'generate',model)
    monkeypatch.setattr(worker,'_fernet',lambda:fernet)
    monkeypatch.setattr(worker,'choose_api_credential',lambda *args:('fixture','company'))
    monkeypatch.setattr(worker,'_dispatch',send)
    monkeypatch.setattr(worker,'target',lambda member,res:('http://synthetic.test/v1/dialogs',{'X-Operator-Id':str(member['telegram_id'])}))
    async def fetch(url,headers,params):
        assert headers['X-Operator-Id']=='0'
        if 'thread' in params:return workspace
        return first if params['notice_generation']=='' else payload
    monkeypatch.setattr(worker,'_fetch',fetch)
    return workspace,payload,model,send


@pytest.mark.parametrize('crm',['waiting','accepted','closed-before-fresh','closed-after-inbound','taken','emergency',
                                'emergency-during-model','transfer-during-model','generation-changed','no-reply',
                                    'staff-reply','staff-unknown','customer-asks-human','unsupported-rules'])
def test_worker_respects_explicit_handoff_and_does_not_change_crm_lifecycle(pilot,db,crm):
    page,payload,model,send=pilot
    if crm!='waiting':
        if crm=='closed-before-fresh':
            old={**page,'dialog':{**page['dialog'],'last_incoming':'older','incoming_at':page['dialog']['incoming_at']-10_000_000}}
            change(STAFF,old,'accept',0)
            change(STAFF,old,'close',1)
            future=time.time_ns()//1000+1_000_000
            page['dialog'].update(incoming_at=future,incoming_first_seen_us=future+1)
            payload['events'][0].update(ts=future,seen=future+1)
            now=worker._NOW
            monkey=pytest.MonkeyPatch()
            monkey.setattr(worker,'_NOW',lambda:now()+2_000_000)
        else:
            change(STAFF,page,'accept',0)
            if crm=='closed-after-inbound':
                change(STAFF,page,'close',1)
            if crm=='taken':
                change(PROFILE,page,'takeover',1)
            if crm in ('staff-reply','staff-unknown'):
                receipt='accepted' if crm=='staff-reply' else 'unknown'
                response=call(STAFF,'send',page,lambda _: {'state':receipt},text='Synthetic staff answer',
                              revision=1,request=str(uuid4()))
                assert response['state']==receipt
    if crm=='customer-asks-human':
        page['messages'][0]['body']='Can I please talk to a human?'
    if crm=='unsupported-rules':
        db.execute("UPDATE saas_ai_agents SET response_policy='{\"enabled\":true}' WHERE tenant_id=%s",(A,));db.commit()
    if crm=='emergency':
        db.execute("UPDATE saas_ai_agent_settings SET emergency_stop=TRUE WHERE tenant_id=%s",(A,));db.commit()
    if crm=='emergency-during-model':
        def stop(*args,**kwargs):
            db.execute("UPDATE saas_ai_agent_settings SET emergency_stop=TRUE WHERE tenant_id=%s",(A,));db.commit()
            return 'Stale draft',{}
        model.side_effect=stop
    if crm=='transfer-during-model':
        def takeover(*args,**kwargs):
            change(PROFILE,page,'takeover',1)
            return 'Stale draft',{}
        model.side_effect=takeover
    if crm=='generation-changed':
        page['dialog']['generation']='b'*32
    if crm=='no-reply':
        model.return_value=('[NO_REPLY]',{})
    try:
        asyncio.run(worker.deliver())  # initializes at the watermark; no previous inbox replay
        assert model.call_count==0 and send.call_count==0
        asyncio.run(worker.deliver())
        asyncio.run(worker.deliver())
        if crm in ('waiting','accepted','closed-before-fresh'):
            model.assert_called_once()
            send.assert_called_once()
            url,headers,body=send.call_args.args
            assert headers['X-Operator-Id']=='0' and body['incoming']['mid']=='fresh'
            assert body['proof']=={'generation':GENERATION,'peer':PEER}
            expected={'waiting':None,'accepted':'accepted','closed-before-fresh':'closed'}[crm]
            row=db.execute("SELECT state FROM saas_instagram_dialog_work")
            assert (row[0]['state'] if row else None)==expected
        else:
            send.assert_not_called()
            if crm not in ('emergency-during-model','transfer-during-model','no-reply'):model.assert_not_called()
            if crm in ('staff-reply','staff-unknown','customer-asks-human'):
                state=db.execute("SELECT state,reason FROM saas_ai_conversation_state WHERE provider='instagram'")
                reason='customer_requested_manager' if crm=='customer-asks-human' else 'instagram_staff_replied'
                assert state==[{'state':'human','reason':reason}]
    finally:
        if crm=='closed-before-fresh':monkey.undo()
