"""Disposable PGlite support C/R/U matrix. No provider or external DB calls."""
import json
import asyncio
import uuid
import pytest
from test_tenant_support_inbox import db, database, A, B, CA, CB, PROFILE
import tenant_support_inbox_store as store
import tenant_support_inbox_summary as summary
import tenant_internal_consultations as consultations
from tenant_linear_policy import TenantLinearError


@pytest.fixture
def seeded(db,monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    monkeypatch.setattr(store,'summarize_created',lambda *_:None)
    monkeypatch.setattr(consultations,'_connect',lambda:db)
    monkeypatch.setattr(summary,'generate',lambda *a,**k:pytest.fail('provider forbidden'))
    dept=str(uuid.uuid4());other=str(uuid.uuid4())
    for key in (dept,other):
        db.execute('INSERT INTO saas_tenant_departments(tenant_id,id,name) VALUES(%s,%s,%s)',(A,key,key))
    for actor,d in ((31,dept),(32,dept),(33,other)):
        db.execute('''INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,department_id,permissions)
          VALUES(%s,%s,'admin',%s,'["support","dialogs"]')''',(A,actor,d))
    keys=[]
    for n,responsible in enumerate((31,32,33,None)):
        conversation='case-'+str(n);lead=100+n
        db.execute('''INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name)
          VALUES(%s,%s,%s,%s,%s)''',(A,CA,conversation,lead,"Customer "+conversation))
        with db.cursor() as cur:
            receipt=store.create_in_transaction(cur,A,CA,conversation,'private reason','fixture-'+str(n))
        db.execute('UPDATE saas_support_tickets SET access_responsible_id=%s WHERE tenant_id=%s AND id=%s',(responsible,A,receipt['id']))
        keys.append(receipt['id'])
    db.commit()
    return keys,dept,other


def configure(db,**scopes):
    db.execute('''INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s,'members',%s::jsonb)
      ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value''',
      (A,json.dumps({'31':{'ai_agents_manage':True,'access_scopes':{'support':scopes}}})))
    db.commit()
    return {'tenant_id':A,'telegram_id':31,'role':'owner'} # stale/forged role ignored


def test_dialog_case_list_is_active_and_requires_both_view_permissions(db, seeded):
    tickets, _, _ = seeded
    def view(profile, conversation='case-0', lead=100):
        return store.list_dialog_cases(profile,CA,conversation,lead)['tickets']
    assert [row['id'] for row in view(PROFILE)] == [tickets[0]]
    assert [row['id'] for row in view(PROFILE,'case-1',101)] == [tickets[1]]
    reader=configure(db, view='self')
    assert [row['id'] for row in view(reader)] == [tickets[0]]
    assert view(reader,'case-1',101) == []
    with pytest.raises(TenantLinearError):
        view(configure(db,view='none'))
    with pytest.raises(TenantLinearError):
        view(PROFILE,'case-1',100)
    with pytest.raises(TenantLinearError):
        view({'tenant_id':B,'telegram_id':22})
    reader=configure(db,view='all')
    db.execute("""UPDATE saas_tenant_workflow_policies
        SET value=jsonb_set(value,'{31,access_scopes,dialogs}','{"view":"none"}'::jsonb)
        WHERE tenant_id=%s AND policy_key='members'""",(A,))
    db.commit()
    with pytest.raises(TenantLinearError):
        view(reader)
    store.update(PROFILE,tickets[0],{'status':'resolved'})
    assert view(PROFILE) == []


def test_owner_can_remove_ticket_without_removing_chat_or_other_tenants(db, seeded):
    from tenant_public_case import _schema

    tickets, _, _ = seeded
    case = tickets[0]
    assert store.detail(PROFILE, case)['capabilities']['delete'] is True
    reader = configure(db, view='all', update='all')
    assert not store.detail(reader, case)['capabilities'].get('delete')
    with pytest.raises(TenantLinearError) as error:
        store.delete(reader, case)
    assert error.value.status == 403
    with pytest.raises(TenantLinearError) as error:
        store.delete({'tenant_id':B, 'telegram_id':22}, case)
    assert error.value.status == 404

    _schema(db)
    db.execute("""INSERT INTO saas_connect_conversations
        (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name)
        VALUES(%s,%s,'synthetic@g.us',199,'Test group')""",(A,CA))
    message_id = str(uuid.uuid4())
    db.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
        VALUES(%s,%s,100,'delete-test-inbound',%s,'incoming','Original conversation')""",
        (message_id,A,'connect:'+CA))
    db.execute("""INSERT INTO saas_public_case_shares
        (id,tenant_id,ticket_id,channel_id,conversation_id,group_channel_id,group_conversation_id,
         token_hash,selected_message_ids,selected_media_ids,public_messages,expires_at)
        VALUES(%s,%s,%s,%s,'case-0',%s,'synthetic@g.us','synthetic-token','[]','[]','[]',now()+interval '1 day')""",
        (str(uuid.uuid4()),A,case,CA,CA))
    db.commit()

    assert store.delete(PROFILE, case) == {'id':case,'deleted':True}
    assert store.delete(PROFILE, case) == {'id':case,'deleted':True}
    assert case not in {item['id'] for item in store.listing(PROFILE, status='all')['tickets']}
    with pytest.raises(TenantLinearError) as error:
        store.detail(PROFILE, case)
    assert error.value.status == 404
    with pytest.raises(TenantLinearError):
        store.update(PROFILE, case, {'status':'new'})
    assert db.execute('SELECT body FROM saas_crm_messages WHERE id=%s', (message_id,)) == [
        {'body':'Original conversation'}]
    assert db.execute('SELECT revoked_at IS NOT NULL AS revoked FROM saas_public_case_shares WHERE ticket_id=%s',
                      (case,)) == [{'revoked':True}]
    assert len(db.execute("SELECT id FROM saas_tenant_audit_events WHERE action='support_delete' AND entity_id=%s",
                          (case,))) == 1
    with db.cursor() as cur:
        new = store.create_in_transaction(cur,A,CA,'case-0','New issue','after-removal',actor=11,source='manual')
    assert new['id'] != case


def test_inline_reply_uses_ticket_route_and_existing_send_receipt(db, seeded, monkeypatch):
    from cryptography.fernet import Fernet
    from unittest.mock import Mock
    import tenant_chat_send_service as service
    import tenant_chat_send_store as sender
    import tenant_connect_transport as transport
    import tenant_platform
    from tenant_support_reply import context

    for module in (sender, transport, tenant_platform):
        monkeypatch.setattr(module, '_connect', lambda: db)
    cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr(transport, '_fernet', lambda: cipher)
    db.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets)
        VALUES(%s,'connect','connected',%s)""", (A, cipher.encrypt(b'{"api_key":"synthetic"}')))
    db.commit()
    send = Mock(return_value='synthetic-reply')
    monkeypatch.setattr(service, 'send_connect', send)
    tickets, _, _ = seeded
    case = tickets[0]
    payload = {'lead_id': 100, 'text': 'Synthetic support reply',
               'support_ticket_id': case, 'request_id': str(uuid.uuid4())}

    def run(data, profile=PROFILE):
        return asyncio.run(service.run(profile, data, None, None, Mock()))

    assert context(PROFILE, case)['can_send'] is True
    with pytest.raises(TenantLinearError) as error:
        run({**payload, 'lead_id': 101})
    assert error.value.status == 409
    with pytest.raises(TenantLinearError) as error:
        context({'tenant_id': B, 'telegram_id': 22}, case)
    assert error.value.status == 404
    send.assert_not_called()

    assert run(payload)['state'] == 'accepted'
    assert run(payload)['message_id'] == 'synthetic-reply'
    send.assert_called_once()
    assert send.call_args.args[0]['channel_id'] == CA
    assert send.call_args.args[0]['conversation_id'] == 'case-0'
    projected = context(PROFILE, case)['messages']
    assert [(m['body'], m['direction'], m['author_name']) for m in projected] == [
        ('Synthetic support reply', 'outgoing', 'Owner')]
    assert context(PROFILE, tickets[1])['messages'] == []
    assert all(m['external_id'] != 'connect:synthetic-reply' for m in store.detail(PROFILE, case)['messages'])

    reader = configure(db, view='self')
    db.execute("UPDATE saas_tenant_workflow_policies SET value=jsonb_set(value,'{31,access_scopes,dialogs}',%s::jsonb) WHERE tenant_id=%s AND policy_key='members'",
               (json.dumps({'view': 'all', 'update': 'none'}), A))
    db.commit()
    assert context(reader, case)['can_send'] is False
    assert len(context(reader, case)['messages']) == 1
    with pytest.raises(TenantLinearError):
        run({**payload, 'request_id': str(uuid.uuid4())}, reader)
    db.execute("UPDATE saas_tenant_workflow_policies SET value=jsonb_set(value,'{31,access_scopes,dialogs,view}','\"none\"'::jsonb) WHERE tenant_id=%s AND policy_key='members'", (A,))
    db.commit()
    assert context(reader, case)['messages'] == []
    send.assert_called_once()


@pytest.mark.parametrize('scope,expected',[('self',1),('department',2),('all',4),('none',0)])
def test_list_count_search_detail(db,seeded,scope,expected):
    keys,_,_=seeded;profile=configure(db,view=scope)
    if scope=='none':
        with pytest.raises(TenantLinearError):store.listing(profile)
        with pytest.raises(TenantLinearError):store.detail(profile,keys[0])
        return
    listing=store.listing(profile)
    assert len(listing['tickets'])==expected
    assert listing['unresolved_count']==expected
    assert 'unassigned_count' not in listing
    assert len(listing['channels'])==1
    for n,key in enumerate(keys):
        allowed=n<expected
        assert len(store.listing(profile,search='case-'+str(n))['tickets'])==int(allowed)
        if allowed: assert store.detail(profile,key)['ticket']['id']==key
        else:
            with pytest.raises(TenantLinearError):store.detail(profile,key)
    assert not store.listing(profile,channel_id=str(uuid.uuid4()))['tickets']


def test_owner_unassigned_count_is_global_within_active_tenant(db,seeded):
    # Add enough rows that the cases cannot all be on one page. None of these
    # fixtures sends a message, starts AI, or uses a live provider.
    for tenant, channel, count in ((A, CA, 53), (B, CB, 8)):
        db.execute('''INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source,title,status,manual_input_hash)
            SELECT %s::uuid,gen_random_uuid(),%s::uuid,'client','manual','Numbered case','waiting',md5('fixture-'||n)
            FROM generate_series(1,%s::int) n''',(tenant,channel,count))
    db.commit()
    first=store.listing(PROFILE)
    assert len(first['tickets'])==50 and first['next_offset']==50
    assert first['unresolved_count']==57 and first['unassigned_count']==57
    assert store.listing(PROFILE,offset=50)['unassigned_count']==57
    empty=store.listing(PROFILE,search='no result',status='resolved',assignee='me')
    assert empty['tickets']==[] and empty['unassigned_count']==57
    assert store.listing({'tenant_id':B,'telegram_id':22})['unassigned_count']==8
    assigned,resolved,deleted,_=seeded[0]
    db.execute("UPDATE saas_support_tickets SET assigned_to=31 WHERE tenant_id=%s AND id=%s",(A,assigned))
    db.execute("UPDATE saas_support_tickets SET status='resolved' WHERE tenant_id=%s AND id=%s",(A,resolved))
    db.execute("UPDATE saas_support_tickets SET deleted_at=now() WHERE tenant_id=%s AND id=%s",(A,deleted))
    db.commit()
    assert store.listing(PROFILE)['unassigned_count']==54
    db.execute("UPDATE saas_support_tickets SET assigned_to=NULL WHERE tenant_id=%s AND id=%s",(A,assigned))
    db.commit()
    assert store.listing(PROFILE)['unassigned_count']==55
    viewer=configure(db,view='all')
    assert 'unassigned_count' not in store.listing(viewer)


def test_independent_update_and_summary_guard(db,seeded):
    keys,_,_=seeded;profile=configure(db,view='none',update='self')
    result=store.update(profile,keys[0],{'description':'changed without read'})
    assert result=={'ticket':{'id':keys[0]},'readable':False}
    with pytest.raises(TenantLinearError):store.update(profile,keys[1],{'description':'forbidden'})
    with pytest.raises(TenantLinearError):summary.reserve(A,keys[1],profile)
    with pytest.raises(TenantLinearError):consultations.listing(profile,keys[0])
    configure(db,view='all',update='none')
    assert store.detail(profile,keys[1])['ticket']['id']==keys[1]
    with pytest.raises(TenantLinearError):store.update(profile,keys[0],{'status':'resolved'})
    with pytest.raises(TenantLinearError):summary.reserve(A,keys[0],profile)


def test_create_only_and_upsert_cannot_update_foreign_case(db,seeded):
    keys,_,_=seeded;profile=configure(db,view='none',create='self',update='none')
    request={'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Synthetic case description','lead_id':41}
    result=store.create(profile,request)
    assert store.create(profile,request)==result
    assert result == {'readable':False,'create_receipt':{'tenant_id':A,'actor_id':31,'request_id':request['request_id']}}
    stored=db.execute('''SELECT t.access_responsible_id FROM saas_support_tickets t JOIN saas_support_events e
      ON (e.tenant_id,e.ticket_id)=(t.tenant_id,t.id) WHERE t.tenant_id=%s AND e.event_key=%s''',(A,'manual:'+request['request_id']))[0]
    assert stored['access_responsible_id']==31
    db.commit()
    assert store.create(profile,{**request,'request_id':str(uuid.uuid4()),'lead_id':101})['readable'] is False
    assert store.detail(PROFILE,keys[1])['ticket']['description']!='Synthetic case description'
    with pytest.raises(TenantLinearError):
        with db.cursor() as cur:
            store.create_in_transaction(cur,A,CA,'case-1','forbidden handoff','new-handoff',actor=31)
    db.rollback()


def test_department_live_changes_and_tenant_fence(db,seeded):
    keys,dept,other=seeded;profile=configure(db,view='department',update='department')
    assert len(store.listing(profile)['tickets'])==2
    db.execute('UPDATE saas_tenant_members SET department_id=%s WHERE tenant_id=%s AND telegram_id=32',(other,A));db.commit()
    with pytest.raises(TenantLinearError):store.detail(profile,keys[1])
    with pytest.raises(TenantLinearError):store.update(profile,keys[1],{'description':'denied'})
    with pytest.raises(TenantLinearError):store.detail({'tenant_id':B,'telegram_id':31},keys[0])


def test_gate_off_sparse_and_ai_inheritance(db,seeded,monkeypatch):
    keys,_,_=seeded;profile=configure(db,view='none',update='none')
    with pytest.raises(TenantLinearError):store.listing(profile)
    monkeypatch.delenv('TENANT_SCOPED_ACCESS_ENABLED')
    assert len(store.listing(profile)['tickets'])==4
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    configure(db,update='none')
    assert len(store.listing(profile)['tickets'])==4
    with pytest.raises(TenantLinearError):store.update(profile,keys[0],{'description':'denied'})


def test_notifications_filter_scoped_tickets_and_counts(db,seeded,monkeypatch):
    import tenant_notification_center as center
    from test_tenant_notification_center import notice
    monkeypatch.setattr(center,'_connect',lambda:db)
    keys,_,_=seeded;profile=configure(db,view='self')
    own=notice(db,actor=31,event='support:own',target='/app?view=support&support_ticket_id='+keys[0])
    other=notice(db,actor=31,event='support:other',target='/app?view=support&support_ticket_id='+keys[1])
    result=center.listing(profile)
    assert result['unread_count']==1
    assert [r['id'] for r in result['notifications']]==[own]
    with pytest.raises(TenantLinearError):center.mark_read(profile,other)
    configure(db,view='none')
    assert center.listing(profile)['unread_count']==0


def test_dialog_projection_does_not_leak_ticket_fields(db,seeded):
    from tenant_operator_access import access
    from tenant_operator_dialogs import projection
    keys,_,_=seeded;profile=configure(db,view='self')
    db.execute('UPDATE saas_support_tickets SET assigned_to=32 WHERE tenant_id=%s',(A,));db.commit()
    with db.cursor() as cur:
        _,_,policy=access(cur,profile,'dialogs')
        sql,args=projection(cur,policy)
        cur.execute(sql+"SELECT conversation_id,assigned_to FROM visible WHERE provider='connect' AND conversation_id LIKE 'case-%%' ORDER BY conversation_id",(A,A,*args,False))
        rows=cur.fetchall()
    assert [r['assigned_to'] for r in rows]==[32,None,None,None]


def test_aggregate_diagnostics_fail_closed_with_narrow_support(db,seeded):
    from tenant_ai_management_access import require_unrestricted_dialog_read
    from tenant_night_report_access import authorize
    _,_,_=seeded;profile=configure(db,view='self')
    with db.cursor() as cur:
        with pytest.raises(TenantLinearError,match='unrestricted_support'):
            require_unrestricted_dialog_read(cur,profile)
        with pytest.raises(TenantLinearError,match='unrestricted_support'):
            authorize(cur,profile)


def test_complete_and_current_member_revocation(db,seeded):
    keys,_,_=seeded;profile=configure(db,view='none',update='self',create='none')
    payload={'request_id':str(uuid.uuid4()),'lead_id':100,'channel_id':CA,
             'conversation_id':'case-0','outcome':'resolved_confirmed'}
    assert store.complete(profile,payload)['readable'] is False
    assert store.complete(profile,payload)['ticket']['id']==keys[0]
    with pytest.raises(TenantLinearError):
        store.complete(profile,{**payload,'request_id':str(uuid.uuid4()),'description':'Synthetic case description','lead_id':101,'conversation_id':'case-1'})
    db.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s AND telegram_id=31',(A,));db.commit()
    with pytest.raises(TenantLinearError):store.update(profile,keys[0],{'description':'stale actor'})


def test_no_create_without_department_and_no_delete_catalog(db,seeded):
    from tenant_scoped_access import SCOPE_ACTION_CATALOG
    profile=configure(db,view='all',create='department')
    db.execute('UPDATE saas_tenant_members SET department_id=NULL WHERE tenant_id=%s AND telegram_id=31',(A,));db.commit()
    with pytest.raises(TenantLinearError):store.create(profile,{'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Synthetic case description','lead_id':41})
    assert SCOPE_ACTION_CATALOG['support']==('view','create','update')


def test_read_only_listing_does_not_enumerate_assignee_options(db,seeded):
    profile=configure(db,view='self',update='none')
    assert store.listing(profile)['members']==[]
    configure(db,view='self',update='self')
    assert store.listing(profile)['members']
    # No visible update target, even though the action itself exists.
    assert store.listing(profile,search='absent-case')['members']==[]


def test_consultation_replay_requires_exact_actor_case_and_input(db,seeded):
    keys,_,_=seeded;profile=configure(db,view='none',update='self')
    request={'case_id':keys[1],'request_key':'private-key','recipient_id':32,'reason':'private','evidence':{'local':'evidence'}}
    first=consultations.create(PROFILE,request)
    assert consultations.create(PROFILE,request)['id']==first['id']
    for data in ({**request,'case_id':keys[0]},):
        with pytest.raises(TenantLinearError,match='consultation_case_changed'):
            consultations.create(profile,data)
    for field,value in (('reason','changed'),('recipient_id',33),('evidence',{})):
        with pytest.raises(TenantLinearError,match='consultation_case_changed'):
            consultations.create(PROFILE,{**request,field:value})
    # Same readable/updatable case still does not make another actor's key ours.
    own_request={**request,'case_id':keys[0],'request_key':'another-actor-key'}
    consultations.create(PROFILE,own_request)
    with pytest.raises(TenantLinearError,match='consultation_case_changed'):
        consultations.create(profile,own_request)
