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
    first={'generation':GENERATION,'after':5,'since':now-5_000_000,'events':[],'automatic_protocol':2}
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
    if crm in {'accepted','closed-before-fresh','closed-after-inbound','taken','transfer-during-model','staff-reply','staff-unknown'}:
        if crm=='closed-before-fresh':
            old={**page,'dialog':{**page['dialog'],'last_incoming':'older','incoming_at':page['dialog']['incoming_at']-10_000_000}}
            change(STAFF,old,'accept',0)
            change(STAFF,old,'close',1)
            change(STAFF,old,'resume_ai',2)
            future=time.time_ns()//1000+1_000_000
            page['dialog'].update(incoming_at=future,incoming_first_seen_us=future+1)
            payload['events'][0].update(ts=future,seen=future+1)
            now=worker._NOW
            monkey=pytest.MonkeyPatch()
            monkey.setattr(worker,'_NOW',lambda:now()+2_000_000)
        else:
            change(STAFF,page,'accept',0)
            if crm=='transfer-during-model':
                change(STAFF,page,'resume_ai',1)
                future=time.time_ns()//1000+1_000_000
                page['dialog'].update(incoming_at=future,incoming_first_seen_us=future+1)
                payload['events'][0].update(ts=future,seen=future+1)
                now=worker._NOW
                monkey=pytest.MonkeyPatch()
                monkey.setattr(worker,'_NOW',lambda:now()+2_000_000)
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
            change(PROFILE,page,'takeover',2)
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
        if crm in ('waiting','closed-before-fresh'):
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
            if crm=='transfer-during-model':model.assert_called_once()
            if crm not in ('emergency-during-model','transfer-during-model','no-reply'):model.assert_not_called()
            if crm in ('staff-reply','staff-unknown','customer-asks-human'):
                state=db.execute("SELECT state,reason FROM saas_ai_conversation_state WHERE provider='instagram'")
                reason='customer_requested_manager' if crm=='customer-asks-human' else 'instagram_staff_replied'
                assert state==[{'state':'human','reason':reason}]
    finally:
        if crm in ('closed-before-fresh','transfer-during-model'):monkey.undo()


@pytest.mark.parametrize(('kind','text','actions','status','changed','expected'),[
    ('phrase','Qiymət nədir?',['handoff_after_reply'],'sent',False,'trigger_reply_sent_then_handoff'),
    ('phone_received','Telefon: +994501234567',['handoff_after_reply'],'sent',False,'trigger_reply_sent_then_handoff'),
    ('phrase','QIYMƏT?',['handoff_after_reply'],'unknown',False,'instagram_automatic_send_unknown'),
    ('phrase','Qiymət nədir?',['handoff_after_reply'],'skipped',False,None),
    ('phrase','Salam',['handoff_after_reply'],'sent',False,None),
    ('phone_received','Məbləğ 123456.',['handoff_after_reply'],'sent',False,None),
    ('phrase','Qiymət nədir?',['create_task'],'sent',False,None),
    ('phrase','Qiymət nədir?',['handoff_after_reply'],'sent',True,None),
])
def test_configured_reply_then_handoff_stays_scoped_and_never_adds_crm_actions(
    pilot,db,kind,text,actions,status,changed,expected,
):
    import json
    page,payload,model,send=pilot
    page['messages'][0]['body']=text
    rule=str(uuid4())
    db.execute("""INSERT INTO saas_ai_agent_triggers
        (tenant_id,id,agent_id,name,trigger_type,condition,actions,enabled,updated_at)
        VALUES(%s,%s,%s,'Synthetic rule',%s,%s::jsonb,%s::jsonb,true,now()-interval '1 hour')""",
        (A,rule,AGENT,kind,json.dumps({'phrase':'qiymət' if kind=='phrase' else ''}),json.dumps(actions)))
    db.commit()
    send.return_value=status
    if changed:
        def edit_after_model(*args,**kwargs):
            db.execute("UPDATE saas_ai_agent_triggers SET version=version+1,condition='{\"phrase\":\"different\"}' WHERE id=%s",(rule,))
            db.commit()
            return 'Old draft',{'input_tokens':2,'output_tokens':2,'total_tokens':4}
        model.side_effect=edit_after_model
    asyncio.run(worker.deliver())  # Activation establishes a no-replay baseline.
    asyncio.run(worker.deliver())
    if actions!=['handoff_after_reply']:
        model.assert_not_called()
    else:
        model.assert_called_once()
    if changed or actions!=['handoff_after_reply']:
        send.assert_not_called()
    else:
        send.assert_called_once()
    rows=db.execute("SELECT state,reason FROM saas_ai_conversation_state WHERE tenant_id=%s AND provider='instagram'",(A,))
    assert rows==([{'state':'human','reason':expected}] if expected else [])
    if expected:
        stamp=time.time_ns()//1000-1000
        payload['after']+=1
        payload['events'][0].update(mid='next',ts=stamp,seen=stamp)
        page['dialog'].update(last_incoming='next',incoming_at=stamp,incoming_first_seen_us=stamp)
        page['messages'][0].update(id='next')
        db.commit()
        asyncio.run(worker.deliver())
        assert db.execute("SELECT status FROM saas_instagram_automatic_arrivals WHERE message_id='next'")==[{'status':'skipped'}]
        model.assert_called_once()
        send.assert_called_once()
    assert db.execute("SELECT count(*) AS n FROM saas_instagram_dialog_work WHERE tenant_id=%s",(A,))[0]['n']==0
    db.commit()


@pytest.mark.parametrize(('incoming','context'),[
    ('Salam','ordinary_reply'),
    ('Qiymət nədir?','handoff'),
    ('Telefon: +994501234567','handoff'),
    ('Salam','actual_task_rule_blocked'),
    ('Salam','unrecognised_payload_blocked'),
])
def test_saved_handoff_rules_ignore_only_inactive_task_text(pilot,db,incoming,context):
    import json
    page,_,model,send=pilot
    page['messages'][0]['body']=incoming
    for kind,phrase in [('phrase','qiymət'),('phone_received','')]:
        condition={'phrase':phrase,'task_text':'','native_task_id':'','native_stage_id':'',
            'target_stage_id':'','native_task_text':'Legacy unused text',
            'native_deal_title':'','native_pipeline_id':'','native_company_name':'','native_responsible_id':''}
        if context=='unrecognised_payload_blocked':
            condition['native_responsible_id']='unexpected-assignee'
        actions=['handoff_after_reply'] if context!='actual_task_rule_blocked' else ['handoff_after_reply','create_task']
        db.execute("""INSERT INTO saas_ai_agent_triggers
            (tenant_id,id,agent_id,name,trigger_type,condition,actions,enabled,updated_at)
            VALUES(%s,%s,%s,'Synthetic saved rule',%s,%s::jsonb,%s::jsonb,true,now()-interval '1 hour')""",
            (A,str(uuid4()),AGENT,kind,json.dumps(condition),json.dumps(actions)))
    db.commit()
    asyncio.run(worker.deliver())
    asyncio.run(worker.deliver())
    if context.endswith('_blocked'):
        model.assert_not_called()
        send.assert_not_called()
    else:
        model.assert_called_once()
        send.assert_called_once()
    state=db.execute("SELECT state,reason FROM saas_ai_conversation_state WHERE provider='instagram' AND tenant_id=%s",(A,))
    assert state==([{'state':'human','reason':'trigger_reply_sent_then_handoff'}] if context=='handoff' else [])
    assert db.execute("SELECT count(*) AS n FROM saas_instagram_dialog_work WHERE tenant_id=%s",(A,))[0]['n']==0
    db.commit()


def test_operator_reply_only_pauses_one_dialog_and_resume_waits_for_new_message(pilot,db):
    from test_instagram_work import OTHER
    from tenant_linear_policy import TenantLinearError
    page,payload,model,send=pilot
    change(STAFF,page,'accept',0)
    assert 'resume_ai' in call(STAFF,'history',page)['work']['available_actions']
    ack=call(STAFF,'send',page,lambda _: {'state':'accepted'},text='Synthetic staff answer',
             revision=1,request=str(uuid4()))
    assert ack['state']=='accepted'
    assert 'resume_ai' in call(STAFF,'history',page)['work']['available_actions']
    with pytest.raises(TenantLinearError):
        change(OTHER,page,'resume_ai',1)
    assert 'resume_ai' not in call(PROFILE,'history',page)['work']['available_actions']
    resumed=change(STAFF,page,'resume_ai',1)
    assert resumed['revision']==2
    assert 'resume_ai' not in call(STAFF,'history',page)['work']['available_actions']
    asyncio.run(worker.deliver())
    asyncio.run(worker.deliver())
    model.assert_not_called();send.assert_not_called()
    assert db.execute("SELECT status FROM saas_instagram_automatic_arrivals WHERE message_id='fresh'")==[{'status':'skipped'}]
    time.sleep(.02)
    stamp=time.time_ns()//1000-1000
    payload['after']+=1
    payload['events'][0].update(mid='after-resume',ts=stamp,seen=stamp)
    page['dialog'].update(last_incoming='after-resume',incoming_at=stamp,incoming_first_seen_us=stamp)
    page['messages'][0].update(id='after-resume')
    db.commit()
    asyncio.run(worker.deliver())
    model.assert_called_once();send.assert_called_once()
    assert send.call_args.args[2]['incoming']['mid']=='after-resume'
    assert send.call_args.args[2]['incoming']['after']>payload['since']
    assert db.execute("SELECT state,operator_id FROM saas_instagram_dialog_work")==[{'state':'accepted','operator_id':37}]
    db.commit()


def test_worker_does_not_generate_for_an_old_gateway(pilot,db,monkeypatch):
    page,payload,model,send=pilot
    original=worker._fetch
    async def old_gateway(*args,**kwargs):
        raw=await original(*args,**kwargs)
        return {key:value for key,value in raw.items() if key!='automatic_protocol'}
    monkeypatch.setattr(worker,'_fetch',old_gateway)
    asyncio.run(worker.deliver())
    asyncio.run(worker.deliver())
    model.assert_not_called();send.assert_not_called()
    assert db.execute('SELECT count(*) AS n FROM saas_instagram_automatic_arrivals')[0]['n']==0
    db.commit()


@pytest.mark.parametrize(('cause','code'),[
    ('company','company_policy_blocks'),
    ('rules','agent_no_answer_policy'),
    ('history','history_incoming_changed'),
    ('credential','model_credential_unavailable'),
])
def test_persist_exact_pre_model_skip_without_replaying(pilot,db,monkeypatch,cause,code):
    page,payload,model,send=pilot
    if cause=='company':
        db.execute("UPDATE saas_ai_agent_settings SET emergency_stop=TRUE WHERE tenant_id=%s",(A,))
    if cause=='rules':
        db.execute("UPDATE saas_ai_agents SET response_policy='{\"enabled\":true}' WHERE tenant_id=%s",(A,))
    if cause=='history':
        page['dialog']['incoming_first_seen_us']+=1
    if cause=='credential':
        monkeypatch.setattr(worker,'choose_api_credential',lambda *args:('','company'))
    db.commit()
    for _ in range(3):asyncio.run(worker.deliver())
    assert db.execute("""SELECT status,stop_reason,model_started_us FROM saas_instagram_automatic_arrivals
                          WHERE message_id='fresh'""")==[
        {'status':'skipped','stop_reason':code,'model_started_us':None}]
    model.assert_not_called()
    send.assert_not_called()


def test_diagnostic_schema_upgrade_preserves_prior_terminal_rows(pilot,db):
    _,_,model,send=pilot
    active=worker.scope()
    worker._poll(active)
    db.execute("ALTER TABLE saas_instagram_automatic_arrivals DROP COLUMN stop_reason")
    db.execute("""INSERT INTO saas_instagram_automatic_arrivals
      (tenant_id,source_id,epoch,generation,peer,thread,source_revision,fingerprint,message_id,ts_us,seen_us,status)
      VALUES(%s,%s,%s,%s,%s,%s,'saved-revision','saved-fingerprint','prior-disabled',1,2,'skipped')""",
               (*active,GENERATION,PEER,THREAD))
    db.commit()
    worker._poll(active)
    assert db.execute("""SELECT status,stop_reason,model_started_us FROM saas_instagram_automatic_arrivals
                         WHERE message_id='prior-disabled'""")==[
        {'status':'skipped','stop_reason':None,'model_started_us':None}]
    model.assert_not_called()
    send.assert_not_called()


@pytest.mark.parametrize(('platform_available','model_allowed','token_cap','expected_reason'),[
    (True,True,0,None),
    (False,True,0,'model_credential_unavailable'),
    (True,False,0,'platform_model_not_allowed'),
    (True,True,300,'platform_token_cap_unsupported'),
])
def test_automatic_without_chat_ai_integration_uses_only_admitted_platform(
        pilot,db,monkeypatch,platform_available,model_allowed,token_cap,expected_reason):
    import tenant_ai_agent_key_policy as policy

    _,_,model,send=pilot
    db.execute("DELETE FROM saas_tenant_integrations WHERE tenant_id=%s AND provider='chat_ai'",(A,))
    db.commit()
    monkeypatch.setenv('OPENAI_API_KEY','synthetic-platform-only')
    monkeypatch.setattr(policy,'platform_key_ready',lambda tenant,agent,provider: (
        platform_available and (tenant,agent,provider)==(A,AGENT,'instagram')))
    monkeypatch.setattr(policy,'platform_model_allowed',lambda _:model_allowed)
    monkeypatch.setattr(policy,'platform_token_limit',lambda _:token_cap)
    monkeypatch.setattr(worker,'platform_model_allowed',lambda _:model_allowed)
    monkeypatch.setattr(worker,'choose_api_credential',policy.choose_api_credential)
    decrypt=Mock(side_effect=AssertionError('no BYOK for this company'))
    monkeypatch.setattr(worker,'_fernet',decrypt)

    for _ in range(3):asyncio.run(worker.deliver())
    row=db.execute("SELECT status,stop_reason,model_started_us FROM saas_instagram_automatic_arrivals WHERE message_id='fresh'")[0]
    assert row['stop_reason']==expected_reason
    decrypt.assert_not_called()
    if expected_reason is None:
        assert row['status']=='sent' and row['model_started_us'] is not None
        model.assert_called_once()
        assert model.call_args.args[0]=='synthetic-platform-only'
        send.assert_called_once()
    else:
        assert row['status']=='skipped' and row['model_started_us'] is None
        model.assert_not_called()
        send.assert_not_called()


@pytest.mark.parametrize('reason',['wrong-tenant','wrong-provider','integration-replaced','emergency-stop'])
def test_configured_chat_ai_binding_or_revision_still_blocks_dispatch(pilot,db,monkeypatch,reason):
    import json
    from cryptography.fernet import Fernet
    _,_,model,send=pilot
    choose=Mock(return_value=('synthetic-platform','platform'))
    if reason in ('wrong-tenant','wrong-provider'):
        key=Fernet(Fernet.generate_key())
        bad={'tenant_id':A if reason=='wrong-provider' else str(uuid4()),
             'provider':'not-chat-ai' if reason=='wrong-provider' else 'chat_ai',
             'api_key':'synthetic'}
        db.execute("UPDATE saas_tenant_integrations SET secrets=%s WHERE tenant_id=%s AND provider='chat_ai'",
                   (key.encrypt(json.dumps(bad).encode()),A))
        db.commit()
        monkeypatch.setattr(worker,'_fernet',lambda:key)
        monkeypatch.setattr(worker,'choose_api_credential',choose)
    else:
        def change_config(*args,**kwargs):
            if reason=='integration-replaced':
                db.execute("UPDATE saas_tenant_integrations SET updated_at=clock_timestamp() WHERE tenant_id=%s AND provider='chat_ai'",(A,))
            else:
                db.execute("UPDATE saas_ai_agent_settings SET emergency_stop=TRUE WHERE tenant_id=%s",(A,))
            db.commit()
            return 'Synthetic draft',{}
        model.side_effect=change_config

    for _ in range(3):asyncio.run(worker.deliver())
    if reason in ('wrong-tenant','wrong-provider'):
        choose.assert_not_called()
        model.assert_not_called()
        code='credential_binding'
    else:
        model.assert_called_once()
        code='company_policy_changed' if reason=='integration-replaced' else 'company_policy_blocks'
    send.assert_not_called()
    assert db.execute("SELECT status,stop_reason FROM saas_instagram_automatic_arrivals WHERE message_id='fresh'")==[
        {'status':'skipped','stop_reason':code}]


def test_platform_only_auto_does_not_bypass_monetary_reservation(pilot,db,monkeypatch):
    import tenant_ai_agent_key_policy as policy
    from tenant_linear_policy import TenantLinearError

    _,_,model,send=pilot
    db.execute("DELETE FROM saas_tenant_integrations WHERE tenant_id=%s AND provider='chat_ai'",(A,))
    db.commit()
    monkeypatch.setattr(policy,'platform_key_ready',lambda *_:True)
    monkeypatch.setattr(policy,'platform_token_limit',lambda _:0)
    monkeypatch.setattr(worker,'platform_model_allowed',lambda _:True)
    monkeypatch.setattr(worker,'choose_api_credential',lambda *_:('synthetic-platform','platform'))
    reserve=Mock(side_effect=TenantLinearError('ai_spend_budget_exhausted',429))
    monkeypatch.setattr(worker,'reserve',reserve)
    for _ in range(3):asyncio.run(worker.deliver())
    reserve.assert_called_once()
    assert reserve.call_args.args[1:2]==(A,)
    model.assert_not_called()
    send.assert_not_called()
    assert db.execute("SELECT status,model_started_us FROM saas_instagram_automatic_arrivals WHERE message_id='fresh'")==[
        {'status':'unknown','model_started_us':None}]


@pytest.mark.parametrize('variant',[
    'platform','missing-money-cap','reservation-not-created','revoked-during-model','rotated-after-reserve',
])
def test_dynamic_instagram_requires_bound_catalogue_and_company_money_reserve(pilot,db,monkeypatch,variant):
    import json

    import tenant_ai_agent_key_policy as keys
    import tenant_ai_spend_budget as spend
    import tenant_chat_ai_provider as provider

    _,_,model,send=pilot
    catalog=worker.platform_catalog
    for name,value in {'_signature':None,'_model_ids':(), '_deadline':0.,
                       '_next_attempt':0.,'_busy':False,'_revision':0}.items():
        monkeypatch.setattr(catalog,name,value)
    for name,value in {'AI_PLATFORM_DYNAMIC_CATALOG':'1','AI_AGENTS_PLATFORM_ENABLED':'1',
                       'OPENAI_API_KEY':'synthetic-platform',
                       'AI_AGENTS_PLATFORM_DEFAULT_TOKEN_LIMIT':'0',
                       'AI_AGENTS_PLATFORM_TENANT_TOKEN_LIMITS':'{}',
                       'AI_MODEL_PRICES_MICROUSD_PER_MILLION':'{}',
                       'AI_TENANT_SPEND_LIMITS_MICROUSD':json.dumps(
                           {} if variant=='missing-money-cap' else {A:5_000_000})}.items():
        monkeypatch.setenv(name,value)
    # Synthetic metadata and model calls only. Use the actual shared policy
    # selector and actual money ledger; no company credential may be read.
    inventory=Mock(return_value=['gpt-4.1'])
    monkeypatch.setattr(provider,'list_models',inventory)
    monkeypatch.setattr(spend,'_connect',lambda:db)
    monkeypatch.setattr(worker,'choose_api_credential',keys.choose_api_credential)
    decrypt=Mock(side_effect=AssertionError('tenant key is out of scope'))
    monkeypatch.setattr(worker,'_fernet',decrypt)
    queried=[]
    query=db.query
    def audit_query(sql,params=()):
        if 'saas_tenant_integrations' in sql:
            queried.append(sql)
            raise AssertionError('tenant key row is out of scope')
        return query(sql,params)
    monkeypatch.setattr(db,'query',audit_query)
    assert catalog.refresh()==('gpt-4.1',)
    assert catalog.available()
    if variant=='reservation-not-created':
        monkeypatch.setattr(worker,'reserve',lambda *_args,**_kwargs:None)
    if variant=='revoked-during-model':
        def revoke(*_args,**_kwargs):
            inventory.return_value=[]
            monkeypatch.setattr(catalog,'_next_attempt',0.)
            assert catalog.refresh()==() and catalog.available()
            return 'Stale draft',{'input_tokens':2,'output_tokens':2,'total_tokens':4}
        model.side_effect=revoke
    if variant=='rotated-after-reserve':
        real_reserve=worker.reserve
        def rotate(*args,**kwargs):
            reservation=real_reserve(*args,**kwargs)
            monkeypatch.setenv('OPENAI_API_KEY','new-synthetic-platform')
            return reservation
        monkeypatch.setattr(worker,'reserve',rotate)

    for _ in range(3):asyncio.run(worker.deliver())
    assert not queried
    decrypt.assert_not_called()
    row,=db.execute("SELECT status,stop_reason,model_started_us FROM saas_instagram_automatic_arrivals WHERE message_id='fresh'")
    ledger=db.execute("SELECT state FROM saas_ai_spend_reservations WHERE tenant_id=%s AND kind='instagram_automatic'",(A,))
    if variant=='platform':
        assert row['status']=='sent' and row['model_started_us'] is not None
        model.assert_called_once()
        assert model.call_args.args[0]=='synthetic-platform'
        send.assert_called_once()
        assert ledger==[{'state':'settled'}]
    elif variant=='revoked-during-model':
        assert row['status']=='skipped' and row['stop_reason']=='platform_model_not_allowed'
        model.assert_called_once()
        send.assert_not_called()
        assert ledger==[{'state':'settled'}]
    else:
        model.assert_not_called()
        send.assert_not_called()
        reason={'missing-money-cap':'tenant_money_cap_required',
                'reservation-not-created':'tenant_money_reservation_required',
                'rotated-after-reserve':'platform_catalogue_changed'}[variant]
        assert row['status']=='skipped' and row['stop_reason']==reason
        assert ledger==([{'state':'released'}] if variant=='rotated-after-reserve' else [])
        if variant!='rotated-after-reserve':assert row['model_started_us'] is None


def test_unavailable_dynamic_catalogue_never_claims_and_only_fresh_queue_resumes(pilot,db,monkeypatch):
    import json

    import tenant_ai_agent_key_policy as keys
    import tenant_ai_spend_budget as spend
    import tenant_chat_ai_provider as provider

    _,payload,model,send=pilot
    catalog=worker.platform_catalog
    for name,value in {'_signature':None,'_model_ids':(), '_deadline':0.,
                       '_next_attempt':0.,'_busy':False,'_revision':0}.items():
        monkeypatch.setattr(catalog,name,value)
    for name,value in {'AI_PLATFORM_DYNAMIC_CATALOG':'1','AI_AGENTS_PLATFORM_ENABLED':'1',
                       'OPENAI_API_KEY':'synthetic-platform',
                       'AI_AGENTS_PLATFORM_DEFAULT_TOKEN_LIMIT':'0',
                       'AI_AGENTS_PLATFORM_TENANT_TOKEN_LIMITS':'{}',
                       'AI_MODEL_PRICES_MICROUSD_PER_MILLION':'{}',
                       'AI_TENANT_SPEND_LIMITS_MICROUSD':json.dumps({A:5_000_000})}.items():
        monkeypatch.setenv(name,value)
    monkeypatch.setattr(provider,'list_models',lambda *_args,**_kw:['gpt-4.1'])
    monkeypatch.setattr(spend,'_connect',lambda:db)
    monkeypatch.setattr(worker,'choose_api_credential',keys.choose_api_credential)
    original_claim=worker._claim
    claim=Mock(wraps=original_claim)
    monkeypatch.setattr(worker,'_claim',claim)

    assert catalog.refresh()==('gpt-4.1',)
    active=worker.scope()
    baseline={**payload,'after':5,'events':[]}
    previously=worker._poll(active)
    current=worker._poll(active,previously,baseline)
    worker._poll(active,current,payload)
    monkeypatch.setattr(catalog,'_deadline',0.)
    assert not catalog.available()
    asyncio.run(worker.deliver())
    claim.assert_not_called()
    assert db.execute("SELECT status FROM saas_instagram_automatic_arrivals")==[{'status':'queued'}]
    model.assert_not_called()
    send.assert_not_called()

    monkeypatch.setattr(catalog,'_next_attempt',0.)
    assert catalog.refresh()==('gpt-4.1',)
    for _ in range(2):asyncio.run(worker.deliver())
    assert db.execute("SELECT status FROM saas_instagram_automatic_arrivals")==[{'status':'sent'}]
    model.assert_called_once()
    send.assert_called_once()


@pytest.mark.parametrize('variant',[
    'greeting','product-question','explicit-callback','version-changed',
    'extra-action','wrong-intent','bad-manager','bad-deadline','unknown-field',
])
def test_sales_trigger_coexists_with_instagram_automatic_without_crm_side_effects(pilot,db,variant):
    import json

    from tenant_ai_tool_grants import provision_schema as provision_tools
    from tenant_crm_native_schema import migrate_native_contacts

    page,_,model,send=pilot
    with db.cursor() as cur:
        migrate_native_contacts(cur)
        provision_tools(cur)
    condition={'semantic':{'intake':'manager_request','text':'Explicit request for a sales callback'},
               'sales_handoff':{'mode':'fixed','manager_ids':[37]},
               'crm_task_due_hours':3,'native_task_text':'Sales callback request'}
    actions=['crm_create_task']
    if variant=='product-question':page['messages'][0]['body']='How much does the CRM cost?'
    elif variant=='explicit-callback':page['messages'][0]['body']='Please call me to discuss the CRM price.'
    else:page['messages'][0]['body']='Salam!'
    if variant=='extra-action':actions.append('handoff_after_reply')
    if variant=='wrong-intent':condition['semantic']['intake']='employee_request'
    if variant=='bad-manager':condition['sales_handoff']['manager_ids']=[True]
    if variant=='bad-deadline':condition['crm_task_due_hours']=721
    if variant=='unknown-field':condition['unrelated_task_action']=True
    rule=str(uuid4())
    db.execute("""INSERT INTO saas_ai_agent_triggers
        (tenant_id,id,agent_id,name,trigger_type,condition,actions,enabled,updated_at)
        VALUES(%s,%s,%s,'Sales test','phrase',%s::jsonb,%s::jsonb,true,now()-interval '1 hour')""",
        (A,rule,AGENT,json.dumps(condition),json.dumps(actions)))
    db.commit()
    if variant=='version-changed':
        def edit_after_model(*args,**kwargs):
            db.execute("UPDATE saas_ai_agent_triggers SET version=version+1 WHERE id=%s",(rule,))
            db.commit()
            return 'Old synthetic draft',{'input_tokens':2,'output_tokens':2,'total_tokens':4}
        model.side_effect=edit_after_model

    for _ in range(3):asyncio.run(worker.deliver())
    row,=db.execute("SELECT status,stop_reason FROM saas_instagram_automatic_arrivals WHERE message_id='fresh'")
    if variant in {'greeting','product-question','explicit-callback'}:
        assert row=={'status':'sent','stop_reason':None}
        model.assert_called_once()
        send.assert_called_once()
    elif variant=='version-changed':
        assert row=={'status':'skipped','stop_reason':'dispatch_context_changed'}
        model.assert_called_once()
        send.assert_not_called()
    else:
        assert row=={'status':'skipped','stop_reason':'reply_rules_unsupported'}
        model.assert_not_called()
        send.assert_not_called()
    for table in ('saas_crm_native_tasks','saas_ai_tool_operations','saas_ai_conversation_state'):
        assert db.execute(f"SELECT count(*) AS n FROM {table} WHERE tenant_id=%s",(A,))==[{'n':0}]
