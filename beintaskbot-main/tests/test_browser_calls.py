"""Real disposable PostgreSQL/WASM; synthetic signaling and audio only."""
import hashlib
import json
import uuid
import pytest
from test_call_recordings import pilot,bundle,PEER,CONVERSATION,ROUTE
from test_tenant_support_inbox import database,db,PROFILE,A,B,CA,CB
from tenant_linear_policy import TenantLinearError
import tenant_browser_calls as calls
import tenant_call_recordings as recordings

BOOT=str(uuid.UUID(int=601));OTHER_BOOT=str(uuid.UUID(int=602));GATEWAY=str(uuid.UUID(int=603))
SDP='v=0\r\n'+'x'*100

@pytest.fixture
def gateway(pilot,monkeypatch):
    db,key,public,old,send=pilot
    cfg={**old,'actors':[11],'gateway_id':GATEWAY,'token_sha256':hashlib.sha256(b'a'*40).hexdigest(),
         'routes':{PEER:{'conversation_id':CONVERSATION,'lead_id':41,'dial_jid':CONVERSATION},
                   CONVERSATION:{'conversation_id':CONVERSATION,'lead_id':41,'dial_jid':CONVERSATION}}}
    monkeypatch.setenv('BEINTASKBOT_BROWSER_CALL_PILOT',json.dumps(cfg));monkeypatch.setattr(calls,'_connect',lambda:db)
    calls.sync(cfg,snapshot())
    return db,key,cfg

def snapshot(seq=1,active=None,ended=None,results=None,boot=BOOT):
    return {'boot_id':boot,'seq':seq,'connected':True,'active':active or [],'ended':ended or [],'results':results or []}

def provider(state='ringing',peer=PEER,direction='inbound',id='provider-test-1'):
    return {'provider_id':id,'peer_jid':peer,'direction':direction,'state':state}

def command(op='start',**fields):
    return {**ROUTE,'op':op,'request_id':str(uuid.uuid4()),'sdp_offer':SDP,'consent_confirmed':True,**fields}

def test_start_idempotency_busy_and_explicit_termination(gateway):
    db,key,cfg=gateway;cmd=command();one=calls.action(PROFILE,cmd);two=calls.action(PROFILE,cmd)
    assert one['id']==two['id']
    with pytest.raises(TenantLinearError):calls.action(PROFILE,command())
    outgoing=calls.sync(cfg,snapshot(2))['commands'][0]
    ack={'id':outgoing['id'],'ok':True,'provider_id':'outgoing-test','sdp_answer':SDP}
    calls.sync(cfg,snapshot(3,active=[provider('connected',CONVERSATION,'outbound','outgoing-test')],results=[ack]))
    assert 'sdp_answer' not in calls.status(PROFILE)['calls'][0]
    assert calls.status(PROFILE,cmd['request_id'])['calls'][0]['sdp_answer']==SDP
    calls.action(PROFILE,command('end',call_id=one['id']))
    # Absence from a snapshot is deliberately not evidence of closing.
    calls.sync(cfg,snapshot(4));assert calls.status(PROFILE)['calls'][0]['state']=='ending'
    with pytest.raises(TenantLinearError):calls.action(PROFILE,command())
    calls.sync(cfg,snapshot(5,ended=[provider('ended',CONVERSATION,'outbound','outgoing-test')]))
    assert calls.status(PROFILE)['calls'][0]['state']=='ended'
    assert calls.action(PROFILE,command())['id']!=one['id']


def test_outgoing_answer_stops_ringing_before_media_connects(gateway):
    _,_,cfg=gateway
    calls.action(PROFILE,command())
    outgoing=calls.sync(cfg,snapshot(2))['commands'][0]
    ack={'id':outgoing['id'],'ok':True,'provider_id':'outgoing-test','sdp_answer':SDP}
    ringing=provider('ringing',CONVERSATION,'outbound','outgoing-test')
    calls.sync(cfg,snapshot(3,active=[ringing],results=[ack]))
    assert calls.status(PROFILE)['calls'][0]['state']=='ringing'
    calls.sync(cfg,snapshot(4,active=[{**ringing,'remote_answered':True}]))
    assert calls.status(PROFILE)['calls'][0]['state']=='starting'
    calls.sync(cfg,snapshot(5,active=[{**ringing,'state':'connected'}]))
    assert calls.status(PROFILE)['calls'][0]['state']=='connected'


def test_legacy_pilot_still_enforces_twenty_call_daily_limit(gateway):
    db,key,cfg=gateway
    db.execute('''INSERT INTO saas_browser_calls
      (id,tenant_id,gateway_id,boot_id,channel_id,conversation_id,lead_id,peer_jid,direction,state)
      SELECT gen_random_uuid(),%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,41,%s,'outbound','ended'
      FROM generate_series(1,20)''',(A,GATEWAY,BOOT,CA,CONVERSATION,CONVERSATION));db.commit()
    with pytest.raises(TenantLinearError) as limited:calls.action(PROFILE,command())
    assert limited.value.status==429 and '20' in str(limited.value)
    assert db.execute('SELECT count(*) AS n FROM saas_browser_calls')[0]['n']==20
    assert not db.execute('SELECT id FROM saas_browser_call_commands');db.commit()

def test_incoming_claim_recording_exact_route_and_replay(gateway):
    db,key,cfg=gateway
    calls.sync(cfg,snapshot(2,active=[provider()]))
    incoming=calls.status(PROFILE)['calls'][0];accept=command('accept',call_id=incoming['id'])
    calls.action(PROFILE,accept)
    with pytest.raises(TenantLinearError):calls.action(PROFILE,command('accept',call_id=incoming['id']))
    work=calls.sync(cfg,snapshot(3,active=[provider()]))['commands'][0]
    calls.sync(cfg,snapshot(4,ended=[provider('ended')],results=[{'id':work['id'],'ok':True,'provider_id':'provider-test-1','sdp_answer':SDP}]))
    raw,wav=bundle(key,call_id='provider-test-1')
    saved=calls.save_recording(cfg,incoming['id'],raw)
    assert calls.save_recording(cfg,incoming['id'],raw)['id']==saved['id']
    assert recordings.load(PROFILE,saved['id'])==wav
    assert calls.status(PROFILE)['calls'][0]['recording_state']=='ready'
    with pytest.raises(TenantLinearError):calls.save_recording(cfg,incoming['id'],bundle(key,call_id='another-test')[0])
    row=db.execute('SELECT direction,message_type FROM saas_crm_messages WHERE message_type=\'call_recording\'');db.commit()
    assert row==[{'direction':'system','message_type':'call_recording'}]


def test_unanswered_incoming_call_creates_readable_missed_timeline_event_once(gateway,monkeypatch):
    db,key,cfg=gateway
    import tenant_platform
    import tenant_operator_dialogs as dialogs
    monkeypatch.setattr(dialogs,'_connect',lambda:db)
    monkeypatch.setattr(tenant_platform,'_connect',lambda:db)
    calls.sync(cfg,snapshot(2,active=[provider()]))
    incoming=calls.status(PROFILE)['calls'][0]
    calls.sync(cfg,snapshot(3,ended=[provider('ended')]))
    event=db.execute('''SELECT id,direction,channel,message_type FROM saas_crm_messages
      WHERE tenant_id=%s::uuid AND external_id=%s''',(A,'browser-call-missed:'+incoming['id']))
    assert event==[{'id':str(uuid.uuid5(uuid.NAMESPACE_URL,'beintaskbot:browser-call-missed:'+incoming['id'])),
      'direction':'system','channel':'connect:'+CA,'message_type':'call_missed'}]
    db.commit()
    listing=dialogs.listing(PROFILE,lifecycle='all',channel='connect:'+CA)
    dialog=next(row for row in listing['dialogs'] if row['lead_id']==41)
    assert dialog['unread_count']==listing['unread_count']==1
    page=dialogs.history(PROFILE,'connect',41,CA,CONVERSATION)
    assert page['read_through_message_id']==event[0]['id']
    dialogs.mark_read(PROFILE,dict(provider='connect',lead_id=41,channel_id=CA,
      conversation_id=CONVERSATION,message_id=page['read_through_message_id']))
    assert next(row for row in dialogs.listing(PROFILE,lifecycle='all',channel='connect:'+CA)['dialogs']
      if row['lead_id']==41)['unread_count']==0

    calls.sync(cfg,snapshot(4,ended=[provider('ended')]))
    assert db.execute("SELECT count(*) AS n FROM saas_crm_messages WHERE tenant_id=%s::uuid AND external_id=%s",
      (A,'browser-call-missed:'+incoming['id']))==[{'n':1}]
    db.commit()


def test_employee_claimed_and_rejected_incoming_call_is_not_missed(gateway):
    db,key,cfg=gateway
    calls.sync(cfg,snapshot(2,active=[provider()]))
    incoming=calls.status(PROFILE)['calls'][0]
    calls.action(PROFILE,command('reject',call_id=incoming['id']))
    calls.sync(cfg,snapshot(3,ended=[provider('ended')]))
    assert db.execute("SELECT id FROM saas_crm_messages WHERE message_type='call_missed'")==[]
    db.commit()

def test_tenant_source_member_consent_and_signature_boundaries(gateway):
    db,key,cfg=gateway
    for change in ({'channel_id':CB},{'lead_id':42},{'conversation_id':'another@s.whatsapp.net'},{'consent_confirmed':False}):
        with pytest.raises(TenantLinearError):calls.action(PROFILE,command(**change))
    with pytest.raises(TenantLinearError):calls.action({'tenant_id':B,'telegram_id':22},command())
    assert calls.status({'tenant_id':B,'telegram_id':22})=={'enabled':False}
    db.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid',(A,));db.commit()
    with pytest.raises(TenantLinearError):calls.action(PROFILE,command())
    with pytest.raises(TenantLinearError):calls.gateway_auth('Bearer '+'b'*40)
    assert calls.gateway_auth('Bearer '+'a'*40)['gateway_id']==GATEWAY


@pytest.mark.parametrize('direction',['inbound','outbound'])
def test_recording_history_direction_requires_exact_stored_binding(gateway,monkeypatch,direction):
    import tenant_operator_dialogs as dialogs
    db,key,cfg=gateway
    monkeypatch.setattr(dialogs,'_connect',lambda:db)
    if direction=='inbound':
        calls.sync(cfg,snapshot(2,active=[provider()]))
        call=calls.status(PROFILE)['calls'][0]
        calls.action(PROFILE,command('accept',call_id=call['id']))
    else:
        call=calls.action(PROFILE,command())
    work=calls.sync(cfg,snapshot(3))['commands'][0]
    peer=PEER if direction=='inbound' else CONVERSATION
    calls.sync(cfg,snapshot(4,ended=[provider('ended',peer,direction)],
        results=[{'id':work['id'],'ok':True,'provider_id':'provider-test-1','sdp_answer':SDP}]))
    calls.save_recording(cfg,call['id'],bundle(key,call_id='provider-test-1',peer_jid=peer)[0])
    page=dialogs.history(PROFILE,'connect',41,CA,CONVERSATION)
    message=next(m for m in page['messages'] if m['message_type']=='call_recording')
    assert message['call_recording']['direction']==direction
    assert message['direction']=='system' and '_call_recording_direction' not in message
    # Existing recordings need no data rewrite, and provider metadata cannot
    # supply a direction or redirect a recording to another physical route.
    row=db.execute("SELECT * FROM saas_crm_messages WHERE message_type='call_recording'")[0]
    db.commit();row.update(source_lead_id=41,source_conversation_id=CONVERSATION)
    assert dialogs._message({**row,'raw':{**row['raw'],'direction':direction}})['call_recording']['direction']=='unknown'
    for tenant,change in [(B,{}),(A,{'source_lead_id':42}),(A,{'channel':'connect:'+CB}),
            (A,{'source_conversation_id':'another@s.whatsapp.net'}),(A,{'external_id':'provider-spoof'})]:
        candidate={**row,**change,'_call_recording_direction':direction}
        with db.cursor() as cur:dialogs._attach_call_recording_directions(cur,tenant,[candidate])
        db.commit()
        assert dialogs._message(candidate)['call_recording']['direction']=='unknown'
    db.execute('UPDATE saas_browser_calls SET recording_id=NULL WHERE id=%s::uuid',(call['id'],));db.commit()
    with db.cursor() as cur:dialogs._attach_call_recording_directions(cur,A,[row])
    db.commit();assert dialogs._message(row)['call_recording']['direction']=='unknown'

def test_late_events_boot_restart_and_browser_loss_fail_closed(gateway):
    db,key,cfg=gateway;call=calls.action(PROFILE,command())
    work=calls.sync(cfg,snapshot(2))['commands'][0]
    calls.sync(cfg,snapshot(3,active=[provider('connected',CONVERSATION,'outbound')],results=[{'id':work['id'],'ok':True,'provider_id':'provider-test-1','sdp_answer':SDP}]))
    db.execute("UPDATE saas_browser_calls SET browser_seen=now()-interval '20 seconds'");db.commit()
    ending=calls.sync(cfg,snapshot(4))['commands'];assert ending[0]['op']=='end'
    with pytest.raises(TenantLinearError):calls.sync(cfg,snapshot(5,boot=OTHER_BOOT))
    with pytest.raises(TenantLinearError):calls.sync(cfg,snapshot(2))
    calls.sync(cfg,snapshot(5,ended=[provider('ended',CONVERSATION,'outbound')]))
    newer=calls.action(PROFILE,command());assert newer['id']!=call['id']
    calls.sync(cfg,snapshot(6,ended=[provider('ended',CONVERSATION,'outbound')]))
    assert next(c for c in calls.status(PROFILE)['calls'] if c['id']==newer['id'])['state']=='starting'

def test_changed_route_and_revocation_terminate_owned_call(gateway):
    db,key,cfg=gateway;calls.action(PROFILE,command())
    db.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid',(A,));db.commit()
    result=calls.sync(cfg,snapshot(2));assert result['commands'][0]['cancelled'] is True
    db.execute('UPDATE saas_tenant_members SET active=TRUE WHERE tenant_id=%s::uuid',(A,));db.commit()
    db.execute("UPDATE saas_connect_conversations SET conversation_id='changed' WHERE tenant_id=%s::uuid",(A,));db.commit()
    with pytest.raises(TenantLinearError):calls.action(PROFILE,command())

def test_retry_not_started_does_not_place_second_call(gateway):
    db,key,cfg=gateway;cmd=command();one=calls.action(PROFILE,cmd)
    work=calls.sync(cfg,snapshot(2))['commands'][0]
    calls.sync(cfg,snapshot(3,results=[{'id':work['id'],'ok':False,'not_started':True,'error_code':'busy'}]))
    assert calls.action(PROFILE,cmd)['id']==one['id']
    assert calls.status(PROFILE)['calls'][0]['state']=='failed'
    assert calls.action(PROFILE,command())['id']!=one['id']


def test_cancel_before_delayed_start_and_private_recovery(gateway):
    db,key,cfg=gateway;cmd=command()
    assert calls.action(PROFILE,{**cmd,'op':'end'})['state']=='not_started'
    with pytest.raises(TenantLinearError):calls.action(PROFILE,cmd)
    later=command();one=calls.action(PROFILE,later)
    assert not calls.status(PROFILE)['calls'][0].get('request_matches')
    assert calls.status(PROFILE,later['request_id'],False)['calls'][0]['request_matches']
    db.execute("UPDATE saas_browser_calls SET browser_seen=now()-interval '30 seconds'");db.commit()
    calls.status(PROFILE,later['request_id'],False)
    assert calls.sync(cfg,snapshot(2))['commands'][0]['cancelled']


def test_api_origin_identity_and_gateway_credential_separation(gateway):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from unittest.mock import Mock
    import tenant_browser_calls_api as api
    async def run():
        app=web.Application();logger=Mock()
        app.router.add_route('*','/browser',api.handler(lambda r:PROFILE,'https://test.local',logger))
        app.router.add_post('/gateway',api.handler(lambda r:None,'https://test.local',logger,'sync'))
        q='?expected_tenant_id='+A+'&expected_user_id=11'
        async with TestClient(TestServer(app)) as client:
            response=await client.post('/browser'+q,json=command(),headers={'Origin':'https://evil.invalid'});assert response.status==403
            response=await client.get('/browser'+q.replace('user_id=11','user_id=22'));assert response.status==409
            response=await client.post('/gateway',json=snapshot(2));assert response.status==403
            response=await client.post('/gateway',json=snapshot(2),headers={'Authorization':'Bearer '+'a'*40,'Origin':'https://test.local'});assert response.status==403
            response=await client.post('/gateway',json=snapshot(2),headers={'Authorization':'Bearer '+'a'*40});assert response.status==200
            response=await client.post('/browser'+q,json=command(),headers={'Origin':'https://test.local'});assert response.status==200
            assert response.headers['Cache-Control']=='no-store';logger.warning.assert_not_called()
    asyncio.run(run())


def test_api_database_diagnostic_is_allowlisted_and_contains_no_error_details(monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from unittest.mock import Mock
    import psycopg
    import tenant_browser_calls_api as api
    async def run():
        logger=Mock();app=web.Application()
        app.router.add_get('/browser',api.handler(lambda r:PROFILE,'https://test.local',logger))
        def failed(*args):raise psycopg.errors.DeadlockDetected('private SQL and identifiers')
        monkeypatch.setattr(calls,'status',failed)
        async with TestClient(TestServer(app)) as client:
            response=await client.get('/browser?expected_tenant_id='+A+'&expected_user_id=11')
            assert response.status==503
            assert 'private' not in await response.text()
        logger.warning.assert_called_once_with('browser_call_request_failed stage=%s code=%s','status','db_deadlock')
    asyncio.run(run())


def test_explicit_archived_owner_pilot_never_reopens_support_or_grants_employee_access(gateway,monkeypatch):
    from tenant_dialog_rollout import transition
    from tenant_dialog_lifecycle import migrate
    from test_tenant_operator_workspace import employee
    db,key,cfg=gateway
    with db.cursor() as cur:
        migrate(cur)
        transition(cur,A,mode='active',admission_enabled=True,expected_generation=0)
    db.commit()
    with pytest.raises(TenantLinearError,match='Сначала примите'):calls.action(PROFILE,command())
    cfg={**cfg,'owner_bound_test_route':True,'actors':[11,33]}
    monkeypatch.setenv('BEINTASKBOT_BROWSER_CALL_PILOT',json.dumps(cfg))
    person=employee(db,['dialogs'])
    with pytest.raises(TenantLinearError):calls.action(person,command())
    one=calls.action(PROFILE,command());assert one['state']=='starting'
    assert not db.execute('SELECT 1 FROM saas_dialog_workflows');db.commit()
    # Even the explicit archive binding cannot override another operator.
    db.execute("INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,revision) VALUES(%s::uuid,%s::uuid,%s,%s::uuid,'accepted',33,1)",(A,CA,CONVERSATION,str(uuid.uuid4())));db.commit()
    with pytest.raises(TenantLinearError):calls.action(PROFILE,command('end',call_id=one['id']))
    assert calls.status(PROFILE)['calls']==[]
    # Gateway independently stops media after the operator loses authorization.
    assert calls.sync(cfg,snapshot(2))['commands'][0]['cancelled']


def test_company_rollout_keeps_fresh_source_ownership_and_tenant_boundaries(gateway,monkeypatch):
    from tenant_dialog_rollout import transition
    from tenant_dialog_lifecycle import migrate
    from test_tenant_operator_workspace import employee
    from test_dialog_source_scopes import grants
    db,key,cfg=gateway
    person=employee(db,['dialogs'])
    assert calls.status(person)=={'enabled':False}
    cfg={**cfg,'all_company_members':True,'owner_bound_test_route':True}
    monkeypatch.setenv('BEINTASKBOT_BROWSER_CALL_PILOT',json.dumps(cfg))
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    with db.cursor() as cur:
        migrate(cur)
        transition(cur,A,mode='active',admission_enabled=True,expected_generation=0)
    db.commit()
    grants(db,33,'self','self')
    assert calls.offer(person,ROUTE)
    assert not calls.offer({'tenant_id':B,'telegram_id':33},ROUTE)
    with pytest.raises(TenantLinearError):calls.action(person,command())
    db.execute('INSERT INTO saas_dialog_source_members(tenant_id,source_id,employee_id,updated_by) VALUES(%s::uuid,%s::uuid,33,11)',(A,CA));db.commit()
    # Company availability never grants the owner's no-reopen exception to staff.
    with pytest.raises(TenantLinearError,match='Сначала примите'):calls.action(person,command())
    db.execute("INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,revision) VALUES(%s::uuid,%s::uuid,%s,%s::uuid,'accepted',33,1)",(A,CA,CONVERSATION,str(uuid.uuid4())));db.commit()
    call=calls.action(person,command());assert call['state']=='starting'
    assert calls.status(person)['calls'][0]['owned']
    # A fresh source revocation hides the call and cancels the queued provider action.
    db.execute('DELETE FROM saas_dialog_source_members WHERE tenant_id=%s::uuid AND employee_id=33',(A,));db.commit()
    assert calls.status(person)['calls']==[]
    assert calls.sync(cfg,snapshot(2))['commands'][0]['cancelled']
    db.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid AND telegram_id=33',(A,));db.commit()
    with pytest.raises(TenantLinearError):calls.status(person)


def test_terminal_command_scrubbing_repairs_only_dirty_rows_of_this_gateway(gateway):
    db, _, cfg = gateway
    other = str(uuid.UUID(int=604))
    fixtures = [
        ("empty-null", GATEWAY, "ended", {}, None),
        ("empty-no-sdp", GATEWAY, "failed", {}, {"ok": False}),
        ("dirty-null", GATEWAY, "ended", {"sdp_offer": SDP}, None),
        ("dirty-sdp", GATEWAY, "failed", {}, {"ok": True, "sdp_answer": SDP}),
        ("other-gateway", other, "ended", {"sdp_offer": SDP}, {"ok": True, "sdp_answer": SDP}),
        ("live", GATEWAY, "connected", {"sdp_offer": SDP}, {"ok": True, "sdp_answer": SDP}),
    ]
    for key, gateway_id, state, payload, result in fixtures:
        call_id = str(uuid.uuid4())
        # Repair also covers terminal rows inherited from an earlier engine boot.
        db.execute("""INSERT INTO saas_browser_calls
          (id,tenant_id,gateway_id,boot_id,channel_id,conversation_id,lead_id,peer_jid,direction,state,provider_id)
          VALUES (%s,%s,%s,%s,%s,%s,41,%s,'outbound',%s,%s)""",
          (call_id,A,gateway_id,OTHER_BOOT,CA,CONVERSATION,CONVERSATION,state,key))
        db.execute("""INSERT INTO saas_browser_call_commands(id,tenant_id,call_id,boot_id,op,payload,state,result)
          VALUES(%s,%s,%s,%s,'start',%s::jsonb,'done',%s::jsonb)""",
          (str(uuid.uuid4()),A,call_id,OTHER_BOOT,json.dumps(payload),None if result is None else json.dumps(result)))
    db.commit()

    def versions():
        value={r['provider_id']:r for r in db.execute("""SELECT c.provider_id,q.xmin::text AS version,q.payload,q.result
          FROM saas_browser_call_commands q JOIN saas_browser_calls c ON c.id=q.call_id""")}
        db.commit()
        return value

    before=versions()
    # A failed cleanup remains discoverable on the next successful poll.
    with db.cursor() as cur:
        calls._scrub_terminal_commands(cur,cfg)
    db.rollback()
    assert versions()==before
    calls.sync(cfg,snapshot(2))
    first=versions()
    assert {k for k in first if first[k]['version']!=before[k]['version']}=={"dirty-null","dirty-sdp"}
    assert first["dirty-null"]["payload"]=={} and first["dirty-null"]["result"] is None
    assert first["dirty-sdp"]["result"]=={"ok":True}
    calls.sync(cfg,snapshot(3))
    assert versions()==first


def test_recording_offer_cooldown_does_not_slow_command_replay(gateway):
    db, _, cfg=gateway
    started=calls.action(PROFILE,command())
    first=calls.sync(cfg,snapshot(2))['commands'][0]
    def dispatch_version():
        row=db.execute("SELECT xmin::text AS version FROM saas_browser_call_commands WHERE id=%s::uuid",(first['id'],))[0]
        db.commit()
        return row['version']
    version=dispatch_version()
    retry=calls.sync(cfg,snapshot(3))
    assert retry['commands']==[first] and retry['recordings']==[]
    assert dispatch_version()==version
    calls.sync(cfg,snapshot(4,results=[{'id':first['id'],'ok':True,'provider_id':'outgoing-test','sdp_answer':SDP}]))
    ended=provider('ended',CONVERSATION,'outbound','outgoing-test')
    expected=[{'call_id':started['id'],'provider_id':'outgoing-test','saved':False}]
    # A real transition offers uploads at once; replay does not scan history.
    assert calls.sync(cfg,snapshot(5,ended=[ended]))['recordings']==expected
    assert calls.sync(cfg,snapshot(6,ended=[ended]))['recordings']==[]
    db.execute("""UPDATE saas_browser_call_gateways SET recordings_offered_at=now()-interval '6 seconds'
       WHERE tenant_id=%s::uuid AND gateway_id=%s::uuid""",(A,GATEWAY));db.commit()
    assert calls.sync(cfg,snapshot(7))['recordings']==expected


def test_company_pause_blocks_new_calls_but_keeps_owned_call_controls(gateway):
    db, _, cfg = gateway
    assert calls.company_preference(PROFILE) == {'enabled': True}
    request = command()
    outgoing = calls.action(PROFILE, request)
    start = calls.sync(cfg, snapshot(2))['commands'][0]
    active = provider('connected', CONVERSATION, 'outbound', 'outgoing-test')
    calls.sync(cfg, snapshot(3, active=[active], results=[
        {'id': start['id'], 'ok': True, 'provider_id': active['provider_id'], 'sdp_answer': SDP}]))
    assert calls.company_preference(PROFILE, False) == {'enabled': False}
    assert calls.company_preference({'tenant_id': B, 'telegram_id': 22}) == {'enabled': True}
    status = calls.status(PROFILE, request['request_id'])
    assert status['admission_paused'] and status['sources'][0]['online']
    assert status['calls'][0]['id'] == outgoing['id'] and status['calls'][0]['request_matches']
    with pytest.raises(TenantLinearError, match='отключены владельцем'):
        calls.action(PROFILE, command())
    calls.action(PROFILE, {**request, 'op': 'end', 'call_id': outgoing['id']})
    assert calls.sync(cfg, snapshot(4))['commands'][0]['op'] == 'end'
    calls.sync(cfg, snapshot(5, ended=[{**active, 'state': 'ended'}]))
    assert calls.status(PROFILE)['calls'][0]['state'] == 'ended'
    calls.sync(cfg, snapshot(6, active=[provider()]))
    assert [row['state'] for row in calls.status(PROFILE)['calls']] == ['ended']
    assert db.execute("SELECT count(*) AS n FROM saas_browser_calls WHERE direction='inbound'")[0]['n'] == 0
    db.commit()
    assert calls.company_preference(PROFILE, True) == {'enabled': True}
    assert calls.action(PROFILE, command())['id'] != outgoing['id']


def test_company_pause_blocks_preexisting_incoming_and_cannot_be_changed_by_employee(gateway):
    db, _, cfg = gateway
    calls.sync(cfg, snapshot(2, active=[provider()]))
    incoming = calls.status(PROFILE)['calls'][0]
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s::uuid,31,'admin','User')", (A,))
    db.commit()
    with pytest.raises(TenantLinearError) as denied:
        calls.company_preference({'tenant_id': A, 'telegram_id': 31, 'role': 'owner'}, False)
    assert denied.value.status == 403
    assert calls.company_preference(PROFILE, False) == {'enabled': False}
    assert calls.status(PROFILE)['calls'] == []
    with pytest.raises(TenantLinearError, match='отключены владельцем'):
        calls.action(PROFILE, command('accept', call_id=incoming['id']))
    assert not db.execute("SELECT id FROM saas_browser_call_commands WHERE op='accept'")
    db.commit()



def test_company_work_hours_gate_calls_and_preserve_existing_controls(gateway, monkeypatch):
    from datetime import datetime, timezone
    import tenant_company_work_hours as hours
    db, _, cfg=gateway
    monkeypatch.setattr(hours, '_connect', lambda: db)
    now=datetime(2026, 12, 14, 5, 59, tzinfo=timezone.utc)  # Monday 09:59 in Baku
    monkeypatch.setattr(calls, 'company_open_now', lambda cur, tenant: hours.open_now(cur,tenant,now=now))
    other={'tenant_id':B,'telegram_id':22}
    assert hours.company_settings(PROFILE) is None
    schedule={'timezone':'Asia/Baku','days':[{'start':'10:00','end':'18:00'},None,None,None,None,None,None]}
    assert hours.company_settings(PROFILE,writing=True,value=schedule)==schedule
    assert hours.company_settings(other) is None
    with pytest.raises(TenantLinearError,match='рабочие часы'):
        calls.action(PROFILE,command())
    outside=provider()
    response=calls.sync(cfg,snapshot(2,active=[outside]))
    assert response['reject_incoming']==[outside['provider_id']]
    status=calls.status(PROFILE)
    assert status['admission_paused'] and status['sources'][0]['outside_work_hours'] and not status['calls']
    assert db.execute("SELECT count(*) AS n FROM saas_browser_calls")[0]['n']==0
    assert db.execute("SELECT count(*) AS n FROM saas_browser_call_commands")[0]['n']==0
    db.commit()
    now=now.replace(hour=6,minute=0)
    request=command(); outgoing=calls.action(PROFILE,request)
    start=calls.sync(cfg,snapshot(3))['commands'][0]
    active=provider('connected',CONVERSATION,'outbound','provider-open')
    calls.sync(cfg,snapshot(4,active=[active],results=[
        {'id':start['id'],'ok':True,'provider_id':active['provider_id'],'sdp_answer':SDP}]))
    now=now.replace(hour=14)
    status=calls.status(PROFILE,request['request_id'])
    assert status['admission_paused'] and status['calls'][0]['state']=='connected'
    assert 'reject_incoming' not in calls.sync(cfg,snapshot(5,active=[active]))
    calls.action(PROFILE,{**request,'op':'end','call_id':outgoing['id']})
    assert calls.sync(cfg,snapshot(6))['commands'][0]['op']=='end'
    assert calls.sync(cfg,snapshot(7,ended=[{**active,'state':'ended'}]))['recordings'][0]['call_id']==outgoing['id']
    assert hours.company_settings(PROFILE,writing=True,value=None) is None
    assert not calls.status(PROFILE)['admission_paused']


def test_company_closing_blocks_queued_start_and_unadmitted_incoming(gateway,monkeypatch):
    db,_,cfg=gateway
    open_now=True
    monkeypatch.setattr(calls,'company_open_now',lambda *_:open_now)
    outgoing=calls.action(PROFILE,command())
    open_now=False
    assert calls.sync(cfg,snapshot(2))['commands']==[]
    assert calls.status(PROFILE)['calls'][0]['id']==outgoing['id']
    assert calls.status(PROFILE)['calls'][0]['state']=='failed'
    open_now=True
    offer=provider(id='pending-provider')
    calls.sync(cfg,snapshot(3,active=[offer]))
    incoming=next(c for c in calls.status(PROFILE)['calls'] if c['state']=='incoming')
    open_now=False
    with pytest.raises(TenantLinearError,match='рабочие часы'):
        calls.action(PROFILE,command('accept',call_id=incoming['id']))
    assert calls.sync(cfg,snapshot(4,active=[offer]))['reject_incoming']==[offer['provider_id']]
    assert all(c['state']!='incoming' for c in calls.status(PROFILE)['calls'])
    open_now=True
    accept=command('accept',call_id=incoming['id'])
    calls.action(PROFILE,accept)
    open_now=False
    assert calls.sync(cfg,snapshot(5,active=[offer]))['commands']==[]
    assert calls.status(PROFILE,accept['request_id'])['calls'][0]['error_code']=='outside_work_hours'
    assert calls.sync(cfg,snapshot(6,active=[offer]))['commands'][0]['op']=='reject'


def test_owner_work_hours_are_company_scoped_and_allow_overnight(gateway,monkeypatch):
    from datetime import datetime, timezone
    import tenant_company_work_hours as hours
    db,_,_=gateway
    monkeypatch.setattr(hours,'_connect',lambda:db)
    saturday={'timezone':'Asia/Baku','days':[None,None,None,None,None,{'start':'22:00','end':'04:00'},None]}
    assert hours.company_settings(PROFILE,writing=True,value=saturday)==saturday
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s::uuid,31,'admin','User')",(A,))
    db.commit()
    with pytest.raises(TenantLinearError) as denied:
        hours.company_settings({'tenant_id':A,'telegram_id':31,'role':'owner'},writing=True,value=None)
    assert denied.value.status==403
    with pytest.raises(TenantLinearError):
        hours.company_settings(PROFILE,writing=True,value={**saturday,'timezone':'Invalid/Zone'})
    with db.cursor() as cur:
        monday=datetime(2026,12,14,1,tzinfo=timezone.utc)
        assert not hours.open_now(cur,A,now=monday)
        assert hours.open_now(cur,B,now=monday)
        assert hours.open_now(cur,A,now=datetime(2026,12,12,23,59,tzinfo=timezone.utc))
        assert not hours.open_now(cur,A,now=datetime(2026,12,13,0,0,tzinfo=timezone.utc))


def test_explicit_retained_managed_spool_can_recover_after_weekend_without_cross_scope(gateway,monkeypatch):
    from datetime import datetime,timedelta,timezone
    import tenant_call_audio_storage
    db,key,cfg=gateway
    expected=str(uuid.uuid4())
    outsider=str(uuid.uuid4())
    synthetic_binding=[]
    # This fixture checks the full signed import and persistence. Compression
    # is stubbed; the separate encoder suite exercises actual FFmpeg.
    monkeypatch.setattr(tenant_call_audio_storage,'compress',lambda wav:b'OggS'+wav)
    def exact_authority(cur,profile,row,config,write=False):
        assert write and profile=={'tenant_id':A,'telegram_id':11} and config['gateway_id']==GATEWAY
        assert (str(row['channel_id']),row['conversation_id'],row['lead_id'])==(CA,CONVERSATION,41)
        synthetic_binding.append(str(row['id']))
        return 11,None
    monkeypatch.setattr(calls,'authorize',exact_authority)
    db.execute('INSERT INTO saas_company_work_hours(tenant_id,schedule) VALUES(%s::uuid,NULL)',(A,))
    for call_id,tenant,gateway_id,provider_id,age in (
        (expected,A,GATEWAY,'deferred-weekend',3),
        (str(uuid.uuid4()),A,GATEWAY,'unlisted-weekend',3),
        (str(uuid.uuid4()),A,GATEWAY,'expired-weekend',31),
        (outsider,B,str(uuid.uuid4()),'other-tenant',3),
    ):
        db.execute('''INSERT INTO saas_browser_calls
          (id,tenant_id,gateway_id,boot_id,channel_id,conversation_id,lead_id,peer_jid,
           actor_id,provider_id,direction,state,consent,created_at)
           VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,41,%s,
            11,%s,'outbound','ended',TRUE,now()-(%s * interval '1 day'))''',
          (call_id,tenant,gateway_id,BOOT,CA if tenant==A else CB,CONVERSATION,CONVERSATION,provider_id,age))
    db.execute('UPDATE saas_browser_call_gateways SET recordings_offered_at=NULL')
    db.commit()
    managed={**cfg,'managed':True}
    started=datetime.now(timezone.utc)-timedelta(days=3)
    manifest={'call_id':'deferred-weekend','peer_jid':CONVERSATION,'started_at':started.isoformat(),
      'ended_at':(started+timedelta(seconds=1)).isoformat(),'expires_at':(started+timedelta(days=30)).isoformat()}
    raw,wav=bundle(key,**manifest)
    with pytest.raises(TenantLinearError):calls.save_recording(managed,expected,raw)
    request={**snapshot(2),'retained_recordings':['deferred-weekend','expired-weekend','other-tenant']}
    assert not calls.sync(managed,request)['recordings'] # disabled hours never grant a grace receipt
    with pytest.raises(TenantLinearError):calls.save_recording(managed,expected,raw)
    db.execute('UPDATE saas_company_work_hours SET schedule=%s::jsonb WHERE tenant_id=%s::uuid',
      (json.dumps({'timezone':'UTC','days':[{'start':'08:00','end':'18:00'}]*5+[None,None]}),A))
    db.execute("UPDATE saas_browser_call_gateways SET recordings_offered_at=NULL")
    db.commit()
    request['seq']=3
    assert calls.sync(managed,request)['recordings']==[
        {'call_id':expected,'provider_id':'deferred-weekend','saved':False}
    ]
    with pytest.raises(TenantLinearError):calls.sync(cfg,{**request,'seq':4})
    with pytest.raises(TenantLinearError):calls.save_recording(cfg,expected,raw)
    with pytest.raises(TenantLinearError):calls.save_recording(managed,outsider,raw)
    bad_peer=bundle(key,**{**manifest,'peer_jid':PEER})[0]
    with pytest.raises(TenantLinearError):calls.save_recording(managed,expected,bad_peer)
    bad_time=started-timedelta(minutes=10)
    bad_timestamp=bundle(key,**{**manifest,'started_at':bad_time.isoformat(),
        'ended_at':(bad_time+timedelta(seconds=1)).isoformat(),'expires_at':(bad_time+timedelta(days=30)).isoformat()})[0]
    with pytest.raises(TenantLinearError):calls.save_recording(managed,expected,bad_timestamp)
    first=calls.save_recording(managed,expected,raw)
    again=calls.save_recording(managed,expected,raw)
    assert first['duplicate'] is False and again=={'id':first['id'],'duplicate':True}
    assert synthetic_binding==[expected,expected]
    assert db.execute("SELECT count(*) AS n FROM saas_test_call_recordings")[0]['n']==1
    db.execute("UPDATE saas_browser_calls SET recording_deferred_until=now()-interval '1 minute' WHERE id=%s::uuid",(expected,))
    db.execute("UPDATE saas_browser_call_gateways SET recordings_offered_at=NULL")
    db.commit()
    assert not calls.sync(managed,{**request,'seq':4})['recordings']
    with pytest.raises(TenantLinearError):calls.save_recording(managed,expected,raw)
