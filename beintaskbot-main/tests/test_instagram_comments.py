from uuid import uuid4
import pytest
from tenant_linear_policy import TenantLinearError
import tenant_instagram_comments as comments
from test_external_dialog_documents import ACCOUNT
from test_tenant_support_inbox import database,db,A,PROFILE
from tenant_instagram_work import provision_schema


@pytest.fixture
def source(db,monkeypatch):
    monkeypatch.setenv('INSTAGRAM_INBOX_ENABLED','1')
    monkeypatch.setenv('INSTAGRAM_TENANT_ID',A)
    monkeypatch.setenv('INSTAGRAM_SOURCE_ID',ACCOUNT)
    monkeypatch.setenv('INSTAGRAM_GATEWAY_TOKEN','g'*40)
    monkeypatch.setattr(comments,'_connect',lambda:db)
    with db.cursor() as cur:provision_schema(cur)
    db.commit()
    return db


def test_comment_source_and_direct_route_are_independently_visible(source):
    import json
    db=source
    source_revision=comments.source_revision(ACCOUNT,'a'*32,'900')
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s,33,'operator','Staff','["dialogs:view"]')""",(A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s,%s,%s::jsonb)""",
        (A,'instagram_dialog_source_'+ACCOUNT,json.dumps({'employee_ids':[33]})))
    db.execute("""INSERT INTO saas_instagram_dialog_work(tenant_id,source_id,thread,source_revision,state,operator_id,revision)
        VALUES(%s,%s,'known-thread',%s,'accepted',11,1)""",(A,ACCOUNT,source_revision));db.commit()
    page={'provider':'instagram','account_id':'42','generation':'a'*32,'items':[
        {'id':'1','media':'100','kind':'FEED','body':'Public','peer':'900','thread':'known-thread','private_used':0}]}
    owner=comments.project(PROFILE,page)
    assert owner['items'][0]['route']['source_revision']==source_revision and owner['can_delete']
    employee=comments.project({'tenant_id':A,'telegram_id':33},page)
    assert not employee['can_reply'] and not employee['can_delete']
    assert not ({'route','peer','thread'} & employee['items'][0].keys())
    assert not employee['items'][0]['private_available'] and owner['items'][0]['private_available']


def test_private_reply_keeps_existing_direct_assignment(source,monkeypatch):
    calls=[]
    monkeypatch.setattr(comments,'_forward',lambda url,headers,data:calls.append(data) or {'state':'accepted'})
    command={'id':'123','action':'private_reply','request':str(uuid4()),'generation':'a'*32,'text':'Reply'}
    proof={'id':'123','thread':'direct','generation':'a'*32,'peer':'77'}
    with pytest.raises(TenantLinearError,match='accept_existing_dialog'):comments.dispatch(PROFILE,command,proof)
    with pytest.raises(TenantLinearError):comments.dispatch(PROFILE,command,{**proof,'generation':'b'*32})
    assert not calls
    assert comments.dispatch(PROFILE,command,{**proof,'thread':None})=={'state':'accepted'}
    assert calls[0]['proof']['thread'] is None


def test_dispatch_and_revocation_before_side_effect(source,monkeypatch):
    calls=[]
    monkeypatch.setattr(comments,'_forward',lambda url,headers,data:calls.append((url,headers,data)) or {'state':'accepted'})
    command={'id':'100','generation':'b'*32,'request':str(uuid4()),'action':'delete'}
    assert comments.dispatch(PROFILE,comments.validate(command))=={'state':'accepted'}
    assert calls[0][1]['X-Operator-Id']=='11' and calls[0][0].endswith('/v1/comments')
    source.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s AND telegram_id=11',(A,));source.commit()
    with pytest.raises(TenantLinearError):comments.dispatch(PROFILE,command)
    assert len(calls)==1
    for malformed in ({**command,'text':'unexpected'},{**command,'id':'../media'},{**command,'action':'private_reply','text':''}):
        with pytest.raises(ValueError):comments.validate(malformed)
