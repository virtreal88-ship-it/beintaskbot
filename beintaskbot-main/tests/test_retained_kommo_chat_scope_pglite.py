"""Retained Kommo read routes using real isolated SQL and synthetic contents."""
from contextlib import nullcontext
import pytest

from test_kommo_board_provenance_postgres import A, B, board, database, db, seed, source
from tenant_linear_policy import TenantLinearError
from tenant_policy import TenantPolicy
from tenant_retained_kommo_chat_scope import capture, migrate
import tenant_chat_attachment_store as attachments
import tenant_chat_history_store as history
import tenant_dialog_access as dialog_access


@pytest.fixture
def chat(board,monkeypatch):
    monkeypatch.setenv('CRM_RETAINED_KOMMO_CHAT_TENANT',A)
    monkeypatch.setattr(history,'_connect',lambda:nullcontext(board))
    monkeypatch.setattr(history,'ensure_schema',lambda conn:None)
    monkeypatch.setattr(attachments,'_connect',lambda:nullcontext(board))
    _,obs=seed(board,'leads',{'id':78,'name':'Synthetic Deal Title','updated_at':100,'created_by':701})
    board.execute("UPDATE saas_crm_deals SET pipeline_id=20,status_id=21 WHERE tenant_id=%s::uuid AND kommo_lead_id=78",(A,))
    board.execute("""UPDATE saas_tenant_integrations SET secrets=decode('beef','hex')
      WHERE tenant_id=%s::uuid AND provider='kommo'""",(A,))
    board.execute("""INSERT INTO saas_crm_messages
      (id,tenant_id,kommo_lead_id,external_id,direction,channel,message_type,media_url,body,raw)
      VALUES(gen_random_uuid(),%s::uuid,78,'file-ref','incoming','kommo','document',
      'https://example.invalid/file','Synthetic attachment','{"synthetic":true}')""",(A,))
    with board.cursor() as cur: migrate(cur)
    revision=board.execute("SELECT source_revision FROM saas_crm_board_provenance WHERE resource='leads' AND external_id=78")[0]['source_revision']
    board.commit()
    return board,obs.binding.account_id,revision


def purge_synthetic(chat):
    db,account,revision=chat
    with db.cursor() as cur: capture(cur,A,11,lead=78,account=account,revision=revision)
    db.execute("DELETE FROM saas_crm_board_provenance WHERE tenant_id=%s::uuid AND resource='leads' AND external_id=78",(A,))
    db.execute("DELETE FROM saas_crm_deals WHERE tenant_id=%s::uuid AND kommo_lead_id=78",(A,))
    db.commit()


def test_history_and_attachment_same_after_verified_purge(chat):
    db,_,_=chat
    owner={'tenant_id':A,'telegram_id':11}
    before_history=history.page(owner,78)
    before_file=attachments.load(owner,78,'file-ref')['row']
    purge_synthetic(chat)
    assert history.page(owner,78)==before_history
    assert attachments.load(owner,78,'file-ref')['row']==before_file
    saved=db.execute("SELECT * FROM saas_crm_retained_kommo_chat_scope")
    assert not set(saved[0]) & {'raw','body','media_url','name','phone'}
    assert not db.execute('SELECT * FROM saas_crm_deals WHERE kommo_lead_id=78')
    # The fallback was not put in generic deal/lead authorization (which
    # also protects import and modification routes).
    with db.cursor() as cur, pytest.raises(TenantLinearError):
        dialog_access.require_kommo_lead_read(cur,A,TenantPolicy({**owner,'active':True,'role':'owner'}),78)


def test_wrong_account_generation_and_inactive_member_denied(chat):
    db,_,_=chat
    owner={'tenant_id':A,'telegram_id':11}
    for check in (lambda:history.page({'tenant_id':B,'telegram_id':22},78),
                  lambda:attachments.load({'tenant_id':B,'telegram_id':22},78,'file-ref')):
        with pytest.raises(TenantLinearError): check()
    purge_synthetic(chat)
    db.execute("UPDATE saas_tenant_integrations SET connected_at=connected_at+interval '1 sec' WHERE tenant_id=%s::uuid",(A,))
    for access in (lambda:history.page(owner,78),lambda:attachments.load(owner,78,'file-ref')):
        with pytest.raises(TenantLinearError): access()
    db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid",(A,))
    assert len(history.page(owner,78)['messages'])==1
    with pytest.raises(TenantLinearError): attachments.load(owner,78,'file-ref')
    db.execute("UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s::uuid AND telegram_id=11",(A,))
    with pytest.raises(TenantLinearError): history.page(owner,78)


def test_capture_refuses_stale_proof_other_actor_and_other_provider(chat):
    db,account,revision=chat
    with db.cursor() as cur:
        for actor,host,rev in ((22,account,revision),(11,account,'0'*64),
                               (11,'other.kommo.com',revision)):
            with pytest.raises(ValueError): capture(cur,A,actor,lead=78,account=host,revision=rev)
    assert not db.execute('SELECT * FROM saas_crm_retained_kommo_chat_scope')




def test_same_staff_scope_before_after_and_revocation(chat,monkeypatch):
    db,_,_=chat
    for actor in (71,72):
        db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,active,permissions)
            VALUES(%s::uuid,%s,'manager',true,'["dialogs","deals"]')""",(A,actor))
    config={'pipelines':[{'pipeline_id':20,'active':True}],
            'stages':[{'pipeline_id':20,'stage_id':21,'settings':{}}],
            'policies':{'members':{'71':{'pipeline_ids':[20]}}}}
    monkeypatch.setattr(history,'_read_tenant_workflow',lambda *_:config)
    monkeypatch.setattr(attachments,'_read_tenant_workflow',lambda *_:config)
    allowed={'tenant_id':A,'telegram_id':71}
    denied={'tenant_id':A,'telegram_id':72}
    def routes(actor):
        return history.page(actor,78),attachments.load(actor,78,'file-ref')['row']
    def assert_denied(actor):
        with pytest.raises(TenantLinearError): history.page(actor,78)
        with pytest.raises(TenantLinearError): attachments.load(actor,78,'file-ref')
    before=routes(allowed)
    assert_denied(denied)
    purge_synthetic(chat)
    assert routes(allowed)==before
    assert_denied(denied)
    config['policies']['members'].clear()
    assert_denied(allowed)


def test_changed_account_denies_same_numeric_thread(chat):
    db,_,_=chat
    owner={'tenant_id':A,'telegram_id':11}
    purge_synthetic(chat)
    db.execute("UPDATE saas_tenant_integrations SET account_domain='other.kommo.com' WHERE tenant_id=%s::uuid",(A,))
    with pytest.raises(TenantLinearError): history.page(owner,78)
    with pytest.raises(TenantLinearError): attachments.load(owner,78,'file-ref')
