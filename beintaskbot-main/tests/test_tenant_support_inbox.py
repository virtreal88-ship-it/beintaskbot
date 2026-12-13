"""Real PostgreSQL SQL/constraint tests, with the AI provider mocked (never production).
Setup: npm install --prefix .support-test-deps @electric-sql/pglite
Run: python -m pytest tests/test_tenant_support_inbox.py -q
"""
import json
from pathlib import Path
import re
import subprocess
import threading
from types import SimpleNamespace
import uuid
from unittest.mock import patch
import pytest
pg_errors=pytest.importorskip('psycopg.errors',reason='Real psycopg required for isolated SQL tests')
import tenant_ai_agents_schema as schema
import tenant_platform_schema as platform_schema
import tenant_chat_ai_schema as chat_schema
import tenant_ai_agent_actions as actions
import tenant_ai_agent_connect as connect_ai
import tenant_ai_agents_store as agents_store
import tenant_ai_agents_store as agents
import tenant_ai_agent_run_store as run_store
import tenant_support_inbox_store as store
import tenant_support_inbox_summary as summary
import tenant_ai_simulation_schema as simulation_schema
import tenant_ai_simulation_engine as simulation
import tenant_ai_group_coordination as group_coordination
import tenant_ai_dashboard as ai_dashboard
import tenant_ai_spend_budget as spend_budget
import tenant_internal_consultations as consultations
import tenant_dialog_consultations as dialog_consultations
import tenant_member_store as member_store
import tenant_consultation_notification_worker as consultation_worker
import tenant_telegram_binding as telegram_binding
import tenant_notifications as tenant_notifications
from tenant_linear_policy import TenantLinearError

ROOT = Path(__file__).resolve().parents[1]
A,B,CA,CB,AGENT = [str(uuid.UUID(int=n)) for n in (101,102,201,202,301)]
PROFILE={'tenant_id':A,'telegram_id':11}


def regeneration_command(profile,ticket_id):
    return {'request_id':str(uuid.uuid4()),'confirm_ai_cost':True,
            'expected_summary_hash':store.detail(profile,ticket_id)['ticket']['summary_hash']}


class Timestamp(str):
    def isoformat(self): return str(self)


class Database:
    def __init__(self):
        self.process=subprocess.Popen(['node',str(ROOT/'tests/support_pglite.cjs')],cwd=ROOT,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8')
        self.transaction=False
        self._query_lock=threading.Lock()
    def query(self,sql,params=()):
        # aiohttp's local integration harness dispatches DB calls through
        # asyncio.to_thread. Keep each pipe request/response pair atomic so a
        # concurrent test request cannot consume another query's result.
        with self._query_lock:
            counter=iter(range(1,1000))
            sql=re.sub(r'%s',lambda _:'$'+str(next(counter)),sql)
            def encode(v):
                if isinstance(v,(bytes,bytearray)): return {'__bytes':bytes(v).hex()}
                return str(v)
            self.process.stdin.write(json.dumps({'sql':sql,'params':params or []},default=encode)+'\n');self.process.stdin.flush()
            line=self.process.stdout.readline()
            if not line: raise RuntimeError(self.process.stderr.read())
            result=json.loads(line,object_hook=lambda v:bytes.fromhex(v['__bytes']) if '__bytes' in v else v)
            if 'error' in result:
                raise pg_errors.lookup(result['code'])(result['error']) if result.get('code') else RuntimeError(result['error'])
            return [{k: Timestamp(v) if k.endswith('_at') and isinstance(v,str) else v
                     for k,v in row.items()} for row in result['rows']]
    def execute(self,sql,params=()):
        if not self.transaction:
            self.query('BEGIN');self.transaction=True
        return self.query(sql,params)
    def __enter__(self): return self
    def __exit__(self,kind,*_):
        if kind:self.rollback()
        else:self.commit()
    def cursor(self):return Cursor(self)
    def commit(self):
        if self.transaction:self.query('COMMIT');self.transaction=False
    def rollback(self):
        if self.transaction:self.query('ROLLBACK');self.transaction=False
    def close(self):pass


class Cursor:
    def __init__(self,conn):self.connection=conn;self.rows=[]
    def __enter__(self):return self
    def __exit__(self,*_):pass
    def execute(self,sql,params=None):self.rows=self.connection.execute(sql,params)
    def fetchall(self):rows,self.rows=self.rows,[];return rows
    def fetchmany(self,size=1):
        rows,self.rows=self.rows[:size],self.rows[size:]
        return rows
    def fetchone(self):return self.rows.pop(0) if self.rows else None


class PGliteStartupConnection:
    """Exclusive borrowed handle for SQL-only startup tests on shared PGlite.

    PGlite has one session. Read its real version, then explicitly undo the
    session state owned by this handle on close without killing the fixture.
    This is NOT evidence of native backend termination, isolation or timing;
    test_startup_transaction_budget_postgres exercises those on native PG.
    """
    def __init__(self,db):
        assert not db.transaction, 'Commit fixture setup before borrowing startup connection'
        assert not getattr(db,'_startup_borrowed',False), 'Startup borrow cannot overlap'
        assert not db.query("SELECT 1 FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory'"), 'Fixture must not own session locks'
        settings=db.query("""SELECT current_setting('server_version_num') AS server_version,
            current_setting('lock_timeout') AS lock_timeout,
            current_setting('transaction_timeout',true) AS transaction_timeout""")[0]
        self.info=SimpleNamespace(server_version=int(settings.pop('server_version')))
        self._settings=settings
        self._db=db
        self.closed=False
        db._startup_borrowed=True

    def _open(self):
        if self.closed:raise RuntimeError('Startup test connection is closed')

    def execute(self,statement,params=()):
        self._open()
        return self._db.execute(statement,params)

    def cursor(self):
        self._open()
        return Cursor(self)

    def commit(self):
        self._open()
        self._db.commit()

    def rollback(self):
        self._open()
        self._db.rollback()

    def close(self):
        if self.closed:return
        self._db.rollback()
        # No caller locks existed at admission, so all session locks belong
        # to this exclusive startup borrow. Run cleanup outside a transaction.
        self._db.query('SELECT pg_advisory_unlock_all()')
        for name,value in self._settings.items():
            if value is not None:self._db.query('SELECT set_config(%s,%s,false)',(name,value))
        self.closed=True
        self._db._startup_borrowed=False


@pytest.fixture(scope='module')
def database():
    if not (ROOT/'.support-test-deps/node_modules/@electric-sql/pglite').exists():
        pytest.skip('Install the isolated PGlite test dependency; see module docstring')
    db=Database()
    platform_schema._schema_ready=False;schema._ready=False;chat_schema._ready=False
    schema.ensure_schema(db)
    chat_schema.ensure_schema(db)
    # Request/queue paths depend on the production startup bootstrap.
    dialog_consultations.schema(db)
    yield db
    db.process.stdin.close();db.process.wait(timeout=10)
    platform_schema._schema_ready=False;schema._ready=False;chat_schema._ready=False


@pytest.fixture
def db(database,monkeypatch):
    # Explicit disposable-schema installation, never a request-time migration.
    from tenant_dialog_rollout import migrate as migrate_rollout
    with database.cursor() as cur:migrate_rollout(cur)
    database.commit()
    # This additive monetary ledger intentionally has no destructive production
    # cleanup path; isolate each PGlite fixture explicitly.
    database.execute('TRUNCATE saas_ai_spend_reservations');database.commit()
    database.execute('TRUNCATE saas_tenants CASCADE');database.commit()
    for module in (store,summary,actions,connect_ai,agents,run_store,simulation,ai_dashboard):monkeypatch.setattr(module,'_connect',lambda:database)
    for tenant,user,channel,lead in ((A,11,CA,41),(B,22,CB,42)):
        database.execute("INSERT INTO saas_tenants(id,slug,name,status,owner_telegram_id) VALUES(%s::uuid,%s,'Company','active',%s)",(tenant,tenant,user))
        database.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s::uuid,%s,'owner','Owner')",(tenant,user))
        database.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name) VALUES(%s::uuid,%s::uuid,'WhatsApp')",(tenant,channel))
        database.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at) VALUES(%s::uuid,%s::uuid,'client',%s,'Client',now())",(tenant,channel,lead))
        database.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body) VALUES(%s::uuid,%s::uuid,%s,'m1',%s,'incoming','Internet is down')",(str(uuid.uuid4()),tenant,lead,'connect:'+channel))
    database.commit()
    yield database
    database.rollback()


def prepare_manual_developer():
    target='synthetic-dev@g.us'
    connection=store._connect()
    dialog_consultations.schema(connection)
    connection.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at) VALUES(%s::uuid,%s::uuid,%s,88,'Synthetic Developer',now()) ON CONFLICT DO NOTHING",(A,CA,target))
    connection.execute("INSERT INTO saas_dialog_developer_markers(tenant_id,channel_id,conversation_id,enabled,updated_by) VALUES(%s::uuid,%s::uuid,%s,TRUE,11) ON CONFLICT(tenant_id,channel_id,conversation_id) DO UPDATE SET enabled=TRUE",(A,CA,target))
    connection.commit()
    return target


def test_pglite_startup_borrow_reads_real_version_and_cleans_failed_transaction(db):
    from contextlib import closing
    before=db.query("SELECT current_setting('lock_timeout') AS lock_timeout,current_setting('transaction_timeout') AS transaction_timeout")
    version=int(db.query("SELECT current_setting('server_version_num') AS version")[0]['version'])
    original=db.query('SELECT name FROM saas_tenants WHERE id=%s::uuid',(A,))
    connection=PGliteStartupConnection(db)
    failure=RuntimeError('Synthetic migration failure')
    with pytest.raises(RuntimeError) as caught:
        with closing(connection):
            assert connection.info.server_version==version
            connection.execute("SET transaction_timeout='5s'")
            connection.execute("SET lock_timeout='2s'")
            connection.commit()  # Session settings survive a nested commit.
            connection.execute("SELECT pg_advisory_lock(hashtextextended('startup-adapter-test',0))")
            connection.execute("UPDATE saas_tenants SET name='Must rollback' WHERE id=%s::uuid",(A,))
            raise failure
    assert caught.value is failure
    assert connection.closed and not db.transaction
    assert db.process.poll() is None
    assert db.query('SELECT name FROM saas_tenants WHERE id=%s::uuid',(A,))==original
    assert db.query("SELECT current_setting('lock_timeout') AS lock_timeout,current_setting('transaction_timeout') AS transaction_timeout")==before
    assert not db.query("SELECT 1 FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory'")
    connection.close()  # Idempotent without consuming/closing the fixture.
    with pytest.raises(RuntimeError,match='closed'):connection.execute('SELECT 1')
    with closing(PGliteStartupConnection(db)) as reopened:
        assert reopened is not connection and reopened.info.server_version==version
        assert reopened.execute('SELECT 1 AS available')==[{'available':1}]


def test_pglite_startup_borrow_cannot_discard_caller_transaction_or_locks(db):
    from contextlib import closing
    db.execute('SELECT 1')
    with pytest.raises(AssertionError,match='Commit fixture setup'):PGliteStartupConnection(db)
    assert db.transaction
    db.rollback()
    db.query("SELECT pg_advisory_lock(hashtextextended('caller-owned-test',0))")
    try:
        with pytest.raises(AssertionError,match='must not own session locks'):PGliteStartupConnection(db)
        assert db.query("SELECT 1 FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory'")
    finally:
        db.query("SELECT pg_advisory_unlock(hashtextextended('caller-owned-test',0))")
    with closing(PGliteStartupConnection(db)) as connection:
        with pytest.raises(AssertionError,match='cannot overlap'):PGliteStartupConnection(db)
        assert not connection.closed


def manual(**values):
    target=prepare_manual_developer()
    return store.create(PROFILE,{'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Internet is down','lead_id':41,
        'assigned_developer_channel_id':CA,'assigned_developer_conversation_id':target,
        'developer_confirmed':True,**values})


@pytest.mark.parametrize('priority,hours',[('normal',24),('high',4),('urgent',1)])
def test_manual_create_applies_priority_and_existing_sla_in_same_write(db,monkeypatch,priority,hours):
    from datetime import datetime,timedelta
    import tenant_support_copilot as sla
    monkeypatch.setattr(sla,'_connect',lambda:db)
    sla.save_sla_policy(PROFILE,{'response_hours':{'urgent':1,'high':4,'normal':24,'low':72}})
    payload={'request_id':str(uuid.uuid4()),'lead_id':41,'description':'Printer does not respond',
             'original_description':'  Check why the printer does not respond  ','next_steps':'Check the printer',
             'employee_request':'Find the asset owner',
             'priority':priority}
    ticket=store.create(PROFILE,payload)['ticket']
    assert ticket['priority']==priority
    assert ticket['description']==payload['description']
    assert ticket['original_description']==payload['original_description'].strip()
    assert ticket['next_steps']==payload['next_steps']
    assert ticket['employee_request']==payload['employee_request']
    assert datetime.fromisoformat(ticket['response_due_at_effective'])==datetime.fromisoformat(ticket['created_at'])+timedelta(hours=hours)
    retry=store.create(PROFILE,payload)['ticket']
    assert retry['id']==ticket['id'] and retry['response_due_at_effective']==ticket['response_due_at_effective']
    for invalid in ({'description':'  '},{'priority':'low'}):
        with pytest.raises(TenantLinearError):
            store.create(PROFILE,{**payload,**invalid})


def test_support_copilot_sla_validation_and_owner_policy(db,monkeypatch):
    import tenant_support_copilot as copilot
    monkeypatch.setattr(copilot,'_connect',lambda:db)
    hours={'urgent':1,'high':4,'normal':24,'low':72}
    saved=copilot.save_sla_policy(PROFILE,{'response_hours':hours})
    assert saved['response_hours']==hours
    assert copilot.read_sla_policy(PROFILE)['response_hours']==hours
    ticket=manual()['ticket']['id']
    store.update(PROFILE,ticket,{'priority':'high'})
    queue=store.listing(PROFILE,status='attention')
    assert queue['attention_count']==1
    assert queue['tickets'][0]['id']==ticket
    assert queue['tickets'][0]['response_due_at_effective']
    with pytest.raises(TenantLinearError):copilot.save_sla_policy({'tenant_id':A,'telegram_id':999,'role':'owner'},{'response_hours':hours})
    for invalid in ({**hours,'urgent':0},{**hours,'urgent':True},{'urgent':1}):
        with pytest.raises(TenantLinearError):copilot._validated_hours(invalid)
    with pytest.raises(TenantLinearError):store.update(PROFILE,ticket,{'priority':[]})



@pytest.mark.parametrize('manual_due',[False,True])
def test_support_card_keeps_legacy_priority_and_sla_when_editing_other_fields(db,monkeypatch,manual_due):
    from datetime import datetime,timedelta
    import tenant_support_copilot as copilot
    monkeypatch.setattr(copilot,'_connect',lambda:db)
    copilot.save_sla_policy(PROFILE,{'response_hours':{'urgent':1,'high':4,'normal':24,'low':72}})
    ticket=manual()['ticket']
    fields={'priority':'low'}
    created_at=datetime.fromisoformat(ticket['created_at'])
    if manual_due:
        fields['response_due_at']=(created_at+timedelta(hours=10)).isoformat()
    store.update(PROFILE,ticket['id'],fields)
    before=store.detail(PROFILE,ticket['id'],card_history=True)['ticket']
    assert datetime.fromisoformat(before['response_due_at_effective'])==created_at+timedelta(hours=10 if manual_due else 72)
    store.update(PROFILE,ticket['id'],{'assigned_to':11,'status':before['status'],'description':'Updated details','next_steps':'Check connection'})
    after=store.detail(PROFILE,ticket['id'],card_history=True)['ticket']
    for field in ('priority','created_at','response_due_at','response_due_at_effective','response_due_manual'):
        assert after[field]==before[field]
    store.update(PROFILE,ticket['id'],{'priority':'high'})
    changed=store.detail(PROFILE,ticket['id'],card_history=True)['ticket']
    assert datetime.fromisoformat(changed['response_due_at_effective'])==created_at+timedelta(hours=10 if manual_due else 4)


def test_support_copilot_recommendations_use_only_published_company_sources_and_resolved_cases(db,monkeypatch):
    import tenant_support_copilot as copilot
    monkeypatch.setattr(copilot,'_connect',lambda:db)
    previous=manual()['ticket']['id']
    store.update(PROFILE,previous,{'description':'Internet outage in the shop','next_steps':'Restarted router','status':'resolved'})
    current=manual()['ticket']['id']
    store.update(PROFILE,current,{'description':'Internet outage at the counter'})
    source_id=str(uuid.uuid4())
    db.execute("INSERT INTO saas_ai_knowledge_sources(id,tenant_id,title,kind,content,content_hash,created_by) VALUES(%s::uuid,%s::uuid,'Network support','text','Internet outage troubleshooting: restart the router','hash',11)",(source_id,A))
    db.execute("INSERT INTO saas_ai_knowledge_chunks(tenant_id,source_id,chunk_no,content) VALUES(%s::uuid,%s::uuid,0,'Internet outage troubleshooting: restart the router')",(A,source_id));db.commit()
    inactive_id=str(uuid.uuid4());foreign_id=str(uuid.uuid4())
    db.execute("INSERT INTO saas_ai_knowledge_sources(id,tenant_id,title,kind,content,active,content_hash,created_by) VALUES(%s::uuid,%s::uuid,'Unpublished','text','Internet outage troubleshooting',FALSE,'inactive',11)",(inactive_id,A))
    db.execute("INSERT INTO saas_ai_knowledge_chunks(tenant_id,source_id,chunk_no,content) VALUES(%s::uuid,%s::uuid,0,'Internet outage troubleshooting')",(A,inactive_id))
    db.execute("INSERT INTO saas_ai_knowledge_sources(id,tenant_id,title,kind,content,content_hash,created_by) VALUES(%s::uuid,%s::uuid,'Other tenant','text','Internet outage troubleshooting','foreign',22)",(foreign_id,B))
    db.execute("INSERT INTO saas_ai_knowledge_chunks(tenant_id,source_id,chunk_no,content) VALUES(%s::uuid,%s::uuid,0,'Internet outage troubleshooting')",(B,foreign_id));db.commit()
    result=copilot.recommendations(PROFILE,current)
    assert result['read_only'] is True
    assert result['knowledge'][0]['title']=='Network support'
    assert result['knowledge'][0]['source_ref']['source_id']==source_id
    assert {item['source_ref']['source_id'] for item in result['knowledge']}=={source_id}
    assert result['similar_cases'][0]['case_id']==previous
    assert result['evidence_coverage']['attachments_in_scope']==0
    assert 'не гарантированная причина' in result['notice']


def test_case_developer_assignment_is_tenant_scoped_and_separate_from_crm_assignee(db,monkeypatch):
    from tenant_dialog_consultations import schema as consultation_schema,developer_marker
    import tenant_dialog_consultations as flow
    monkeypatch.setattr(flow,'_connect',lambda:db)
    consultation_schema(db)
    ticket=manual()['ticket']['id']
    db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at) VALUES(%s::uuid,%s::uuid,%s,77,'Developer group',now())",(A,CA,'developers@g.us'))
    db.execute("INSERT INTO saas_dialog_developer_markers(tenant_id,channel_id,conversation_id,enabled,updated_by) VALUES(%s::uuid,%s::uuid,%s,TRUE,11)",(A,CA,'developers@g.us'));db.commit()
    saved=store.update(PROFILE,ticket,{'assigned_developer_channel_id':CA,'assigned_developer_conversation_id':'developers@g.us'})
    assert saved['ticket']['assigned_developer_channel_id']==CA
    assert saved['ticket']['assigned_developer_conversation_id']=='developers@g.us'
    assert saved['ticket']['assigned_developer_name']=='Developer group'
    assert saved['ticket']['assigned_to'] is None
    cleared=store.update(PROFILE,ticket,{'assigned_developer_channel_id':None,'assigned_developer_conversation_id':None})
    assert cleared['ticket']['assigned_developer_channel_id'] is None


def test_case_developer_assignment_rejects_unmarked_destination(db,monkeypatch):
    from tenant_dialog_consultations import schema as consultation_schema
    import tenant_dialog_consultations as flow
    monkeypatch.setattr(flow,'_connect',lambda:db)
    consultation_schema(db);ticket=manual()['ticket']['id']
    db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at) VALUES(%s::uuid,%s::uuid,%s,77,'Ordinary group',now())",(A,CA,'ordinary@g.us'));db.commit()
    with pytest.raises(TenantLinearError):store.update(PROFILE,ticket,{'assigned_developer_channel_id':CA,'assigned_developer_conversation_id':'ordinary@g.us'})


def test_auto_dispatch_setting_revalidates_every_selected_developer_route(db,monkeypatch):
    from tenant_dialog_consultations import schema as consultation_schema,developer_marker
    from tenant_ai_agents_store import _validate_case_developer_destinations
    import tenant_dialog_consultations as flow
    monkeypatch.setattr(flow,'_connect',lambda:db);consultation_schema(db)
    db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at) VALUES(%s::uuid,%s::uuid,'synthetic-dev@g.us',88,'Synthetic Dev',now())",(A,CA));db.commit()
    developer_marker(PROFILE,{'channel_id':CA,'conversation_id':'synthetic-dev@g.us','enabled':True})
    with db.cursor() as cur:
        _validate_case_developer_destinations(cur,PROFILE,A,{'auto_case_dispatch_enabled':True,
          'developer_destinations':[{'channel_id':CA,'conversation_id':'synthetic-dev@g.us'}]})
    with pytest.raises(TenantLinearError):
        with db.cursor() as cur:
            _validate_case_developer_destinations(cur,PROFILE,A,{'auto_case_dispatch_enabled':True,
              'developer_destinations':[{'channel_id':CA,'conversation_id':'client'}]})


def test_auto_dispatch_owner_binding_survives_edit_disable_and_rejects_forgery(db,monkeypatch):
    seed_job(db)
    from tenant_dialog_consultations import schema as consultation_schema,developer_marker
    import tenant_dialog_consultations as flow
    monkeypatch.setattr(agents_store,'_connect',lambda:db);monkeypatch.setattr(flow,'_connect',lambda:db)
    consultation_schema(db)
    db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at) VALUES(%s::uuid,%s::uuid,'settings-dev@g.us',89,'Synthetic Developer',now()) ON CONFLICT DO NOTHING",(A,CA))
    developer_marker(PROFILE,{'channel_id':CA,'conversation_id':'settings-dev@g.us','enabled':True})
    db.execute("UPDATE saas_ai_agents SET mode='automatic' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,AGENT));db.commit()
    enabled=agents_store.save_agent(PROFILE,{'expected_version':1,'response_policy':{
      'enabled':False,'action':'stop','fallback_action':'stop','max_clarifications':1,'stop_reply':'',
      'auto_case_dispatch_enabled':True,'developer_destinations':[{'channel_id':CA,'conversation_id':'settings-dev@g.us'}]}},agent_id=AGENT)
    assert enabled['response_policy']['auto_case_dispatch_owner_id']==11
    edited=agents_store.save_agent(PROFILE,{'expected_version':enabled['version'],'name':'Night support edited','response_policy':{
      'enabled':False,'action':'stop','fallback_action':'stop','max_clarifications':1,'stop_reply':'',
      'auto_case_dispatch_enabled':True,'developer_destinations':[{'channel_id':CA,'conversation_id':'settings-dev@g.us'}]}},agent_id=AGENT)
    assert edited['response_policy']['auto_case_dispatch_owner_id']==11
    with pytest.raises(TenantLinearError):
        agents_store.save_agent(PROFILE,{'expected_version':edited['version'],'response_policy':{
          'enabled':False,'action':'stop','fallback_action':'stop','max_clarifications':1,'stop_reply':'',
          'auto_case_dispatch_enabled':True,'developer_destinations':[{'channel_id':CA,'conversation_id':'settings-dev@g.us'}],
          'auto_case_dispatch_owner_id':22}},agent_id=AGENT)
    disabled=agents_store.save_agent(PROFILE,{'expected_version':edited['version'],'response_policy':{
      'enabled':False,'action':'stop','fallback_action':'stop','max_clarifications':1,'stop_reply':'',
      'auto_case_dispatch_enabled':False,'developer_destinations':[]}},agent_id=AGENT)
    assert disabled['response_policy']['auto_case_dispatch_enabled'] is False
    assert 'auto_case_dispatch_owner_id' not in disabled['response_policy']


def test_support_cards_expose_verified_direct_phone_but_never_group_address(db):
    from tenant_support_customer_identity import backfill
    db.execute("INSERT INTO saas_connect_direct_identities(tenant_id,connect_channel_id,identity_key,canonical_conversation_id) VALUES(%s::uuid,%s::uuid,'15550001111@s.whatsapp.net','client')",(A,CA))
    db.execute("UPDATE saas_connect_conversations SET manual_display_name='Preferred customer' WHERE tenant_id=%s::uuid AND lead_id=41",(A,))
    direct=manual()['ticket']['id']
    db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,phone) VALUES(%s::uuid,%s::uuid,'synthetic-team@g.us',99,'Synthetic Team','+15559999999')",(A,CA))
    group=manual(lead_id=99)['ticket']['id']
    db.execute("UPDATE saas_support_tickets SET customer_display_name='' WHERE id=%s::uuid",(group,))
    db.execute("UPDATE saas_connect_conversations SET manual_display_name='New name' WHERE tenant_id=%s::uuid AND lead_id=41",(A,))
    db.execute("UPDATE saas_connect_conversations SET phone='+15557777777' WHERE tenant_id=%s::uuid AND lead_id=42",(B,))
    db.commit()
    by_id={row['id']:row for row in store.listing(PROFILE)['tickets']}
    assert by_id[direct]['customer_verified_phone']=='+15550001111'
    assert by_id[direct]['contact_name']=='Preferred customer'
    assert by_id[group]['contact_name']==''
    assert by_id[group]['customer_verified_phone']==''
    assert not by_id[group].get('phone')
    details=store.detail(PROFILE,direct)['ticket']
    assert (details['contact_name'],details['customer_verified_phone'])==('Preferred customer','+15550001111')
    assert store.detail(PROFILE,group)['ticket']['contact_name']=='', 'opening a legacy case cannot backfill it'
    with db.cursor() as cur:backfill(cur)
    db.commit()
    assert store.detail(PROFILE,group)['ticket']['contact_name']=='Synthetic Team'
    assert store.detail(PROFILE,direct)['ticket']['contact_name']=='Preferred customer'
    db.execute("UPDATE saas_support_tickets SET customer_display_name='' WHERE id=%s::uuid",(group,))
    db.commit()
    with db.cursor() as cur:backfill(cur)
    db.commit()
    assert store.detail(PROFILE,group)['ticket']['contact_name']=='', 'the migration is one-shot'
    other=store.create({'tenant_id':B,'telegram_id':22},{'request_id':str(uuid.uuid4()),'lead_id':42,'employee_request':'Check the reported issue','description':'Other tenant'})['ticket']
    assert other['customer_verified_phone']=='', 'same conversation ID in another tenant/channel is not evidence'


def test_automatic_case_dispatch_intents_are_created_only_for_new_opted_in_cases(db):
    job=seed_job(db)
    db.execute("UPDATE saas_crm_messages SET external_id='connect:m1' WHERE tenant_id=%s::uuid AND external_id='m1'",(A,))
    db.execute("UPDATE saas_ai_agents SET mode='automatic',response_policy=%s::jsonb WHERE tenant_id=%s::uuid AND id=%s::uuid",
      (json.dumps({'auto_case_dispatch_enabled':True,'auto_case_dispatch_owner_id':11,'developer_destinations':[{'channel_id':CA,'conversation_id':'synthetic-dev@g.us'}]}),A,AGENT));db.commit()
    with db.cursor() as cur:
        receipt=store.handoff_ticket(cur,{**job,'source_message_id':'m1','case_message_ids':['m1']},'synthetic escalation')
    db.commit()
    assert receipt['created'] is True
    rows=db.execute('SELECT state,owner_id,channel_id::text AS channel_id,conversation_id FROM saas_ai_case_developer_dispatches')
    assert rows==[{'state':'queued','owner_id':11,'channel_id':CA,'conversation_id':'synthetic-dev@g.us'}]
    with db.cursor() as cur:
        retry=store.handoff_ticket(cur,{**job,'source_message_id':'m1','case_message_ids':['m1']},'synthetic escalation')
    db.commit()
    assert retry['created'] is False
    assert db.execute('SELECT count(*) AS n FROM saas_ai_case_developer_dispatches')[0]['n']==1


def test_automatic_case_dispatch_is_off_by_default(db):
    job=seed_job(db)
    with db.cursor() as cur:
        receipt=store.handoff_ticket(cur,{**job,'source_message_id':'m1','case_message_ids':['m1']},'synthetic escalation')
    db.commit()
    assert receipt['created'] is True
    assert db.execute('SELECT count(*) AS n FROM saas_ai_case_developer_dispatches')[0]['n']==0


def test_direct_login_employee_is_atomic_and_does_not_require_synthetic_email(db, monkeypatch):
    monkeypatch.setattr(member_store, '_connect', lambda: db)
    created=member_store.provision_employee_account(
        tenant_id=A,owner_id=11,first_name='Developer',last_name='One',login='developer.one',
        password='a-safe-initial-password',password_confirm='a-safe-initial-password',role='worker',
        permissions=['support'],email='',phone='')
    db.commit()
    row=db.execute('''SELECT u.email,u.force_password_change,m.permissions FROM saas_auth_users u
      JOIN saas_tenant_members m ON m.tenant_id=u.tenant_id AND m.telegram_id=u.actor_id
      WHERE u.actor_id=%s''',(created['actor_id'],))[0]
    assert row['email'] is None
    assert row['force_password_change'] is True
    assert row['permissions']==['support']
    with pytest.raises(Exception):
        member_store.provision_employee_account(
            tenant_id=A,owner_id=11,first_name='Developer',last_name='Two',login='developer.one',
            password='a-safe-initial-password',password_confirm='a-safe-initial-password',role='worker',
            permissions=[],email='',phone='')
    db.rollback()


def test_employee_rights_round_trip_preserves_hidden_and_legacy_grants(db, monkeypatch):
    """Real isolated PostgreSQL round-trip for the employee-editor payload."""
    monkeypatch.setattr(member_store, '_connect', lambda: db)
    db.execute('''INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
      VALUES(%s::uuid,77,'operator','Legacy employee',%s::jsonb)''',
               (A,'["tasks","deals","customers","employees","finance","legacy:retired"]'))
    db.commit()
    member_store.upsert_member(tenant_id=A,owner_id=11,telegram_id=77,
        display_name='Legacy employee',role='operator',permissions=['tasks','deals','customers','dialogs','support'])
    db.commit()
    row=db.execute('SELECT role,permissions FROM saas_tenant_members WHERE tenant_id=%s::uuid AND telegram_id=77',(A,))[0]
    assert row['role']=='operator'
    assert set(row['permissions'])=={'tasks','deals','customers','dialogs','support','employees','finance','legacy:retired'}
    # The returned shape separates stored grants from policy-effective access.
    reopened=member_store.list_members(tenant_id=A,owner_id=11)
    target=next(item for item in reopened if item['telegram_id']==77)
    assert {'employees','finance','legacy:retired'} <= set(target['explicit_permissions'])
    assert target['legacy_permissions']==['legacy:retired']


def test_manual_ticket_does_not_start_ai_summary(db):
    with patch.object(store,'summarize_created') as summarize:
        result=manual()
    summarize.assert_not_called()
    assert result['ticket']['summary_state']=='pending'
    assert result['ticket']['description']=='Internet is down'
    assert len(result['messages'])==1
    assert db.execute("SELECT count(*) AS n FROM saas_tenant_integrations WHERE provider='kommo'")[0]['n']==0
    db.commit()
    assert store.listing(PROFILE)['tickets'][0]['status']=='new'


def test_owner_can_attach_old_source_media_idempotently_without_delivery(db,monkeypatch):
    monkeypatch.setattr(store,'_connect',lambda:db)
    consultations.schema(db)
    db.commit()
    ticket=manual()['ticket']['id']
    media_id=str(uuid.uuid4())
    db.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,message_type)
      VALUES(%s::uuid,%s::uuid,41,'old-image','connect:'||%s,'incoming','','image')""",(media_id,A,CA));db.commit()
    first=store.attach_case_media(PROFILE,ticket,[media_id])
    second=store.attach_case_media(PROFILE,ticket,[media_id])
    assert first['attached_count']==second['attached_count']==1
    assert second['attached_message_ids']==[media_id]
    assert db.execute('SELECT count(*) AS n FROM saas_support_ticket_messages WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND message_id=%s::uuid',(A,ticket,media_id))[0]['n']==1
    detail=store.detail(PROFILE,ticket)
    assert any(str(row['id'])==media_id for row in detail['attached_media'])
    assert db.execute('SELECT count(*) AS n FROM saas_internal_consultations WHERE tenant_id=%s::uuid',(A,))[0]['n']==0


def test_available_case_media_paginates_only_metadata_from_exact_source(db,monkeypatch):
    monkeypatch.setattr(store,'_connect',lambda:db)
    ticket=manual()['ticket']['id']
    ids=[]
    for n in range(1,53):
        media_id=str(uuid.UUID(int=1000+n));ids.append(media_id)
        db.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,message_type)
          VALUES(%s::uuid,%s::uuid,41,%s,%s,'incoming','do not return message body','image')""",
          (media_id,A,'connect:media-'+str(n),'connect:'+CA))
    db.commit()
    first=store.available_case_media(PROFILE,ticket)
    assert len(first['messages'])==50 and first['next_before']
    assert all('body' not in row and row['message_type']=='image' for row in first['messages'])
    second=store.available_case_media(PROFILE,ticket,first['next_before'])
    assert len(second['messages'])==2 and second['next_before'] is None
    assert set(row['id'] for row in first['messages']).isdisjoint(row['id'] for row in second['messages'])


def test_attach_media_rejects_same_channel_message_from_another_conversation(db,monkeypatch):
    monkeypatch.setattr(store,'_connect',lambda:db)
    ticket=manual()['ticket']['id']
    db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name) VALUES(%s::uuid,%s::uuid,'other-client',99,'Other')",(A,CA))
    media_id=str(uuid.uuid4())
    db.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,message_type)
      VALUES(%s::uuid,%s::uuid,99,'foreign-image','connect:'||%s,'incoming','','image')""",(media_id,A,CA));db.commit()
    with pytest.raises(TenantLinearError) as error:store.attach_case_media(PROFILE,ticket,[media_id])
    assert error.value.status==404
    assert db.execute('SELECT count(*) AS n FROM saas_support_ticket_messages WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND message_id=%s::uuid',(A,ticket,media_id))[0]['n']==0


def test_attach_media_is_owner_only_even_with_dialog_grant(db,monkeypatch):
    monkeypatch.setattr(store,'_connect',lambda:db)
    ticket=manual()['ticket']['id']
    media_id=str(uuid.uuid4())
    db.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,message_type)
      VALUES(%s::uuid,%s::uuid,41,'owner-only-image',%s,'incoming','','image')""",(media_id,A,'connect:'+CA))
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions) VALUES(%s::uuid,77,'operator','Staff','[\"support\",\"dialogs\"]'::jsonb)",(A,));db.commit()
    with pytest.raises(TenantLinearError) as error:store.attach_case_media({'tenant_id':A,'telegram_id':77},ticket,[media_id])
    assert error.value.status==403
    assert db.execute('SELECT count(*) AS n FROM saas_support_ticket_messages WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND message_id=%s::uuid',(A,ticket,media_id))[0]['n']==0


def test_manual_event_dedup_even_after_resolution(db):
    with patch.object(store,'summarize_created'):
        prepare_manual_developer()
        data={'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Synthetic case description','lead_id':41,'assigned_developer_channel_id':CA,
          'assigned_developer_conversation_id':'synthetic-dev@g.us','developer_confirmed':True}
        first=store.create(PROFILE,data)['ticket']['id']
        assert store.create(PROFILE,data)['ticket']['id']==first
        second=manual()['ticket']['id']
        assert second!=first
        store.update(PROFILE,first,{'status':'resolved'})
        assert [row['id'] for row in store.list_dialog_cases(PROFILE,CA,'client',41)['tickets']]==[second]
        assert store.create(PROFILE,data)['ticket']['id']==first
        assert manual()['ticket']['id']!=first
        assert len(store.listing(PROFILE,status='all')['tickets'])==3


def test_cross_tenant_read_update_create_and_channel_are_denied(db):
    ticket=manual()['ticket']['id']
    foreign={'tenant_id':B,'telegram_id':22}
    with pytest.raises(TenantLinearError):store.detail(foreign,ticket)
    with pytest.raises(TenantLinearError):store.update(foreign,ticket,{'status':'resolved'})
    with pytest.raises(TenantLinearError):store.create(PROFILE,{'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Synthetic case description','lead_id':42})
    with pytest.raises(TenantLinearError):store.create(PROFILE,{'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Synthetic case description','channel_id':CB,'conversation_id':'client'})
    assert store.listing(foreign)['tickets']==[]
    assert store.detail(PROFILE,ticket)['ticket']['status']=='new'


def test_assignment_and_status_filters(db):
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s::uuid,33,'admin','Support')",(A,))
    db.execute("INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s::uuid,'members','{\"33\":{\"ai_agents_manage\":true}}'::jsonb)",(A,));db.commit()
    ticket=manual()['ticket']['id']
    claimant={**PROFILE,'telegram_id':33}
    claimed=store.update(claimant,ticket,{'action':'take'})['ticket']
    assert claimed['assigned_to']==33 and claimed['status']=='in_progress'
    with pytest.raises(TenantLinearError,match='уже взял другой сотрудник'):
        store.update(PROFILE,ticket,{'action':'take'})
    assert store.listing(PROFILE,'in_progress','33')['tickets'][0]['id']==ticket
    assert store.listing(PROFILE,assignee='unassigned')['tickets']==[]
    with pytest.raises(TenantLinearError):store.update(PROFILE,ticket,{'assigned_to':22})
    store.update(PROFILE,ticket,{'status':'resolved'})
    assert store.listing(PROFILE)['tickets']==[]
    assert store.detail(PROFILE,ticket)['ticket']['resolved_at']
    with pytest.raises(TenantLinearError,match='уже решено'):
        store.update(claimant,ticket,{'action':'take'})


@pytest.mark.parametrize('case',['archived','suspended','inactive','worker','admin_without_grant'])
def test_live_access_checks(db,case):
    ticket=manual()['ticket']['id']
    if case in {'archived','suspended'}:db.execute('UPDATE saas_tenants SET status=%s WHERE id=%s::uuid',(case,A))
    elif case=='inactive':db.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid',(A,))
    else:db.execute('UPDATE saas_tenant_members SET role=%s WHERE tenant_id=%s::uuid',('worker' if case=='worker' else 'admin',A))
    db.commit()
    for operation in (lambda:store.listing(PROFILE),lambda:store.detail(PROFILE,ticket),lambda:manual(),lambda:store.update(PROFILE,ticket,{'status':'resolved'})):
        with pytest.raises(TenantLinearError):operation()
    assert db.execute('SELECT status FROM saas_support_tickets WHERE tenant_id=%s::uuid',(A,))[0]['status']=='new'


def seed_job(db):
    db.execute("INSERT INTO saas_ai_agents(tenant_id,id,name,created_by,enabled) VALUES(%s::uuid,%s::uuid,'Night support',11,TRUE)",(A,AGENT))
    db.execute("INSERT INTO saas_ai_agent_settings(tenant_id,enabled) VALUES(%s::uuid,TRUE)",(A,))
    db.execute("INSERT INTO saas_tenant_webhook_events(tenant_id,fingerprint,provider) VALUES(%s::uuid,'evt','connect')",(A,))
    db.execute("INSERT INTO saas_ai_conversation_state(tenant_id,provider,conversation_id,channel_id,agent_id,state) VALUES(%s::uuid,'connect','client',%s,%s::uuid,'active')",(A,CA,AGENT))
    db.execute("INSERT INTO saas_ai_agent_jobs(tenant_id,agent_id,provider,conversation_id,chat_id,channel_id,lead_id,event_fingerprint,talk_id,due_at) VALUES(%s::uuid,%s::uuid,'connect','client','client',%s,41,'evt','',now())",(A,AGENT,CA))
    db.commit()
    return {'tenant_id':A,'provider':'connect','agent_id':AGENT,'conversation_id':'client','chat_id':'client','channel_id':CA,'lead_id':41,'event_fingerprint':'evt','lease_token':str(uuid.uuid4()),'revision':1}


def test_active_manual_job_is_fenced_before_ai_reservation(db):
    job=seed_job(db)
    db.execute("UPDATE saas_ai_agent_settings SET auto_send_enabled=TRUE WHERE tenant_id=%s::uuid",(A,))
    db.execute("UPDATE saas_ai_agents SET mode='manual' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,AGENT))
    db.execute("UPDATE saas_ai_agent_jobs SET state='processing',lease_token=%s WHERE tenant_id=%s::uuid AND agent_id=%s::uuid",(job['lease_token'],A,AGENT))
    db.commit()
    config,reason=run_store.load_agent_config(job,with_block_reason=True)
    assert config is None
    assert reason=='manual_mode_requires_operator_request'


def test_handoff_creates_one_waiting_ticket_and_event_receipt(db):
    job=seed_job(db)
    with patch.object(store,'summarize_created'):
        assert actions.handoff(job,'Cannot fix internet')
        assert not actions.handoff(job,'Cannot fix internet')
    tickets=store.listing(PROFILE)['tickets']
    assert len(tickets)==1 and tickets[0]['status']=='waiting'
    assert tickets[0]['source']=='ai_handoff'
    assert tickets[0]['reason']=='Cannot fix internet'
    store.update(PROFILE,tickets[0]['id'],{'status':'resolved'})
    # Re-delivery of the exact event cannot reopen a resolved request.
    with db.cursor() as cur:
        receipt=store.handoff_ticket(cur,job,'Cannot fix internet')
    db.commit()
    assert receipt['id']==tickets[0]['id'] and not receipt['created']
    assert store.listing(PROFILE)['tickets']==[]


def test_handoff_without_bootstrapped_auto_outbox_schema_fails_closed_without_runtime_ddl(db):
    from tenant_support_inbox_schema import create_schema
    job=seed_job(db)
    db.execute("UPDATE saas_ai_agents SET mode='automatic',response_policy=%s::jsonb WHERE tenant_id=%s::uuid AND id=%s::uuid",
      (json.dumps({'auto_case_dispatch_enabled':True,'auto_case_dispatch_owner_id':11,
       'developer_destinations':[{'channel_id':CA,'conversation_id':'synthetic-dev@g.us'}]}),A,AGENT))
    db.execute('DROP TABLE saas_ai_case_developer_dispatches');db.commit()
    # Case creation is still durable; request path detects absent bootstrap and
    # does not opportunistically issue CREATE TABLE under the business lock.
    with db.cursor() as cur:receipt=store.handoff_ticket(cur,{**job,'event_fingerprint':'missing-outbox-schema'},'Synthetic issue')
    db.commit()
    assert receipt and receipt['created'] is True
    assert db.execute("SELECT to_regclass('saas_ai_case_developer_dispatches') AS ready")[0]['ready'] is None
    create_schema(db)


def handoff_claim(db, job, source=None):
    source=source or str(uuid.uuid4())
    db.execute('''INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,
      channel,body,message_type,happened_at) VALUES(%s::uuid,%s::uuid,41,%s,'incoming',%s,'Issue details','text',now())''',
      (str(uuid.uuid4()),A,'connect:'+source,'connect:'+CA))
    db.execute("UPDATE saas_ai_agent_jobs SET state='processing',lease_token=%s,lease_until=now()+interval '3 minutes',revision=1 WHERE tenant_id=%s::uuid AND event_fingerprint='evt'",
      (job['lease_token'],A))
    db.commit()
    return source


def test_generated_handoff_rechecks_latest_inbound_under_dialog_lock(db):
    job=seed_job(db);source=handoff_claim(db,job)
    job['revision']=1
    db.execute('''INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,
      channel,body,message_type,happened_at) VALUES(%s::uuid,%s::uuid,41,'connect:source-2','incoming',%s,'Correction','text',now()+interval '1 minute')''',
      (str(uuid.uuid4()),A,'connect:'+CA));db.commit()
    assert not actions.handoff(job,'Investigate current issue',source_message_id=source,
        expected_conversation_revision=1)
    assert store.listing(PROFILE)['tickets']==[]
    state=db.execute("SELECT state FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s AND conversation_id='client'",(A,CA))[0]
    assert state['state']=='active'


def test_generated_handoff_does_not_overwrite_takeover_or_expired_conversation_revision(db):
    job=seed_job(db);source=handoff_claim(db,job);job['revision']=1
    db.execute("UPDATE saas_ai_conversation_state SET state='human',reason='operator_takeover',revision=revision+1 WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s AND conversation_id='client'",(A,CA));db.commit()
    assert not actions.handoff(job,'Stale generated handoff',source_message_id=source,
        expected_conversation_revision=1)
    ticket_rows=store.listing(PROFILE)['tickets']
    assert len(ticket_rows)==0
    assert db.execute("SELECT reason FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s AND conversation_id='client'",(A,CA))[0]['reason']=='operator_takeover'


def test_generated_handoff_current_event_creates_one_case_and_skips_queued_jobs(db):
    job=seed_job(db);source=handoff_claim(db,job);job['revision']=1
    claimed=db.execute("SELECT state,lease_token,revision,lease_until>clock_timestamp() AS live FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND event_fingerprint='evt'",(A,))[0]
    state=db.execute("SELECT state,revision FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s AND conversation_id='client'",(A,CA))[0]
    latest=db.execute("SELECT external_id FROM saas_crm_messages WHERE tenant_id=%s::uuid AND kommo_lead_id=41 AND channel=%s AND direction='incoming' ORDER BY COALESCE(happened_at,created_at) DESC,id DESC LIMIT 1",(A,'connect:'+CA))[0]
    assert claimed['state']=='processing' and claimed['lease_token']==job['lease_token'] and claimed['revision']==1 and claimed['live'] is True
    assert state=={'state':'active','revision':1}
    assert latest['external_id']=='connect:'+source
    with patch.object(store,'summarize_created'):
        assert actions.handoff(job,'Current issue needs investigation',source_message_id=source,
            expected_conversation_revision=1)
        assert not actions.handoff(job,'Current issue needs investigation',source_message_id=source,
            expected_conversation_revision=1)
    tickets=store.listing(PROFILE)['tickets']
    assert len(tickets)==1 and tickets[0]['reason']=='Current issue needs investigation'
    state=db.execute("SELECT state,error_code FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND event_fingerprint='evt'",(A,))[0]
    assert state=={'state':'skipped','error_code':'human_handoff'}


def test_auto_case_preserve_active_keeps_group_authority_and_jobs(db,monkeypatch):
    import tenant_ai_group_coordination as groups
    job=seed_job(db);group='120363431037910651@g.us';source=str(uuid.uuid4())
    monkeypatch.setattr(actions,'_connect',lambda:db)
    groups.create_schema(db)
    db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,conversation_kind,lead_id) VALUES(%s::uuid,%s::uuid,%s,'group',999)",(A,CA,group))
    db.execute("UPDATE saas_ai_agents SET scopes=%s::jsonb WHERE tenant_id=%s::uuid AND id=%s::uuid",(json.dumps([{'provider':'connect','channel_id':CA,'allow_group_messages':True}]),A,AGENT))
    db.execute("INSERT INTO saas_ai_group_coordination(tenant_id,group_jid,state,revision,assignments) VALUES(%s::uuid,%s,'active',7,%s::jsonb)",(A,group,json.dumps([{'agent_id':AGENT,'channel_id':CA,'priority':0}])))
    db.execute("INSERT INTO saas_ai_conversation_state(tenant_id,provider,conversation_id,channel_id,agent_id,state,revision) VALUES(%s::uuid,'connect',%s,%s,%s::uuid,'active',4)",(A,group,CA,AGENT))
    db.execute("UPDATE saas_ai_agent_jobs SET conversation_id=%s,chat_id=%s,state='processing',lease_token=%s,lease_until=now()+interval '3 minutes',lead_id=999,revision=1 WHERE tenant_id=%s::uuid AND event_fingerprint='evt'",(group,group,job['lease_token'],A))
    db.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel,body,message_type,happened_at) VALUES(%s::uuid,%s::uuid,999,%s,'incoming',%s,'Group issue','text',now())",(source,A,'connect:'+source,'connect:'+CA));db.commit()
    job.update({'lead_id':999,'conversation_id':group,'chat_id':group,'lease_token':job['lease_token'],'revision':1})
    state=db.execute("SELECT revision FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s AND conversation_id=%s",(A,CA,group))[0]['revision'];db.commit()
    with patch.object(store,'summarize_created'):
        assert actions.handoff(job,'Create a support case',source_message_id=source,
            expected_conversation_revision=state,preserve_active=True)
    assert db.execute("SELECT state,revision FROM saas_ai_group_coordination WHERE tenant_id=%s::uuid AND group_jid=%s",(A,group))[0]=={'state':'active','revision':7}
    assert db.execute("SELECT state FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s AND conversation_id=%s",(A,CA,group))[0]['state']=='active'
    assert db.execute("SELECT state FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND event_fingerprint='evt'",(A,))[0]['state']=='skipped'


def test_reply_then_handoff_creates_ticket(db):
    job=seed_job(db)
    with patch.object(store,'summarize_created'):
        assert connect_ai.finish_sent_after_reply_handoff(job,{'run_id':str(uuid.uuid4())},'msg-sent')
    assert store.listing(PROFILE)['tickets'][0]['reason']=='trigger_reply_sent_then_handoff'


def test_manual_handoff_creates_ticket_and_pause_does_not(db):
    seed_job(db)
    agents.set_conversation_state(PROFILE,'client','paused',provider='connect',channel_id=CA)
    assert store.listing(PROFILE)['tickets']==[]
    agents.set_conversation_state(PROFILE,'client','human','Manual handoff','connect',CA)
    assert store.listing(PROFILE)['tickets'][0]['status']=='waiting'


def test_viewing_and_status_changes_do_not_resume_ai(db):
    seed_job(db)
    actions.handoff({'tenant_id':A,'chat_id':'client','provider':'connect','event_fingerprint':'evt','channel_id':CA,'lead_id':41},'Needs support')
    ticket=store.listing(PROFILE)['tickets'][0]['id']
    before=db.execute('SELECT * FROM saas_ai_conversation_state')[0];db.commit()
    store.detail(PROFILE,ticket);store.listing(PROFILE);store.update(PROFILE,ticket,{'status':'resolved'})
    after=db.execute('SELECT * FROM saas_ai_conversation_state')[0];db.commit()
    assert before==after


def test_history_pagination_stays_with_exact_channel(db):
    for i in range(110):
        db.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,happened_at) VALUES(%s::uuid,%s::uuid,41,%s,%s,'incoming',%s,'2026-10-16 00:00:00Z')",(str(uuid.uuid4()),A,'message'+str(i),'connect:'+CA,str(i)))
    db.commit();first=manual();ticket=first['ticket']['id']
    assert first['scope']['message_count']==50
    assert first['scope']['initial_limit']==50 and first['scope']['has_earlier_source']
    # Old full-history cases retain their exact-channel pagination; creating a
    # new case now pins the explicitly disclosed bounded snapshot above.
    db.execute("UPDATE saas_support_tickets SET history_scope='legacy' WHERE id=%s::uuid",(ticket,))
    db.execute('DELETE FROM saas_support_ticket_messages WHERE ticket_id=%s::uuid',(ticket,));db.commit()
    first=store.detail(PROFILE,ticket)
    ids=[];page=first
    while True:
        ids.extend(m['id'] for m in page['messages'])
        if not page['next_before']:break
        page=store.detail(PROFILE,ticket,page['next_before'])
    assert len(ids)==111 and len(set(ids))==111


def config_company(db,limit=50,*,assign_agent=False):
    from cryptography.fernet import Fernet
    cipher=Fernet(Fernet.generate_key())
    if assign_agent:
        seed_job(db)
        db.execute("UPDATE saas_ai_agents SET model='test-model',language='az' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,AGENT))
    secret=cipher.encrypt(json.dumps({'tenant_id':A,'provider':'chat_ai','api_key':'test-key'}).encode())
    db.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata) VALUES(%s::uuid,'chat_ai','connected',%s,%s::jsonb)",(A,secret,json.dumps({'enabled':True,'consent':True,'model':'test-model','daily_limit':limit})))
    db.commit()
    return cipher


def automatic_case(db, *, summarize=True):
    with db.cursor() as cur:
        receipt=store.create_in_transaction(cur,A,CA,'client','Agent requested help',
                                            'handoff:'+str(uuid.uuid4()))
    db.commit()
    if summarize:
        store.summarize_created(A,receipt)
    return store.detail(PROFILE,receipt['id'])


def test_ai_summary_fields_and_shared_budget_receipt(db):
    cipher=config_company(db,assign_agent=True)
    output={'description':'Нет интернета','summary':'Клиент без связи','suggestions':'Перезагрузка','next_steps':'Проверить линию'}
    with patch.object(summary,'_fernet',return_value=cipher),patch.object(summary,'generate',return_value=(json.dumps(output),{'total_tokens':12})) as provider:
        result=automatic_case(db)
    assert result['ticket']['summary_state']=='completed'
    for key,value in output.items():assert result['ticket'][key]==value
    assert provider.call_args.args[2]=='summary'
    assert db.execute('SELECT reserved_calls,state FROM saas_ai_agent_runs')[0]=={'reserved_calls':1,'state':'completed'}
    db.commit()


def test_russian_support_history_produces_azerbaijani_ticket_fields_without_translating_evidence(db):
    cipher=config_company(db,assign_agent=True)
    db.execute("UPDATE saas_crm_messages SET body='Не работает интернет после перезагрузки модема' WHERE external_id='m1'")
    db.commit()
    output={
        'description':'İnternet bağlantısı işləmir',
        'summary':'Müştəri modemi yenidən başlatdıqdan sonra internetə qoşula bilmir.',
        'suggestions':'Agent modemi yenidən başlatmağı təklif edib.',
        'next_steps':'İnternet xəttini və modemin bağlantısını yoxlayın.',
    }
    with patch.object(summary,'_fernet',return_value=cipher),patch.object(summary,'generate',return_value=(json.dumps(output,ensure_ascii=False),{'total_tokens':12})) as provider:
        result=automatic_case(db)

    for key,value in output.items():
        assert result['ticket'][key]==value
    # The assigned agent chooses Azerbaijani while quotations stay original.
    assert provider.call_args.kwargs['extra_context']['assigned_agent_language']=='az'
    assert any('Не работает интернет после перезагрузки модема' in line['text'] for line in provider.call_args.args[3])
    # Persisted correspondence remains in the language actually sent by the customer.
    assert any(message['body']=='Не работает интернет после перезагрузки модема' for message in result['messages'])
    assert db.execute('SELECT description,summary,suggestions,next_steps FROM saas_support_tickets WHERE id=%s::uuid',(result['ticket']['id'],))[0]==output
    db.commit()


def test_ai_failure_keeps_ticket_and_consumes_reservation(db):
    cipher=config_company(db,assign_agent=True)
    with patch.object(summary,'_fernet',return_value=cipher),patch.object(summary,'generate',side_effect=RuntimeError('unavailable')):
        result=automatic_case(db)
    assert result['ticket']['summary_state']=='unavailable'
    assert result['ticket']['description']=='Internet is down'
    assert db.execute('SELECT reserved_calls,state FROM saas_ai_agent_runs')[0]=={'reserved_calls':1,'state':'unknown'}
    db.commit()


def test_daily_budget_exhaustion_never_calls_provider(db):
    cipher=config_company(db,1,assign_agent=True)
    db.execute("INSERT INTO saas_chat_ai_runs(tenant_id,request_id,requested_by,lead_id,input_hash,config_version,status,reserved_calls) VALUES(%s::uuid,%s::uuid,11,41,'x','v','unknown',1)",(A,str(uuid.uuid4())));db.commit()
    with patch.object(summary,'_fernet',return_value=cipher),patch.object(summary,'generate') as provider:
        result=automatic_case(db)
    provider.assert_not_called()
    assert result['ticket']['summary_state']=='unavailable'


def test_platform_summary_uses_existing_agent_run_and_token_accounting(db):
    seed_job(db)
    db.execute("UPDATE saas_ai_agents SET model='platform-test-model' WHERE tenant_id=%s::uuid",(A,));db.commit()
    output={k:'Test' for k in ('description','summary','suggestions','next_steps')}
    with patch.object(summary,'choose_api_credential',return_value=('platform-test-key','platform')),patch.object(summary,'platform_model_allowed',return_value=True),patch.object(summary,'generate',return_value=(json.dumps(output),{'input_tokens':10,'output_tokens':5,'total_tokens':15})):
        result=automatic_case(db)
    assert result['ticket']['summary_state']=='completed'
    assert db.execute('SELECT total_tokens FROM saas_ai_agent_token_usage')[0]['total_tokens']==15
    assert db.execute('SELECT state FROM saas_ai_agent_runs')[0]['state']=='completed';db.commit()


def test_database_constraints_block_cross_tenant_route_and_duplicate_automatic_open(db):
    automatic_case(db,summarize=False)
    with pytest.raises(pg_errors.ForeignKeyViolation):
        with db:
            db.execute("INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source) VALUES(%s::uuid,%s::uuid,%s::uuid,'client','manual')",(A,str(uuid.uuid4()),CB))
    with pytest.raises(pg_errors.UniqueViolation):
        with db:
            db.execute("INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source) VALUES(%s::uuid,%s::uuid,%s::uuid,'client','manual')",(A,str(uuid.uuid4()),CA))


def test_ordinary_inbound_does_not_create_ticket(db,monkeypatch):
    seed_job(db)
    db.execute("UPDATE saas_ai_agent_settings SET auto_send_enabled=TRUE WHERE tenant_id=%s::uuid",(A,))
    db.execute("UPDATE saas_ai_agents SET mode='automatic' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,AGENT))
    db.execute("UPDATE saas_ai_agents SET scopes=%s::jsonb WHERE tenant_id=%s::uuid",(json.dumps([{'provider':'connect','channel_id':CA}]),A));db.commit()
    monkeypatch.setattr(connect_ai,'runtime_flag',lambda name:True)
    with patch.object(connect_ai,'allowed',return_value=True):
        assert connect_ai.enqueue(A,channel_id=CA,conversation_id='client',lead_id=41,message_id='ordinary',event_id='ordinary',text='Hello')==1
    assert store.listing(PROFILE)['tickets']==[]


def test_failed_route_check_rolls_back_handoff_and_creates_no_ticket(db):
    job=seed_job(db);job['channel_id']=CB
    with pytest.raises(TenantLinearError):actions.handoff(job,'Invalid channel')
    assert db.execute('SELECT state FROM saas_ai_conversation_state')[0]['state']=='active';db.commit()
    assert store.listing(PROFILE)['tickets']==[]


def test_reopening_conflicting_automatic_ticket_returns_409(db):
    first=automatic_case(db,summarize=False)['ticket']['id']
    store.update(PROFILE,first,{'status':'resolved'})
    automatic_case(db,summarize=False)
    with pytest.raises(TenantLinearError) as caught:store.update(PROFILE,first,{'status':'waiting'})
    assert caught.value.status==409


def test_complete_ticket_is_idempotent_and_keeps_unconfirmed_outcome(db):
    request_id=str(uuid.uuid4())
    payload={'request_id':request_id,'lead_id':41,'channel_id':CA,'conversation_id':'client',
             'outcome':'recommendations_unknown','note':'Customer has not confirmed yet.','propose_knowledge':True}
    first=store.complete(PROFILE,payload)['ticket']
    second=store.complete(PROFILE,payload)['ticket']
    assert first['id']==second['id']
    assert first['status']=='resolved'
    assert first['completion_outcome']=='recommendations_unknown'
    assert first['completion_note']=='Customer has not confirmed yet.'
    assert first['knowledge_candidate_requested'] is True
    assert db.execute('SELECT count(*) AS n FROM saas_support_tickets WHERE tenant_id=%s::uuid',(A,))[0]['n']==1
    db.commit()


def test_complete_ticket_rejects_cross_tenant_and_idempotency_reuse(db):
    payload={'request_id':str(uuid.uuid4()),'lead_id':41,'channel_id':CA,'conversation_id':'client',
             'outcome':'resolved_confirmed','note':'','propose_knowledge':False}
    ticket=store.complete(PROFILE,payload)['ticket']
    with pytest.raises(TenantLinearError):store.complete({'tenant_id':B,'telegram_id':22},payload)
    altered={**payload,'outcome':'unresolved'}
    with pytest.raises(TenantLinearError):store.complete(PROFILE,altered)
    assert store.detail(PROFILE,ticket['id'])['ticket']['completion_outcome']=='resolved_confirmed'
    db.commit()


def test_ai_does_not_overwrite_employee_edits(db):
    cipher=config_company(db,assign_agent=True)
    output={k:'AI' for k in ('description','summary','suggestions','next_steps')}
    with patch.object(store,'summarize_created'):ticket=manual()['ticket']['id']
    def provider(*args,**kwargs):
        store.update(PROFILE,ticket,{'description':'Employee description','next_steps':'Check router'})
        return json.dumps(output),{}
    with patch.object(summary,'_fernet',return_value=cipher),patch.object(summary,'generate',side_effect=provider):
        summary.regenerate(PROFILE,ticket,regeneration_command(PROFILE,ticket))
    result=store.detail(PROFILE,ticket)['ticket']
    assert result['description']=='Employee description' and result['next_steps']=='Check router'
    assert result['summary']==''
    versions=store.detail(PROFILE,ticket)['summary_history']
    assert versions[0]['state']=='conflict' and versions[0]['proposal']['summary']=='AI'


def test_summary_platform_cap_never_calls_provider(db):
    seed_job(db)
    db.execute("UPDATE saas_ai_agents SET model='platform-test-model' WHERE tenant_id=%s::uuid",(A,));db.commit()
    with patch.object(store,'summarize_created'):ticket=manual()['ticket']['id']
    run=str(uuid.uuid4())
    db.execute("INSERT INTO saas_ai_agent_runs(tenant_id,id,agent_id,event_fingerprint,revision,model,state) VALUES(%s::uuid,%s::uuid,%s::uuid,'evt',1,'test','completed')",(A,run,AGENT))
    db.execute("INSERT INTO saas_ai_agent_token_usage(tenant_id,id,run_id,agent_id,model,total_tokens) VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,'test',10)",(A,str(uuid.uuid4()),run,AGENT));db.commit()
    with patch.object(summary,'choose_api_credential',return_value=('platform-key','platform')),patch.object(summary,'platform_model_allowed',return_value=True),patch.object(summary,'platform_token_limit',return_value=10),patch.object(summary,'generate') as provider:
        with pytest.raises(TenantLinearError) as error:
            summary.regenerate(PROFILE,ticket,regeneration_command(PROFILE,ticket))
        assert error.value.status==429
    provider.assert_not_called()
    assert store.detail(PROFILE,ticket)['ticket']['summary_state']=='pending'


def test_http_origin_identity_and_tenant_scope(db):
    import asyncio
    import logging
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from tenant_support_inbox_api import handler
    prepare_manual_developer()
    async def scenario():
        current=dict(PROFILE)
        app=web.Application()
        member=lambda _request:current
        app.router.add_route('GET','/tickets',handler(member,'https://crm.test',logging.getLogger(__name__),'tickets'))
        app.router.add_route('POST','/tickets',handler(member,'https://crm.test',logging.getLogger(__name__),'tickets'))
        app.router.add_route('GET','/tickets/{ticket_id}',handler(member,'https://crm.test',logging.getLogger(__name__),'ticket'))
        app.router.add_route('PATCH','/tickets/{ticket_id}',handler(member,'https://crm.test',logging.getLogger(__name__),'ticket'))
        async with TestClient(TestServer(app)) as client:
            data={'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Synthetic case description','lead_id':41,'expected_tenant_id':A,'expected_user_id':11,
              'assigned_developer_channel_id':CA,'assigned_developer_conversation_id':'synthetic-dev@g.us','developer_confirmed':True}
            assert (await client.post('/tickets',json=data)).status==403
            assert (await client.post('/tickets',headers={'Origin':'https://evil.test'},json=data)).status==403
            assert (await client.post('/tickets',headers={'Origin':'https://crm.test'},json={**data,'expected_tenant_id':B})).status==409
            response=await client.post('/tickets',headers={'Origin':'https://crm.test'},json=data)
            assert response.status==200
            ticket=(await response.json())['result']['ticket']['id']
            response=await client.get('/tickets/'+ticket)
            assert response.status==200 and response.headers['Cache-Control']=='no-store'
            current.update(tenant_id=B,telegram_id=22)
            assert (await client.get('/tickets/'+ticket)).status==404
            assert (await client.patch('/tickets/'+ticket,headers={'Origin':'https://crm.test'},json={'expected_tenant_id':B,'expected_user_id':22,'status':'resolved'})).status==404
    asyncio.run(scenario())


def test_case_card_and_journal_independently_authorize_exact_ticket_without_loading_transcript(db):
    import asyncio
    import logging
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from tenant_support_inbox_api import handler

    ticket=manual()['ticket']
    case_id=ticket['id']
    async def scenario():
        current=dict(PROFILE)
        app=web.Application()
        app.router.add_get('/tickets/{ticket_id}',handler(lambda _:current,'https://crm.test',logging.getLogger(__name__),'ticket'))
        async with TestClient(TestServer(app)) as client:
            path='/tickets/'+case_id
            scope={'expected_tenant_id':A,'expected_user_id':11,'case_activity':'1'}
            activity={'available':True,'events':[{'id':'exact-case-action'}],'omitted':False}
            with patch('tenant_support_case_activity.project',return_value=activity) as project, \
                 patch('tenant_support_case_context.messages',side_effect=AssertionError('No transcript reads')):
                response=await client.get(path,params={**scope,'defer_case_activity':'1'})
                assert response.status==200 and response.headers['Cache-Control']=='no-store'
                card=(await response.json())['result']
                assert card['ticket']['id']==case_id
                assert card['ticket']['description']=='Internet is down'
                assert card['activity_deferred'] is True and 'activity' not in card
                assert card['messages']==[]
                project.assert_not_called()
                with patch.object(store,'eligible_members',side_effect=AssertionError('No staff editor query')):
                    response=await client.get(path,params={**scope,'activity_only':'1'})
                assert response.status==200
                assert (await response.json())['result']=={'ticket_id':case_id,'activity':activity}
                assert str(project.call_args.args[3]['id'])==case_id and project.call_args.args[2]==A
                response=await client.get(path,params=scope)
                assert response.status==200 and (await response.json())['result']['activity']==activity
                assert project.call_count==2, 'legacy combined case metadata and journal remain supported'
                assert (await client.get(path,params={**scope,'defer_case_activity':'1','activity_only':'1'})).status==400
                assert (await client.get(path,params={**scope,'activity_only':'1','message_id':case_id})).status==400
                current.update(tenant_id=B,telegram_id=22)
                assert (await client.get(path,params={**scope,'activity_only':'1'})).status==409
                other={**scope,'expected_tenant_id':B,'expected_user_id':22}
                for mode in ('defer_case_activity','activity_only'):
                    assert (await client.get(path,params={**other,mode:'1'})).status==404
                assert project.call_count==2,'no denied request can run or reveal the case activity projection'
    asyncio.run(scenario())


def test_case_action_denial_identifies_verified_session(monkeypatch):
    import asyncio
    import logging
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    import tenant_operator_copilot as copilot
    import tenant_support_inbox_api as api

    def deny(_profile, _payload):
        raise TenantLinearError('Action not permitted.', 403)

    monkeypatch.setattr(copilot, 'format_case_description', deny)
    monkeypatch.setattr(api, 'create', deny)

    async def scenario():
        app = web.Application()
        origin = 'https://crm.test'
        member = lambda request: PROFILE if request.headers.get('X-Test-Session') else None
        app.router.add_post('/tickets', api.handler(member, origin, logging.getLogger(__name__), 'tickets'))
        app.router.add_post('/tickets/description',
                            api.handler(member, origin, logging.getLogger(__name__), 'ticket_description'))
        data = {'expected_tenant_id': PROFILE['tenant_id'], 'expected_user_id': PROFILE['telegram_id']}
        async with TestClient(TestServer(app)) as client:
            for path in ('/tickets/description', '/tickets'):
                headers = {'Origin': origin, 'X-Test-Session': 'active'}
                response = await client.post(path, headers=headers, json=data)
                assert response.status == 403 and (await response.json())['scope_verified'] is True
                response = await client.post(path, headers={'Origin': origin}, json=data)
                assert response.status == 403 and 'scope_verified' not in await response.json()
                response = await client.post(path, headers=headers, json={**data, 'expected_user_id': 999})
                assert response.status == 409 and 'scope_verified' not in await response.json()
                response = await client.post(path, headers={**headers, 'Origin': 'https://other.test'}, json=data)
                assert response.status == 403 and 'scope_verified' not in await response.json()

    asyncio.run(scenario())


def test_handoff_trigger_still_records_ticket_if_operator_won_state_race(db):
    job=seed_job(db)
    db.execute("UPDATE saas_ai_conversation_state SET state='human',reason='manager_replied'");db.commit()
    with patch.object(store,'summarize_created'):
        connect_ai.finish_sent_after_reply_handoff(job,{'run_id':str(uuid.uuid4())},'msg-sent')
    assert len(store.listing(PROFILE)['tickets'])==1
    assert db.execute('SELECT reason FROM saas_ai_conversation_state')[0]['reason']=='manager_replied';db.commit()


def test_last_message_time_includes_outbound_messages(db):
    ticket=manual()['ticket']['id']
    db.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,happened_at) VALUES(%s::uuid,%s::uuid,41,'later-outgoing',%s,'outgoing','Checking','2099-01-01T00:00:00Z')",(str(uuid.uuid4()),A,'connect:'+CA));db.commit()
    assert store.listing(PROFILE)['tickets'][0]['last_message_at'].startswith('2099-01-01')


@pytest.fixture
def cold_simulation_db(db):
    # A second, entirely isolated PostgreSQL/WASM database, with the mandatory
    # core schema committed but no optional simulation tables.
    other=Database()
    try:
        schema.ensure_schema(other);other.commit()
        assert other.execute("SELECT to_regclass('saas_ai_simulation_configs') AS present")[0]['present'] is None
        other.commit()
        yield other
    finally:
        other.rollback()
        other.process.stdin.close();other.process.wait(timeout=10)


def test_simulation_ready_hint_from_other_database_cannot_skip_bootstrap(db,cold_simulation_db,monkeypatch):
    monkeypatch.setattr(simulation_schema,'_ready',False)
    simulation_schema.ensure_schema(db);db.commit()
    monkeypatch.setattr(simulation_schema,'_ready',True)
    db=cold_simulation_db
    simulation_schema.ensure_schema(db)
    assert db.execute("SELECT to_regclass('saas_ai_simulation_configs') AS present")[0]['present']
    from tenant_ai_unused_archive import fences_ready
    with db.cursor() as cur:assert fences_ready(cur)
    db.commit()


def test_simulation_rolled_back_bootstrap_cannot_poison_next_attempt(cold_simulation_db,monkeypatch):
    db=cold_simulation_db
    monkeypatch.setattr(simulation_schema,'_ready',False)
    simulation_schema.ensure_schema(db)
    assert db.execute("SELECT to_regclass('saas_ai_simulation_configs') AS present")[0]['present']
    db.rollback()
    assert db.execute("SELECT to_regclass('saas_ai_simulation_configs') AS present")[0]['present'] is None
    db.commit()
    # The old implementation left _ready=True despite rolling back every table.
    assert simulation_schema._ready is True
    simulation_schema.ensure_schema(db)
    assert db.execute("SELECT to_regclass('saas_ai_simulation_configs') AS present")[0]['present']
    db.commit()


@pytest.mark.parametrize('warm_hint',[False,True])
def test_simulation_warm_schema_is_read_only_and_preserves_caller_transaction(db,monkeypatch,warm_hint):
    simulation_schema.ensure_schema(db);db.commit()
    monkeypatch.setattr(simulation_schema,'_ready',warm_hint)
    monkeypatch.setattr(platform_schema,'_schema_ready',False)
    original_query=db.query;statements=[]
    def observe(sql,params=()):
        statements.append(sql.lstrip().split(None,1)[0].upper())
        return original_query(sql,params)
    db.execute("UPDATE saas_connect_conversations SET contact_name='simulation-uncommitted' WHERE tenant_id=%s::uuid AND lead_id=41",(A,))
    monkeypatch.setattr(db,'query',observe)
    simulation_schema.ensure_schema(db)
    assert not set(statements)&{'ALTER','CREATE','DROP','DO','COMMIT'},statements
    assert not db.execute("SELECT mode FROM pg_locks WHERE pid=pg_backend_pid() AND (mode='AccessExclusiveLock' OR locktype='advisory')")
    db.rollback()
    assert db.execute('SELECT contact_name FROM saas_connect_conversations WHERE tenant_id=%s::uuid AND lead_id=41',(A,))[0]['contact_name']=='Client'
    db.commit()


@pytest.mark.parametrize('missing', ['context_snapshot','review_status','recheck_fk','live_index'])
def test_simulation_readiness_rechecks_existing_schema_and_rollback(db,monkeypatch,missing):
    simulation_schema.ensure_schema(db);db.commit()
    mutations={
        'context_snapshot':'ALTER TABLE saas_ai_simulation_runs DROP COLUMN context_snapshot',
        'review_status':'ALTER TABLE saas_ai_dashboard_issue_reviews DROP CONSTRAINT saas_ai_dashboard_issue_reviews_status_check',
        'recheck_fk':'ALTER TABLE saas_ai_simulation_queue DROP CONSTRAINT saas_ai_simulation_queue_recheck_run_fk',
        'live_index':'DROP INDEX saas_ai_simulation_queue_live_event_idx',
    }
    db.execute(mutations[missing]);db.commit()
    monkeypatch.setattr(simulation_schema,'_ready',True)
    try:
        assert not simulation_schema._schema_current(db)
        simulation_schema.ensure_schema(db)
        assert simulation_schema._schema_current(db)
        db.rollback()
        assert not simulation_schema._schema_current(db)
        simulation_schema.ensure_schema(db);db.commit()
        assert simulation_schema._schema_current(db)
    finally:
        db.rollback();simulation_schema.ensure_schema(db);db.commit()


def seed_simulation(db, *, enabled=True, channel=CA, conversation='client', lead_id=41, group=False):
    simulation_schema._ready=False
    simulation_schema.ensure_schema(db)
    db.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s::uuid,'connect','connected') ON CONFLICT DO NOTHING",(A,))
    db.execute("INSERT INTO saas_ai_agent_settings(tenant_id,enabled,emergency_stop,auto_send_enabled) VALUES(%s::uuid,TRUE,FALSE,FALSE) ON CONFLICT(tenant_id) DO UPDATE SET enabled=TRUE,emergency_stop=FALSE,auto_send_enabled=FALSE",(A,))
    db.execute("INSERT INTO saas_ai_agents(id,tenant_id,name,created_by,enabled,mode,role,scopes,expert_policy,model,instructions) VALUES(%s::uuid,%s::uuid,'Simulation Primary',11,TRUE,'automatic','primary',%s::jsonb,'{}'::jsonb,'test-model','Answer from evidence only')",(AGENT,A,json.dumps([{'provider':'connect','channel_id':channel,'allow_group_messages':group}])))
    db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at) VALUES(%s::uuid,%s::uuid,%s,%s,'Simulation client',now()) ON CONFLICT DO NOTHING",(A,channel,conversation,lead_id))
    db.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,author_name,body,message_type) VALUES(%s::uuid,%s::uuid,%s,%s,%s,'incoming','Client','Simulation question','text') ON CONFLICT DO NOTHING",(str(uuid.uuid4()),A,lead_id,'connect:'+('group-message' if group else 'simulation-message'),'connect:'+channel))
    db.execute("INSERT INTO saas_ai_simulation_configs(tenant_id,enabled,agent_id,channel_ids,conversation_ids,starts_at,token_budget,message_limit,max_parallel,max_calls_per_event,max_output_tokens) VALUES(%s::uuid,%s,%s::uuid,%s::jsonb,'[]'::jsonb,now()-interval '1 minute',20000,10,1,3,128)",(A,enabled,AGENT,json.dumps([channel])))
    row=db.execute("SELECT id FROM saas_crm_messages WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND channel=%s ORDER BY created_at DESC LIMIT 1",(A,lead_id,'connect:'+channel))[0]
    db.commit()
    return str(row['id'])


def queue_simulation(db, *, tenant=A, channel=CA, source, event='new-message',conversation='client',lead_id=41):
    with db.cursor() as cur:
        result=simulation.enqueue_inbound(cur,tenant_id=tenant,channel_id=channel,
            conversation_id=conversation,lead_id=lead_id,source_message_id=source,
            source_event_id=event,occurred_at=None)
    db.commit()
    return result


def seed_simulation_run(db, *, outcome='virtual_reply', events=None, refs=None):
    source=seed_simulation(db)
    queue_id=str(uuid.uuid4())
    db.execute('''INSERT INTO saas_ai_simulation_queue(id,tenant_id,channel_id,conversation_id,lead_id,source_message_id,
        source_event_id,event_fingerprint,state,completed_at)
        VALUES(%s::uuid,%s::uuid,%s::uuid,'client',41,%s::uuid,'demo-event','demo-fingerprint','completed',now())''',
        (queue_id,A,CA,source))
    run_id=str(uuid.uuid4())
    db.execute('''INSERT INTO saas_ai_simulation_runs( id,tenant_id,queue_id,channel_id,conversation_id,source_message_id,
        primary_agent_id,outcome,virtual_reply,events,knowledge_refs,total_tokens)
        VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,'client',%s::uuid,%s::uuid,%s,'Virtual draft',%s::jsonb,%s::jsonb,17)''',
        (run_id,A,queue_id,CA,source,AGENT,outcome,json.dumps(events or []),json.dumps(refs or [])))
    db.commit()
    return run_id,source,queue_id


def test_simulation_schema_defaults_off_and_is_tenant_scoped(db,monkeypatch):
    source=seed_simulation(db,enabled=False)
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name!='AI_SIMULATION_ENABLED')
    assert simulation.enqueue_inbound(db,tenant_id=A,channel_id=CA,conversation_id='client',lead_id=41,
        source_message_id=source,source_event_id='new-message',occurred_at=None) is False
    assert db.execute('SELECT count(*) AS n FROM saas_ai_simulation_queue')[0]['n']==0
    assert simulation.list_runs(PROFILE)==[]


def test_simulation_public_config_is_json_serializable_with_psycopg_uuids():
    from tenant_ai_simulation_engine import _public_config
    config=_public_config({'tenant_id':uuid.UUID(A),'agent_id':uuid.UUID(AGENT),'channel_ids':[CA],
        'conversation_ids':[],'enabled':False,'emergency_stop':False,'state':'stopped','token_budget':0,
        'message_limit':0,'max_parallel':1,'max_calls_per_event':3,'max_output_tokens':800,
        'starts_at':None,'ends_at':None,'updated_at':None})
    encoded=json.dumps(config)
    assert str(uuid.UUID(AGENT)) in encoded and 'tenant_id' not in config


def test_simulation_public_runs_are_json_serializable_with_psycopg_uuids():
    from tenant_ai_simulation_engine import _public_run
    item=_public_run({'id':uuid.uuid4(),'queue_id':uuid.uuid4(),'channel_id':uuid.uuid4(),
        'conversation_id':'client@g.us','primary_agent_id':uuid.UUID(AGENT),
        'recheck_of_run_id':uuid.uuid4(),'created_at':Timestamp('2026-10-22T12:00:00Z'),
        'outcome':'virtual_reply','events':[]})
    assert json.loads(json.dumps(item))['conversation_id']=='client@g.us'


def test_simulation_inbound_queue_dedupes_and_tenant_fences(db,monkeypatch):
    source=seed_simulation(db)
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    assert queue_simulation(db,source=source)
    assert not queue_simulation(db,source=source)
    assert not queue_simulation(db,tenant=B,source=source,event='foreign-tenant')
    assert db.execute('SELECT count(*) AS n FROM saas_ai_simulation_queue WHERE tenant_id=%s::uuid',(A,))[0]['n']==1
    assert db.execute('SELECT count(*) AS n FROM saas_ai_simulation_queue WHERE tenant_id=%s::uuid',(B,))[0]['n']==0


def test_simulation_admission_enforces_message_limit_before_queueing(db,monkeypatch):
    first=seed_simulation(db)
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    db.execute("UPDATE saas_ai_simulation_configs SET message_limit=1 WHERE tenant_id=%s::uuid",(A,));db.commit()
    assert queue_simulation(db,source=first,event='first')
    second=str(uuid.uuid4())
    db.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,author_name,body,message_type) VALUES(%s::uuid,%s::uuid,41,'connect:second-message',%s,'incoming','Client','Another question','text')",
               (second,A,'connect:'+CA));db.commit()
    assert not queue_simulation(db,source=second,event='second')
    assert db.execute("SELECT count(*) AS n FROM saas_ai_simulation_queue WHERE tenant_id=%s::uuid",(A,))[0]['n']==1


def test_simulation_claims_only_one_message_per_dialog_at_a_time(db,monkeypatch):
    source=seed_simulation(db)
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    assert queue_simulation(db,source=source,event='first')
    second=str(uuid.uuid4())
    db.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,author_name,body,message_type) VALUES(%s::uuid,%s::uuid,41,'connect:second-message',%s,'incoming','Client','One more question','text')",
               (second,A,'connect:'+CA));db.commit()
    assert queue_simulation(db,source=second,event='second')
    first_claim=simulation.claim_next()
    assert first_claim
    assert simulation.claim_next() is None
    simulation._complete(first_claim,'skipped',stop_reason='test_complete')
    assert simulation.claim_next()


def test_simulation_recovers_only_work_interrupted_before_provider(db,monkeypatch):
    source=seed_simulation(db)
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    assert queue_simulation(db,source=source)
    first=simulation.claim_next();assert first and first['attempts']==1
    db.execute("UPDATE saas_ai_simulation_queue SET lease_until=now()-interval '1 second' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,first['id']));db.commit()
    recovered=simulation.claim_next()
    assert recovered and recovered['id']==first['id'] and recovered['attempts']==2
    assert recovered['provider_started_at'] is None


def test_simulation_accepts_manual_primary_without_changing_real_mode(db,monkeypatch):
    source=seed_simulation(db)
    _enable_spend_budget(db, monkeypatch)
    monkeypatch.setenv('AI_MODEL_PRICES_MICROUSD_PER_MILLION', json.dumps({'test-model': {'input': 1_000_000, 'output': 2_000_000}}))
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    assert queue_simulation(db,source=source)
    monkeypatch.setattr(actions,'enabled_triggers',lambda *_: [])
    monkeypatch.setattr(run_store,'knowledge_context',lambda *_a,**_k: [])
    def credentials(*_args):
        db.execute("UPDATE saas_ai_agents SET mode='manual' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,AGENT));db.commit()
        return 'mock-key','test-model','company',{}
    monkeypatch.setattr(simulation,'_provider_credentials',credentials)
    monkeypatch.setattr('tenant_chat_ai_provider.generate',lambda *_a,**_k: ('Virtual draft',{'total_tokens':7}))
    job=simulation.claim_next()
    assert simulation.process(job)
    run=simulation.list_runs(PROFILE)[0]
    assert run['outcome']=='virtual_reply' and run['sent'] is False
    assert db.execute("SELECT mode FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,AGENT))[0]['mode']=='manual'
    assert db.execute("SELECT kind,state FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid",(A,))[0] == {'kind':'simulation_primary','state':'settled'}


def test_simulation_executor_records_virtual_reply_and_has_no_live_effects(db,monkeypatch):
    source=seed_simulation(db)
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    assert queue_simulation(db,source=source)
    monkeypatch.setattr(actions,'enabled_triggers',lambda *_: [])
    monkeypatch.setattr(run_store,'knowledge_context',lambda *_args,**_kwargs: [])
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: ('mock-key','test-model','company',{}))
    calls=[]
    def fake_generate(*args,**kwargs):
        calls.append((args,kwargs))
        return 'Please share the order number so I can check this.',{'input_tokens':25,'output_tokens':12,'total_tokens':37}
    monkeypatch.setattr('tenant_chat_ai_provider.generate',fake_generate)
    import tenant_connect_transport as transport
    monkeypatch.setattr(transport,'send_ai_reply_if_active',lambda *_a,**_k: pytest.fail('Simulation attempted an external send'))
    before={table:db.execute(f'SELECT count(*) AS n FROM {table}')[0]['n'] for table in
            ('saas_crm_messages','saas_crm_deals','saas_crm_tasks','saas_support_tickets',
             'saas_tenant_notifications','saas_ai_agent_jobs','saas_ai_conversation_state','saas_ai_group_coordination')}
    job=simulation.claim_next()
    assert job and job['tenant_id']==A
    assert simulation.process(job)
    run=simulation.list_runs(PROFILE)[0]
    assert len(calls)==1,json.dumps(run,default=str)
    assert run['outcome']=='virtual_reply' and run['sent'] is False
    assert run['virtual_reply'].startswith('Please share')
    snapshot=db.execute('SELECT context_snapshot FROM saas_ai_simulation_runs WHERE id=%s::uuid',(run['id'],))[0]['context_snapshot']
    assert snapshot[-1]['role']=='client' and snapshot[-1]['author_type']=='customer'
    state=db.execute("SELECT session_started_at,virtual_state FROM saas_ai_simulation_dialog_state WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id='client'",(A,CA))[0]
    assert state['virtual_state']['sent'] is False and state['virtual_state']['last_reply']==run['virtual_reply']
    assert db.execute("SELECT count(*) AS n FROM saas_ai_simulation_dialog_state WHERE tenant_id=%s::uuid",(B,))[0]['n']==0
    after={table:db.execute(f'SELECT count(*) AS n FROM {table}')[0]['n'] for table in before}
    assert after==before
    assert db.execute("SELECT sum(actual_tokens) AS n FROM saas_ai_simulation_usage WHERE tenant_id=%s::uuid",(A,))[0]['n']==37


def test_simulation_next_synthetic_turn_receives_prior_virtual_state(db,monkeypatch):
    """Only the preceding virtual result in this simulation session is reused."""
    source=seed_simulation(db)
    _enable_spend_budget(db,monkeypatch)
    monkeypatch.setenv('AI_MODEL_PRICES_MICROUSD_PER_MILLION', json.dumps({'test-model': {'input': 1_000_000, 'output': 2_000_000}}))
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    monkeypatch.setattr(actions,'enabled_triggers',lambda *_: [])
    monkeypatch.setattr(run_store,'knowledge_context',lambda *_args,**_kwargs: [])
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: ('mock-key','test-model','company',{}))
    prior_states=[]
    def fake_generate(*_args,**kwargs):
        prior_states.append(kwargs['extra_context']['prior_simulation_state'])
        return f'Synthetic draft {len(prior_states)}',{'total_tokens':7}
    monkeypatch.setattr('tenant_chat_ai_provider.generate',fake_generate)

    assert queue_simulation(db,source=source,event='synthetic-first')
    assert simulation.process(simulation.claim_next())
    second=str(uuid.uuid4())
    db.execute("INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,author_name,body,message_type) VALUES(%s::uuid,%s::uuid,41,'connect:synthetic-second',%s,'incoming','Synthetic client','Synthetic follow-up','text')",
               (second,A,'connect:'+CA));db.commit()
    assert queue_simulation(db,source=second,event='synthetic-second')
    assert simulation.process(simulation.claim_next())

    assert prior_states[0]=={}
    assert prior_states[1]=={'outcome':'virtual_reply','last_reply':'Synthetic draft 1',
                             'stop_reason':'','sent':False}
    state=db.execute("SELECT virtual_state FROM saas_ai_simulation_dialog_state WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id='client'",(A,CA))[0]['virtual_state']
    assert state['source_message_id']==second and state['last_reply']=='Synthetic draft 2'
    assert not db.execute("SELECT 1 FROM saas_ai_simulation_dialog_state WHERE tenant_id=%s::uuid",(B,))


@pytest.mark.parametrize('action,expected_outcome,event_type',[
    ('stop','virtual_stop',None),('handoff','virtual_stop','virtual_handoff'),
    ('create_task','virtual_stop','virtual_employee_request'),('clarify','virtual_reply',None),
])
def test_simulation_virtualizes_no_answer_action_without_live_side_effects(db,monkeypatch,action,expected_outcome,event_type):
    source=seed_simulation(db)
    policy={'enabled':True,'action':action,'fallback_action':'handoff','max_clarifications':1,'stop_reply':''}
    db.execute("UPDATE saas_ai_agents SET response_policy=%s::jsonb WHERE tenant_id=%s::uuid AND id=%s::uuid",
               (json.dumps(policy),A,AGENT));db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    assert queue_simulation(db,source=source)
    monkeypatch.setattr(actions,'enabled_triggers',lambda *_: [])
    monkeypatch.setattr(run_store,'knowledge_context',lambda *_args,**_kwargs: [])
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: pytest.fail('no-answer stop must not make an AI call'))
    monkeypatch.setattr('tenant_chat_ai_provider.generate',lambda *_a,**_k: pytest.fail('no-answer stop must not call the provider'))
    before={table:db.execute(f'SELECT count(*) AS n FROM {table}')[0]['n'] for table in
            ('saas_crm_messages','saas_crm_deals','saas_crm_tasks','saas_support_tickets',
             'saas_tenant_notifications','saas_ai_agent_jobs','saas_ai_conversation_state','saas_ai_group_coordination')}
    assert simulation.process(simulation.claim_next())
    run=simulation.list_runs(PROFILE)[0]
    assert run['outcome']==expected_outcome and run['virtual_stop_reason']==f'no_answer_{action}'
    assert {'type':'virtual_no_answer_action','action':action,'reason':'missing_knowledge','executed':False} in run['events']
    if event_type: assert any(event.get('type')==event_type and event.get('executed') is False for event in run['events'])
    after={table:db.execute(f'SELECT count(*) AS n FROM {table}')[0]['n'] for table in before}
    assert after==before


def test_simulation_calls_only_explicitly_allowed_expert_and_accounts_tokens(db,monkeypatch):
    source=seed_simulation(db)
    expert=str(uuid.uuid4())
    db.execute("INSERT INTO saas_ai_agents(id,tenant_id,name,created_by,enabled,mode,role,scopes,expert_policy,model,instructions) VALUES(%s::uuid,%s::uuid,'Internal Expert',11,TRUE,'manual','expert','[]'::jsonb,%s::jsonb,'expert-test-model','Internal analysis only')",
               (expert,A,json.dumps({'internal':True,'allowed_primary_ids':[AGENT],'tools':[]})))
    db.execute("UPDATE saas_ai_agents SET expert_policy=%s::jsonb WHERE tenant_id=%s::uuid AND id=%s::uuid",
               (json.dumps({'expert_agent_id':expert}),A,AGENT));db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    db.execute("INSERT INTO saas_ai_agent_triggers(tenant_id,id,agent_id,name,trigger_type,condition,actions,enabled) VALUES(%s::uuid,%s::uuid,%s::uuid,'Ask expert','phrase',%s::jsonb,'[\"call_expert\"]'::jsonb,TRUE)",
               (A,str(uuid.uuid4()),AGENT,json.dumps({'phrase':'Simulation','expert_agent_ids':[expert]})));db.commit()
    monkeypatch.setattr(run_store,'knowledge_context',lambda *_a,**_k: [])
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: ('mock-key','test-model','company',{}))
    calls=[]
    def fake_generate(_key,_model,mode,*_args,**_kwargs):
        calls.append(mode)
        if mode=='expert':
            return json.dumps({'cause':'unknown','evidence':[],'confidence':'low','safe_actions':[],
                'additional_information':'Check the order status.','requires_human':False,'ticket_summary':'New customer inquiry.'}),{'total_tokens':19}
        return 'I can check the order status for you.',{'total_tokens':31}
    monkeypatch.setattr('tenant_chat_ai_provider.generate',fake_generate)
    assert queue_simulation(db,source=source)
    assert simulation.process(simulation.claim_next())
    run=simulation.list_runs(PROFILE)[0]
    assert calls==['expert','reply'],json.dumps(run,default=str)
    assert run['outcome']=='virtual_reply' and len(run['expert_results'])==1
    assert db.execute("SELECT sum(actual_tokens) AS n FROM saas_ai_simulation_usage WHERE tenant_id=%s::uuid",(A,))[0]['n']==50


def test_simulation_executor_blocks_ambiguous_primary_before_provider(db,monkeypatch):
    source=seed_simulation(db)
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    assert queue_simulation(db,source=source)
    second=str(uuid.uuid4())
    db.execute("INSERT INTO saas_ai_agents(id,tenant_id,name,created_by,enabled,mode,role,scopes,expert_policy,model) VALUES(%s::uuid,%s::uuid,'Second Primary',11,TRUE,'automatic','primary',%s::jsonb,'{}'::jsonb,'test-model')",(second,A,json.dumps([{'provider':'connect','channel_id':CA,'allow_group_messages':False}])))
    db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    monkeypatch.setattr(actions,'enabled_triggers',lambda *_: [])
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: pytest.fail('Ambiguous simulation reached credentials'))
    job=simulation.claim_next()
    assert simulation.process(job)
    run=simulation.list_runs(PROFILE)[0]
    assert run['outcome']=='blocked',json.dumps(run,default=str)
    assert run['virtual_stop_reason']=='primary_not_unique_or_scope_mismatch'


def test_simulation_enable_requires_explicit_start_confirmation(db,monkeypatch):
    seed_simulation(db,enabled=False)
    # A Simulation run is virtual: the primary remains Manual for real
    # conversations and does not acquire an Active-mode send capability.
    db.execute("UPDATE saas_ai_agents SET mode='manual' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,AGENT));db.commit()
    db.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s::uuid,'connect','connected') ON CONFLICT DO NOTHING",(A,));db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name in {'AI_SIMULATION_ENABLED','AI_AGENTS_ENABLED'})
    base={'enabled':True,'agent_id':AGENT,'channel_ids':[CA],'conversation_ids':[],
          'token_budget':10000,'message_limit':10,'max_parallel':1,'max_calls_per_event':2,
          'max_output_tokens':128}
    with pytest.raises(TenantLinearError):simulation.save_config(PROFILE,base)
    with pytest.raises(TenantLinearError):simulation.save_config(PROFILE,{**base,'enabled':'true','confirm_start':True})
    saved=simulation.save_config(PROFILE,{**base,'confirm_start':True})
    assert saved['enabled'] is True and saved['starts_at']
    assert saved['runtime_enabled'] is True
    assert db.execute("SELECT mode FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,AGENT))[0]['mode']=='manual'
    foreign=simulation.read_config({'tenant_id':B,'telegram_id':22})
    assert foreign['enabled'] is False and foreign['agent_id'] is None and foreign['channel_ids']==[]


def test_simulation_api_requires_same_origin_and_explicit_tenant(db,monkeypatch):
    import asyncio,logging
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from tenant_ai_simulation_api import handler
    seed_simulation(db,enabled=False)
    db.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s::uuid,'connect','connected') ON CONFLICT DO NOTHING",(A,));db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name in {'AI_SIMULATION_ENABLED','AI_AGENTS_ENABLED'})
    async def scenario():
        app=web.Application();app.router.add_route('GET','/settings',handler(lambda _r:PROFILE,'https://crm.test',logging.getLogger('test'),'settings'))
        app.router.add_route('PATCH','/settings',handler(lambda _r:PROFILE,'https://crm.test',logging.getLogger('test'),'settings'))
        async with TestClient(TestServer(app)) as client:
            assert (await client.get('/settings')).status==200
            payload={'expected_tenant_id':A,'expected_user_id':11,'enabled':True,'confirm_start':True,
                'agent_id':AGENT,'channel_ids':[CA],'conversation_ids':[],'token_budget':10000,'message_limit':5,
                'max_parallel':1,'max_calls_per_event':2,'max_output_tokens':128}
            assert (await client.patch('/settings',json=payload)).status==403
            assert (await client.patch('/settings',headers={'Origin':'https://crm.test'},json={**payload,'expected_tenant_id':B})).status==409
            response=await client.patch('/settings',headers={'Origin':'https://crm.test'},json=payload)
            assert response.status==200 and (await response.json())['result']['enabled'] is True
    asyncio.run(scenario())


def test_simulation_emergency_stop_fences_queued_and_pre_provider_work(db,monkeypatch):
    source=seed_simulation(db)
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name in {'AI_SIMULATION_ENABLED','AI_AGENTS_ENABLED'})
    assert queue_simulation(db,source=source)
    saved=simulation.save_config(PROFILE,{'emergency_stop':True})
    assert saved['emergency_stop'] is True
    assert db.execute("SELECT state,error_code FROM saas_ai_simulation_queue WHERE tenant_id=%s::uuid",(A,))[0]=={'state':'skipped','error_code':'emergency_stop'}
    assert simulation.claim_next() is None


def test_simulation_unknown_provider_outcome_is_not_retried(db,monkeypatch):
    source=seed_simulation(db)
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name in {'AI_SIMULATION_ENABLED','AI_AGENTS_ENABLED'})
    assert queue_simulation(db,source=source)
    queue=db.execute('SELECT id FROM saas_ai_simulation_queue WHERE tenant_id=%s::uuid',(A,))[0]['id']
    db.execute("UPDATE saas_ai_simulation_queue SET state='processing',lease_token=%s::uuid,lease_until=now()-interval '1 second',provider_started_at=now()-interval '4 minutes' WHERE id=%s::uuid",(str(uuid.uuid4()),queue))
    db.execute("INSERT INTO saas_ai_simulation_usage(tenant_id,queue_id,call_no,agent_id,call_kind,reserved_tokens,state) VALUES(%s::uuid,%s::uuid,1,%s::uuid,'primary',100,'reserved')",(A,queue,AGENT));db.commit()
    assert simulation.claim_next() is None
    assert db.execute("SELECT state,error_code FROM saas_ai_simulation_queue WHERE id=%s::uuid",(queue,))[0]=={'state':'unknown','error_code':'provider_result_unknown'}
    assert db.execute("SELECT state FROM saas_ai_simulation_usage WHERE queue_id=%s::uuid",(queue,))[0]['state']=='unknown'


def test_simulation_skips_event_already_claimed_by_active_mode(db,monkeypatch):
    source=seed_simulation(db)
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name in {'AI_SIMULATION_ENABLED','AI_AGENTS_ENABLED'})
    assert queue_simulation(db,source=source)
    fingerprint=simulation._event_fingerprint('new-message')
    db.execute("INSERT INTO saas_tenant_webhook_events(tenant_id,fingerprint,provider,event_type,payload,state) VALUES(%s::uuid,%s,'connect','incoming_message','{}'::jsonb,'completed')",(A,fingerprint))
    db.execute("INSERT INTO saas_ai_agent_jobs(tenant_id,agent_id,provider,conversation_id,chat_id,channel_id,lead_id,event_fingerprint,talk_id,due_at,state) VALUES(%s::uuid,%s::uuid,'connect','client','client',%s,41,%s,'',now(),'sent')",(A,AGENT,CA,fingerprint));db.commit()
    monkeypatch.setattr(actions,'enabled_triggers',lambda *_: [])
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: pytest.fail('Active-owned event must not call provider again'))
    job=simulation.claim_next()
    assert simulation.process(job)
    run=simulation.list_runs(PROFILE)[0]
    assert run['outcome']=='skipped' and run['virtual_stop_reason']=='active_mode_already_processed'


def test_simulation_does_not_overlap_active_work_on_same_dialog(db,monkeypatch):
    source=seed_simulation(db)
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    assert queue_simulation(db,source=source)
    active_fingerprint=simulation._event_fingerprint('other-active-event')
    db.execute("INSERT INTO saas_tenant_webhook_events(tenant_id,fingerprint,provider,event_type,payload,state) VALUES(%s::uuid,%s,'connect','incoming_message','{}'::jsonb,'processing')",(A,active_fingerprint))
    db.execute("INSERT INTO saas_ai_agent_jobs(tenant_id,agent_id,provider,conversation_id,chat_id,channel_id,lead_id,event_fingerprint,talk_id,due_at,state) VALUES(%s::uuid,%s::uuid,'connect','client','client',%s,41,%s,'',now(),'processing')",(A,AGENT,CA,active_fingerprint));db.commit()
    monkeypatch.setattr(actions,'enabled_triggers',lambda *_: [])
    monkeypatch.setattr(run_store,'knowledge_context',lambda *_a,**_k: [])
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: ('mock-key','test-model','company',{}))
    monkeypatch.setattr('tenant_chat_ai_provider.generate',lambda *_a,**_k: pytest.fail('Concurrent Active dialog reached provider'))
    assert simulation.process(simulation.claim_next())
    run=simulation.list_runs(PROFILE)[0]
    assert run['outcome']=='blocked' and run['virtual_stop_reason']=='simulation_stopped_before_provider'


def test_simulation_respects_legacy_channel_quarantine(db,monkeypatch):
    source=seed_simulation(db)
    db.execute("INSERT INTO saas_ai_conversation_state(tenant_id,provider,channel_id,conversation_id,agent_id,state,reason,revision) VALUES(%s::uuid,'connect','','client',%s::uuid,'active','legacy',1)",(A,AGENT));db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    assert queue_simulation(db,source=source)
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: pytest.fail('Ambiguous legacy route reached credentials'))
    assert simulation.process(simulation.claim_next())
    run=simulation.list_runs(PROFILE)[0]
    assert run['outcome']=='blocked' and run['virtual_stop_reason']=='legacy_channel_ambiguous'


def test_simulation_marks_unavailable_audio_with_specific_reason_without_provider_call(db,monkeypatch):
    source=seed_simulation(db)
    db.execute("UPDATE saas_crm_messages SET body='',message_type='audio' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,source));db.commit()
    db.execute('''INSERT INTO saas_ai_conversation_state
        (tenant_id,provider,channel_id,conversation_id,agent_id,state,reason,revision)
        VALUES(%s::uuid,'connect',%s,'client',%s::uuid,'human','manager_replied',1)''',(A,CA,AGENT));db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name in {'AI_SIMULATION_ENABLED','AI_AGENTS_ENABLED'})
    assert queue_simulation(db,source=source)
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: pytest.fail('Unavailable media reached provider'))
    job=simulation.claim_next()
    assert simulation.process(job)
    run=simulation.list_runs(PROFILE)[0]
    assert run['outcome']=='unsupported'
    assert run['virtual_stop_reason']=='simulation_audio_attachment_missing'
    assert {'type':'simulation_unsupported','reason':'media_context_unavailable',
            'detail':'simulation_audio_attachment_missing','message_type':'audio','executed':False} in run['events']
    assert {'type':'active_mode_stop_observed','reason':'conversation_human_or_paused',
            'live_state':'human','executed':False} in run['events']


@pytest.mark.parametrize('message_type,body,reason',[
    ('audio','','simulation_audio_attachment_missing'),
    ('image','','simulation_image_attachment_missing'),
    ('document','','simulation_document_attachment_missing'),
    ('sticker','','simulation_media_type_unsupported'),
])
def test_simulation_media_context_is_persisted_or_explicitly_unavailable(message_type,body,reason):
    text,event=simulation._source_media_context({'message_type':message_type,'body':body})
    assert text=='' and event['detail']==reason and event['executed'] is False
    text,event=simulation._source_media_context({'message_type':message_type,'body':'Saved safe context'})
    assert text=='Saved safe context'
    assert event=={'type':'media_context_available','message_type':message_type,
                   'source':'persisted_message_text','executed':False}


@pytest.mark.parametrize('source,reason',[
    ({'message_type':'audio','body':'','raw':{'voice_transcription':{'status':'failed'},'media_url':'https://private.example/a'}},'simulation_audio_transcription_failed'),
    ({'message_type':'audio','body':'','raw':{'voice_transcription':{'status':'completed'},'media_url':'https://private.example/a'}},'simulation_audio_transcript_empty'),
    ({'message_type':'audio','body':'','raw':{'media_url':'https://private.example/a'}},'simulation_audio_transcription_not_requested'),
    ({'message_type':'image','body':'','raw':{'media_status':'expired','media_url':'https://private.example/a'}},'simulation_media_url_expired'),
    ({'message_type':'image','body':'','raw':{'media_url':'https://private.example/a'}},'simulation_image_analysis_not_requested'),
])
def test_simulation_media_reason_uses_only_persisted_metadata(source,reason):
    text,event=simulation._source_media_context(source)
    assert text=='' and event['detail']==reason and event['executed'] is False


@pytest.mark.parametrize('message_type,body',[
    ('text','Müştəri yenidən yazıb: vəziyyəti yoxlayın.'),
    ('image','Müştərinin şəkil üçün əlavə etdiyi izah.'),
    ('audio','Müştəri səs yazısında vəziyyətin yoxlanmasını istəyir.'),
])
def test_simulation_observes_human_pause_and_keeps_virtual_processing(db,monkeypatch,message_type,body):
    """A prior staff reply stops Active, but never prevents virtual observation."""
    source=seed_simulation(db)
    db.execute('''INSERT INTO saas_crm_messages
        (id,tenant_id,kommo_lead_id,external_id,channel,direction,author_name,body,message_type,happened_at)
        VALUES(%s::uuid,%s::uuid,41,'connect:staff-reply',%s,'outgoing','Operator','Baxıram.', 'text',now()-interval '1 minute')''',
        (str(uuid.uuid4()),A,'connect:'+CA))
    db.execute("UPDATE saas_crm_messages SET body=%s,message_type=%s WHERE tenant_id=%s::uuid AND id=%s::uuid",
               (body,message_type,A,source))
    db.execute('''INSERT INTO saas_ai_conversation_state
        (tenant_id,provider,channel_id,conversation_id,agent_id,state,reason,revision)
        VALUES(%s::uuid,'connect',%s,'client',%s::uuid,'human','manager_replied',7)''',(A,CA,AGENT))
    db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda _name: True)
    assert queue_simulation(db,source=source,event='customer-follow-up-'+message_type)
    monkeypatch.setattr(actions,'enabled_triggers',lambda *_: [])
    monkeypatch.setattr(run_store,'knowledge_context',lambda *_args,**_kwargs: [])
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: ('mock-key','test-model','company',{}))
    provider_calls=[]
    monkeypatch.setattr('tenant_chat_ai_provider.generate',
        lambda *_args,**_kwargs: (provider_calls.append(message_type) or 'Virtual follow-up',
                                   {'input_tokens':11,'output_tokens':7,'total_tokens':18}))
    before=db.execute("SELECT state,reason,revision FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s AND conversation_id='client'",(A,CA))[0]
    assert simulation.process(simulation.claim_next())
    run=simulation.list_runs(PROFILE)[0]
    assert provider_calls==[message_type]
    assert run['outcome']=='virtual_reply' and run['sent'] is False
    assert {'type':'active_mode_stop_observed','reason':'conversation_human_or_paused',
            'live_state':'human','executed':False} in run['events']
    after=db.execute("SELECT state,reason,revision FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s AND conversation_id='client'",(A,CA))[0]
    assert after==before
    assert db.execute("SELECT count(*) AS n FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid",(A,))[0]['n']==0


def test_simulation_group_requires_live_group_authority_without_mutating_it(db,monkeypatch):
    group='12345@g.us';source=seed_simulation(db,conversation=group,lead_id=43,group=True)
    db.execute("INSERT INTO saas_ai_group_coordination(tenant_id,group_jid,assignments,reason) VALUES(%s::uuid,%s,'[]'::jsonb,'group_assignment_required') ON CONFLICT DO NOTHING",(A,group));db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name in {'AI_SIMULATION_ENABLED','AI_AGENTS_ENABLED'})
    assert queue_simulation(db,source=source,conversation=group,lead_id=43)
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: pytest.fail('Paused group reached provider'))
    job=simulation.claim_next()
    assert simulation.process(job)
    run=simulation.list_runs(PROFILE)[0]
    assert run['outcome']=='virtual_stop' and run['virtual_stop_reason']=='group_binding_paused'
    assert run['events'][-1]=={'type':'virtual_stop','reason':'group_binding_paused',
                                'policy':'group_binding_required','executed':False}
    assert db.execute("SELECT state,assignments FROM saas_ai_group_coordination WHERE tenant_id=%s::uuid AND group_jid=%s",(A,group))[0]['state']=='paused'


def test_simulation_group_jid_classification_does_not_treat_lid_as_a_group():
    assert group_coordination.group_jid('12345-67890@g.us')=='12345-67890@g.us'
    assert group_coordination.group_jid('12345@lid') is None


def test_simulation_group_active_binding_is_tenant_channel_and_primary_specific(db,monkeypatch):
    group='12345-67890@g.us'; source=seed_simulation(db,conversation=group,lead_id=43,group=True)
    # A valid Primary binding in another channel is never an implicit route.
    db.execute("""INSERT INTO saas_ai_group_coordination(tenant_id,group_jid,state,assignments,reason)
      VALUES(%s::uuid,%s,'active',%s::jsonb,'operator_agent_assigned')""",
      (A,group,json.dumps([{'agent_id':AGENT,'channel_id':CB}])))
    db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name in {'AI_SIMULATION_ENABLED','AI_AGENTS_ENABLED'})
    assert queue_simulation(db,source=source,conversation=group,lead_id=43)
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: pytest.fail('Mismatched group route reached provider'))
    assert simulation.process(simulation.claim_next())
    run=simulation.list_runs(PROFILE)[0]
    assert run['virtual_stop_reason']=='group_primary_channel_mismatch'
    assert db.execute("SELECT assignments FROM saas_ai_group_coordination WHERE tenant_id=%s::uuid AND group_jid=%s",(A,group))[0]['assignments'][0]['channel_id']==CB


def test_simulation_group_active_explicit_primary_can_run_without_mutating_binding(db,monkeypatch):
    group='12345-67891@g.us'; source=seed_simulation(db,conversation=group,lead_id=43,group=True)
    assignment=[{'agent_id':AGENT,'channel_id':CA,'priority':0}]
    db.execute("""INSERT INTO saas_ai_group_coordination(tenant_id,group_jid,state,assignments,reason)
      VALUES(%s::uuid,%s,'active',%s::jsonb,'operator_agent_assigned')""",(A,group,json.dumps(assignment)))
    db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name in {'AI_SIMULATION_ENABLED','AI_AGENTS_ENABLED'})
    assert queue_simulation(db,source=source,conversation=group,lead_id=43)
    monkeypatch.setattr(actions,'enabled_triggers',lambda *_: [])
    monkeypatch.setattr(run_store,'knowledge_context',lambda *_args,**_kwargs: [])
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: ('mock-key','test-model','company',{}))
    monkeypatch.setattr('tenant_chat_ai_provider.generate',lambda *_args,**_kwargs: ('Virtual group draft',{'input_tokens':11,'output_tokens':7,'total_tokens':18}))
    assert simulation.process(simulation.claim_next())
    run=simulation.list_runs(PROFILE)[0]
    assert run['outcome']=='virtual_reply' and run['sent'] is False
    assert db.execute("SELECT state,assignments FROM saas_ai_group_coordination WHERE tenant_id=%s::uuid AND group_jid=%s",(A,group))[0]=={'state':'active','assignments':assignment}


def test_simulation_token_budget_blocks_provider_call(db,monkeypatch):
    source=seed_simulation(db)
    db.execute("UPDATE saas_ai_simulation_configs SET token_budget=100 WHERE tenant_id=%s::uuid",(A,));db.commit()
    monkeypatch.setattr(simulation,'runtime_flag',lambda name: name in {'AI_SIMULATION_ENABLED','AI_AGENTS_ENABLED'})
    assert queue_simulation(db,source=source)
    monkeypatch.setattr(actions,'enabled_triggers',lambda *_: [])
    monkeypatch.setattr(run_store,'knowledge_context',lambda *_a,**_k: [])
    monkeypatch.setattr(simulation,'_provider_credentials',lambda *_: ('mock-key','test-model','company',{}))
    monkeypatch.setattr('tenant_chat_ai_provider.generate',lambda *_a,**_k: pytest.fail('Budget exhaustion reached paid provider'))
    job=simulation.claim_next();assert simulation.process(job)
    run=simulation.list_runs(PROFILE)[0]
    assert run['outcome']=='blocked' and run['virtual_stop_reason']=='simulation_budget_exhausted'
    assert db.execute("SELECT count(*) AS n FROM saas_ai_simulation_usage WHERE state IN ('reserved','succeeded','unknown')")[0]['n']==0


def test_simulation_executor_has_no_live_side_effect_imports():
    import ast
    tree=ast.parse((ROOT/'tenant_ai_simulation_engine.py').read_text(encoding='utf-8'))
    imports={node.module for node in ast.walk(tree) if isinstance(node,ast.ImportFrom)}
    imports.update(alias.name for node in ast.walk(tree) if isinstance(node,ast.Import) for alias in node.names)
    assert not any(name in imports for name in {'tenant_ai_agent_worker','tenant_connect_transport','tenant_chat_send_api','tenant_linear_tasks_api','tenant_ai_agent_actions.handoff'})
    calls={node.func.attr for node in ast.walk(tree) if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute)}
    assert not calls.intersection({'send','send_ai_reply','send_ai_reply_if_active','handoff','execute_matching_actions','create_task','move_stage','update_phone'})


def test_ai_dashboard_is_tenant_scoped_and_uses_recorded_values(db,monkeypatch):
    run_id,_source,_queue=seed_simulation_run(db,events=[{'type':'trigger_matched','trigger_id':'t1'}])
    fingerprint='case-extraction-not-active-job'
    db.execute("INSERT INTO saas_tenant_webhook_events(tenant_id,fingerprint,provider,event_type,payload,state) VALUES(%s::uuid,%s,'connect','knowledge_extraction','{}'::jsonb,'completed')",(A,fingerprint))
    db.execute("INSERT INTO saas_ai_agent_runs(tenant_id,id,agent_id,event_fingerprint,revision,model,state,result) VALUES(%s::uuid,%s::uuid,%s::uuid,%s,1,'local-preview','completed','{}'::jsonb)",(A,str(uuid.uuid4()),AGENT,fingerprint));db.commit()
    board=ai_dashboard.dashboard(PROFILE)
    assert [agent['id'] for agent in board['agents']]==[AGENT]
    assert board['simulation']['runs']==1 and board['simulation']['tokens']==17
    assert board['simulation']['trigger_matches']==1
    assert board['agents'][0]['active_runs']==0  # unrelated AI runs are not Active worker jobs
    assert all(item['tenant_id']==A for item in ai_dashboard.events(PROFILE,mode='simulation'))
    detail=ai_dashboard.simulation_run(PROFILE,run_id)
    assert detail['sent'] is False and 'tenant_id' not in detail
    json.dumps(detail)
    foreign={**PROFILE,'tenant_id':B,'telegram_id':22}
    assert ai_dashboard.events(foreign,mode='simulation')==[]
    with pytest.raises(TenantLinearError): ai_dashboard.simulation_run(foreign,run_id)


def test_ai_dashboard_issues_are_evidence_based_and_reviewable(db):
    run_id,_source,_queue=seed_simulation_run(db,events=[{'type':'expert_unavailable','reason':'expert_scope_denied'}],refs=[{'source_id':'synthetic-source'}])
    issues=ai_dashboard.issues(PROFILE)
    assert len(issues)==1 and issues[0]['category']=='expert_unavailable'
    assert issues[0]['status']=='new'
    result=ai_dashboard.review_issue(PROFILE,run_id,'expert_unavailable','in_review')
    assert result['status']=='in_review'
    assert ai_dashboard.issues(PROFILE)[0]['status']=='in_review'
    with pytest.raises(TenantLinearError): ai_dashboard.review_issue(PROFILE,run_id,'provider_result_unknown','confirmed')


def test_ai_dashboard_marks_possible_trigger_miss_as_review_prompt(db):
    run_id,_source,_queue=seed_simulation_run(db,events=[{'type':'trigger_checked','enabled_count':2,
        'matched':False,'possible_topic':'price'}],refs=[{'source_id':'demo-source'}])
    issues=ai_dashboard.issues(PROFILE)
    assert len(issues)==1 and issues[0]['category']=='possible_trigger_miss'
    assert 'not proof' in issues[0]['suggested_action'].lower()
    assert ai_dashboard.review_issue(PROFILE,run_id,'possible_trigger_miss','confirmed')['status']=='confirmed'


def test_ai_dashboard_recheck_is_tenant_scoped_and_idempotent(db,monkeypatch):
    run_id,_source,_queue=seed_simulation_run(db)
    monkeypatch.setattr('tenant_ai_agent_runtime_flags.enabled',lambda _name:True)
    first=ai_dashboard.enqueue_recheck(PROFILE,run_id,'request-123')
    second=ai_dashboard.enqueue_recheck(PROFILE,run_id,'request-123')
    assert first['queued'] and not first['idempotent']
    assert second['idempotent'] and first['queue_id']==second['queue_id']
    assert db.execute("SELECT count(*) AS n FROM saas_ai_simulation_queue WHERE tenant_id=%s::uuid AND recheck_of_run_id=%s::uuid",(A,run_id))[0]['n']==1
    foreign={**PROFILE,'tenant_id':B,'telegram_id':22}
    with pytest.raises(TenantLinearError): ai_dashboard.enqueue_recheck(foreign,run_id,'other-tenant')



def _enable_spend_budget(db, monkeypatch, cap=5_000_000):
    monkeypatch.setattr(spend_budget, '_connect', lambda: db)
    monkeypatch.setenv('AI_TENANT_SPEND_LIMITS_MICROUSD', json.dumps({A: cap, B: cap}))
    monkeypatch.setenv('AI_MODEL_PRICES_MICROUSD_PER_MILLION', json.dumps({
        'priced-model': {'input': 1_000_000, 'output': 2_000_000},
    }))
    spend_budget.ensure_schema(db)
    db.commit()


def test_shared_spend_reservation_is_atomic_idempotent_and_tenant_scoped(db, monkeypatch):
    _enable_spend_budget(db, monkeypatch)
    with db.cursor() as cur:
        one = spend_budget.reserve(cur, A, 'simulation:one', 'simulation_primary', 'priced-model', 1_000_000, 1_000_000)
        assert one
        # Retries for the same webhook/call key neither consume nor reserve twice.
        assert spend_budget.reserve(cur, A, 'simulation:one', 'simulation_primary', 'priced-model', 1_000_000, 1_000_000) == one
    db.commit()
    with db.cursor() as cur:
        with pytest.raises(TenantLinearError) as exhausted:
            spend_budget.reserve(cur, A, 'expert:two', 'expert', 'priced-model', 1_000_000, 1_000_000)
        assert exhausted.value.status == 429
        # A different tenant receives its own cap, never A's reservation.
        assert spend_budget.reserve(cur, B, 'expert:two', 'expert', 'priced-model', 1_000_000, 1_000_000)
    db.commit()
    spend_budget.settle(A, 'simulation:one', {'input_tokens': 100, 'output_tokens': 100, 'total_tokens': 200})
    with db.cursor() as cur:
        assert spend_budget.reserve(cur, A, 'extraction:three', 'live_case_extraction', 'priced-model', 1_000_000, 1_000_000)
    db.commit()


def test_shared_spend_budget_fails_closed_and_retains_unknown_provider_result(db, monkeypatch):
    _enable_spend_budget(db, monkeypatch)
    with db.cursor() as cur:
        with pytest.raises(TenantLinearError) as unknown_price:
            spend_budget.reserve(cur, A, 'active:missing-price', 'active_primary', 'unpriced-model', 1, 1)
        assert unknown_price.value.status == 409
        spend_budget.reserve(cur, A, 'active:ambiguous', 'active_primary', 'priced-model', 1_000_000, 1_000_000)
    db.commit()
    spend_budget.settle(A, 'active:ambiguous', {}, unknown=True)
    row = db.execute("SELECT state,reserved_microusd,actual_microusd FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid AND call_key='active:ambiguous'", (A,))[0]
    assert row['state'] == 'unknown' and row['actual_microusd'] is None and row['reserved_microusd'] == 3_000_000
    with db.cursor() as cur:
        with pytest.raises(TenantLinearError):
            spend_budget.reserve(cur, A, 'simulation:cannot-fit', 'simulation_primary', 'priced-model', 1_000_000, 1_000_000)


def test_shared_spend_budget_rejects_provider_usage_above_preflight_upper_bound(db, monkeypatch):
    _enable_spend_budget(db, monkeypatch)
    with db.cursor() as cur:
        spend_budget.reserve(cur, A, 'expert:bounded', 'expert', 'priced-model', 10, 10)
    db.commit()
    # A later receipt beyond the preflight cap is ambiguous: retain, don't undercharge.
    spend_budget.settle(A, 'expert:bounded', {'input_tokens': 100, 'output_tokens': 100, 'total_tokens': 200})
    row = db.execute("SELECT state FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid AND call_key='expert:bounded'", (A,))[0]
    assert row['state'] == 'unknown'


def test_internal_consultation_is_tenant_scoped_idempotent_and_never_sends_customer_message(db, monkeypatch):
    monkeypatch.setattr(consultations, '_connect', lambda: db)
    monkeypatch.setattr(consultations, '_hours', lambda: False)
    ticket=manual()['ticket']['id']
    payload={'case_id':ticket,'recipient_id':11,'reason':'Проверить кассу','evidence':{'message_id':'m1'},'request_key':'consultation-once'}
    first=consultations.create(PROFILE,payload)
    second=consultations.create(PROFILE,payload)
    assert first['created'] and not second['created']
    assert first['status']=='queued_after_hours' and first['customer_message_sent'] is False
    rows=consultations.listing(PROFILE,ticket)['consultations']
    assert len(rows)==1 and rows[0]['recipient_id']==11
    answer=consultations.reply(PROFILE,first['id'],{'response':'Нужны логи кассы','kind':'diagnosis'})
    assert answer['safe_customer_draft'] and answer['publication_requires_approval']
    foreign={'tenant_id':B,'telegram_id':22}
    assert consultations.listing(foreign,ticket)['consultations']==[]
    with pytest.raises(TenantLinearError): consultations.reply(foreign,first['id'],{'response':'x','kind':'diagnosis'})


def test_internal_consultation_listing_retains_recipientless_group_receipt(db,monkeypatch):
    monkeypatch.setattr(consultations,'_connect',lambda:db)
    ticket=manual()['ticket']['id']
    consultations.schema(db)
    consultation_id=str(uuid.uuid4())
    db.execute('''INSERT INTO saas_internal_consultations
      (tenant_id,id,case_id,channel_id,conversation_id,request_key,reason,evidence,status,recipient_id,delivery_state)
      VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,'client','group-consultation',
        'Developer group needs case context','{}'::jsonb,'waiting_specialist',NULL,'pilot_group_pending')''',
      (A,consultation_id,ticket,CA))
    db.commit()

    listed=consultations.listing(PROFILE,ticket)['consultations']

    assert len(listed)==1
    assert listed[0]['id']==consultation_id
    assert listed[0]['recipient_id'] is None
    assert listed[0]['recipient_name'] is None
    assert 'request_key' not in listed[0] and 'tenant_id' not in listed[0]


def test_after_hours_ai_consultation_waits_for_in_hours_final_authorization(db, monkeypatch):
    monkeypatch.setattr(consultations, '_connect', lambda: db)
    monkeypatch.setattr(consultation_worker, '_connect', lambda: db)
    monkeypatch.setattr(consultations, '_hours', lambda: False)
    profile={'tenant_id':A,'telegram_id':11,'active':True,'role':'owner','permissions':['support'],'workflow':{}}
    monkeypatch.setattr(member_store, 'member', lambda *_: profile)
    monkeypatch.setattr(telegram_binding, 'binding_snapshot', lambda **_: {'chat_id':777,'verified_at':'2026-10-25T08:00:00+00:00'})
    monkeypatch.setattr(tenant_notifications, 'notification_channels', lambda *_, **__: ['telegram'])
    ticket=manual()['ticket']['id']
    job={'tenant_id':A,'agent_id':AGENT,'provider':'connect','channel_id':CA,'conversation_id':'client','event_fingerprint':'webhook-after-hours'}
    db.execute('INSERT INTO saas_support_events(tenant_id,event_key,ticket_id) VALUES(%s::uuid,%s,%s::uuid)',(A,'handoff:webhook-after-hours',ticket));db.commit()
    receipt=consultations.create_from_ai(job,recipient_id=11,reason='ai_developer_consultation:missing_knowledge',evidence={})
    assert receipt['status']=='queued_after_hours' and receipt['delivery']=='telegram_pending'
    queued=db.execute('''SELECT status,chat_id,binding_verified_at FROM saas_consultation_telegram_deliveries
      WHERE tenant_id=%s::uuid AND consultation_id=%s::uuid''',(A,receipt['id']))[0]
    assert queued['status']=='pending' and queued['chat_id']==777
    monkeypatch.setattr(consultation_worker, '_hours', lambda: False)
    assert consultation_worker.claim_delivery() is None
    monkeypatch.setattr(consultation_worker, '_hours', lambda: True)
    monkeypatch.setattr(consultation_worker, 'member', lambda *_: profile)
    monkeypatch.setattr(consultation_worker, 'binding_snapshot', lambda **_: {'chat_id':777,'verified_at':'2026-10-25T08:00:00+00:00'})
    monkeypatch.setattr(consultation_worker, 'notification_channels', lambda *_, **__: ['telegram'])
    claimed=consultation_worker.claim_delivery()
    assert claimed and claimed['consultation_id']==receipt['id']
    assert consultation_worker._current_delivery_permission(claimed)
    row=db.execute('SELECT status FROM saas_internal_consultations WHERE tenant_id=%s::uuid AND id=%s::uuid',(A,receipt['id']))[0]
    assert row['status']=='waiting_specialist'


def test_ai_consultation_uses_handoff_case_notifies_recipient_and_never_sends_customer_message(db, monkeypatch):
    monkeypatch.setattr(consultations, '_connect', lambda: db)
    monkeypatch.setattr(consultations, '_hours', lambda: False)
    ticket=manual()['ticket']['id']
    job={'tenant_id':A,'agent_id':AGENT,'provider':'connect','channel_id':CA,'conversation_id':'client','event_fingerprint':'webhook-consult-1'}
    db.execute('INSERT INTO saas_support_events(tenant_id,event_key,ticket_id) VALUES(%s::uuid,%s,%s::uuid)',(A,'handoff:webhook-consult-1',ticket));db.commit()
    first=consultations.create_from_ai(job,recipient_id=11,reason='ai_developer_consultation:missing_knowledge',evidence={'source_external_id':'m1'})
    second=consultations.create_from_ai(job,recipient_id=11,reason='ai_developer_consultation:missing_knowledge',evidence={'source_external_id':'m1'})
    assert first['created'] and first['customer_message_sent'] is False
    assert not second['created'] and second['id']==first['id']
    assert db.execute("SELECT count(*) AS n FROM saas_tenant_notifications WHERE tenant_id=%s::uuid AND telegram_id=11",(A,))[0]['n']==1
    row=db.execute("SELECT delivery_state,status,ai_run_id FROM saas_internal_consultations WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,first['id']))[0]
    assert row['delivery_state']=='internal_inbox' and row['status']=='queued_after_hours' and row['ai_run_id'] is None
    consultations.reply(PROFILE,first['id'],{'response':'Исправлено в версии 2.4','kind':'deployed_fix'})
    assert db.execute('SELECT knowledge_candidate_requested FROM saas_support_tickets WHERE tenant_id=%s::uuid',(A,))[0]['knowledge_candidate_requested'] is True


def test_pilot_group_consultation_is_a_case_destination_without_employee_identity(db, monkeypatch):
    monkeypatch.setattr(consultations, '_connect', lambda: db)
    monkeypatch.setattr(consultations, '_hours', lambda: False)
    import tenant_ai_pilot as pilot
    monkeypatch.setattr(pilot, 'manual_live_job', lambda _job: True)
    monkeypatch.setattr(pilot, 'configured_group_scope', lambda: {
        'tenant_id': A, 'channel_id': CA, 'conversation_id': 'developers@g.us'})
    monkeypatch.setattr(pilot, 'pilot_group_handoff_allowed', lambda *_a, **_k: True)
    ticket=manual()['ticket']['id']
    job={'tenant_id':A,'agent_id':AGENT,'provider':'connect','channel_id':CA,
        'conversation_id':'client','event_fingerprint':'webhook-group-consult-1'}
    db.execute('INSERT INTO saas_support_events(tenant_id,event_key,ticket_id) VALUES(%s::uuid,%s,%s::uuid)',
        (A,'handoff:webhook-group-consult-1',ticket));db.commit()
    first=consultations.create_from_ai(job,recipient_id=None,destination='pilot_group',
        reason='ai_developer_consultation:unsupported_evidence',evidence={'source_external_id':'m1'})
    second=consultations.create_from_ai(job,recipient_id=None,destination='pilot_group',
        reason='ai_developer_consultation:unsupported_evidence',evidence={'source_external_id':'m1'})
    assert first['created'] and first['recipient_id'] is None
    assert first['delivery']=='pilot_group_pending' and first['customer_message_sent'] is False
    assert not second['created'] and second['id']==first['id']
    row=db.execute('SELECT recipient_id,delivery_state FROM saas_internal_consultations WHERE tenant_id=%s::uuid AND id=%s::uuid',
        (A,first['id']))[0]
    assert row=={'recipient_id':None,'delivery_state':'pilot_group_pending'}
    assert db.execute("SELECT count(*) AS n FROM saas_tenant_notifications WHERE tenant_id=%s::uuid",(A,))[0]['n']==0
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,permissions) VALUES(%s::uuid,33,'operator','[]'::jsonb)",(A,));db.commit()
    monkeypatch.setattr(consultations,'authorize',lambda _cur,profile:(A,profile['telegram_id']))
    with pytest.raises(TenantLinearError,match='consultation_reply_forbidden'):
        consultations.reply({'telegram_id':33},first['id'],{'response':'unverified','kind':'diagnosis'})


def test_ai_consultation_does_not_select_newer_unrelated_ticket(db, monkeypatch):
    monkeypatch.setattr(consultations, '_connect', lambda: db)
    old=manual()['ticket']['id']
    job={'tenant_id':A,'agent_id':AGENT,'provider':'connect','channel_id':CA,'conversation_id':'client','event_fingerprint':'old-event'}
    db.execute('INSERT INTO saas_support_events(tenant_id,event_key,ticket_id) VALUES(%s::uuid,%s,%s::uuid)',(A,'handoff:old-event',old))
    db.execute("UPDATE saas_support_tickets SET status='resolved' WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,old));db.commit()
    new=manual()['ticket']['id']
    assert new != old
    result=consultations.create_from_ai(job,recipient_id=11,reason='test',evidence={})
    assert result == {'created':False,'reason':'support_case_missing'}
    assert db.execute('SELECT count(*) AS n FROM saas_internal_consultations WHERE tenant_id=%s::uuid',(A,))[0]['n']==0


def test_ai_consultation_requires_same_tenant_and_route_handoff_event(db, monkeypatch):
    monkeypatch.setattr(consultations, '_connect', lambda: db)
    ticket=manual()['ticket']['id']
    db.execute('INSERT INTO saas_support_events(tenant_id,event_key,ticket_id) VALUES(%s::uuid,%s,%s::uuid)',(A,'handoff:correct-event',ticket));db.commit()
    job={'tenant_id':A,'agent_id':AGENT,'provider':'connect','channel_id':CA,'conversation_id':'client','event_fingerprint':'missing-event'}
    for invalid in (job, {**job,'event_fingerprint':'correct-event','channel_id':CB},
                    {**job,'event_fingerprint':'correct-event','conversation_id':'another'}):
        assert consultations.create_from_ai(invalid,recipient_id=11,reason='test',evidence={}) == {'created':False,'reason':'support_case_missing'}


def test_manual_case_creation_without_developer_is_independent_and_idempotent(db,monkeypatch):
    import tenant_dialog_consultations as flow
    # No developer catalog/schema/recipient is needed for ordinary case creation.
    forbidden=__import__('unittest.mock',fromlist=['Mock']).Mock(side_effect=AssertionError('no developer lookup'))
    monkeypatch.setattr(flow,'developer_target',forbidden)
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions) VALUES(%s::uuid,33,'operator','Support employee','[\"support\",\"dialogs\"]'::jsonb)",(A,))
    db.commit()
    employee={'tenant_id':A,'telegram_id':33}
    payload={'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Synthetic case description','lead_id':41}
    created=store.create(employee,payload)
    repeated=store.create(employee,payload)
    first,again=created['ticket'],repeated['ticket']
    assert first['id']==again['id']
    event={'id':'support-case:'+first['id'],'kind':'case_created','at':first['created_at']}
    assert created['case_created_event']==repeated['case_created_event']==event
    assert first['assigned_developer_channel_id'] is None
    assert first['assigned_developer_conversation_id'] is None
    assert first['assigned_to'] is None
    assert not db.execute('SELECT id FROM saas_ai_case_developer_dispatches')
    assert not db.execute('SELECT id FROM saas_internal_consultations')
    forbidden.assert_not_called()


def test_dialog_case_events_match_exact_route_and_support_read_access(db):
    from contextlib import nullcontext
    from tenant_support_access import policy_access

    created=store.create(PROFILE,{
        'request_id':str(uuid.uuid4()),'lead_id':41,'employee_request':'Check the reported issue','description':'Synthetic case description'})
    store.create({'tenant_id':B,'telegram_id':22},{
        'request_id':str(uuid.uuid4()),'lead_id':42,'employee_request':'Check the reported issue','description':'Foreign case description'})
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,permissions)
       VALUES(%s::uuid,33,'operator','["dialogs"]')""",(A,))
    # The PGlite adapter exposes one SQL session. Test the real projection
    # SQL through that session with no extra nested-transaction shim.
    conn=SimpleNamespace(transaction=nullcontext)
    window={'messages':[],'before':None,'history_leads':[41],'history_channel':'connect:'+CA}
    with db.cursor() as cur:
        _,_,owner=policy_access(cur,PROFILE)
        from tenant_operator_access import access
        _,_,operator=access(cur,{'tenant_id':A,'telegram_id':33})
        assert store.case_timeline(conn,cur,owner,A,CA,'client',**window)=={
            'case_created_events':[created['case_created_event']]}
        assert store.case_timeline(conn,cur,owner,A,CB,'client',**window)=={'case_created_events':[]}
        assert store.case_timeline(conn,cur,owner,A,CA,'other',**window)=={'case_created_events':[]}
        assert store.case_timeline(conn,cur,operator,A,CA,'client',**window)=={'case_created_events':[]}


def test_new_case_create_does_not_clear_existing_legacy_developer(db):
    old=manual()['ticket']
    current=store.create(PROFILE,{'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Synthetic case description','lead_id':41})['ticket']
    assert current['id']!=old['id']
    assert current['assigned_developer_conversation_id'] is None
    assert store.detail(PROFILE,old['id'])['ticket']['assigned_developer_conversation_id']==old['assigned_developer_conversation_id']


@pytest.mark.parametrize('extra',[{'developer_confirmed':True},{'assigned_developer_channel_id':CA},
    {'assigned_developer_channel_id':CA,'assigned_developer_conversation_id':'dev@g.us'}])
def test_incomplete_legacy_developer_create_still_rejected(db,extra):
    with pytest.raises(TenantLinearError):
        store.create(PROFILE,{'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Synthetic case description','lead_id':41,**extra})
    assert not db.execute('SELECT id FROM saas_support_tickets')


def test_developer_free_create_retains_source_dialog_permission(db):
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions) VALUES(%s::uuid,33,'operator','Support only','[\"support\"]'::jsonb)",(A,))
    db.commit()
    with pytest.raises(TenantLinearError) as denied:
        store.create({'tenant_id':A,'telegram_id':33},{'request_id':str(uuid.uuid4()),'employee_request':'Check the reported issue','description':'Synthetic case description','lead_id':41})
    assert denied.value.status==403
    assert not db.execute('SELECT id FROM saas_support_tickets')


@pytest.mark.parametrize('missing',[
    'table', 'risk_assessment', 'reply_draft', 'priority', 'priority_suggestion',
    'priority_reason', 'response_due_at', 'response_due_manual', 'attention_index',
    'priority_check', 'priority_suggestion_check',
])
def test_support_sla_upgrade_cannot_be_hidden_by_schema_readiness(db, missing, monkeypatch):
    ticket=str(uuid.uuid4())
    db.execute("""INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source,description,assigned_to,created_by)
        VALUES(%s::uuid,%s::uuid,%s::uuid,'client','manual','Keep historical case',11,11)""",(A,ticket,CA))
    db.commit()
    before=db.execute('SELECT id,name FROM saas_tenants ORDER BY id')
    historical=db.execute('SELECT id,tenant_id,description,assigned_to,created_by,status FROM saas_support_tickets')
    if missing=='table':
        db.execute('DROP TABLE saas_support_sla_policies')
    elif missing=='attention_index':
        db.execute('DROP INDEX saas_support_attention_idx')
    elif missing.endswith('_check'):
        db.execute('ALTER TABLE saas_support_tickets DROP CONSTRAINT saas_support_'+missing)
    else:
        db.execute('ALTER TABLE saas_support_tickets DROP COLUMN '+missing)
    db.commit()
    try:
        assert not schema._schema_current(db), 'Incomplete support SLA upgrade was certified ready'
        assert schema._schema_current(db, include_support_sla=False)
        def unrelated_bootstrap(*args, **kwargs):
            raise AssertionError('SLA-only upgrade invoked unrelated bootstrap')
        monkeypatch.setattr(schema, '_ensure_platform_schema', unrelated_bootstrap)
        monkeypatch.setattr('tenant_support_inbox_schema.create_schema', unrelated_bootstrap)
        schema.ensure_schema(db)
        assert schema._schema_current(db)
        assert db.execute('SELECT id,name FROM saas_tenants ORDER BY id')==before
        assert db.execute('SELECT count(*) AS n FROM saas_support_sla_policies')[0]['n']==0
        assert db.execute('SELECT id,tenant_id,description,assigned_to,created_by,status FROM saas_support_tickets')==historical
        result=store.listing(PROFILE)
        assert [row['id'] for row in result['tickets']]==[ticket]
        assert result['sla_policy']=={}
        # A ready recheck must not rerun schema work or populate a default SLA.
        schema.ensure_schema(db)
        assert db.execute('SELECT count(*) AS n FROM saas_support_sla_policies')[0]['n']==0
    finally:
        db.rollback()
        from tenant_support_inbox_schema import create_sla_schema
        create_sla_schema(db)
        db.commit()


def test_support_card_period_priority_and_original_description(db,monkeypatch):
    monkeypatch.setattr(store,'summarize_created',lambda *_:None)
    payload={'request_id':str(uuid.uuid4()),'lead_id':41,'employee_request':'Check the reported issue','description':'Original customer issue'}
    for invalid in ('','   ',None):
        with pytest.raises(TenantLinearError) as error:
            store.create(PROFILE,{**payload,'description':invalid})
        assert error.value.status==400
    for invalid in ('','   ',None):
        with pytest.raises(TenantLinearError) as error:
            store.create(PROFILE,{**payload,'employee_request':invalid})
        assert error.value.status==400
    initial=store.create(PROFILE,payload)['ticket']
    assert initial['employee_request']==payload['employee_request']
    key=initial['id']
    def message(text,seconds):
        db.execute('''INSERT INTO saas_crm_messages (id,tenant_id,kommo_lead_id,external_id,channel,direction,body,message_type,created_at,happened_at)
          VALUES(%s,%s,41,%s,%s,'incoming',%s,'text',%s::timestamptz+make_interval(secs=>%s),%s::timestamptz+make_interval(secs=>%s))''',
          (uuid.uuid4(),A,text,'connect:'+CA,text,initial['created_at'],seconds,initial['created_at'],seconds))
    from tenant_dialog_lifecycle import migrate
    with db.cursor() as cur:
        migrate(cur)
        cur.execute("""INSERT INTO saas_dialog_episodes(tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id,accepted_at)
          VALUES(%s,%s,%s,'client',41,11,11,%s::timestamptz-interval '1 hour')""",
          (A,uuid.uuid4(),CA,initial['created_at']))
    db.execute("UPDATE saas_support_tickets SET history_scope='conversation' WHERE id=%s",(key,))
    for text,seconds in [('before',-3700),('during',-1800),('after',1800)]:
        message(text,seconds)
    db.commit()
    with pytest.raises(TenantLinearError):store.update(PROFILE,key,{'description':'   '})
    store.update(PROFILE,key,{'priority':'urgent','assigned_to':11,'description':'Edited description'})
    active=store.detail(PROFILE,key,card_history=True)
    active_bodies={row['body'] for row in active['messages']}
    assert 'during' in active_bodies and not active_bodies.intersection({'before','after'})
    assert active['ticket']['priority']=='urgent'
    assert active['ticket']['original_description']==payload['description']
    assert active['ticket']['creator_name']=='Owner'
    assert active['ticket']['created_by']==initial['created_by']
    store.update(PROFILE,key,{'status':'resolved'})
    closed_at=store.detail(PROFILE,key)['ticket']['resolved_at']
    store.update(PROFILE,key,{'status':'resolved','assigned_to':None})
    view=store.detail(PROFILE,key,card_history=True)
    assert view['ticket']['created_at']==active['ticket']['created_at']
    assert view['ticket']['resolved_at']==closed_at
    bodies={row['body'] for row in view['messages']}
    assert 'during' in bodies and not bodies.intersection({'before','after'})
    from tenant_support_case_context import require_card_message
    import tenant_platform_core
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:db)
    ids={row['external_id']:row['id'] for row in db.execute(
        "SELECT external_id,id FROM saas_crm_messages WHERE external_id IN ('before','during','after')")}
    require_card_message(PROFILE,key,CA,'client',41,ids['during'])
    for channel, lead, message_id in [(CA,41,ids['before']),(CA,41,ids['after']),
                                      (CB,41,ids['during']),(CA,42,ids['during'])]:
        with pytest.raises(TenantLinearError):
            require_card_message(PROFILE,key,channel,'client',lead,message_id)


@pytest.mark.parametrize('scope, allowed', [('all', True), ('self', False), ('department', False), ('none', False)])
def test_take_honors_explicit_support_scope_without_legacy_grant(db, monkeypatch, scope, allowed):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    ticket = manual()['ticket']['id']
    claimant = {**PROFILE, 'telegram_id': 33}
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
      VALUES(%s::uuid,33,'operator','Scoped support employee','[]'::jsonb)""", (A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key)
      DO UPDATE SET value=EXCLUDED.value""", (A,json.dumps({'33':{'access_scopes':{'support':{'view':'all','update':scope}}}})))
    db.commit()
    assert store.detail(claimant,ticket)['ticket']['status']=='new'
    if allowed:
        # Explicit support scope authorizes assignment without the old grant.
        assert store.update(PROFILE,ticket,{'assigned_to':33})['ticket']['assigned_to']==33
        store.update(PROFILE,ticket,{'assigned_to':None})
        claimed = store.update(claimant,ticket,{'action':'take'})['ticket']
        assert claimed['assigned_to']==33 and claimed['status']=='in_progress'
        with pytest.raises(TenantLinearError, match='уже взял'):
            store.update(PROFILE,ticket,{'action':'take'})
    else:
        with pytest.raises(TenantLinearError):
            store.update(claimant,ticket,{'action':'take'})
        assert store.detail(PROFILE,ticket)['ticket']['assigned_to'] is None


@pytest.mark.parametrize('scope', ['self', 'department'])
def test_owner_assigns_employee_with_limited_support_scope_without_expanding_access(db, monkeypatch, scope):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    ticket = manual()['ticket']['id']
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
      VALUES(%s::uuid,33,'operator','Limited employee','["operator_api"]'::jsonb)""", (A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key)
      DO UPDATE SET value=EXCLUDED.value""",
      (A,json.dumps({'33':{'access_scopes':{'support':{'view':scope,'update':'none'}}}})))
    db.commit()
    employee = {'tenant_id': A, 'telegram_id': 33}
    with pytest.raises(TenantLinearError):
        store.detail(employee, ticket)
    result = store.update(PROFILE, ticket, {'assigned_to':33})
    assert result['ticket']['assigned_to'] == 33
    with pytest.raises(TenantLinearError):
        store.detail(employee, ticket)
    with pytest.raises(TenantLinearError):
        store.update(employee, ticket, {'status':'in_progress'})


def test_assignment_rejects_denied_or_foreign_member(db, monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    ticket = manual()['ticket']['id']
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
      VALUES(%s::uuid,33,'operator','Denied','["support"]'::jsonb)""", (A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key)
      DO UPDATE SET value=EXCLUDED.value""",
      (A,json.dumps({'33':{'access_scopes':{'support':{'view':'none'}}}})))
    db.commit()
    for user in (33,22):
        with pytest.raises(TenantLinearError):
            store.update(PROFILE,ticket,{'assigned_to':user})
    assert store.detail(PROFILE,ticket)['ticket']['assigned_to'] is None


def test_case_linked_dialogues_only_use_verified_exact_visible_sources(db, monkeypatch):
    import tenant_platform
    from tenant_support_reply import linked_dialogues
    monkeypatch.setattr(tenant_platform,'_connect',lambda:db)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    phone='15550001111@s.whatsapp.net'
    second=str(uuid.uuid4())
    db.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name)
      VALUES(%s::uuid,%s::uuid,'Personal source')""",(A,second))
    for ch,lead,jid,phone_label in ((CA,53,phone,''),(second,54,phone,''),(second,55,'15550001112@s.whatsapp.net','+15550001111')):
        db.execute("""INSERT INTO saas_connect_conversations
          (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,phone,last_message_at)
          VALUES(%s::uuid,%s::uuid,%s,%s,'Same name',%s,now())""",(A,ch,jid,lead,phone_label))
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
      VALUES(%s::uuid,33,'operator','Scoped employee','["support"]'::jsonb)""",(A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members','{"33":{"access_scopes":{"dialogs":{"view":"self"}}}}'::jsonb)
      ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,))
    db.execute("INSERT INTO saas_dialog_source_members(tenant_id,provider,source_id,employee_id,updated_by) VALUES(%s::uuid,'connect',%s::uuid,33,11)",(A,CA))
    db.commit()
    ticket=manual(lead_id=53)['ticket']['id']
    assert linked_dialogues(PROFILE,ticket)['verified_phone']=='+15550001111'
    assert [row['lead_id'] for row in linked_dialogues(PROFILE,ticket)['dialogs']]==['53','54']
    staff={**PROFILE,'telegram_id':33}
    assert [row['lead_id'] for row in linked_dialogues(staff,ticket)['dialogs']]==['53']
    with pytest.raises(TenantLinearError):
        linked_dialogues({'tenant_id':B,'telegram_id':22},ticket)
    db.execute("DELETE FROM saas_dialog_source_members WHERE tenant_id=%s::uuid AND employee_id=33",(A,))
    db.commit()
    with pytest.raises(TenantLinearError):
        linked_dialogues(staff,ticket)


def test_assignee_can_use_own_source_without_original_dialog_right(db, monkeypatch):
    import tenant_platform
    import tenant_connect_transport
    import tenant_dialog_compose_api as compose
    from tenant_dialog_compose_api import _validate_case_phone, _link_case_dialog
    from tenant_support_reply import assignee_history, linked_dialogues, require_dialog_view, require_route
    monkeypatch.setattr(tenant_platform, '_connect', lambda: db)
    monkeypatch.setattr(compose, '_connect', lambda: db)
    monkeypatch.setattr(tenant_connect_transport, 'connect_route', lambda *_: {'native':True})
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED', 'true')
    phone = '15550001234'
    jid = phone + '@s.whatsapp.net'
    personal, unrelated = str(uuid.uuid4()), str(uuid.uuid4())
    for source, label in ((personal,'Assigned employee source'), (unrelated,'Other source')):
        db.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name)
          VALUES(%s::uuid,%s::uuid,%s)""", (A,source,label))
    for source, lead in ((CA,63), (unrelated,65)):
        db.execute("""INSERT INTO saas_connect_conversations
          (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at)
          VALUES(%s::uuid,%s::uuid,%s,%s,'Synthetic customer',now())""", (A,source,jid,lead))
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
      VALUES(%s::uuid,33,'operator','Assigned employee','["support","dialogs"]'::jsonb)""", (A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members','{"33":{"access_scopes":{"dialogs":{"view":"self","update":"all"},"support":{"view":"all","update":"all"}}}}'::jsonb)
      ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""", (A,))
    db.execute("""INSERT INTO saas_dialog_source_members(tenant_id,provider,source_id,employee_id,updated_by)
      VALUES(%s::uuid,'connect',%s::uuid,33,11)""", (A,personal))
    db.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s::uuid,'connect','connected')",(A,))
    db.commit()
    created=manual(lead_id=63)['ticket']
    ticket=created['id']
    from tenant_dialog_lifecycle import migrate
    with db.cursor() as cur:
        migrate(cur)
        cur.execute("""INSERT INTO saas_dialog_episodes(tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id,accepted_at)
          VALUES(%s,%s,%s,%s,63,11,11,%s::timestamptz-interval '1 hour')""",
          (A,uuid.uuid4(),CA,jid,created['created_at']))
    db.execute("UPDATE saas_support_tickets SET history_scope='conversation' WHERE id=%s",(ticket,))
    for body, seconds in [('before case episode',-3700),('evidence in case',-1800),('after case creation',1800)]:
        db.execute("""INSERT INTO saas_crm_messages
          (id,tenant_id,kommo_lead_id,external_id,channel,direction,body,message_type,created_at,happened_at)
          VALUES(%s,%s,63,%s,%s,'incoming',%s,'text',%s::timestamptz+make_interval(secs=>%s),%s::timestamptz+make_interval(secs=>%s))""",
          (uuid.uuid4(),A,body,'connect:'+CA,body,created['created_at'],seconds,created['created_at'],seconds))
    db.commit()
    staff = {**PROFILE,'telegram_id':33}
    with pytest.raises(TenantLinearError):
        linked_dialogues(staff,ticket)
    db.execute("UPDATE saas_support_tickets SET assigned_to=33 WHERE id=%s::uuid", (ticket,))
    db.commit()
    assert linked_dialogues(staff,ticket) == {
        'dialogs': [], 'verified_phone': '+'+phone, 'case_history_only': True}

    with db.cursor() as cur:
        original = require_route(cur,staff,ticket)
        with pytest.raises(TenantLinearError):
            require_dialog_view(cur,staff,original)
        _validate_case_phone(cur,staff,ticket,phone,personal)
        for wrong_phone,source in (('15550001235',personal), (phone,unrelated), (phone,CA)):
            with pytest.raises(TenantLinearError):
                _validate_case_phone(cur,staff,ticket,wrong_phone,source)
        # The original remains hidden even if previously explicitly linked.
        _link_case_dialog(cur,PROFILE,ticket,CA,jid)
    db.commit()
    payload={'case_ticket_id':ticket,'channel_id':personal,'phone':phone,'request_id':str(uuid.uuid4()),'text':'Synthetic follow-up'}
    prepared=compose._prepare(staff,payload)
    assert prepared['existing'] is False and prepared['route']['channel_id']==personal
    assert compose._prepare(staff,payload)['existing'] is True
    rows=linked_dialogues(staff,ticket)['dialogs']
    assert len(rows)==1 and rows[0]['channel_id']==personal and rows[0]['case_linked'] is True
    assert str(rows[0]['lead_id'])==str(prepared['route']['lead_id'])
    history=assignee_history(staff,ticket)['messages']
    assert [m['body'] for m in history]==['evidence in case']
    assert 'raw' not in history[0] and 'external_id' not in history[0]
    db.execute("UPDATE saas_support_tickets SET customer_phone='+15550001235' WHERE id=%s::uuid", (ticket,))
    db.commit()
    assert linked_dialogues(staff,ticket)['verified_phone'] == ''
    with db.cursor() as cur, pytest.raises(TenantLinearError):
        _validate_case_phone(cur,staff,ticket,phone,personal)
    db.execute("UPDATE saas_support_tickets SET customer_phone=%s,assigned_to=11 WHERE id=%s::uuid", ('+'+phone,ticket))
    db.commit()
    with pytest.raises(TenantLinearError):
        linked_dialogues(staff,ticket)
    with db.cursor() as cur, pytest.raises(TenantLinearError):
        _validate_case_phone(cur,staff,ticket,phone,personal)
    with pytest.raises(TenantLinearError):
        assignee_history(staff,ticket)
