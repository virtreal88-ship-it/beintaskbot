from contextlib import nullcontext
import uuid
from test_kommo_board_provenance_postgres import A, board, database, db, source
from test_crm_import_provenance_postgres import observed
from tenant_crm_repository import CRMRepository
from tenant_crm_sync_data import deleted_page, normalize_page
from tenant_crm_sync_import import import_deals
from tenant_crm_sync_store import SyncPageStore, connection_id, ensure_sync_schema
from tenant_lead_purge_marker import marker, migrate, skip_ids
from tenant_crm_relation_contract import ProviderBinding


def test_lead_replay_fences_verified_and_unbound_writers(board):
    ensure_sync_schema(board)
    with board.cursor() as cur:
        migrate(cur)
        keys=marker(A,'synthetic.kommo.com',42)
        cur.execute("INSERT INTO saas_crm_lead_purge_markers VALUES(%s::uuid,%s,%s)",(A,*keys))
        for account,expected in [('synthetic.kommo.com',{42}),('distinct.kommo.com',set())]:
            assert skip_ids(cur,A,[42,43],ProviderBinding(A,'kommo',account,'new'))==expected
        assert skip_ids(cur,A,[42,43])=={42}
        assert import_deals(cur,A,[{'id':42,'updated_at':1794355200}])==0
        run=str(uuid.uuid4())
        cid=connection_id(cur,A)
        cur.execute("""INSERT INTO saas_crm_sync_jobs(tenant_id,resource,run_id,connection_id,status)
             VALUES(%s::uuid,'leads',%s::uuid,%s,'queued')""",(A,run,cid))
    repo=CRMRepository(lambda:nullcontext(board),lambda _:None)
    assert repo.upsert_deals(tenant_id=A,deals=[{'id':42},{'id':43}])==1
    job=dict(tenant_id=A,resource='leads',run_id=run,connection_id=cid,phase='active')
    rows,proof=observed('leads',(42,44),pipeline_id=20,status_id=21)
    SyncPageStore(board,job).save_page(normalize_page('leads',rows,{}),done=False,observation=proof)
    assert board.execute("SELECT last_record_id,records_saved FROM saas_crm_sync_jobs WHERE resource='leads'")==[{'last_record_id':44,'records_saved':1}]
    SyncPageStore(board,{**job,'phase':'deleted'}).save_page(deleted_page(
        [{'id':42,'updated_at':1794441600,'is_deleted':True}]),done=False)
    assert board.execute("SELECT last_record_id,records_saved FROM saas_crm_sync_jobs WHERE resource='leads'")==[{'last_record_id':42,'records_saved':1}]
    assert not board.execute("SELECT * FROM saas_crm_deals WHERE kommo_lead_id=42")
    assert not board.execute("SELECT * FROM saas_crm_board_provenance WHERE resource='leads' AND external_id=42")
