"""Explicit support creation in an accepted episode; synthetic DB only."""
import json
import uuid
from unittest.mock import Mock
import pytest
from test_tenant_support_inbox import database, db, A, B, CA, CB, PROFILE
from test_dialog_lifecycle_pglite import episodes, command, payload, state
import tenant_support_inbox_store as store
import tenant_dialog_lifecycle as lifecycle
import tenant_dialog_consultations as consultation
from tenant_linear_policy import TenantLinearError


def create_data(episode, revision=1, **extra):
    return {'request_id':str(uuid.uuid4()),'channel_id':CA,'conversation_id':'client','lead_id':41,
            'episode_id':episode,'expected_revision':revision,'description':'Synthetic request','employee_request':'Check the report',**extra}


def seed_members(db,episode,total=255):
    ids=[]
    for i in range(total):
        key=str(uuid.uuid4());ids.append(key)
        db.execute('''INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,created_at,happened_at)
          VALUES(%s::uuid,%s::uuid,41,%s,%s,'incoming',%s,clock_timestamp(),clock_timestamp())''',
          (key,A,'connect:SYNTHETIC_EPISODE_'+key,'connect:'+CA,'Cycle message '+str(i)))
        db.execute('''INSERT INTO saas_dialog_episode_messages(tenant_id,episode_id,message_id)
          VALUES(%s::uuid,%s::uuid,%s::uuid)''',(A,episode,key))
    db.commit();return ids


def test_create_freezes_all_episode_members_and_preserves_accepted_state(episodes,monkeypatch):
    accepted=command()['lifecycle'];ids=seed_members(episodes,accepted['id'])
    paid=Mock(side_effect=AssertionError('Must not analyze automatically'))
    monkeypatch.setattr(store,'summarize_created',paid)
    request=create_data(accepted['id'])
    result=store.create(PROFILE,request);ticket=result['ticket']
    assert ticket['dialog_episode_id']==accepted['id']
    assert state(episodes)['state']=='accepted'
    assert state(episodes)['revision']==1
    detail=store.detail(PROFILE,ticket['id'])
    assert detail['scope']['message_count']==255
    assert detail['scope']['initial_limit'] is None
    assert detail['history_context']['episode_id']==accepted['id']
    assert store.detail(PROFILE,ticket['id'],card_history=True)['scope']['message_count']==255
    all_rows=list(detail['messages'])
    while detail['next_before']:
        detail=store.detail(PROFILE,ticket['id'],before=detail['next_before'])
        all_rows=detail['messages']+all_rows
    assert len(all_rows)==len(ids) and {row['id'] for row in all_rows}==set(ids)
    # Later members of the still-open cycle never expand this saved request.
    late=seed_members(episodes,accepted['id'],1)
    assert store.detail(PROFILE,ticket['id'])['scope']['message_count']==255
    assert store.detail(PROFILE,ticket['id'],card_history=True)['scope']['message_count']==255
    assert store.create(PROFILE,request)['ticket']['id']==ticket['id']
    command('close',1)
    assert store.create(PROFILE,request)['ticket']['id']==ticket['id']
    assert not paid.called


@pytest.mark.parametrize('wrong',['stale_revision','wrong_episode','wrong_operator','wrong_tenant','manual_ids','closed'])
def test_creation_revalidates_episode_owner_scope_and_cas(episodes,wrong):
    accepted=command()['lifecycle'];seed_members(episodes,accepted['id'],2)
    request=create_data(accepted['id']);profile=PROFILE
    if wrong=='stale_revision':request['expected_revision']=0
    if wrong=='wrong_episode':request['episode_id']=str(uuid.uuid4())
    if wrong=='wrong_operator':profile={**PROFILE,'telegram_id':33}
    if wrong=='wrong_tenant':profile={'tenant_id':B,'telegram_id':22}
    if wrong=='manual_ids':request['message_ids']=[str(uuid.uuid4())]
    if wrong=='closed':command('close',1)
    with pytest.raises(TenantLinearError):store.create(profile,request)
    assert episodes.execute('SELECT count(*) AS n FROM saas_support_tickets')[0]['n']==0
    episodes.commit()


def test_manual_cases_are_independent_within_and_across_cycles(episodes):
    first=command()['lifecycle'];seed_members(episodes,first['id'],2)
    request=create_data(first['id'])
    case=store.create(PROFILE,request)['ticket']
    another=store.create(PROFILE,create_data(first['id'],description='Separate issue',
                                             employee_request='Review the second issue'))['ticket']
    command('close',1);second=command('start',2)['lifecycle']
    third=store.create(PROFILE,create_data(second['id'],3))['ticket']
    assert len({case['id'],another['id'],third['id']})==3
    assert case['dialog_episode_id']==another['dialog_episode_id']==first['id']
    assert third['dialog_episode_id']==second['id']
    assert store.create(PROFILE,request)['ticket']['id']==case['id']
    assert another['description']=='Separate issue'
    assert another['employee_request']=='Review the second issue'
    assert another['priority']=='normal'
    assert len(store.list_dialog_cases(PROFILE,CA,'client',41)['tickets'])==3
    store.update(PROFILE,case['id'],{'status':'resolved'})
    assert {row['id'] for row in store.list_dialog_cases(PROFILE,CA,'client',41)['tickets']}=={another['id'],third['id']}
    assert state(episodes)['state']=='accepted'
    for changed in ({'employee_request':'Changed input'},{'description':'Different issue'}):
        with pytest.raises(TenantLinearError) as error:
            store.create(PROFILE,{**request,**changed})
        assert error.value.status==409


def test_binding_schema_upgrade_is_additive_and_reads_fail_closed(db,monkeypatch):
    import tenant_ai_agents_schema as schema
    from tenant_support_case_context import load_scope
    with db.cursor() as cur:
        made=store.create_in_transaction(cur,A,CA,'client','Old case','legacy-upgrade',actor=11,source='manual')
    db.commit()
    before=db.execute('SELECT id::text,history_scope,created_at FROM saas_support_tickets');db.commit()
    for name in ('dialog_episode_id','history_started_at','history_frozen_at'):
        db.execute('ALTER TABLE saas_support_tickets DROP COLUMN '+name)
    db.commit()
    with db.cursor() as cur:
        with pytest.raises(TenantLinearError) as blocked:load_scope(cur,A,made['id'])
        assert blocked.value.status==503
    db.commit()
    monkeypatch.setattr(schema,'_ensure_platform_schema',Mock(side_effect=AssertionError('Full bootstrap must not run')))
    schema.ensure_schema(db)
    after=db.execute('SELECT id::text,history_scope,created_at FROM saas_support_tickets')
    assert after==before
    assert db.execute('SELECT dialog_episode_id,history_started_at,history_frozen_at FROM saas_support_tickets')[0]=={
        'dialog_episode_id':None,'history_started_at':None,'history_frozen_at':None}
    db.commit()
    schema.ensure_schema(db)
    assert not schema._ensure_platform_schema.called


def test_legacy_material_addition_cannot_expand_frozen_lifecycle_snapshot(episodes):
    accepted=command()['lifecycle'];ids=seed_members(episodes,accepted['id'],2)
    ticket=store.create(PROFILE,create_data(accepted['id']))['ticket']['id']
    late=seed_members(episodes,accepted['id'],1)[0]
    # Even a persisted legacy addition event cannot redefine a new episode.
    episodes.execute('''INSERT INTO saas_support_ticket_messages(tenant_id,ticket_id,message_id,event_key)
      VALUES(%s::uuid,%s::uuid,%s::uuid,'support-material-picker:legacy')''',(A,ticket,late))
    episodes.commit()
    detail=store.detail(PROFILE,ticket)
    assert {row['id'] for row in detail['messages']}==set(ids)
    assert detail['scope']['message_count']==2


@pytest.mark.parametrize('participant_channel', [CA, CB], ids=['same-number', 'different-number'])
def test_joined_group_operator_can_create_visible_case_on_the_exact_source(episodes, monkeypatch, participant_channel):
    from tenant_dialog_group_work import enroll

    db = episodes
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    group = '120363000000700000@g.us'
    shared_episode = str(uuid.uuid4())
    db.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name) VALUES(%s,%s,'Other source')", (A, CB))
    for channel, lead in ((CA, 101), (CB, 102)):
        db.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,conversation_kind)
            VALUES(%s,%s,%s,%s,'group')""", (A, channel, group, lead))
        db.execute("""INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
            VALUES(%s,%s,%s,%s,'accepted',%s,4)""",
            (A, channel, group, shared_episode, 33 if channel == CB == participant_channel else 11))
    db.execute("""INSERT INTO saas_dialog_episodes(tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id,group_leader_channel_id)
        VALUES(%s,%s,%s,%s,101,11,11,%s)""", (A, shared_episode, CA, group, CA))
    settings = {'33': {'access_scopes': {'dialogs': {'view': 'self', 'update': 'self'},
                                       'support': {'view': 'self', 'create': 'self', 'update': 'self'}}}}
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s,'members',%s::jsonb)""", (A, json.dumps(settings)))
    # Both source grants are present, so the chosen source still needs its own
    # active participation. Source access alone cannot authorize the write.
    for channel in (CA, CB):
        db.execute("""INSERT INTO saas_dialog_source_members(tenant_id,source_id,employee_id,updated_by)
            VALUES(%s,%s,33,11)""", (A, channel))
    messages = {}
    for channel, lead in ((CA, 101), (CB, 102)):
        msg_id = str(uuid.uuid4())
        messages[channel] = msg_id
        db.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,created_at,happened_at)
            VALUES(%s,%s,%s,%s,%s,'incoming','Synthetic group message',clock_timestamp(),clock_timestamp())""",
            (msg_id, A, lead, msg_id, 'connect:'+channel))
        db.execute("""INSERT INTO saas_dialog_episode_messages(tenant_id,episode_id,message_id)
            VALUES(%s,%s,%s)""", (A, shared_episode, msg_id))
    db.commit()

    staff = {'tenant_id': A, 'telegram_id': 33}
    request = {**create_data(shared_episode, 4), 'conversation_id': group,
               'channel_id': participant_channel, 'lead_id': 101 if participant_channel == CA else 102}
    with pytest.raises(TenantLinearError):
        store.create(staff, request)

    with db.cursor() as cur:
        for actor, channel in ((11, CA), (33, participant_channel)):
            account = '994500000111' if channel == CA else '994500000112'
            enroll(cur, A, shared_episode, actor, channel, group, {
                'scope': {'account': account+'@s.whatsapp.net', 'generation': 'fixture'},
                'account_lid': '', 'gateway_id': str(uuid.uuid4()),
            })
    db.commit()

    wrong_channel = CB if participant_channel == CA else CA
    with pytest.raises(TenantLinearError):
        store.create(staff, {**request, 'channel_id': wrong_channel,
                             'lead_id': 102 if wrong_channel == CB else 101})
    with pytest.raises(TenantLinearError):
        store.create(staff, {**request, 'expected_revision': 3})
    assert not store.listing(staff)['tickets']

    result = store.create(staff, request)
    ticket = result['ticket']
    assert ticket['dialog_episode_id'] == shared_episode
    assert ticket['channel_id'] == participant_channel
    assert ticket['created_by'] == 33
    assert result['case_created_event']['id'] == 'support-case:'+ticket['id']
    assert [item['id'] for item in store.listing(staff)['tickets']] == [ticket['id']]
    sidebar_cases = store.list_dialog_cases(staff, participant_channel, group, request['lead_id'])['tickets']
    assert [item['id'] for item in sidebar_cases] == [ticket['id']]
    wrong_lead = 102 if wrong_channel == CB else 101
    assert store.list_dialog_cases(PROFILE, wrong_channel, group, wrong_lead)['tickets'] == []
    assert [msg['id'] for msg in store.detail(staff, ticket['id'], card_history=True)['messages']] == [messages[participant_channel]]
    assert store.create(staff, request)['ticket']['id'] == ticket['id']
    another=store.create(staff,{**request,'request_id':str(uuid.uuid4()),'description':'Separate group issue'})['ticket']
    assert another['id']!=ticket['id'] and another['dialog_episode_id']==shared_episode
    assert {row['id'] for row in store.list_dialog_cases(staff, participant_channel, group, request['lead_id'])['tickets']}=={
        ticket['id'], another['id']}
    assert store.list_dialog_cases(PROFILE, wrong_channel, group, wrong_lead)['tickets'] == []

    db.execute("""UPDATE saas_dialog_group_participants SET left_at=clock_timestamp()
        WHERE tenant_id=%s AND episode_id=%s AND actor_id=33""", (A, shared_episode))
    db.commit()
    with pytest.raises(TenantLinearError):
        store.create(staff, {**request, 'request_id': str(uuid.uuid4())})
    assert db.execute('SELECT count(*) AS n FROM saas_support_tickets')[0]['n'] == 2
    assert db.execute('SELECT operator_id FROM saas_dialog_episodes')[0]['operator_id'] == 11
