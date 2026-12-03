"""Customer claims stay source-scoped notes and never become verified identity."""
from uuid import uuid4
import pytest

from tenant_ai_unverified_phone import extract
from tenant_dialog_internal_comments import provision_schema
from tenant_linear_policy import TenantLinearError
from test_internal_ai_tools import A,CA,AGENT,PROFILE,ROUTE,workspace,runtime,tools
from test_tenant_support_inbox import database,db
from test_ai_crm_tools_sources import seed_trigger,proposals,configure


@pytest.mark.parametrize(('message','expected'),[
    ('+994 50 123 45 67','+994501234567'),
    ('Мой номер: 050 123 45 67','0501234567'),
    ('Phone: +1 (212) 555-0100','+12125550100'),
    ('номер: 123456789012345@lid',None),
    ('123456789012345@lid',None),
    ('номер: +994501234567 или +994501234568',None),
    ('номер: 1234567 7654321',None),
    ('2026-12-03',None),
    ('номер ٠٥٠١٢٣٤٥٦٧',None),
    ('заказ 1234567890 готов',None),
    ('номер 12345',None),
    ('номер 1234567890123456',None),
])
def test_extract_never_promotes_lid_or_ambiguous_numbers(message,expected):
    assert extract(message)==expected


def init(workspace,body):
    with workspace.cursor() as cur:
        provision_schema(cur)
    workspace.execute('DELETE FROM saas_dialog_internal_comments')
    workspace.execute("UPDATE saas_crm_messages SET body=%s WHERE tenant_id=%s AND external_id='m1'",(body,A))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'customer.save_phone':'approval'}})
    trigger=seed_trigger(workspace,['crm_capture_phone'])
    workspace.commit()
    return trigger


def test_whatsapp_number_is_an_unverified_internal_note_not_contact_identity(workspace):
    trigger=init(workspace,'Мой номер: +994 50 123 45 67')
    op,=proposals(workspace,ROUTE,'m1',trigger)
    assert op['text']=='+••••••••4567'
    assert '+994501234567' not in str(op)
    saved=workspace.execute('SELECT arguments,context FROM saas_ai_tool_operations WHERE id=%s',(op['id'],))[0]
    assert saved['arguments']=={'phone_mask':'+••••••••4567'}
    assert '+994501234567' not in str(saved)
    assert not workspace.execute('SELECT id FROM saas_dialog_internal_comments')
    result=runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    assert result['state']=='applied'
    assert runtime.resolve(PROFILE,op['id'],{'decision':'approve'})==result
    notes=workspace.execute('SELECT provider,channel_id,conversation_id,note FROM saas_dialog_internal_comments WHERE tenant_id=%s',(A,))
    assert notes==[{'provider':'connect','channel_id':CA,'conversation_id':'client',
                    'note':'Номер со слов клиента (не подтверждён): +994501234567'}]
    assert not workspace.execute("SELECT id FROM saas_crm_native_contacts WHERE phone<>''")
    assert not workspace.execute('SELECT identity_key FROM saas_connect_direct_identities WHERE tenant_id=%s',(A,))


def test_no_action_for_ambiguous_or_hidden_id(workspace):
    trigger=init(workspace,'номер: 123456789012345@lid')
    with workspace.cursor() as cur:
        plan=runtime.prepare(cur,A,11,AGENT,ROUTE,'m1')
        assert plan
        assert runtime.propose(cur,A,11,{'id':AGENT,'version':1},plan,{trigger})==[]
    workspace.commit()
    assert not workspace.execute('SELECT id FROM saas_ai_tool_operations')
    assert not workspace.execute('SELECT id FROM saas_dialog_internal_comments')


def test_number_proposal_cannot_apply_after_customer_changes_message(workspace):
    trigger=init(workspace,'Мой номер: +994 50 123 45 67')
    op,=proposals(workspace,ROUTE,'m1',trigger)
    workspace.execute("UPDATE saas_crm_messages SET body='Номер изменился: +994 50 123 45 68' WHERE tenant_id=%s AND external_id='m1'",(A,))
    workspace.commit()
    with pytest.raises(TenantLinearError):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    assert not workspace.execute('SELECT id FROM saas_dialog_internal_comments')


def test_tiktok_unverified_number_stays_in_exact_source_note(workspace,monkeypatch):
    from tenant_external_dialog_schema import migrate
    from tenant_ai_tool_source import tiktok_evidence
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur:
        migrate(cur)
        provision_schema(cur)
    workspace.execute('DELETE FROM saas_dialog_internal_comments')
    configure(workspace,'tiktok',source)
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'customer.save_phone':'approval'}})
    trigger=seed_trigger(workspace,['crm_capture_phone'])
    workspace.commit()
    route={'kind':'dialog','provider':'tiktok','channel_id':source,'conversation_id':'synthetic.thread'}
    proof={**route,'lead_id':0,'peer_id':'synthetic-peer','source_revision':'synthetic-generation','confirmed_phone':''}
    history={'work':{'state':'accepted','operator':11,'revision':4},
             'messages':[{'message':'t1','body':'Phone: +994 50 123 45 67','outgoing':False}]}
    evidence=tiktok_evidence(PROFILE,route,history,proof)
    forged={**evidence,'incoming_body':'Phone: +994 50 123 45 68'}
    with workspace.cursor() as cur:
        plan=runtime.prepare(cur,A,11,AGENT,route,'t1',forged)
        assert runtime.propose(cur,A,11,{'id':AGENT,'version':1},plan,{trigger})==[]
    workspace.commit()
    assert not workspace.execute('SELECT id FROM saas_ai_tool_operations')
    op,=proposals(workspace,route,'t1',trigger,evidence)
    assert runtime.resolve(PROFILE,op['id'],{'decision':'approve'},evidence=evidence)['state']=='applied'
    note=workspace.execute('SELECT provider,conversation_id,note FROM saas_dialog_internal_comments WHERE tenant_id=%s',(A,))
    assert note==[{'provider':'tiktok','conversation_id':'synthetic.thread',
                   'note':'Номер со слов клиента (не подтверждён): +994501234567'}]
    import tenant_external_dialog_documents as documents
    monkeypatch.setattr(documents,'_connect',lambda:workspace)
    visible=documents.operate(PROFILE,proof,{'action':'notes'})['notes']
    assert [entry['note'] for entry in visible]==[note[0]['note']]
    assert not workspace.execute("SELECT id FROM saas_crm_native_contacts WHERE phone<>''")


def test_missing_candidate_never_partially_reserves_a_multi_action_chain(workspace):
    with workspace.cursor() as cur: provision_schema(cur)
    workspace.execute('DELETE FROM saas_dialog_internal_comments')
    workspace.execute("UPDATE saas_crm_messages SET body='No number here' WHERE tenant_id=%s AND external_id='m1'",(A,))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'customer.save_phone':'approval','task.create':'approval'}})
    trigger=seed_trigger(workspace,['crm_create_task','crm_capture_phone'])
    workspace.commit()
    with workspace.cursor() as cur:
        plan=runtime.prepare(cur,A,11,AGENT,ROUTE,'m1')
        assert runtime.propose(cur,A,11,{'id':AGENT,'version':1},plan,{trigger})==[]
    workspace.commit()
    assert not workspace.execute('SELECT id FROM saas_ai_tool_operations')


def test_revoked_phone_grant_never_writes_the_note(workspace):
    trigger=init(workspace,'Мой номер: +994 50 123 45 67')
    op,=proposals(workspace,ROUTE,'m1',trigger)
    tools.settings(PROFILE,AGENT,{'expected_version':1,'grants':{'customer.save_phone':'denied'}})
    with pytest.raises(TenantLinearError):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    assert not workspace.execute('SELECT id FROM saas_dialog_internal_comments')


def test_automatic_mode_records_only_an_internal_note(workspace):
    import asyncio
    import logging
    with workspace.cursor() as cur: provision_schema(cur)
    workspace.execute('DELETE FROM saas_dialog_internal_comments')
    workspace.execute("UPDATE saas_crm_messages SET body='Phone: +994 50 123 45 67' WHERE tenant_id=%s AND external_id='m1'",(A,))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'customer.save_phone':'automatic'}})
    trigger=seed_trigger(workspace,['crm_capture_phone'])
    workspace.commit()
    assert proposals(workspace,ROUTE,'m1',trigger)==[]
    asyncio.run(runtime.run_automatic_tick(logging.getLogger(__name__)))
    assert len(workspace.execute('SELECT id FROM saas_dialog_internal_comments'))==1
    assert not workspace.execute("SELECT id FROM saas_crm_native_contacts WHERE phone<>''")


def test_widget_number_is_saved_to_its_exact_staff_note(workspace,monkeypatch):
    from tenant_beinsystems_operator_schema import migrate_widget_queue
    from test_operator_widget import CREDENTIALS
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    monkeypatch.setenv('BEINSYSTEMS_WIDGET_QUEUE_ENABLED','true')
    source=CREDENTIALS['connection_instance_id']
    with workspace.cursor() as cur:
        migrate_widget_queue(cur)
        provision_schema(cur)
    workspace.execute('DELETE FROM saas_dialog_internal_comments')
    workspace.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
        VALUES(%s,'active',now(),true,1)""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata)
        VALUES(%s,'beinsystems_operator','connected',%s::jsonb)""",
        (A,runtime._json({key:value for key,value in CREDENTIALS.items() if key!='token'})))
    workspace.execute("""INSERT INTO saas_widget_sources(tenant_id,instance,generation,refreshed_at)
        VALUES(%s,%s,'one',now())""",(A,source))
    workspace.execute("""INSERT INTO saas_widget_dialogs(tenant_id,instance,chat_id,identity,revision,title,
        upstream_at,visible,writable,latest_in,state,operator_id,upstream_status)
        VALUES(%s,%s,15,'site-client','site-rev','Test','',true,true,1,'accepted',11,'open')""",(A,source))
    workspace.execute("""INSERT INTO saas_widget_messages(tenant_id,instance,chat_id,identity,mid,sender,author,body,attachment,at,fresh)
        VALUES(%s,%s,15,'site-client',1,'client','Test','Phone: +994 50 123 45 67',false,now(),true)""",(A,source))
    configure(workspace,'operator_widget',source)
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'customer.save_phone':'approval'}})
    trigger=seed_trigger(workspace,['crm_capture_phone'])
    workspace.commit()
    route={'kind':'dialog','provider':'operator_widget','channel_id':source,'conversation_id':'site-client','lead_id':15}
    op,=proposals(workspace,route,'1',trigger)
    assert runtime.resolve(PROFILE,op['id'],{'decision':'approve'})['state']=='applied'
    assert workspace.execute('SELECT provider,channel_id,conversation_id,lead_id,note FROM saas_dialog_internal_comments')==[
        {'provider':'operator_widget','channel_id':source,'conversation_id':'site-client','lead_id':15,
         'note':'Номер со слов клиента (не подтверждён): +994501234567'}]
    assert not workspace.execute("SELECT id FROM saas_crm_native_contacts WHERE phone<>''")


def test_two_numbers_never_execute_automatic_task_then_phone_chain(workspace):
    import asyncio
    import logging
    with workspace.cursor() as cur: provision_schema(cur)
    workspace.execute('DELETE FROM saas_dialog_internal_comments')
    workspace.execute("UPDATE saas_crm_messages SET body='Phone: +994501234567 or +994501234568' WHERE tenant_id=%s AND external_id='m1'",(A,))
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'customer.save_phone':'automatic','task.create':'automatic'}})
    trigger=seed_trigger(workspace,['crm_create_task','crm_capture_phone'])
    workspace.commit()
    assert proposals(workspace,ROUTE,'m1',trigger)==[]
    asyncio.run(runtime.run_automatic_tick(logging.getLogger(__name__)))
    assert not workspace.execute('SELECT id FROM saas_ai_tool_operations')
    assert not workspace.execute('SELECT id FROM saas_crm_native_tasks')
    assert not workspace.execute('SELECT id FROM saas_dialog_internal_comments')


def test_other_tenant_cannot_confirm_a_number_proposal(workspace):
    from test_internal_ai_tools import B
    trigger=init(workspace,'Мой номер: +994 50 123 45 67')
    op,=proposals(workspace,ROUTE,'m1',trigger)
    with pytest.raises(TenantLinearError):
        runtime.resolve({'tenant_id':B,'telegram_id':22},op['id'],{'decision':'approve'})
    assert not workspace.execute('SELECT id FROM saas_dialog_internal_comments')


def test_lost_employee_permission_blocks_number_note(workspace):
    trigger=init(workspace,'Мой номер: +994 50 123 45 67')
    op,=proposals(workspace,ROUTE,'m1',trigger)
    workspace.execute("UPDATE saas_tenant_members SET role='worker' WHERE tenant_id=%s AND telegram_id=11",(A,))
    workspace.commit()
    with pytest.raises(TenantLinearError):
        runtime.resolve(PROFILE,op['id'],{'decision':'approve'})
    assert not workspace.execute('SELECT id FROM saas_dialog_internal_comments')


def test_tiktok_sales_chain_creates_standalone_task_and_unverified_note(workspace,monkeypatch):
    from tenant_external_dialog_schema import migrate
    from tenant_ai_tool_source import tiktok_evidence
    source=str(uuid4())
    for key,value in {'TIKTOK_PILOT_ENABLED':'1','TIKTOK_PILOT_TENANT_ID':A,'TIKTOK_PILOT_ACCOUNT_ID':source}.items():
        monkeypatch.setenv(key,value)
    with workspace.cursor() as cur:
        migrate(cur)
        provision_schema(cur)
    workspace.execute('DELETE FROM saas_dialog_internal_comments')
    configure(workspace,'tiktok',source)
    tools.settings(PROFILE,AGENT,{'expected_version':0,'grants':{'task.create':'approval','customer.save_phone':'approval'}})
    trigger=seed_trigger(workspace,['crm_create_task','crm_capture_phone'])
    workspace.commit()
    route={'kind':'dialog','provider':'tiktok','channel_id':source,'conversation_id':'sales.thread'}
    proof={**route,'lead_id':0,'peer_id':'synthetic-peer','source_revision':'synthetic-generation','confirmed_phone':''}
    history={'work':{'state':'accepted','operator':11,'revision':4},
             'messages':[{'message':'sales1','body':'Phone: +994 50 123 45 67','outgoing':False}]}
    evidence=tiktok_evidence(PROFILE,route,history,proof)
    task_op,phone_op=proposals(workspace,route,'sales1',trigger,evidence)
    assert phone_op['text']=='+••••••••4567'
    with pytest.raises(TenantLinearError,match='ai_tool_previous_step_required'):
        runtime.resolve(PROFILE,phone_op['id'],{'decision':'approve'},evidence=evidence)
    task=runtime.resolve(PROFILE,task_op['id'],{'decision':'approve'},evidence=evidence)
    phone=runtime.resolve(PROFILE,phone_op['id'],{'decision':'approve'},evidence=evidence)
    assert task['state']==phone['state']=='applied'
    saved=workspace.execute('SELECT deal_id,origin FROM saas_crm_native_tasks WHERE id=%s',(task['result']['task_id'],))[0]
    assert saved=={'deal_id':None,'origin':route}
    assert workspace.execute('SELECT note FROM saas_dialog_internal_comments')==[
        {'note':'Номер со слов клиента (не подтверждён): +994501234567'}]
    assert not workspace.execute("SELECT id FROM saas_crm_native_contacts WHERE phone<>''")
    operations=workspace.execute('SELECT arguments FROM saas_ai_tool_operations WHERE id=%s',(phone_op['id'],))
    assert '+994501234567' not in str(operations)


def test_unsupported_provider_never_reads_a_connect_message(workspace):
    from tenant_ai_unverified_phone import incoming_text
    with workspace.cursor() as cur:
        assert incoming_text(cur,A,{'provider':'future'},
                             {'direction':'incoming','id':str(uuid4()),'digest':'x'},None) is None
