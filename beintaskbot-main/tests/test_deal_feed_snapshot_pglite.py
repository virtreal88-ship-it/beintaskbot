"""The deal response uses real isolated PostgreSQL rows, not mock task descriptions."""
import json
import uuid
from types import SimpleNamespace

from test_tenant_support_inbox import A, B, PROFILE, db, database
from test_kommo_board_provenance_postgres import board, seed, source
import tenant_crm_native_deals as deals
from tenant_native_task_links import deal_feed_linked_tasks
from tenant_sales_deal_events import feed_events, record


def test_native_deal_snapshot_includes_task_text_and_exact_committed_transition(db, monkeypatch):
    ident, task, other = (str(uuid.uuid4()) for _ in range(3))
    monkeypatch.setattr(deals, "_connect", lambda: db)
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s::uuid,'p')",(A,))
    for stage, name in (('open','New lead'),('review','Needs review')):
        db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s::uuid,'p',%s,%s)",(A,stage,name))
    db.execute("INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id) VALUES(%s::uuid,%s::uuid,'Sale','p','review')",(A,ident))
    for key, parent, text in ((task,ident,'Real task description'),(str(uuid.uuid4()),None,'Wrong deal')):
        db.execute("INSERT INTO saas_crm_native_tasks(tenant_id,id,text,deal_id,created_by,responsible_id) VALUES(%s::uuid,%s::uuid,%s,%s::uuid,11,11)",(A,key,text,parent))
    with db.cursor() as cur:
        event,=record(cur,A,11,{'id':ident,'pipeline_id':'p','stage_id':'review'},{'pipeline_id':'p','stage_id':'open'})
        pair,=feed_events(cur,A,'native_deal',ident,event_id=event)
        assert (pair['stage_from'],pair['stage_to'])==('New lead','Needs review')
        assert not feed_events(cur,A,'native_deal',other,event_id=event)
    db.commit()
    assert 'feed_tasks' not in deals.get_deal(A,ident,actor_id=11)
    snapshot=deals.get_deal(A,ident,actor_id=11,include_events=True)
    row,=snapshot['feed_tasks']['linked']
    assert row['id']==task and row['text']=='Real task description'
    assert snapshot['feed_events']==[pair]
    assert deals.get_deal(B,ident,actor_id=22,include_events=True) is None


def test_kommo_feed_task_scope_uses_connection_generation(db):
    ids=[str(uuid.uuid4()) for _ in range(3)]
    for key,generation,lead in zip(ids,('current','old','current'),('42','42','43')):
        origin=json.dumps(dict(kind='kommo_deal',id=lead,account_id='acct',connection_generation=generation))
        db.execute("INSERT INTO saas_crm_native_tasks(tenant_id,id,text,created_by,responsible_id,origin) VALUES(%s::uuid,%s::uuid,'Exact linked text',11,11,%s::jsonb)",(A,key,origin))
    with db.cursor() as cur:
        row,=deal_feed_linked_tasks(cur,A,'42',binding=SimpleNamespace(account_id='acct',connection_generation='current'))
        assert (row['id'],row['text'])==(ids[0],'Exact linked text')


def test_kommo_deal_snapshot_uses_confirmed_task_text_not_empty_provider_payload(board, monkeypatch):
    import tenant_platform
    from tenant_kommo_local_deal import deal_projection
    from tenant_kommo_local_state import audit, migrate
    monkeypatch.setattr(tenant_platform,'_connect',lambda:board)
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    raw, observation=seed(board,'leads',{'id':42,'name':'Synthetic','pipeline_id':20,'status_id':201,'updated_at':100})
    seed(board,'tasks',{'id':123,'text':'','task_type_id':2,'updated_at':100})
    board.execute("UPDATE saas_crm_deals SET pipeline_id=20,status_id=201 WHERE tenant_id=%s::uuid AND kommo_lead_id=42",(A,))
    board.execute("UPDATE saas_crm_tasks SET kommo_lead_id=42,text='Confirmed task text' WHERE tenant_id=%s::uuid AND kommo_task_id=123",(A,))
    with board.cursor() as cur:
        migrate(cur)
        audit(cur,observation.binding,11,'kommo_deal_stage_local','kommo_lead',42,{
            'from':{'name':'Sent'},'to':{'name':'Accepted'},
            'account_id':observation.binding.account_id,'connection_generation':observation.binding.connection_generation})
    board.commit()
    profile={**PROFILE,'tenant_id':A,'active':True,'role':'owner'}
    deal={'tenant_id':A,'kommo_lead_id':42,'pipeline_id':20,'status_id':201,'name':'Synthetic','raw':raw}
    snapshot=deal_projection(profile,deal,include_events=True)
    task,=snapshot['feed_tasks']['kommo']
    assert task['status']=='open'
    assert (task['description'],task['text'])==('Confirmed task text','Confirmed task text')
    event,=snapshot['feed_events']
    assert (event['stage_from'],event['stage_to'])==('Sent','Accepted')


def test_kommo_deal_feeds_follow_current_native_task_link_after_move_and_detach(db):
    from tenant_task_deal_binding import migrate, _save_link
    task=str(uuid.uuid4())
    binding=SimpleNamespace(account_id='acct',connection_generation='current')
    profile={'tenant_id':A,'telegram_id':11}
    origin=json.dumps(dict(kind='kommo_deal',id='42',account_id='acct',connection_generation='current'))
    db.execute("INSERT INTO saas_crm_native_tasks(tenant_id,id,text,created_by,responsible_id,origin) VALUES(%s::uuid,%s::uuid,'Current task',11,11,%s::jsonb)",(A,task,origin))
    with db.cursor() as cur:
        migrate(cur)

        def feeds():
            return [[x['id'] for x in deal_feed_linked_tasks(cur,A,lead,binding=binding)] for lead in ('42','43')]

        assert feeds()==[[task],[]]
        _save_link(cur,profile,'native',task,{'source':'kommo','id':'43'},binding)
        assert feeds()==[[],[task]]
        _save_link(cur,profile,'native',task,None,binding)
        assert feeds()==[[],[]]
        cur.execute("SELECT origin FROM saas_crm_native_tasks WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,task))
        assert cur.fetchone()['origin']==json.loads(origin)


def test_imported_task_feeds_follow_local_link_not_cached_provider_deal(board, monkeypatch):
    import tenant_platform
    from tenant_kommo_local_deal import deal_projection
    from tenant_kommo_local_state import migrate as migrate_kommo
    from tenant_task_deal_binding import migrate, _save_link
    from tenant_task_flow import _rows
    monkeypatch.setattr(tenant_platform,'_connect',lambda:board)
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    profile={**PROFILE,'tenant_id':A,'telegram_id':11,'active':True,'role':'owner'}
    native=str(uuid.uuid4())
    deal={}
    for lead in (42,43):
        raw,observation=seed(board,'leads',{'id':lead,'name':str(lead),'pipeline_id':20,'status_id':201,'updated_at':100})
        deal[lead]={'tenant_id':A,'kommo_lead_id':lead,'pipeline_id':20,'status_id':201,'name':str(lead),'raw':raw}
    seed(board,'tasks',{'id':123,'text':'Imported task body','updated_at':100})
    board.execute("UPDATE saas_crm_deals SET pipeline_id=20,status_id=201 WHERE tenant_id=%s::uuid",(A,))
    board.execute("UPDATE saas_crm_tasks SET kommo_lead_id=42 WHERE tenant_id=%s::uuid AND kommo_task_id=123",(A,))
    with board.cursor() as cur:
        migrate(cur)
        migrate_kommo(cur)
    board.commit()

    def feeds():
        return [[x['id'] for x in deal_projection(profile,deal[lead],include_events=True)['feed_tasks']['kommo']]
                for lead in (42,43)]

    def link(source, ident):
        with board.cursor() as cur:
            _save_link(cur,profile,'kommo','123',{'source':source,'id':ident} if source else None,observation.binding)
        board.commit()

    assert feeds()==[['123'],[]]
    link('kommo','43')
    assert feeds()==[[],['123']]
    item,=deal_projection(profile,deal[43],include_events=True)['feed_tasks']['kommo']
    assert item['feed_deal_id']=='43' and item['kommo_lead_id']=='42'
    assert item['description']=='Imported task body'
    link('native',native)
    assert feeds()==[[],[]]
    with board.cursor() as cur:
        row,=_rows(cur,profile,'kommo',native_deal_filter=native,limit=50)
        assert row['id']=='123'
        assert not _rows(cur,{**profile,'tenant_id':B},'kommo',native_deal_filter=native,limit=50)
    link(None,None)
    assert feeds()==[[],[]]
    with board.cursor() as cur:
        assert not _rows(cur,profile,'kommo',native_deal_filter=native,limit=50)


def test_offline_kommo_feed_only_returns_saved_same_origin_records(board,monkeypatch):
    import tenant_platform
    from tenant_kommo_local_deal import deal_projection
    from tenant_kommo_local_state import migrate, write
    from tenant_crm_relation_contract import ProviderBinding
    monkeypatch.setattr(tenant_platform,'_connect',lambda:board)
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    raw, observation=seed(board,'leads',{'id':42,'name':'Synthetic','pipeline_id':20,'status_id':201,'updated_at':100})
    binding=observation.binding
    for ident in (122,123,124):
        seed(board,'tasks',{'id':ident,'text':'Task '+str(ident),'updated_at':100})
        board.execute("UPDATE saas_crm_tasks SET kommo_lead_id=42 WHERE tenant_id=%s::uuid AND kommo_task_id=%s",(A,ident))
    board.execute("UPDATE saas_crm_board_provenance SET connection_generation='wrong' WHERE tenant_id=%s::uuid AND resource='tasks' AND external_id=122",(A,))
    board.execute("UPDATE saas_crm_board_provenance SET raw_digest='wrong' WHERE tenant_id=%s::uuid AND resource='tasks' AND external_id=124",(A,))
    for generation in (binding.connection_generation,'wrong'):
        origin=json.dumps(dict(kind='kommo_deal',id='42',account_id=binding.account_id,connection_generation=generation))
        board.execute("INSERT INTO saas_crm_native_tasks(tenant_id,id,text,created_by,responsible_id,origin) VALUES(%s::uuid,%s::uuid,%s,11,11,%s::jsonb)",(A,str(uuid.uuid4()),'Linked' if generation==binding.connection_generation else 'Foreign',origin))
    with board.cursor() as cur:
        migrate(cur)
        write(cur,binding,'leads',42,{'crm_notes':{'a':{'id':'a','text':'Saved','created_at':100},
            'b':{'id':'b','text':'Deleted','deleted':True}}})
        write(cur,ProviderBinding(A,'kommo',binding.account_id,'wrong'),'leads',42,{'crm_notes':{'c':{'id':'c','text':'Foreign'}}})
    board.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid AND provider IN ('kommo','kommo_manual')",(A,))
    board.commit()
    owner={**PROFILE,'tenant_id':A,'role':'owner','active':True}
    deal={'tenant_id':A,'kommo_lead_id':42,'pipeline_id':20,'status_id':201,'name':'Synthetic','raw':raw}
    snapshot=deal_projection(owner,deal,include_events=True)
    assert [t['id'] for t in snapshot['feed_tasks']['kommo']]==['123']
    assert [t['text'] for t in snapshot['feed_tasks']['linked']]==['Linked']
    assert snapshot['feed_saved_notes']==[{'id':'a','text':'Saved','created_at':100,'editable':False}]
    staff={**owner,'role':'admin','permissions':['deals:view']}
    staff_snapshot=deal_projection(staff,deal,include_events=True)
    assert staff_snapshot['feed_saved_notes']==snapshot['feed_saved_notes']
    assert staff_snapshot['feed_tasks']==snapshot['feed_tasks']
    assert staff_snapshot['feed_events']==snapshot['feed_events']
    for denied in ({**staff,'active':False},{**staff,'tenant_id':B}):
        hidden=deal_projection(denied,deal,include_events=True)
        assert not {'feed_saved_notes','feed_tasks','feed_events'}.intersection(hidden)
    assert 'feed_saved_notes' not in deal_projection(staff,deal,include_events=False)
    assert 'feed_saved_notes' not in deal_projection(owner,{**deal,'raw':{**raw,'updated_at':101}},include_events=True)
