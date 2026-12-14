import uuid
import pytest
import tenant_external_dialog_documents as documents
import tenant_external_dialog_route as routes
import tenant_external_dialog_phone as phones
import tenant_instagram_document_origins as backlinks
import tenant_instagram_related_channels as channels
from tenant_instagram_work import provision_schema
from tenant_linear_policy import TenantLinearError
from test_external_dialog_documents import database,db,external,create,ACCOUNT
from test_tenant_support_inbox import A,PROFILE


@pytest.fixture
def ig(external,monkeypatch):
    db,_=external
    monkeypatch.setenv('INSTAGRAM_INBOX_ENABLED','1')
    monkeypatch.setenv('INSTAGRAM_TENANT_ID',A)
    monkeypatch.setenv('INSTAGRAM_SOURCE_ID',ACCOUNT)
    monkeypatch.setattr(backlinks,'_connect',lambda:db)
    monkeypatch.setattr(channels,'_connect',lambda:db)
    with db.cursor() as cur:
        provision_schema(cur)
    db.commit()
    key={'provider':'instagram','lead_id':0,'conversation_id':'meta-ig-thread','channel_id':ACCOUNT}
    proof=routes.attest(key,{'provider':'instagram','thread':'meta-ig-thread','account_id':'910','peer':'911',
        'generation':'a'*32,'confirmed_phone':'+994500000000','phone_origin':'tiktok_contact_card'})
    assert not proof['confirmed_phone']
    return db,proof


def test_documents_tasks_without_deal_backlinks_and_retry(ig):
    db,proof=ig
    company,_=create(ig,'company',{'name':'IG Company'})
    contact,_=create(ig,'contact',{'name':'Customer'})
    task,command=create(ig,'task',{'text':'Call back','responsible_id':11,'due_at':'2027-01-01T09:00:00Z'})
    assert not documents.operate(PROFILE,proof,command)['created']
    stored=db.execute("SELECT deal_id,origin,contact_id::text,company_id::text FROM saas_crm_native_tasks WHERE id=%s",(task['id'],))[0]
    assert stored['deal_id'] is None and stored['origin']['source_revision']==proof['source_revision']
    assert stored['contact_id']==contact['id'] and stored['company_id']==company['id']
    ticket,_=create(ig,'ticket',{'title':'Question','description':'Dispatch time'})
    deal,_=create(ig,'deal',{'title':'Order','pipeline_id':'external','stage_id':'new'})
    assert backlinks.candidates(PROFILE,'ticket',ticket['id'],proof)[0]['source_revision']==proof['source_revision']
    listing=documents.operate(PROFILE,proof,{'action':'list'})
    assert all(len(listing['documents'][k])==1 for k in ('deals','tasks','tickets','companies','contacts'))
    assert listing['whatsapp']==[] and listing['can_manage']
    match=documents.operate(PROFILE,proof,{'action':'search','kind':'deal','fields':{'query':'Ord'}})
    assert match['items']==[{'label':'Order','id':deal['id']}]
    unlink={'action':'unlink','kind':'deal','id':deal['id'],'expected_route_revision':proof['source_revision']}
    assert not documents.operate(PROFILE,proof,unlink)['linked']
    assert documents.operate(PROFILE,proof,{'action':'list'})['suggested_deals']==[{'label':'Order','id':deal['id']}]
    assert not backlinks.candidates(PROFILE,'deal',deal['id'],proof)
    assert documents.operate(PROFILE,proof,{**unlink,'action':'link'})['linked']
    with pytest.raises(TenantLinearError):
        documents.operate(PROFILE,{**proof,'source_revision':'b'*64},unlink)
    assert len(db.execute('SELECT id FROM saas_crm_native_tasks'))==1


def test_synced_contact_and_deal_keep_local_edges_and_replay_once(ig,monkeypatch):
    db,proof=ig
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    company,_=create(ig,'company',{'name':'Local company'})
    for kind in ('contact','deal'):
        db.execute("""INSERT INTO saas_crm_provider_settings(tenant_id,entity_type,provider,mode,primary_provider,
            sync_direction,allowed_fields,enabled_since) VALUES(%s,%s,'kommo','beintaskbot','beintaskbot',
            'bidirectional','["description"]',now())""",(A,kind))
    db.commit()
    contact,contact_command=create(ig,'contact',{'name':'Without phone'})
    deal,deal_command=create(ig,'deal',{'title':'Incoming lead','pipeline_id':'external','stage_id':'new','responsible_id':11})
    for result,command in ((contact,contact_command),(deal,deal_command)):
        replay=documents.operate(PROFILE,proof,command)
        assert replay=={'id':result['id'],'kind':result['kind'],'created':False}
        assert backlinks.candidates(PROFILE,result['kind'],result['id'],proof)[0]['source_revision']==proof['source_revision']
    assert db.execute('SELECT phone,company_id FROM saas_crm_native_contacts')==[{'phone':'','company_id':None}]
    assert db.execute('SELECT company_id,contact_id FROM saas_crm_native_deals')==[{'company_id':None,'contact_id':None}]
    related=documents.operate(PROFILE,proof,{'action':'list','parent_document':{'kind':'company','id':company['id']}})
    assert [str(row['id']) for row in related['documents']['contacts']]==[contact['id']]
    assert [str(row['id']) for row in related['documents']['deals']]==[deal['id']]


def test_phone_conflicts_and_sources(ig):
    db,proof=ig
    one={'phone':'+994501234567','message_id':'msg-a'}
    two={'phone':'+994551234567','message_id':'msg-b'}
    def send(candidates,**fields):
        pr={**proof,'phone_candidates':candidates,'phones_truncated':False}
        action='set_phone' if fields else 'phone'
        return documents.operate(PROFILE,pr,{'action':action,'expected_route_revision':proof['source_revision'],'fields':fields})
    assert send([one,two])['phone']['revision']==0
    saved=send([one])['phone']
    assert (saved['phone'],saved['origin'],saved['source_message'])==(one['phone'],'customer_message','msg-a')
    assert send([one,two])['phone']==saved
    with pytest.raises(TenantLinearError,match='phone_evidence_changed'):
        send([one,two],phone=two['phone'],source_message='msg-a',previous_revision=1)
    manual=send([one,two],phone='055 222 33 44',previous_revision=1)['phone']
    assert manual=={'phone':'+994552223344','origin':'staff','source_message':None,'revision':2}
    with pytest.raises(TenantLinearError,match='phone_changed'):
        send([one,two],phone=one['phone'],previous_revision=1)
    assert send([],phone='',previous_revision=2)['phone']['phone']==''
    assert send([one])['phone']['phone']==''
    assert not db.execute("SELECT 1 FROM saas_external_dialog_routes WHERE confirmed_phone<>''")
    assert not db.execute('SELECT id FROM saas_crm_native_contacts')


def test_only_explicit_contact_shares_authorized_channels(ig,external):
    from test_tenant_support_inbox import CA
    db,proof=ig
    contact,_=create(ig,'contact',{'name':'Known customer'})
    other,_=create(external,'contact',{'name':'Known customer'})
    route={'kind':'contact','id':contact['id'],'action':'link','expected_route_revision':external[1]['source_revision']}
    documents.operate(PROFILE,external[1],route)
    jid='994700000001@s.whatsapp.net'
    db.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,conversation_kind)
        VALUES(%s,%s,%s,9901,'contact')""",(A,CA,jid))
    db.execute("""INSERT INTO saas_crm_native_dialog_contacts(tenant_id,provider,lead_id,channel_id,conversation_id,
        contact_id,customer_phone,created_by) VALUES(%s,'connect',9901,%s,%s,%s,'994700000001',11)""",
        (A,CA,jid,contact['id']));db.commit()
    whatsapp,tiktok=channels.related(PROFILE,proof,contact['id'])
    assert [(r['channel_id'],r['conversation_id']) for r in whatsapp]==[(CA,jid)]
    assert [r['source_revision'] for r in tiktok]==[external[1]['source_revision']]
    with pytest.raises(TenantLinearError,match='contact_not_linked'):
        channels.related(PROFILE,proof,other['id'])
    db.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s AND telegram_id=11',(A,));db.commit()
    with pytest.raises(TenantLinearError):
        channels.related(PROFILE,proof,contact['id'])


def test_task_form_pins_revision_and_replays_once(ig):
    from tenant_crm_native_tasks import create_task,NativeTaskAccessError
    db,proof=ig
    origin={k:proof[k] for k in ('provider','conversation_id','channel_id','source_revision')}
    origin['kind']='dialog'
    args=dict(created_by=11,actor_id=11,idempotency_key=str(uuid.uuid4()),origin=origin,route_proof=proof,connection=db)
    task=create_task(A,None,'From Instagram',11,**args)
    assert str(task['id'])==str(create_task(A,None,'From Instagram',11,**args)['id'])
    assert not task['deal_id']
    with pytest.raises((NativeTaskAccessError,TenantLinearError)):
        create_task(A,None,'From Instagram',11,**{**args,'origin':{**origin,'source_revision':'f'*64}})
    assert len(db.execute('SELECT id FROM saas_crm_native_tasks'))==1


def test_instagram_evidence_needs_provider_owner_and_peer(ig):
    _,proof=ig
    route={k:proof[k] for k in ('provider','channel_id','conversation_id','lead_id')}
    base={'provider':'instagram','thread':route['conversation_id'],'account_id':'100','peer':'200','generation':'a'*32}
    for changed in ({'thread':'wrong'},{'peer':'100'},{'peer':'unverified'},{'account_id':None},{'provider':'tiktok'}):
        with pytest.raises(TenantLinearError):routes.attest(route,{**base,**changed})
    assert phones.normalize('050 123 45 67')=='+994501234567'


def test_contact_backlink_requires_an_explicit_instagram_link(ig):
    db, proof = ig
    linked, _ = create(ig, 'contact', {'name': 'Same display name'})
    other = str(uuid.uuid4())
    db.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name)
        VALUES(%s,%s,'Same display name')""", (other,A))
    db.commit()

    found = backlinks.candidates(PROFILE, 'contact', linked['id'], proof)
    assert [(row['account_id'],row['thread_id'],row['source_revision']) for row in found] == [
        (proof['channel_id'],proof['conversation_id'],proof['source_revision'])
    ]
    assert backlinks.candidates(PROFILE, 'contact', other, proof) == []
