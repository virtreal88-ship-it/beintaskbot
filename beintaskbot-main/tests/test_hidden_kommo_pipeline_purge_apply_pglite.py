"""Exact purge transaction synthetic SQL test; never calls production or Kommo."""
from contextlib import contextmanager

import pytest
from psycopg.sql import Composable
from test_retained_kommo_chat_scope_pglite import A, B, board, chat, database, db, seed, source
from tenant_board_columns import migrate as catalog_migrate
from tenant_kommo_local_state import migrate as state_migrate
from tenant_task_customer import migrate as customer_migrate
from tenant_task_purge_marker import marker as task_marker, migrate as task_migrate
from tenant_lead_purge_marker import migrate as lead_migrate

import tenant_hidden_kommo_pipeline_purge as purge

KEY='synthetic-private-key-for-isolated-tests-only'
EXACT=(1,2,1)


class Result:
    def __init__(self,rows): self.rows=rows
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows


class Adapter:
    def __init__(self,board): self.board=board
    def execute(self,statement,params=()):
        return Result(self.board.execute(
            statement.as_string() if isinstance(statement,Composable) else statement,params))
    @contextmanager
    def cursor(self):
        with self.board.cursor() as cur:
            class Wrapped:
                def execute(self,s,p=()): return cur.execute(s,p)
                def fetchone(self): return cur.fetchone()
                def fetchall(self): return cur.fetchall()
                def executemany(self,s,p): return cur.executemany(
                    s.as_string() if isinstance(s,Composable) else s,p)
            yield Wrapped()


@pytest.fixture
def cohort(chat,monkeypatch):
    board,account,_=chat
    monkeypatch.setenv('CRM_HIDDEN_PIPELINE_PURGE_TENANT',A)
    seed(board,'leads',{'id':78,'pipeline_id':20,'name':'Synthetic Deal Title','updated_at':100,'created_by':701})
    for task in (90,91):
        seed(board,'tasks',{'id':task,'entity_id':78,'entity_type':'leads','updated_at':100,'is_completed':task==90})
    board.execute("UPDATE saas_crm_tasks SET kommo_lead_id=78,completed=(kommo_task_id=90) WHERE tenant_id=%s::uuid",(A,))
    with board.cursor() as cur:
        catalog_migrate(cur); state_migrate(cur); customer_migrate(cur); task_migrate(cur); lead_migrate(cur)
    board.execute("""INSERT INTO saas_crm_kommo_board_catalog(tenant_id,account_id,original_catalog)
        VALUES (%s::uuid,%s,'{"20":{"name":"Sövdələşmələr"}}')""",(A,account))
    board.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,active)
        VALUES(%s::uuid,'20','Sövdələşmələr',false)""",(A,))
    board.commit()
    return board,(A,11,account,'20','Sövdələşmələr',EXACT)


def test_receipt_verified_overlap_and_same_message_rows(cohort):
    board,args=cohort
    conn=Adapter(board)
    prepared=purge.prepare(conn,*args,key=KEY)
    receipt=prepared['receipt']
    assert not prepared['blockers']
    assert prepared['message_count']==1 and len(prepared['histories'])==1
    before=conn.execute("SELECT * FROM saas_crm_messages WHERE kommo_lead_id=78").fetchall()
    board.execute("DELETE FROM saas_crm_tasks WHERE kommo_task_id=90")
    board.execute("DELETE FROM saas_crm_board_provenance WHERE resource='tasks' AND external_id=90")
    with pytest.raises(ValueError,match='receipt_overlap_unverified'):
        purge.prepare(conn,*args,receipt=receipt,key=KEY)
    board.execute("INSERT INTO saas_crm_task_purge_markers VALUES(%s::uuid,%s,%s)",(A,*task_marker(A,args[2],90)))
    preview=purge.prepare(conn,*args,receipt=receipt,key=KEY)
    assert preview['overlap']==1
    outcome=purge.apply(conn,*args,prior=preview['fingerprint'],receipt=receipt,key=KEY,
                       expected_histories=1,expected_messages=1)
    assert outcome['status']=='purged' and outcome['task_count']==1
    assert before==conn.execute("SELECT * FROM saas_crm_messages WHERE kommo_lead_id=78").fetchall()
    assert not conn.execute("SELECT * FROM saas_crm_deals WHERE kommo_lead_id=78").fetchall()
    assert not conn.execute("SELECT * FROM saas_crm_tasks WHERE kommo_lead_id=78").fetchall()
    assert conn.execute("SELECT count(*) n FROM saas_crm_retained_kommo_chat_scope").fetchone()['n']==1


def test_rejects_stale_preview_before_mutating(cohort):
    board,args=cohort
    conn=Adapter(board)
    prepared=purge.prepare(conn,*args,key=KEY)
    with pytest.raises(ValueError,match='preview_changed'):
        purge.apply(conn,*args,prior='0'*64,receipt=prepared['receipt'],key=KEY,
                    expected_histories=1,expected_messages=1)
    assert conn.execute("SELECT count(*) n FROM saas_crm_deals WHERE kommo_lead_id=78").fetchone()['n']==1
    assert conn.execute("SELECT count(*) n FROM saas_crm_retained_kommo_chat_scope").fetchone()['n']==0


def test_integrated_completed_then_pipeline_requires_private_receipt(cohort,monkeypatch,tmp_path):
    import json
    from tenant_task_flow import TaskFlowError
    import tenant_completed_task_purge as completed
    board,args=cohort
    conn=Adapter(board)
    monkeypatch.setattr(purge,'EXPECTED_PIPELINE',EXACT)
    monkeypatch.setattr(completed,'EXPECTED_NATIVE',1)
    monkeypatch.setattr(completed,'EXPECTED_KOMMO',2)
    monkeypatch.setattr(completed,'EXPECTED_HIDDEN',1)
    monkeypatch.setattr(completed,'_connect',lambda:board)
    monkeypatch.setenv('CRM_COMPLETED_TASK_PURGE_TENANT',A)
    monkeypatch.setenv('CRM_HIDDEN_PIPELINE_PURGE_PIPELINE_ID','20')
    monkeypatch.setenv('CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_KEY',KEY)
    monkeypatch.delenv('CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_FILE',raising=False)
    native_id=board.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,status)
        VALUES(%s::uuid,gen_random_uuid(),'Synthetic completed',11,'completed') RETURNING id::text""",(A,))[0]['id']
    route=board.execute("""INSERT INTO saas_external_dialog_routes
        (tenant_id,id,provider,account_id,thread_id,peer_id,source_revision)
        VALUES(%s::uuid,gen_random_uuid(),'tiktok',gen_random_uuid(),'thread','peer','source')
        RETURNING id::text""",(A,))[0]['id']
    board.execute("""INSERT INTO saas_external_dialog_documents(tenant_id,route_id,kind,id,created_by)
        VALUES(%s::uuid,%s::uuid,'task',%s::uuid,11)""",(A,route,native_id))
    seed(board,'tasks',{'id':92,'entity_id':79,'updated_at':100,'is_completed':True})
    board.execute("UPDATE saas_crm_tasks SET completed=true,kommo_lead_id=79 WHERE kommo_task_id=92")
    board.execute("INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,deleted_at) VALUES(%s::uuid,79,now())",(A,))
    board.commit()
    owner={'tenant_id':A,'telegram_id':11,'role':'owner','active':True}
    task_preview=completed.preview(owner)
    assert task_preview['fingerprint'], task_preview
    before=purge.prepare(conn,*args,key=KEY)
    receipt=before['receipt']
    with pytest.raises(ValueError,match='completed_purge_must_run_first'):
        purge.apply(conn,*args,prior=before['fingerprint'],receipt=receipt,key=KEY,
                    expected_histories=1,expected_messages=1)
    board.rollback()
    with pytest.raises(TaskFlowError,match='task_purge_pipeline_receipt_required'):
        completed.execute(owner,task_preview['fingerprint'])
    assert board.execute("SELECT count(*) n FROM saas_crm_tasks WHERE tenant_id=%s::uuid",(A,))[0]['n']==3
    # Tampering with the receipt cannot cross the interlock.
    path=tmp_path/'private.json'
    monkeypatch.setenv('CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_FILE',str(path))
    path.write_text(json.dumps({**receipt,'mac':'0'*64}),encoding='utf-8')
    path.chmod(0o600)
    with pytest.raises(TaskFlowError,match='task_purge_pipeline_receipt_required'):
        completed.execute(owner,task_preview['fingerprint'])
    path.write_text(json.dumps(receipt),encoding='utf-8')
    assert completed.execute(owner,task_preview['fingerprint'])['purged']==3
    after=purge.prepare(conn,*args,receipt=receipt,key=KEY)
    assert after['overlap']==1
    result=purge.apply(conn,*args,prior=after['fingerprint'],receipt=receipt,key=KEY,
                       expected_histories=1,expected_messages=1)
    assert result['status']=='purged' and result['task_count']==1
    assert board.execute("SELECT count(*) n FROM saas_crm_deals WHERE kommo_lead_id=79")[0]['n']==1
    assert board.execute("SELECT count(*) n FROM saas_crm_messages WHERE kommo_lead_id=78")[0]['n']==1

def _seed_read_cursors(board):
    board.execute("""CREATE TABLE IF NOT EXISTS saas_operator_dialog_reads(
      tenant_id uuid NOT NULL, telegram_id bigint NOT NULL, provider text NOT NULL,
      channel_id text NOT NULL, conversation_id text NOT NULL, lead_id bigint NOT NULL,
      last_read_message_id uuid, last_read_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(tenant_id,telegram_id,provider,channel_id,conversation_id,lead_id))""")
    pointer=board.execute("SELECT id FROM saas_crm_messages WHERE tenant_id=%s::uuid AND kommo_lead_id=78",(A,))[0]['id']
    for actor,lead,message,route in [(11,78,pointer,'a'),(11,78,None,'b'),(11,9999,None,'a')]:
        board.execute("""INSERT INTO saas_operator_dialog_reads
          (tenant_id,telegram_id,provider,channel_id,conversation_id,lead_id,last_read_message_id,last_read_at)
          VALUES(%s::uuid,%s,'kommo','kommo',%s,%s,%s::uuid,now())""",(A,actor,route,lead,message))
    board.execute("""INSERT INTO saas_operator_dialog_reads
       (tenant_id,telegram_id,provider,channel_id,conversation_id,lead_id,last_read_at)
       VALUES(%s::uuid,22,'kommo','kommo','',78,now())""",(B,))
    board.commit()


def test_exact_pipeline_removes_all_and_only_confirmed_tasks_and_two_read_cursors(cohort):
    board,args=cohort
    conn=Adapter(board)
    _seed_read_cursors(board)
    seed(board,'leads',{'id':79,'name':'Outside hidden pipeline','updated_at':100})
    seed(board,'tasks',{'id':92,'entity_id':79,'updated_at':100,'is_completed':True})
    board.execute("UPDATE saas_crm_tasks SET completed=true,kommo_lead_id=79 WHERE kommo_task_id=92")
    board.commit()
    old_plan=purge.prepare(conn,*args,key=KEY)
    assert old_plan['blockers']['saas_operator_dialog_reads.lead_id']==2
    with pytest.raises(ValueError,match='receipt_read_cursor_scope_changed'):
        purge.prepare(conn,*args,receipt=old_plan['receipt'],key=KEY,exact_read_count=2)
    exact=purge.prepare(conn,*args,key=KEY,exact_read_count=2)
    assert not exact['blockers'] and exact['read_state']['count']==2
    receipt=exact['receipt']
    assert receipt['data']['read_state']==exact['read_state']
    before_messages=purge.message_snapshot(conn,A,[78])
    retained=conn.execute("SELECT * FROM saas_operator_dialog_reads WHERE tenant_id<>%s::uuid OR lead_id<>78 ORDER BY tenant_id,lead_id",(A,)).fetchall()
    result=purge.apply(conn,*args,prior=exact['fingerprint'],receipt=receipt,key=KEY,
                       expected_histories=1,expected_messages=1,exact_read_count=2)
    assert result['status']=='purged' and result['task_count']==2 and result['operator_read_cursors']==2
    assert before_messages==purge.message_snapshot(conn,A,[78])
    assert conn.execute("SELECT * FROM saas_operator_dialog_reads ORDER BY tenant_id,lead_id").fetchall()==retained
    assert conn.execute("SELECT kommo_task_id FROM saas_crm_tasks").fetchall()==[{'kommo_task_id':92}]
    assert conn.execute("SELECT kommo_lead_id FROM saas_crm_deals").fetchall()==[{'kommo_lead_id':79}]
    assert conn.execute("SELECT count(*) n FROM saas_crm_task_purge_markers").fetchone()['n']==2


@pytest.mark.parametrize('kind',['changed','wrong_pointer','wrong_provider','wrong_count','tampered_receipt'])
def test_exact_pipeline_fails_before_touching_any_data_on_bad_read_scope(cohort,kind):
    board,args=cohort
    conn=Adapter(board)
    _seed_read_cursors(board)
    prepared=purge.prepare(conn,*args,key=KEY,exact_read_count=2)
    receipt=prepared['receipt']
    if kind=='changed':
        board.execute("UPDATE saas_operator_dialog_reads SET last_read_at=last_read_at+interval '1 second' WHERE telegram_id=11 AND lead_id=78")
    elif kind=='wrong_pointer':
        board.execute("UPDATE saas_operator_dialog_reads SET last_read_message_id=gen_random_uuid() WHERE telegram_id=11 AND lead_id=78")
    elif kind=='wrong_provider':
        board.execute("UPDATE saas_operator_dialog_reads SET provider='connect' WHERE telegram_id=11 AND lead_id=78")
    elif kind=='wrong_count':
        board.execute("INSERT INTO saas_operator_dialog_reads (tenant_id,telegram_id,provider,channel_id,conversation_id,lead_id,last_read_at) VALUES(%s::uuid,11,'kommo','kommo','c',78,now())",(A,))
    else:
        receipt['data']['read_state']['count']=3
    board.commit()
    snapshot=conn.execute("SELECT * FROM saas_operator_dialog_reads ORDER BY tenant_id,lead_id,telegram_id,conversation_id").fetchall()
    if kind in {'wrong_pointer','wrong_provider','wrong_count'}:
        assert 'unverified_operator_read_cursors' in purge.prepare(conn,*args,key=KEY,exact_read_count=2)['blockers']
    with pytest.raises(ValueError,match='receipt_read_cursor_scope_changed|receipt_authentication_failed'):
        purge.apply(conn,*args,prior=prepared['fingerprint'],receipt=receipt,key=KEY,
                    expected_histories=1,expected_messages=1,exact_read_count=2)
    assert conn.execute("SELECT * FROM saas_operator_dialog_reads ORDER BY tenant_id,lead_id,telegram_id,conversation_id").fetchall()==snapshot
    assert conn.execute("SELECT count(*) n FROM saas_crm_deals").fetchone()['n']==1
    assert conn.execute("SELECT count(*) n FROM saas_crm_tasks").fetchone()['n']==2
    assert conn.execute("SELECT count(*) n FROM saas_crm_retained_kommo_chat_scope").fetchone()['n']==0

def _prepare_exact_message_fixture(board):
    from tenant_kommo_message_purge_marker import migrate
    with board.cursor() as cur:
        migrate(cur)
    board.execute("""UPDATE saas_crm_messages SET raw='{"id":"file-ref","chat_id":"exact-chat","origin":"kommo"}'
      WHERE tenant_id=%s::uuid AND kommo_lead_id=78""",(A,))
    board.execute("""INSERT INTO saas_tenant_audit_events
      (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload,created_at)
      VALUES(gen_random_uuid(),%s::uuid,11,'integration_connected','integration','kommo_manual',
        '{"account_domain":"synthetic.kommo.com"}',now()-interval '1 day')""",(A,))
    board.execute("UPDATE saas_tenant_integrations SET provider='kommo_manual' WHERE tenant_id=%s::uuid AND provider='kommo'",(A,))
    _seed_read_cursors(board)


def test_exact_hidden_purge_removes_messages_and_prevents_same_account_replay(cohort):
    from tenant_crm_repository import CRMRepository
    from tenant_crm_sync_store import connection_id
    from tenant_crm_native_access import CRMAccessError
    board,args=cohort
    _prepare_exact_message_fixture(board)
    conn=Adapter(board)
    _foreign=conn.execute("""INSERT INTO saas_crm_messages
      (id,tenant_id,kommo_lead_id,external_id,direction,channel,body,raw)
      VALUES(gen_random_uuid(),%s::uuid,901,'unrelated','incoming','kommo','UNTOUCHED',
        '{"id":"unrelated","chat_id":"other-chat"}') RETURNING id""",(A,)).fetchone()['id']
    board.commit()
    before=purge.prepare(conn,*args,key=KEY,exact_read_count=2,exact_message_count=1)
    assert not before['blockers'],before['blockers']
    receipt=before['receipt']
    assert receipt['data']['messages_to_remove']['count']==1
    assert 'file-ref' not in str(receipt) and 'exact-chat' not in str(receipt)
    result=purge.apply(conn,*args,prior=before['fingerprint'],receipt=receipt,key=KEY,
        expected_histories=1,expected_messages=1,exact_read_count=2,exact_message_count=1)
    assert result['status']=='purged' and result['deleted_messages']==1 and result['deleted_threads']==1
    assert result['retained_messages']==0 and result['operator_read_cursors']==2
    assert not purge.message_snapshot(conn,A,[78])
    assert len(purge.message_snapshot(conn,A,[901]))==1
    assert conn.execute("SELECT count(*) n FROM saas_crm_retained_kommo_chat_scope").fetchone()['n']==0
    board.commit()
    with board.cursor() as cur:
        expected=connection_id(cur,A)
    board.commit()
    repo=CRMRepository(lambda:board,lambda c:None)
    item={'id':'file-ref','channel':'kommo','raw':{'id':'file-ref','chat_id':'exact-chat'}}
    def write(record=item,binding=expected,lead=78):
        return repo.upsert_messages(tenant_id=A,kommo_lead_id=lead,messages=[record],expected_connection=binding)
    assert write()==0
    board.execute("UPDATE saas_tenant_integrations SET connected_at=connected_at+interval '1 day' WHERE tenant_id=%s::uuid AND provider='kommo_manual'",(A,))
    board.commit()
    with pytest.raises(CRMAccessError,match='kommo_message_binding_changed'):
        write()
    board.rollback()
    with board.cursor() as cur:
        reconnected=connection_id(cur,A)
    board.commit()
    assert write(binding=reconnected)==0
    with pytest.raises(CRMAccessError,match='kommo_message_tombstone_identity_ambiguous'):
        write({**item,'raw':{}},binding=reconnected)
    board.rollback()
    with pytest.raises(CRMAccessError,match='kommo_message_provider_conflict'):
        write({**item,'channel':'connect:other'},binding=reconnected)
    board.rollback()
    # Same account plus external ID on a changed route isn't a verified re-key.
    with pytest.raises(CRMAccessError,match='kommo_message_tombstone_identity_ambiguous'):
        write({**item,'raw':{'id':'file-ref','chat_id':'other-chat'}},binding=reconnected,lead=901)
    board.rollback()
    new_item={'id':'fresh-external','channel':'kommo','raw':{'id':'fresh-external','chat_id':'exact-chat'}}
    assert write(new_item,binding=reconnected)==0
    assert write(new_item,binding=reconnected,lead=902)==1
    board.execute("UPDATE saas_tenant_integrations SET account_domain='different.kommo.com',connected_at=connected_at+interval '1 day' WHERE tenant_id=%s::uuid AND provider='kommo_manual'",(A,))
    board.commit()
    with pytest.raises(CRMAccessError,match='kommo_message_binding_changed'):
        write()
    board.rollback()
    with board.cursor() as cur:
        different=connection_id(cur,A)
    board.commit()
    assert write(binding=different)==1


@pytest.mark.parametrize('kind',['shared_chat','shared_media','unknown_id','second_message','unknown_account','oauth_footprint'])
def test_exact_message_scope_fails_closed_without_removing_other_history(cohort,kind):
    board,args=cohort
    _prepare_exact_message_fixture(board)
    if kind in ('shared_chat','shared_media'):
        chat='exact-chat' if kind=='shared_chat' else 'other-chat'
        media='https://example.invalid/file' if kind=='shared_media' else ''
        board.execute("""INSERT INTO saas_crm_messages
          (id,tenant_id,kommo_lead_id,external_id,direction,channel,body,raw,media_url)
          VALUES(gen_random_uuid(),%s::uuid,901,'unrelated','incoming','kommo','UNTOUCHED',
            jsonb_build_object('id','unrelated','chat_id',%s::text),%s)""",(A,chat,media))
    elif kind=='unknown_id':
        board.execute("UPDATE saas_crm_messages SET raw='{}' WHERE tenant_id=%s::uuid AND kommo_lead_id=78",(A,))
    elif kind=='unknown_account':
        board.execute("DELETE FROM saas_tenant_audit_events WHERE tenant_id=%s::uuid AND entity_type='integration'",(A,))
    elif kind=='oauth_footprint':
        board.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status,account_domain,connected_at) VALUES(%s::uuid,'kommo','disconnected','synthetic.kommo.com',now())",(A,))
    else:
        board.execute("""INSERT INTO saas_crm_messages
          (id,tenant_id,kommo_lead_id,external_id,direction,channel,body,raw)
          VALUES(gen_random_uuid(),%s::uuid,78,'extra','incoming','kommo','UNTOUCHED',
            '{"id":"extra","chat_id":"exact-chat"}')""",(A,))
    board.commit()
    conn=Adapter(board)
    before=purge.prepare(conn,*args,key=KEY,exact_read_count=2,exact_message_count=1)
    assert before['blockers']
    snapshot=conn.execute("SELECT * FROM saas_crm_messages ORDER BY id").fetchall()
    with pytest.raises(ValueError,match='dependency_conflict'):
        purge.apply(conn,*args,prior=before['fingerprint'],receipt=before['receipt'],key=KEY,
            expected_histories=1,expected_messages=1,exact_read_count=2,exact_message_count=1)
    assert conn.execute("SELECT * FROM saas_crm_messages ORDER BY id").fetchall()==snapshot
    assert conn.execute("SELECT count(*) n FROM saas_crm_kommo_message_purge_markers").fetchone()['n']==0



@pytest.mark.parametrize('case', ['deal_raw_id','deal_raw_pipeline','deal_revision',
                                   'task_raw_id','task_raw_lead','task_entity_type','task_revision'])
def test_exact_purge_rejects_denormalized_observation_mismatch(cohort,case):
    import json

    board,args=cohort
    resource,table,key,ident = (('leads','saas_crm_deals','kommo_lead_id',78)
        if case.startswith('deal') else ('tasks','saas_crm_tasks','kommo_task_id',90))
    if case.endswith('revision'):
        board.execute("""UPDATE saas_crm_board_provenance SET source_revision=repeat('a',64)
            WHERE tenant_id=%s::uuid AND resource=%s AND external_id=%s""",(A,resource,ident))
    else:
        from tenant_kommo_board_provenance import digest
        field,wrong = {
            'deal_raw_id':('id',79), 'deal_raw_pipeline':('pipeline_id',21),
            'task_raw_id':('id',89), 'task_raw_lead':('entity_id',79), 'task_entity_type':('entity_type','contacts'),
        }[case]
        original=board.execute(f"SELECT raw FROM {table} WHERE tenant_id=%s::uuid AND {key}=%s",(A,ident))[0]['raw']
        raw={**original, field:wrong}
        proof=board.execute("""SELECT account_id,connection_generation FROM saas_crm_board_provenance
          WHERE tenant_id=%s::uuid AND resource=%s AND external_id=%s""",(A,resource,ident))[0]
        # Correct cryptographic digests are not scope proof after raw/cached relation drift.
        raw_hash=digest(raw)
        rev=digest(dict(binding=dict(tenant_id=A,provider='kommo',**proof),
                        resource=resource,id=str(raw['id']),raw=raw_hash))
        board.execute(f"UPDATE {table} SET raw=%s::jsonb WHERE tenant_id=%s::uuid AND {key}=%s",(json.dumps(raw),A,ident))
        board.execute("""UPDATE saas_crm_board_provenance SET raw_digest=%s,source_revision=%s
            WHERE tenant_id=%s::uuid AND resource=%s AND external_id=%s""",(raw_hash,rev,A,resource,ident))
    with pytest.raises(ValueError,match=case.split('_')[0]+'_not_verified'):
        purge.prepare(Adapter(board),*args,key=KEY,exact_read_count=0,exact_message_count=0)


def test_exact_pipeline_blocks_unverified_native_task_origin_without_deleting(cohort):
    board,args=cohort
    _prepare_exact_message_fixture(board)
    conn=Adapter(board)
    before=purge.prepare(conn,*args,key=KEY,exact_read_count=2,exact_message_count=1)
    assert not before['blockers']
    board.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,status,origin)
        VALUES(%s::uuid,gen_random_uuid(),'Synthetic native task',11,'open',
        '{"kind":"kommo_deal","id":"78","account_id":"ambiguous.kommo.com"}')""",(A,))
    after=purge.prepare(conn,*args,key=KEY,exact_read_count=2,exact_message_count=1)
    assert after['blockers']=={'saas_crm_native_tasks.origin':1}
    with pytest.raises(ValueError,match='preview_changed'):
        purge.apply(conn,*args,prior=before['fingerprint'],receipt=before['receipt'],key=KEY,
            expected_histories=1,expected_messages=1,exact_read_count=2,exact_message_count=1)
    assert conn.execute("SELECT count(*) n FROM saas_crm_native_tasks WHERE tenant_id=%s::uuid",(A,)).fetchone()['n']==1
    assert len(purge.message_snapshot(conn,A,[78]))==1
