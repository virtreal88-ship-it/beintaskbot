"""Exact group read union; no transport, state mutations or AI calls."""
import json,uuid
import pytest
from test_group_coordination import database,db,flow,channels,group,A,B,CA,CB,PROFILE,G
import tenant_operator_dialogs as dialogs
import tenant_ai_agent_connect as connect
from tenant_connect_group_history import page
from tenant_linear_policy import TenantLinearError

AUTHOR_LID = '123456789012345@lid'
AUTHOR_PHONE = '+12025550101'
AUTHOR_JID = AUTHOR_PHONE[1:] + '@s.whatsapp.net'

@pytest.fixture
def history_db(group,monkeypatch):
    d=group['db'];monkeypatch.setattr(dialogs,'_connect',lambda:d);monkeypatch.setattr(dialogs,'runtime_flag',lambda _:True)
    return d


def add(d,n,channel=CA,*,event=None,participant='994500000001@s.whatsapp.net',direction='incoming',body='same',tenant=A,lead=None,raw_patch=None):
    raw={'channelId':channel,'conversationId':G,'externalMessageId':event or 'EVENT_'+str(n),'participantJid':participant,'participantName':'Real sender'}
    raw.update(raw_patch or {})
    d.execute('''INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,author_name,body,message_type,happened_at,raw)
      VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,'Real sender',%s,'text',%s::timestamptz,%s::jsonb)''',
      (str(uuid.UUID(int=10000+n)),tenant,lead or (1001 if channel==CA else 1002),'connect:stored_'+str(n),'connect:'+channel,direction,body,'2026-10-18T00:'+str(n//60).zfill(2)+':'+str(n%60).zfill(2)+'Z',json.dumps(raw)))
    d.commit()


def test_long_short_union_pagination_unique_and_sorted(history_db):
    d=history_db
    for n in range(125):add(d,n,CA if n<5 else CB)
    result=[];before=None
    while True:
        response=dialogs.history(PROFILE,'connect',1001,CA,G,before=before)
        result=response['messages']+result;before=response['next_before']
        if not before:break
    assert len(result)==125 and len({x['id'] for x in result})==125
    assert [x['happened_at'] for x in result]==sorted(x['happened_at'] for x in result)
    assert {x['source_channel_id'] for x in result}=={CA,CB}
    assert all(x['author_name']=='Real sender' and 'raw' not in x for x in result)
    assert len([x for x in dialogs.listing(PROFILE)['dialogs'] if x['conversation_id']==G])==1


def test_only_verified_duplicates_collapsed(history_db):
    d=history_db
    add(d,1,CA,event='SHARED_EVENT');add(d,2,CB,event='SHARED_EVENT')
    add(d,3,CB,event='OTHER_EVENT');add(d,4,CB,event='SHARED_EVENT',participant='994500000002@s.whatsapp.net')
    add(d,5,CA,event='AMBIGUOUS',participant='');add(d,6,CB,event='AMBIGUOUS',participant='')
    add(d,7,CB,event='SHARED_EVENT',raw_patch={'conversationId':'other@g.us'})
    values=dialogs.history(PROFILE,'connect',1001,CA,G)['messages']
    assert len(values)==6
    merged=next(x for x in values if len(x['sources'])==2)
    assert {x['channel_id'] for x in merged['sources']}=={CA,CB}
    assert len(d.execute('SELECT id FROM saas_crm_messages WHERE kommo_lead_id IN (1001,1002)'))==7


@pytest.mark.parametrize('participant,patch', [
    (AUTHOR_JID, {}),
    ('12025550101:7@c.us', {}),
    (AUTHOR_LID, {'participantAlt': AUTHOR_JID}),
    (AUTHOR_LID, {'participantIdentity': {'lid': AUTHOR_LID, 'jid': AUTHOR_JID}}),
])
def test_incoming_group_author_phone_from_saved_message(history_db, participant, patch):
    add(history_db, 1, participant=participant, raw_patch=patch)
    message, = dialogs.history(PROFILE, 'connect', 1001, CA, G)['messages']
    assert message['participant_phone'] == AUTHOR_PHONE
    assert message['author_name'] == 'Real sender' and message['participant_jid'] == participant
    assert 'raw' not in message and '_participant_phone' not in message


@pytest.mark.parametrize('participant,patch', [
    (AUTHOR_LID, {'participantAlt': AUTHOR_JID}),
    (AUTHOR_JID, {'participantIdentity': {'lid': AUTHOR_LID, 'jid': AUTHOR_JID}}),
])
def test_group_author_phone_uses_the_other_visible_copy(history_db, monkeypatch, participant, patch):
    from test_tenant_operator_workspace import employee

    d = history_db
    add(d, 1, CA, event='SAME_AUTHOR', participant=AUTHOR_LID)
    add(d, 2, CB, event='SAME_AUTHOR', participant=participant, raw_patch=patch)
    owner_message, = dialogs.history(PROFILE, 'connect', 1001, CA, G)['messages']
    assert owner_message['source_channel_id'] == CA and owner_message['participant_jid'] == AUTHOR_LID
    assert len(owner_message['sources']) == 2 and owner_message['participant_phone'] == AUTHOR_PHONE

    operator = employee(d, ['dialogs'], role='operator')
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    d.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",
        (A, json.dumps({'33': {'access_scopes': {'dialogs': {'view': 'self', 'update': 'self'}}}})))
    d.execute("""INSERT INTO saas_dialog_source_members(tenant_id,provider,source_id,employee_id,updated_by)
      VALUES(%s,'connect',%s,33,11)""", (A, CA))
    d.commit()

    visible_message, = dialogs.history(operator, 'connect', 1001, CA, G)['messages']
    assert visible_message['id'] == owner_message['id']
    assert [source['channel_id'] for source in visible_message['sources']] == [CA]
    assert 'participant_phone' not in visible_message


@pytest.mark.parametrize('other_participant,other_event,patch', [
    ('223456789012345@lid', 'SAME_AUTHOR', {}),
    (AUTHOR_LID, 'DIFFERENT_EVENT', {}),
    (AUTHOR_LID, 'SAME_AUTHOR', {'channelId': CA}),
    (AUTHOR_LID, 'SAME_AUTHOR', {'conversationId': '120363999999999@g.us'}),
])
def test_group_author_phone_rejects_unrelated_copies(history_db, other_participant, other_event, patch):
    add(history_db, 1, CA, event='SAME_AUTHOR', participant=AUTHOR_LID)
    add(history_db, 2, CB, event=other_event, participant=other_participant,
        raw_patch={'participantAlt': AUTHOR_JID, **patch})
    messages = dialogs.history(PROFILE, 'connect', 1001, CA, G)['messages']
    assert len(messages) == 2 and all(len(message['sources']) == 1 for message in messages)
    assert 'participant_phone' not in next(message for message in messages if message['source_channel_id'] == CA)


@pytest.mark.parametrize('patch', [{'externalMessageId': 12345}, {'fromMe': True}])
def test_group_author_phone_does_not_use_unproven_merged_copy(history_db, patch):
    add(history_db, 1, CA, event='12345', participant=AUTHOR_LID)
    add(history_db, 2, CB, event='12345', participant=AUTHOR_LID, raw_patch={'participantAlt': AUTHOR_JID, **patch})
    message, = dialogs.history(PROFILE, 'connect', 1001, CA, G)['messages']
    assert len(message['sources']) == 2
    assert message['source_channel_id'] == CA and 'participant_phone' not in message


@pytest.mark.parametrize('patch', [
    {},
    {'participantIdentity': {'lid': '223456789012345@lid', 'jid': AUTHOR_JID}},
    {'participantIdentity': {'lid': AUTHOR_LID, 'jid': '12025550101@lid'}},
    {'participantIdentity': {'lid': AUTHOR_LID, 'jid': AUTHOR_JID}, 'participantIdentityConflict': True},
    {'participantAlt': AUTHOR_JID, 'conversationIdentityConflict': True},
    {'participantAlt': AUTHOR_JID, 'fromMe': True},
    {'participantAlt': '12025550102@s.whatsapp.net', 'participantIdentity': {'lid': AUTHOR_LID, 'jid': AUTHOR_JID}},
])
def test_group_author_phone_requires_consistent_phone_evidence(history_db, patch):
    add(history_db, 1, participant=AUTHOR_LID, raw_patch=patch)
    message, = dialogs.history(PROFILE, 'connect', 1001, CA, G)['messages']
    assert message['author_name'] == 'Real sender' and 'participant_phone' not in message


@pytest.mark.parametrize('use_alias_pair', [False, True])
def test_group_author_phone_conflicts_across_visible_copies(history_db, use_alias_pair):
    d = history_db
    add(d, 1, CA, event='CONFLICT_EVENT', participant=AUTHOR_LID)
    for index, jid in enumerate((AUTHOR_JID, '12025550102@s.whatsapp.net'), start=2):
        if use_alias_pair:
            add(d, index, CB, event='CONFLICT_EVENT', participant=jid,
                raw_patch={'participantIdentity': {'lid': AUTHOR_LID, 'jid': jid}, 'participantName': ''})
            d.execute('UPDATE saas_crm_messages SET author_name=%s WHERE external_id=%s',
                      (jid.split('@')[0], f'connect:stored_{index}'))
            d.commit()
        else:
            add(d, index, CB, event='CONFLICT_EVENT', participant=AUTHOR_LID, raw_patch={'participantAlt': jid})
    messages = dialogs.history(PROFILE, 'connect', 1001, CA, G)['messages']
    assert len(messages) == (3 if use_alias_pair else 1)
    assert all('participant_phone' not in message for message in messages)
    assert messages[0]['author_name'] == 'Real sender'
    if use_alias_pair:
        assert all(message['author_name'] == '' for message in messages[1:])


def test_author_phone_is_only_projected_for_incoming_group_participants(history_db):
    d = history_db
    add(d, 1, direction='outgoing', participant=AUTHOR_JID)
    add(d, 2, participant=AUTHOR_JID, raw_patch={'verified_employee_id': 11})
    add(d, 3, lead=41, participant=AUTHOR_JID, raw_patch={'conversationId': 'client'})
    group_messages = dialogs.history(PROFILE, 'connect', 1001, CA, G)['messages']
    direct_messages = dialogs.history(PROFILE, 'connect', 41, CA, 'client')['messages']
    assert [message['author_type'] for message in group_messages] == ['operator', 'employee']
    direct = next(message for message in direct_messages if message['external_id'] == 'connect:stored_3')
    assert direct['author_type'] == 'customer'
    assert all('participant_phone' not in message for message in [*group_messages, direct])


@pytest.mark.parametrize('message_type', ['text', 'video'])
def test_native_outbound_receipt_and_group_echo_have_one_history_entry(history_db, message_type):
    from tenant_whatsapp_native_rollout import migrate

    d = history_db
    phone = '994500000001@s.whatsapp.net'
    lid = '123456789@lid'
    with d.cursor() as cur:
        migrate(cur)
    d.execute("""INSERT INTO saas_whatsapp_capture_generations(tenant_id,channel_id,generation,gateway_id,account_jid)
      VALUES(%s::uuid,%s::uuid,'one',%s::uuid,%s)""", (A, CA, str(uuid.uuid4()), phone))
    receipt = {'_crm_native_send_receipt': True, 'message_deleted': True}
    if message_type == 'video':
        receipt = {'_crm_group_send_receipt': True, 'nativeEventId': 'a'*64}
        d.execute("""INSERT INTO saas_whatsapp_native_inbox(tenant_id,channel_id,generation,event_id,
          sequence,after_sequence,payload_sha256,encrypted_payload) VALUES(%s::uuid,%s::uuid,'one',%s,1,0,'test','test')""",
            (A, CA, receipt['nativeEventId']))
    add(d, 1, CA, event='GROUP_RECEIPT', participant='', direction='outgoing',
        raw_patch={'fromMe': True, **receipt})
    add(d, 2, CB, event='GROUP_RECEIPT', participant=lid, raw_patch={'fromMe': False,
        'participantAlt': phone, 'transport': 'beintaskbot_whatsapp', 'message_deleted': True})
    add(d, 3, CB, event='GROUP_RECEIPT', participant='994500000002@s.whatsapp.net')
    d.execute("UPDATE saas_crm_messages SET message_type=%s WHERE raw->>'externalMessageId'='GROUP_RECEIPT'",
              (message_type,))
    d.commit()
    original = str(uuid.UUID(int=10001))
    peer = str(uuid.UUID(int=10002))
    with d.cursor() as cur:
        rows = page(cur, A, G)
        assert len(rows) == 2
        owned = next(row for row in rows if row['direction'] == 'outgoing')
        assert str(owned['id']) == original and owned['raw']['fromMe'] is True
        assert all(owned['raw'][key] == value for key, value in receipt.items())
        assert {source['channel_id'] for source in owned['sources']} == {CA, CB}
        assert str(page(cur, A, G, selected_row_id=peer)[0]['id']) == original
        assert str(page(cur, A, G, selected_row_id=peer, channel_ids=[CB])[0]['id']) == peer
    d.execute("""INSERT INTO saas_whatsapp_capture_generations(tenant_id,channel_id,generation,gateway_id,account_jid)
      VALUES(%s::uuid,%s::uuid,'two',%s::uuid,'994500000003@s.whatsapp.net')""", (A, CA, str(uuid.uuid4())))
    with d.cursor() as cur:
        assert len(page(cur, A, G)) == (2 if message_type == 'video' else 3)


def test_read_snapshot_selects_the_captured_copy_on_the_open_channel(history_db):
    d=history_db
    add(d,1,CA,event='SHARED_EVENT')
    add(d,2,CB,event='SHARED_EVENT',direction='outgoing')
    result=dialogs.history(PROFILE,'connect',1001,CA,G)
    assert len(result['messages'])==1
    assert result['messages'][0]['source_channel_id']==CB
    assert result['read_through_message_id']==str(uuid.UUID(int=10001))
    dialogs.mark_read(PROFILE,{'provider':'connect','lead_id':1001,'channel_id':CA,'conversation_id':G,'message_id':result['read_through_message_id']})


def test_names_directions_media_route_and_isolation(history_db):
    d=history_db
    add(d,1,CA);add(d,2,CB,direction='outgoing');add(d,3,CB)
    d.execute('''INSERT INTO saas_connect_participant_display_names(tenant_id,connect_channel_id,conversation_id,participant_jid,display_name,updated_by)
      VALUES(%s::uuid,%s::uuid,%s,'994500000001@s.whatsapp.net','Channel B name',11)''',(A,CB,G));d.commit()
    result=dialogs.history(PROFILE,'connect',1001,CA,G)['messages']
    assert result[0]['author_name']=='Real sender' and result[2]['author_name']=='Channel B name'
    assert result[1]['direction']=='outgoing' and result[1]['author_type']=='operator'
    assert result[2]['source_lead_id']==1002
    with d.cursor() as cur:assert page(cur,B,G)==[] and page(cur,A,'another group')==[]
    with pytest.raises(TenantLinearError):dialogs.history({**PROFILE,'tenant_id':B},'connect',1001,CA,G)
    anchor=d.execute('SELECT id FROM saas_crm_messages WHERE kommo_lead_id=41')[0]['id']
    assert dialogs.history(PROFILE,'connect',1001,CA,G,before=str(anchor))['messages']==[]


def test_context_union_bounded_without_changing_source_history(history_db,monkeypatch):
    d=history_db;monkeypatch.setattr(connect,'_connect',lambda:d)
    for n in range(90):add(d,n,CA if n==89 else CB)
    own=connect.history(A,1001,CA)
    assert len(own)==1
    job={'tenant_id':A,'channel_id':CA,'conversation_id':G,'lead_id':1001}
    ctx=connect.group_context(job,own,own[0]['happened_at'])
    assert len(ctx)==80 and ctx[-1]['external_id']==own[0]['external_id']
    assert len(connect.history(A,1001,CA))==1
    assert connect.group_context({**job,'lead_id':1002},own,own[0]['happened_at'])==[]
    assert connect.group_context({**job,'conversation_id':'client'},own,own[0]['happened_at']) is own
    assert all('source_channels' in x and x['author_name']=='Real sender' for x in ctx)


def test_dedup_precedes_pagination_and_foreign_rows_stay_out(history_db):
    d=history_db
    for n in range(60):add(d,n)
    for n in range(60,65):add(d,n,CB,event='EVENT_'+str(n-10))
    d.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id) VALUES(%s::uuid,%s::uuid,'120363000000001@g.us',2001)",(A,CA));d.commit()
    add(d,70,CA,lead=2001,body='other-group')
    d.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id) VALUES(%s::uuid,%s::uuid,%s,2002)",(B,CB,G));d.commit()
    add(d,71,CB,lead=2002,tenant=B,body='other-tenant')
    first=dialogs.history(PROFILE,'connect',1001,CA,G)
    second=dialogs.history(PROFILE,'connect',1001,CA,G,before=first['next_before'])
    both=second['messages']+first['messages']
    assert len(first['messages'])==50 and len(second['messages'])==10 and second['next_before'] is None
    assert len({x['id'] for x in both})==60 and all(x['body']=='same' for x in both)
    assert all(len(x['sources'])<=2 for x in both)


@pytest.mark.parametrize('mode',['manual','automatic'])
def test_worker_uses_other_channel_evidence_without_extra_send(group,monkeypatch,mode):
    from test_group_coordination import groups,agents,config,incoming
    f=group;d=f['db']
    d.execute('DELETE FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid',(A,))
    d.execute('UPDATE saas_ai_agents SET mode=%s WHERE tenant_id=%s::uuid',(mode,A));d.commit()
    add(d,1,CB,body='Only channel B knows the router model')
    d.execute("UPDATE saas_crm_messages SET happened_at=now()-interval '1 day' WHERE kommo_lead_id=1002");d.commit()
    groups.configure(PROFILE,config());agents.set_conversation_state(PROFILE,G,'active',provider='connect',channel_id=CA)
    assert incoming(f,CA,'NEW_GROUP_QUESTION')==1
    f['process']()
    f['generate'].assert_called_once()
    context=f['generate'].call_args.args[3]
    assert any('Only channel B knows' in line['text'] for line in context)
    assert len(context)<=30 and any(line.get('sender')=='Real sender' for line in context)
    assert f['send'].call_count==int(mode=='automatic')
    if mode=='automatic':assert f['send'].call_args.args[0]['channel_id']==CA
    assert d.execute('SELECT count(*) n FROM saas_ai_agent_drafts')[0]['n']==int(mode=='manual')
    assert incoming(f,CA,'NEW_GROUP_QUESTION')==0


def test_read_does_not_mutate_jobs_state_or_drafts_and_requires_permission(history_db):
    from test_tenant_operator_workspace import employee
    d=history_db;add(d,1,CB)
    tables=['saas_ai_agent_jobs','saas_ai_agent_drafts','saas_ai_conversation_state','saas_ai_group_coordination']
    before={t:d.execute('SELECT * FROM '+t) for t in tables}
    person=employee(d,['dialogs'])
    assert dialogs.history(person,'connect',1001,CA,G)['messages']
    after={t:d.execute('SELECT * FROM '+t) for t in tables}
    assert before==after
    denied=employee(d,[],actor=34)
    with pytest.raises(TenantLinearError):dialogs.history(denied,'connect',1001,CA,G)


def test_photo_duplicate_uses_current_channel_replica(history_db,monkeypatch):
 d=history_db;monkeypatch.setattr(connect,'_connect',lambda:d)
 add(d,1,CA,event='PHOTO_EVENT',body='Synthetic caption');add(d,2,CB,event='PHOTO_EVENT',body='Synthetic caption')
 ids=[str(uuid.UUID(int=9001)),str(uuid.UUID(int=9002))]
 for lead,key in [(1001,ids[0]),(1002,ids[1])]:d.execute("UPDATE saas_crm_messages SET message_type='image',external_id=%s WHERE kommo_lead_id=%s",('connect:'+key,lead))
 d.commit();rows=connect.history(A,1002,CB)
 merged=connect.group_context({'tenant_id':A,'channel_id':CB,'lead_id':1002,'conversation_id':G},rows,'2026-10-18T01:00:00Z')
 photo=next(r for r in merged if r['message_type']=='image');assert photo['photo_message_id']==ids[1] and photo['channel']==CB
 assert len([r for r in merged if r['message_type']=='image'])==1
 assert len(photo['source_channels'])==2


@pytest.mark.parametrize('out_first',[False,True])
def test_company_echo_alias_and_ai_context(history_db,monkeypatch,out_first):
    d=history_db;monkeypatch.setattr(connect,'_connect',lambda:d)
    lid='123456789012345@lid';jid='994500000001@s.whatsapp.net'
    add(d,1 if out_first else 2,CA,event='COMPANY_ECHO',participant=lid,direction='outgoing')
    add(d,2 if out_first else 1,CB,event='COMPANY_ECHO',participant=jid,
        raw_patch={'participantIdentity':{'lid':lid,'jid':jid}})
    result=dialogs.history(PROFILE,'connect',1001,CA,G)['messages']
    assert len(result)==1 and result[0]['author_type']=='operator'
    assert result[0]['direction']=='outgoing' and result[0]['source_channel_id']==CA
    assert {x['direction'] for x in result[0]['sources']}=={'incoming','outgoing'}
    own=connect.history(A,1001,CA)
    ctx=connect.group_context({'tenant_id':A,'channel_id':CA,'conversation_id':G,'lead_id':1001},own,'2026-10-19T00:00:00Z')
    assert len(ctx)==1 and ctx[0]['direction']=='outgoing'
    assert d.execute('SELECT count(*) n FROM saas_crm_messages WHERE kommo_lead_id IN (1001,1002)')[0]['n']==2


def test_alias_is_event_scoped_not_text_or_author_guess(history_db):
    d=history_db;lid='123456789012345@lid';jid='994500000001@s.whatsapp.net'
    add(d,1,CA,event='PROVED',participant=lid,direction='outgoing')
    add(d,2,CB,event='PROVED',participant=jid,raw_patch={'participantIdentity':{'lid':lid,'jid':jid}})
    # Same text and same event ID from another author remains separate.
    add(d,3,CB,event='PROVED',participant='994500000002@s.whatsapp.net')
    # Alias evidence from another event cannot repair ambiguous legacy copies.
    add(d,4,CA,event='LEGACY',participant=lid,direction='outgoing')
    add(d,5,CB,event='LEGACY',participant=jid)
    assert len(dialogs.history(PROFILE,'connect',1001,CA,G)['messages'])==4


@pytest.mark.parametrize('patch',[
    {'participantIdentity':{'lid':'bad@lid','jid':'994500000001@s.whatsapp.net'}},
    {'participantIdentity':{'lid':'123456789012345@lid','jid':'994500000001@s.whatsapp.net'},'channelId':CA},
    {'participantIdentity':{'lid':'123456789012345@lid','jid':'994500000001@s.whatsapp.net'},'conversationId':'120363999999999@g.us'},
])
def test_bad_alias_or_scope_never_merges(history_db,patch):
    d=history_db
    add(d,1,CA,event='SHARED',participant='123456789012345@lid',direction='outgoing')
    add(d,2,CB,event='SHARED',raw_patch=patch)
    assert len(dialogs.history(PROFILE,'connect',1001,CA,G)['messages'])==2


def test_conflicting_aliases_fail_closed(history_db):
    d=history_db;lid='123456789012345@lid'
    add(d,1,CA,event='SHARED',participant=lid,direction='outgoing')
    for n,jid in [(2,'994500000001@s.whatsapp.net'),(3,'994500000002@s.whatsapp.net')]:
        add(d,n,CB,event='SHARED',participant=jid,raw_patch={'participantIdentity':{'lid':lid,'jid':jid}})
    assert len(dialogs.history(PROFILE,'connect',1001,CA,G)['messages'])==3



def test_anchor_scoped_group_history_and_foreign_fallback(history_db):
    d=history_db
    for n in range(60):add(d,n,CA if n%2 else CB)
    anchor=str(uuid.UUID(int=10020))
    result=dialogs.history(PROFILE,'connect',1001,CA,G,anchor=anchor)
    assert result['anchor_message_id']==anchor
    assert anchor in {m['id'] for m in result['messages']}
    assert {m['source_channel_id'] for m in result['messages']}=={CA,CB}
    alien=d.execute('SELECT id FROM saas_crm_messages WHERE kommo_lead_id=41')[0]['id'];d.commit()
    fallback=dialogs.history(PROFILE,'connect',1001,CA,G,anchor=str(alien))
    assert fallback['anchor_message_id'] is None
    assert len(fallback['messages'])==50 and str(alien) not in {m['id'] for m in fallback['messages']}


def test_group_context_retains_safe_staff_and_ai_provenance(history_db,monkeypatch):
    from tenant_episode_media import context_lines
    d=history_db;monkeypatch.setattr(connect,'_connect',lambda:d)
    add(d,1,CA,body='Staff hypothesis',raw_patch={'verified_employee_id':11})
    add(d,2,CA,body='Earlier AI hypothesis',raw_patch={'ai_authored':True})
    add(d,3,CA,body='Customer followup')
    own=connect.history(A,1001,CA)
    ctx=connect.group_context({'tenant_id':A,'channel_id':CA,'conversation_id':G,'lead_id':1001},own,'2026-10-19T00:00:00Z')
    assert all('raw' not in item for item in ctx)
    lines,_=context_lines(ctx,own)
    assert [line['speaker'] for line in lines]==['EMPLOYEE','ASSISTANT','CLIENT']
    assert [line['provenance']['statement_origin'] for line in lines]==['employee_statement_unverified','prior_ai_statement_unverified','customer_statement']

@pytest.mark.parametrize('echo_first',[True,False])
def test_signed_echo_enriches_local_send_for_group_dedup(history_db,monkeypatch,echo_first):
    import tenant_connect_transport as transport
    d=history_db
    monkeypatch.setattr(transport,'_verify_signature',lambda *args:True)
    mid=str(uuid.uuid4())
    raw={'source':'connect','status':'pending','verified_employee_id':11}
    d.execute('''INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,author_name,body,message_type,happened_at,raw)
      VALUES(%s::uuid,%s::uuid,1001,%s,%s,'outgoing','Owner','same','text',NOW(),%s::jsonb)''',
      (str(uuid.uuid4()),A,'connect:'+mid,'connect:'+CA,json.dumps(raw)));d.commit()
    event={'id':str(uuid.uuid4()),'type':'message.outbound.observed','data':{'id':mid,'channelId':CA,'conversationId':G,'externalMessageId':'SHARED123','participantJid':'994500000001@s.whatsapp.net','fromMe':True,'source':'connect','status':'sent','type':'text','text':'same'}}
    def echo():
        assert transport.ingest(json.dumps(event).encode(),'test',event)
    if echo_first:echo()
    add(d,1,CB,event='SHARED123')
    if not echo_first:echo()
    echo()
    values=dialogs.history(PROFILE,'connect',1001,CA,G)['messages']
    assert len(values)==1 and values[0]['direction']=='outgoing'
    assert len(values[0]['sources'])==2
    saved=d.execute('SELECT raw,author_name FROM saas_crm_messages WHERE external_id=%s',('connect:'+mid,))[0]
    assert saved['author_name']=='Owner' and saved['raw']['verified_employee_id']==11
    assert saved['raw']['status']=='sent'
    with d.cursor() as cur:
        scoped=page(cur,A,G,channel_ids=[CB])
    assert len(scoped)==1 and scoped[0]['direction']=='incoming'


@pytest.mark.parametrize('name,raw,kind,confirmed',[
    ('Synthetic employee',{'verified_employee_id':11},'operator',True),
    ('Unknown sender',{'source':'unknown'},'operator',False),
    ('Operator',{'source':'linked_phone'},'linked_phone',False),
    ('AI Agent',{'source':'connect'},'ai',False),
    ('Operator',{'ai_authored':True},'ai',False),
])
def test_direct_outbound_author_provenance(name,raw,kind,confirmed):
    view=dialogs._message({'channel':'connect:'+CA,'direction':'outgoing','message_type':'text','raw':raw,'author_name':name})
    assert (view['author_type'],view['author_name'],bool(view.get('crm_employee_author')))==(kind,name,confirmed)


def test_restore_only_confirmed_employee_placeholder(history_db):
    history_db.execute("UPDATE saas_tenant_members SET display_name='Synthetic name' WHERE tenant_id=%s AND telegram_id=11",(A,))
    messages=[{'direction':'outgoing','raw':{'verified_employee_id':11},'author_name':'Operator'},
              {'direction':'outgoing','raw':{'verified_employee_id':11},'author_name':'Saved name'},
              {'direction':'outgoing','raw':{'source':'unknown'},'author_name':'Unknown sender'}]
    with history_db.cursor() as cur:
        dialogs._restore_employee_names(cur,A,messages)
    assert [message['author_name'] for message in messages]==['Synthetic name','Saved name','Unknown sender']


def test_synchronous_group_receipt_collapses_cross_channel_copy_without_echo(history_db,monkeypatch):
    import tenant_connect_transport as transport
    d=history_db
    monkeypatch.setattr(transport,'_connect',lambda:d)
    monkeypatch.setattr(transport,'_schema',lambda _:None)
    # AI author avoids unrelated human-control writes in this persistence test.
    # The receipt contract is identical for any authorized caller.
    receipt={'channelId':CA,'conversationId':G,'externalMessageId':'CONFIRMED_SEND',
        'fromMe':True,'status':'sent','_crm_group_send_receipt':True,'participantJid':'994500000001@s.whatsapp.net'}
    transport.record_outbound(A,1001,{'channel_id':CA,'conversation_id':G},'synthetic','local-send',author='AI Agent',receipt=receipt)
    add(d,1,CB,event='CONFIRMED_SEND',body='synthetic')
    with d.cursor() as cur: rows=page(cur,A,G)
    assert len(rows)==1 and rows[0]['direction']=='outgoing' and rows[0]['raw']['status']=='sent'
    assert len(rows[0]['sources'])==2
    assert len(d.execute("SELECT id FROM saas_crm_messages WHERE kommo_lead_id IN (1001,1002)"))==2
    # Same text with another provider event still remains independent.
    add(d,2,CB,event='OTHER_EVENT',body='synthetic')
    with d.cursor() as cur: assert len(page(cur,A,G))==2
    # A repeated local receipt is idempotent and never regresses delivery.
    d.execute("UPDATE saas_crm_messages SET raw=raw||'{\"status\":\"read\"}'::jsonb WHERE external_id='connect:local-send'");d.commit()
    transport.record_outbound(A,1001,{'channel_id':CA,'conversation_id':G},'synthetic','local-send',author='AI Agent',receipt=receipt)
    assert d.execute("SELECT raw FROM saas_crm_messages WHERE external_id='connect:local-send'")[0]['raw']['status']=='read'


def test_sync_receipt_after_earlier_lid_echo_preserves_proven_alias(history_db,monkeypatch):
    import tenant_connect_transport as transport
    d=history_db;monkeypatch.setattr(transport,'_connect',lambda:d);monkeypatch.setattr(transport,'_schema',lambda _:None)
    jid='994500000001@s.whatsapp.net';lid='888888@lid'
    add(d,1,CA,event='SYNC_EVENT',participant=lid,direction='outgoing',raw_patch={'participantIdentity':{'lid':lid,'jid':jid},'status':'delivered'})
    receipt={'channelId':CA,'conversationId':G,'externalMessageId':'SYNC_EVENT','fromMe':True,'_crm_group_send_receipt':True,'participantJid':jid}
    transport.record_outbound(A,1001,{'channel_id':CA,'conversation_id':G},'synthetic','stored_1',author='AI Agent',receipt=receipt)
    raw=d.execute("SELECT raw FROM saas_crm_messages WHERE external_id='connect:stored_1'")[0]['raw']
    assert raw['participantJid']==lid and raw['status']=='delivered'
    add(d,2,CB,event='SYNC_EVENT',participant=jid)
    with d.cursor() as cur:assert len(page(cur,A,G))==1
    d.execute("UPDATE saas_crm_messages SET direction='incoming' WHERE external_id='connect:stored_1'");d.commit()
    with pytest.raises(transport.TenantPlatformError):transport.record_outbound(A,1001,{'channel_id':CA,'conversation_id':G},'synthetic','stored_1',author='AI Agent',receipt=receipt)
