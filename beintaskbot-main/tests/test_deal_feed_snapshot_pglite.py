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
    assert (task['description'],task['text'])==('Confirmed task text','Confirmed task text')
    event,=snapshot['feed_events']
    assert (event['stage_from'],event['stage_to'])==('Sent','Accepted')
