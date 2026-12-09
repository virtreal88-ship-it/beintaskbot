"""Isolated SQL verification of offline placement. No production/provider requests."""
from contextlib import nullcontext
import json

import pytest
from test_kommo_board_provenance_postgres import A,B,board,cache,database,db,seed,source
from tenant_crm_native_access import CRMAccessError
from tenant_crm_repository import CRMRepository
from tenant_kommo_local_state import migrate,read,write
import tenant_kommo_native_placement as placement


@pytest.fixture
def offline(board,monkeypatch):
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',f'{A},{B}')
    monkeypatch.setattr(placement,'_connect',lambda:board)
    raw,observation=seed(board,'leads',{'id':12,'name':'Synthetic','pipeline_id':20,'status_id':201,'updated_at':100})
    cache(board,'leads',{'id':13,'name':'Unproven','updated_at':100})
    board.execute("UPDATE saas_crm_deals SET pipeline_id=20,status_id=201 WHERE tenant_id=%s",(A,))
    board.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    board.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings) VALUES
        (%s::uuid,'local','Sales','{"provider":"beintaskbot"}'),
        (%s::uuid,'legacy','External','{"provider":"kommo"}'),
        (%s::uuid,'foreign','Foreign','{"provider":"beintaskbot"}')""",(A,A,B))
    board.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES
        (%s::uuid,'local','one','Incoming'),(%s::uuid,'local','two','Negotiating'),
        (%s::uuid,'legacy','one','Imported'),(%s::uuid,'foreign','one','Private')""",(A,A,A,B))
    with board.cursor() as cur:
        migrate(cur)
        write(cur,observation.binding,'leads',12,{'deal_fields':{'title':'Preserve me'}})
    board.commit()
    return board,observation,raw,CRMRepository(lambda:nullcontext(board),lambda c:None)


def test_offline_move_keeps_single_original_card_and_preserves_bindings(offline, monkeypatch):
    db,obs,raw,repo=offline
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    args={'lead_id':'12','pipeline_id':'local','stage_id':'one','revision':row['native_placement_revision']}
    first=placement.move(A,11,args)
    assert first['lead_id']=='12' and first['native_placement']['stage_name']=='Incoming'
    assert first['native_placement_revision']!=args['revision']
    rows,total=repo.list_deals(tenant_id=A)
    assert len(rows)==total==2
    picked=next(row for row in rows if row['kommo_lead_id']==12)
    assert picked['raw']==raw and picked['pipeline_id']==20 and picked['status_id']==201
    assert picked['native_placement']==first['native_placement']
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement']==first['native_placement']
    assert next(row for row in rows if row['kommo_lead_id']==13)['native_placement_unverified']
    with db.cursor() as cur:
        assert read(cur,obs.binding,'leads',12)['deal_fields']=={'title':'Preserve me'}
    assert repo.list_deals(tenant_id=A,scope=[{'pipeline_id':99,'status_ids':[101]}])==([],0)
    assert db.execute("SELECT count(*)::int AS n FROM saas_crm_native_deals")==[{'n':0}]
    with pytest.raises(CRMAccessError,match='native_placement_changed'):
        placement.move(A,11,{**args,'stage_id':'two'})
    second=placement.move(A,11,{**args,'stage_id':'two','revision':first['native_placement_revision']})
    assert second['native_placement']['stage_name']=='Negotiating'
    transition=second['feed_event']
    assert (transition['kind'],transition['stage_from'],transition['stage_to'])==('stage_changed','Incoming','Negotiating')
    from tenant_sales_deal_events import feed_events
    with db.cursor() as cur:
        assert feed_events(cur,A,'kommo_lead',12,obs.binding,placement_pipeline_ids={'local'})==[transition]
        restricted,=feed_events(cur,A,'kommo_lead',12,obs.binding,placement_pipeline_ids={'foreign'})
        assert 'stage_from' not in restricted and 'stage_to' not in restricted
        assert not feed_events(cur,A,'kommo_lead',12)
        assert not feed_events(cur,A,'kommo_lead',12,obs.binding)
        assert not feed_events(cur,B,'kommo_lead',12)
        assert not feed_events(cur,A,'kommo_lead',13,obs.binding)
        from dataclasses import replace
        assert not feed_events(cur,A,'kommo_lead',12,replace(obs.binding,connection_generation='different'),
                               placement_pipeline_ids={'local'})
        assert not feed_events(cur,A,'kommo_lead',12,replace(obs.binding,account_id='different'),
                               placement_pipeline_ids={'local'})
        db.commit()
    import tenant_platform
    from tenant_kommo_local_deal import deal_projection
    from tenant_scoped_access_store import read_access_profile
    monkeypatch.setattr(tenant_platform,'_connect',lambda:db)
    with db.cursor() as cur:
        owner=read_access_profile(cur,A,11)
    for role in ('owner','manager'):
        db.commit()
        staff={**owner,'role':role,'workflow':{'pipelines':[{'pipeline_id':20}],'policies':{'modules':{'deals':True},
               'members':{'11':{'pipeline_ids':['local',20]}}}},'permissions':['deals','deals:view']}
        snapshot=deal_projection(staff,row,include_events=True)
        assert snapshot['feed_events']==[transition]
    db.commit()
    again=placement.move(A,11,{**args,'stage_id':'two','revision':second['native_placement_revision']})
    assert again=={k:v for k,v in second.items() if k!="feed_event"}
    assert db.execute("SELECT count(*)::int AS n FROM saas_tenant_audit_events WHERE action='kommo_deal_native_placement'")==[{'n':2}]


def test_destinations_permissions_and_source_provenance_fail_closed(offline):
    db,obs,raw,repo=offline
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    args={'lead_id':'12','pipeline_id':'local','stage_id':'one','revision':row['native_placement_revision']}
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,77,'operator','Staff','["deals"]')""",(A,))
    db.commit()
    with pytest.raises(CRMAccessError,match='forbidden'):
        placement.move(A,77,args)
    for destination in ('legacy','foreign'):
        with pytest.raises(CRMAccessError,match='native_placement_stage_unavailable'):
            placement.move(A,11,{**args,'pipeline_id':destination})
    with pytest.raises(CRMAccessError,match='native_placement_source_unverified'):
        placement.move(A,11,{**args,'lead_id':'13'})
    cache(db,'leads',{**raw,'updated_at':101});db.commit()
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement_unverified']
    with pytest.raises(CRMAccessError,match='native_placement_source_unverified'):
        placement.move(A,11,args)
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    db.commit()
    with pytest.raises(CRMAccessError,match='native_placement_kommo_connected'):
        placement.move(A,11,args)


def test_old_overlay_never_follows_new_account_generation(offline):
    db,obs,raw,repo=offline
    rev=repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement_revision']
    placement.move(A,11,{'lead_id':'12','pipeline_id':'local','stage_id':'one','revision':rev})
    db.execute("""UPDATE saas_crm_board_provenance SET account_id='other.kommo.com',
        connection_generation='kommo:new-observation',source_revision=%s
        WHERE tenant_id=%s AND external_id=12""",('a'*64,A));db.commit()
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    assert 'native_placement' not in row
    assert row['native_placement_revision']!=rev


def test_move_does_not_mutate_tasks_explicit_detach_or_outboxes(offline):
    from uuid import uuid4
    from tenant_native_task_links import deal_feed_linked_tasks
    from tenant_task_deal_binding import migrate as migrate_links, _save_link

    db,obs,raw,repo=offline
    linked,detached=str(uuid4()),str(uuid4())
    binding=obs.binding
    origin=json.dumps({'kind':'kommo_deal','id':'12','account_id':binding.account_id,
                       'connection_generation':binding.connection_generation})
    for ident in (linked,detached):
        db.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,created_by,responsible_id,origin)
            VALUES(%s::uuid,%s::uuid,'Existing CRM task',11,11,%s::jsonb)""",(A,ident,origin))
    db.execute("""INSERT INTO saas_crm_tasks(tenant_id,kommo_task_id,kommo_lead_id,text)
        VALUES(%s::uuid,701,12,'Existing imported task')""",(A,))
    with db.cursor() as cur:
        migrate_links(cur)
        profile={'tenant_id':A,'telegram_id':11}
        _save_link(cur,profile,'native',linked,{'source':'kommo','id':'12'},binding)
        _save_link(cur,profile,'native',detached,None,binding)
        assert [item['id'] for item in deal_feed_linked_tasks(cur,A,'12',binding=binding)]==[linked]
    db.commit()
    tables=['saas_crm_tasks','saas_crm_native_tasks','saas_crm_task_deal_bindings',
            'saas_crm_sync_outbox','saas_crm_relation_outbox','saas_crm_scalar_outbox']
    def snapshots():
        return {table:db.execute(f'SELECT to_jsonb(t) AS row FROM {table} t WHERE tenant_id=%s::uuid ORDER BY to_jsonb(t)::text',(A,))
                for table in tables}
    before=snapshots()
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    result=placement.move(A,11,{'lead_id':'12','pipeline_id':'local','stage_id':'one',
                                    'revision':row['native_placement_revision']})
    assert result['native_placement']['stage_id']=='one'
    assert snapshots()==before
    with db.cursor() as cur:
        assert [item['id'] for item in deal_feed_linked_tasks(cur,A,'12',binding=binding)]==[linked]

def test_filter_placement_before_count_and_pagination(offline):
    db, obs, raw, repo = offline
    for i in range(21,32):
        cache(db, 'leads', {'id':i, 'name':'Newer unrelated', 'pipeline_id':20, 'status_id':201, 'updated_at':150+i})
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    raw2, obs2=seed(db,'leads',{'id':99,'name':'Second matching deal','pipeline_id':20,'status_id':201,'updated_at':199})
    db.execute("UPDATE saas_crm_deals SET pipeline_id=20,status_id=201 WHERE tenant_id=%s",(A,))
    db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    db.commit()
    for ident in (12,99):
        rev=repo.get_deal(tenant_id=A,kommo_lead_id=ident)['native_placement_revision']
        placement.move(A,11,{'lead_id':str(ident),'pipeline_id':'local','stage_id':'one','revision':rev})
    def page(**kw):
        return repo.list_deals(tenant_id=A,native_placement_pipeline='local',limit=1,**kw)
    first, total=page()
    second, next_total=page(offset=1)
    assert total==next_total==2
    assert {first[0]['kommo_lead_id'],second[0]['kommo_lead_id']}=={12,99}
    assert page(scope=[{'pipeline_id':99,'status_ids':[101]}])==([],0)
    db.execute("UPDATE saas_crm_deals SET name='Second matching deal' WHERE tenant_id=%s AND kommo_lead_id=99",(A,))
    match, matched=page(search='Second matching')
    assert matched==1 and match[0]['kommo_lead_id']==99
    cache(db,'leads',{**raw2,'updated_at':200})
    db.commit()
    rows, total=page()
    assert total==1 and rows[0]['kommo_lead_id']==12
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    db.commit()
    assert page()==([],0)

def test_native_pipeline_filter_before_page(offline,monkeypatch):
    import tenant_crm_native_deals as native
    db,_,_,_=offline
    monkeypatch.setattr(native,'_connect',lambda: db)
    db.execute("""INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id)
        VALUES(%s::uuid,gen_random_uuid(),'Native A','local','one'),(%s::uuid,gen_random_uuid(),'Native B','local','two'),
              (%s::uuid,gen_random_uuid(),'Other','legacy','one'),(%s::uuid,gen_random_uuid(),'Other tenant','foreign','one')""",(A,A,A,B))
    db.commit()
    first=native.list_deals(A,limit=1,actor_id=11,pipeline_id='local')
    second=native.list_deals(A,limit=1,actor_id=11,pipeline_id='local',offset=1)
    assert {first[0]['title'],second[0]['title']}=={'Native A','Native B'}
    assert native.list_deals(A,actor_id=11,pipeline_id='foreign')==[]

@pytest.mark.parametrize("failure,expected,attempts",[
    ("lock_once",200,2),("lock_twice",503,2),
    ("revision_conflict",409,0),("unknown_commit",503,1),
])
def test_single_stage_save_retries_only_definitely_aborted_transaction(offline, monkeypatch,
                                                                      failure, expected, attempts):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from psycopg import OperationalError
    from psycopg.errors import LockNotAvailable
    from tenant_scoped_access_store import read_access_profile

    db, _, _, repo = offline
    with db.cursor() as cur:
        profile = read_access_profile(cur, A, 11)
    row = repo.get_deal(tenant_id=A, kommo_lead_id=12)
    db.commit()
    real_audit = placement.audit
    tried = []
    def audit(*args):
        tried.append(True)
        event = real_audit(*args)
        if failure == "lock_twice" or failure == "lock_once" and len(tried) == 1:
            raise LockNotAvailable("synthetic lock timeout after audit insert")
        if failure == "unknown_commit":
            raise OperationalError("synthetic lost connection")
        return event
    monkeypatch.setattr(placement, "audit", audit)

    async def request():
        origin = "https://synthetic.example"
        app = web.Application()
        path = "/api/platform/crm/deals/native-placement"
        app.router.add_post(path, placement.handler(lambda request: profile, origin))
        async with TestClient(TestServer(app)) as client:
            response = await client.post(path, headers={"Origin":origin},
                params={"expected_tenant_id":A,"expected_user_id":"11"},
                json={"lead_id":"12","pipeline_id":"local","stage_id":"one",
                      "revision":"0"*64 if failure == "revision_conflict" else row["native_placement_revision"]})
            assert response.status == expected
            receipt = await response.json()
            assert receipt["success"] == (expected == 200)
            if expected == 200:
                assert receipt["native_placement"]["stage_id"] == "one"
            elif expected == 409:
                assert receipt["error"] == "native_placement_changed"

    asyncio.run(request())
    saved = db.execute("SELECT count(*)::int AS n FROM saas_tenant_audit_events WHERE action='kommo_deal_native_placement'")
    assert saved == [{"n":int(expected == 200)}]
    assert len(tried) == attempts
