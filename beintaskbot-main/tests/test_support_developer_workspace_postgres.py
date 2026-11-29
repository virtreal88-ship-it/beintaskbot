"""Case-local developer conversations on disposable native PostgreSQL."""
import hashlib
import hmac
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Event
import uuid

import psycopg
from psycopg.rows import dict_row
import pytest

import tenant_chat_send_store as sends
import tenant_connect_transport as transport
import tenant_customer_media_service as media
import tenant_dialog_consultations as flow
from tenant_chat_upload_policy import prepare
from tenant_linear_policy import TenantLinearError
from tenant_support_case_developer import card_workspace, chat_action, read, select_recipient, send, watch, workspace_directory
from test_case_consultations_unified import case_ready, ready
from test_case_consultations_unified import test_support_card_messages_are_explicit_and_separate_by_case as case_isolation
from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import A, CA, PROFILE, db


def test_late_reply_between_two_cases_on_native_postgres(case_ready,monkeypatch):
    local,_,_=case_ready
    monkeypatch.setattr(flow,'_connect',lambda:psycopg.connect(local.dsn,row_factory=dict_row))
    case_isolation(case_ready)


def test_unquoted_reply_routes_only_to_one_open_case_at_signed_ingress(case_ready, monkeypatch):
    from cryptography.fernet import Fernet
    from tenant_support_inbox_store import create
    from test_dialog_consultations import TARGET

    local,data,sender=case_ready
    first=data['case_id']
    cipher=Fernet(Fernet.generate_key())
    secret='synthetic-case-webhook'
    local.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets) VALUES(%s,'connect','connected',%s)",
                  (A,cipher.encrypt(json.dumps({'webhook_secret':secret}).encode())))
    local.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id) VALUES(%s,%s,'other-client',81)",(A,CA))
    local.commit()
    monkeypatch.setattr(flow,'_connect',lambda:psycopg.connect(local.dsn,row_factory=dict_row))
    monkeypatch.setattr(transport,'_connect',flow._connect)
    monkeypatch.setattr(transport,'_fernet',lambda:cipher)
    second=create(PROFILE,{'request_id':str(uuid.uuid4()),'lead_id':81,'description':'Another case','employee_request':'Check the second report'})['ticket']['id']

    def start(ticket, label):
        request=str(uuid.uuid4())
        sender.return_value={'message_id':'sent-'+label,'external_message_id':'PROVIDER_'+label}
        assert send(PROFILE,ticket,{'request_id':request,'channel_id':CA,'conversation_id':TARGET,'text':label})['state']=='sent'
        return request

    def incoming(text, quote=None, timestamp=None, message_id=None):
        message_id=message_id or str(uuid.uuid4())
        event={'id':str(uuid.uuid4()),'type':'message.inbound.received',
               'occurred_at':timestamp or datetime.now(timezone.utc).isoformat(),
               'data':{'id':message_id,'channelId':CA,'conversationId':TARGET,'fromMe':False,
                       'type':'text','text':text,'participantName':'Developer',
                       **({'quotedExternalMessageId':quote} if quote else {})}}
        raw=json.dumps(event).encode()
        signature='sha256='+hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
        assert transport.ingest(raw,signature,event)
        return message_id

    original=start(first,'FIRST')
    before_delivery=watch(PROFILE,first)['revision']
    local.execute('''UPDATE saas_crm_messages SET raw=raw||'{"status":"delivered"}'::jsonb
      WHERE tenant_id=%s AND external_id='connect:sent-FIRST' ''',(A,))
    local.commit()
    assert watch(PROFILE,first)['revision']!=before_delivery
    assert read(PROFILE,first)['deliveries'][0]['delivery_state']=='delivered'
    incoming('Unquoted first')
    parallel=start(second,'SECOND')
    overlap_at=datetime.now(timezone.utc).isoformat()
    ambiguous=incoming('Ambiguous plain reply')
    incoming('Quoted second','PROVIDER_SECOND')
    chat_action(PROFILE,first,{'action':'end','chat_id':original})
    incoming('Ambiguous plain reply',message_id=ambiguous)
    incoming('Delayed unquoted reply from overlapping sessions',timestamp=overlap_at)
    incoming('Late quote','PROVIDER_FIRST')
    incoming('Unquoted second')
    chat_action(PROFILE,second,{'action':'end','chat_id':parallel})
    incoming('Outside a case')
    start(first,'THIRD')
    incoming('Delayed event',timestamp='2026-01-01T00:00:00+00:00')
    incoming('Unquoted in new session')
    first_history=read(PROFILE,first)
    second_history=read(PROFILE,second)
    assert [row['body'] for row in first_history['deliveries']]==[
        'FIRST','Unquoted first','THIRD','Unquoted in new session']
    assert [row['body'] for row in second_history['deliveries']]==['SECOND','Quoted second','Unquoted second']
    assert first_history['sessions'][-1]['opener_name']==first_history['sessions'][-1]['closer_name']
    assert second_history['deliveries'][1]['quoted_provider_message_id']=='PROVIDER_SECOND'

    latest=first_history['active_chat']
    following={'chat_id':latest['id'],'request_id':str(uuid.uuid4()),'channel_id':CA,
               'conversation_id':TARGET,'text':'Quoted follow-up'}
    with pytest.raises(TenantLinearError,match='support_developer_quote_unavailable'):
        send(PROFILE,first,{**following,'quote_id':original})
    with pytest.raises(TenantLinearError,match='support_developer_quote_unavailable'):
        send(PROFILE,first,{**following,'quote_id':parallel})
    sender.return_value={'message_id':'quoted-message','external_message_id':'PROVIDER_FOLLOWUP'}
    assert send(PROFILE,first,{**following,'quote_id':latest['id']})['state']=='sent'
    assert sender.call_args.kwargs=={'quoted_message_id':'PROVIDER_THIRD'}
    assert read(PROFILE,first)['deliveries'][-1]['quoted_provider_message_id']=='PROVIDER_THIRD'
    count=sender.call_count
    assert send(PROFILE,first,{**following,'quote_id':latest['id']})['state']=='sent'
    assert sender.call_count==count


@pytest.mark.asyncio
async def test_two_sources_first_receipt_and_attachment_without_accepting_dialog(case_ready, monkeypatch):
    local, data, sender = case_ready
    ticket=data['case_id']
    direct='994500000111@s.whatsapp.net'
    alternate, disabled=(str(uuid.uuid4()) for _ in range(2))
    local.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s,'connect','connected')",(A,))
    for channel, lead, active in ((CA,110,True),(alternate,111,True),(disabled,112,False)):
        if channel!=CA:
            local.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,active) VALUES(%s,%s,%s,%s)",
                          (A,channel,'Other WhatsApp',active))
        local.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at)
          VALUES(%s,%s,%s,%s,'Developer',now())""",(A,channel,direct,lead))
    local.commit()
    flow.developer_marker(PROFILE,{'channel_id':CA,'conversation_id':direct,'enabled':True})
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    local.execute("""UPDATE saas_tenant_members SET permissions='["dialogs","support"]'::jsonb
      WHERE tenant_id=%s AND telegram_id=33""",(A,))
    local.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",
      (A,json.dumps({'33':{'access_scopes':{'dialogs':{'view':'all','update':'self'},
        'support':{'view':'all','update':'all'}}}})))
    local.execute("""INSERT INTO saas_dialog_source_members(tenant_id,provider,source_id,employee_id,updated_by)
      VALUES(%s,'connect',%s,33,11)""",(A,CA))
    local.commit()
    from tenant_dialog_lifecycle import migrate
    from tenant_dialog_rollout import transition
    with local.cursor() as cur:
        migrate(cur)
        transition(cur,A,mode='active',admission_enabled=True,expected_generation=0)
    local.commit()
    def connection():
        return psycopg.connect(local.dsn,row_factory=dict_row,options='-c lock_timeout=3000 -c statement_timeout=6000')
    for module in (flow,sends,media):
        monkeypatch.setattr(module,'_connect',connection)
    route={'tenant_id':A,'channel_id':alternate,'conversation_id':direct,'api_key':'synthetic'}
    monkeypatch.setattr(transport,'connect_route',lambda cur,tenant,lead:route if lead==111 else None)
    monkeypatch.setattr(sends,'connect_route',transport.connect_route)
    visible={row['channel_id'] for row in select_recipient(PROFILE,ticket,direct)['destinations'] if row['conversation_id']==direct}
    assert visible=={CA,alternate}
    assert workspace_directory(PROFILE)['recipients'].count({'recipient_key':direct,'customer_name':'Developer'})==1
    assert 'destinations' not in read(PROFILE,ticket)
    with connection() as conn, conn.cursor() as cur:
        initial=card_workspace(cur,PROFILE,ticket)
        assert initial['revision']=='0' and initial['can_start']
        assert 'deliveries' not in initial
        assert conn.execute("SELECT count(*) AS n FROM saas_support_developer_chats WHERE ticket_id=%s",(ticket,)).fetchone()['n']==0
    payload={'request_id':str(uuid.uuid4()),'channel_id':alternate,'conversation_id':direct,'text':'Test first message'}
    restricted={'tenant_id':A,'telegram_id':33}
    assert {row['channel_id'] for row in select_recipient(restricted,ticket,direct)['destinations'] if row['conversation_id']==direct}=={CA}
    with pytest.raises(TenantLinearError) as denied:
        send(restricted,ticket,payload)
    assert denied.value.status==403
    with pytest.raises(TenantLinearError):
        send(PROFILE,ticket,{**payload,'channel_id':disabled})
    at_provider,finish=Event(),Event()
    def receipt(selected,text,request_id):
        assert selected==route and request_id==payload['request_id']
        at_provider.set()
        assert finish.wait(3)
        return {'message_id':'developer_text','external_message_id':'CASE_TEXT_01'}
    sender.side_effect=receipt
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(send,PROFILE,ticket,payload)
        try:
            if not at_provider.wait(6):
                first.result(timeout=1)
                pytest.fail('The first send did not reach the provider')
            with connection() as conn:
                assert conn.execute("SELECT count(*) AS n FROM saas_support_developer_chats WHERE ticket_id=%s",(ticket,)).fetchone()['n']==0
            competing=pool.submit(send,PROFILE,ticket,{**payload,'request_id':str(uuid.uuid4()),'channel_id':CA})
        finally:
            finish.set()
        assert first.result(timeout=6)['state']=='sent'
        with pytest.raises(TenantLinearError,match='support_developer_chat_open'):
            competing.result(timeout=6)
    chat=read(PROFILE,ticket)['active_chat']
    assert chat['channel_id']==alternate and chat['lead_id']=='111' and sender.call_count==1
    with connection() as conn, conn.cursor() as cur:
        resumed=card_workspace(cur,PROFILE,ticket)
        assert [row['body'] for row in resumed['deliveries']]==['Test first message']
        assert resumed['active_chat']['id']==chat['id']
        assert 'destinations' not in resumed
    assert watch(PROFILE,ticket,chat['id'])['revision']==resumed['revision']
    from tenant_support_dialog_progress import read_progress
    import tenant_support_inbox_store as support_store
    monkeypatch.setattr(support_store,'_connect',connection)
    with connection() as conn:
        source=conn.execute("""SELECT t.channel_id::text,t.conversation_id,c.lead_id
          FROM saas_support_tickets t JOIN saas_connect_conversations c ON c.tenant_id=t.tenant_id
            AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
          WHERE t.id=%s""",(ticket,)).fetchone()
        delayed=conn.execute("""UPDATE saas_consultation_group_deliveries
          SET created_at=updated_at-INTERVAL '5 minutes'
          WHERE tenant_id=%s AND request_id=%s RETURNING created_at,updated_at""",(A,payload['request_id'])).fetchone()
    scoped_progress=read_progress(PROFILE,ticket,source['channel_id'],source['conversation_id'],source['lead_id'])
    confirmed=next(event for event in scoped_progress['events'] if event['kind']=='developer_sent')
    assert confirmed['at']==delayed['updated_at'].isoformat()
    assert confirmed['at']!=delayed['created_at'].isoformat()
    assert 'Test first message' not in repr(scoped_progress)
    selected=[]
    def attachment(credentials,*args):
        selected.append((credentials['channel_id'],credentials['conversation_id']))
        return {'provider_accepted':True,'state':'accepted','message_id':'developer_file','provider_message_id':'CASE_FILE_01',
                'delivery_state':'sent','media_type':'document','operation_id':str(uuid.uuid4()),'delivered':False,'retry_safe':False}
    monkeypatch.setattr(media,'_submit',attachment)
    content=b'%PDF-1.7 case workspace fixture'
    command=prepare({'request_id':str(uuid.uuid4()),'lead_id':111,'text':'Attachment in scope',
                     'consultation_id':chat['consultation_id']},'case.pdf','application/pdf',content)
    assert (await media.run(PROFILE,command,content,logging.getLogger(__name__)))['state']=='accepted'
    assert selected==[(alternate,direct)]
    assert not local.execute('SELECT 1 FROM saas_dialog_workflows WHERE conversation_id=%s',(direct,))
    local.commit()
    chat_action(PROFILE,ticket,{'action':'end','chat_id':chat['id']})
    result=read(PROFILE,ticket)
    assert result['active_chat'] is None and result['sessions'][0]['closed_at']
    assert [(row['body'],row['external_id']) for row in result['deliveries']]==[
        ('Test first message',None),('Attachment in scope','connect:developer_file')]
    with pytest.raises(TenantLinearError,match='support_developer_chat_closed'):
        await media.run(PROFILE,{**command,'request_id':str(uuid.uuid4())},content,logging.getLogger(__name__))
    assert selected==[(alternate,direct)]


    closed_history_revision=watch(restricted,ticket)['history_access_revision']
    local.execute("""UPDATE saas_tenant_workflow_policies SET value=jsonb_set(value,'{33,access_scopes,dialogs,view}',%s::jsonb)
      WHERE tenant_id=%s AND policy_key='members'""",(json.dumps('self'),A))
    local.commit()
    assert watch(restricted,ticket)['history_access_revision']!=closed_history_revision
    assert not read(restricted,ticket)['deliveries']

    # A current native source still works when the legacy Connect integration is off.
    from tenant_whatsapp_native_rollout import migrate as migrate_native
    with local.cursor() as cur:migrate_native(cur)
    monkeypatch.setenv('BEINTASKBOT_UNIFIED_WHATSAPP_SEND','1')
    gateway=str(uuid.uuid4())
    account='994500000122@s.whatsapp.net'
    local.execute("""INSERT INTO saas_browser_call_sources
      (tenant_id,channel_id,gateway_id,account_jid,token_sha256,encrypted_token,created_by)
      VALUES(%s,%s,%s,%s,%s,%s,11)""",(A,alternate,gateway,account,'synthetic-'+gateway,b'fixture'))
    local.execute("""INSERT INTO saas_whatsapp_capture_generations
      (tenant_id,channel_id,generation,gateway_id,account_jid,enabled,projection_enabled)
      VALUES(%s,%s,'case-test',%s,%s,TRUE,TRUE)""",(A,alternate,gateway,account))
    local.execute("""INSERT INTO saas_whatsapp_native_routes(tenant_id,channel_id,generation,enabled)
      VALUES(%s,%s,'case-test',TRUE)""",(A,alternate))
    local.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s AND provider='connect'",(A,))
    local.commit()
    assert {row['channel_id'] for row in select_recipient(PROFILE,ticket,direct)['destinations'] if row['conversation_id']==direct}=={alternate}
