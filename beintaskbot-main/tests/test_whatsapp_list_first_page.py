"""Before/after list equality on synthetic SQL fixtures; never production."""
import importlib.util
import json
from pathlib import Path
import uuid

import pytest
from test_tenant_support_inbox import database, db, A, B, CA, CB, PROFILE, AGENT
from test_dialog_lifecycle_pglite import episodes
from test_crm_native_companies import company_db
import tenant_operator_dialogs as dialogs
import tenant_operator_list_snapshot as snapshot


def frozen(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).parent/'fixtures'/f'{name}.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


old_snapshot=frozen('operator_list_snapshot_59765c3f')
old_unread=frozen('operator_unread_59765c3f')


def before(monkeypatch,profile,**options):
    with monkeypatch.context() as previous:
        previous.setattr(snapshot,'ListSnapshot',old_snapshot.ListSnapshot)
        previous.setattr(dialogs,'_unread_counts',old_unread._unread_counts)
        return dialogs.listing(profile,**options)


@pytest.fixture
def queue(episodes,monkeypatch):
    monkeypatch.setattr(dialogs,'_connect',lambda:episodes)
    monkeypatch.setattr(dialogs,'runtime_flag',lambda _:True)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    episodes.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",
      (A,json.dumps({'33':{'access_scopes':{'dialogs':{'view':'self','update':'self'}}}})))
    episodes.execute("""INSERT INTO saas_dialog_source_members
      (tenant_id,provider,source_id,employee_id,updated_by) VALUES(%s::uuid,'connect',%s::uuid,33,11)""",(A,CA))
    episodes.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name) VALUES(%s::uuid,%s::uuid,'Private source')",(A,CB))
    episodes.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s::uuid,44,'operator','Other operator')",(A,))
    for prefix,count,channel,lead,start in [('visible-',45,CA,1000,'2026-12-01'),
                                          ('owned-elsewhere-',75,CA,2000,'2026-12-03'),
                                          ('private-source-',60,CB,3000,'2026-12-04'),
                                          ('closed-',25,CA,4000,'2026-12-02')]:
        episodes.execute("""INSERT INTO saas_connect_conversations
          (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at)
          SELECT %s::uuid,%s::uuid,%s||n,%s+n,%s||n,%s::timestamptz+n*interval '1 minute'
          FROM generate_series(1,%s) n""",(A,channel,prefix,lead,prefix,start,count))
        episodes.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,happened_at)
          SELECT gen_random_uuid(),%s::uuid,%s+n,%s||n,%s,'incoming','Synthetic message',
            %s::timestamptz+n*interval '1 minute' FROM generate_series(1,%s) n""",(A,lead,prefix,'connect:'+channel,start,count))
        if prefix in {'owned-elsewhere-','closed-'}:
            episodes.execute("""INSERT INTO saas_dialog_workflows
              (tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
              SELECT %s::uuid,%s::uuid,%s||n,gen_random_uuid(),%s,44,1 FROM generate_series(1,%s) n""",
              (A,channel,prefix,'closed' if prefix=='closed-' else 'accepted',count))
    for channel,lead in ((CA,5001),(CB,5002)):
        episodes.execute("""INSERT INTO saas_connect_conversations
          (tenant_id,connect_channel_id,conversation_id,lead_id,conversation_kind,display_name,last_message_at)
          VALUES(%s::uuid,%s::uuid,'120363000001@g.us',%s,'group','Synthetic group','2026-12-05')""",(A,channel,lead))
        episodes.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,happened_at)
          VALUES(gen_random_uuid(),%s::uuid,%s,%s,%s,'incoming','Synthetic group message','2026-12-05')""",
          (A,lead,'group-'+str(lead),'connect:'+channel))
    episodes.commit()
    return episodes


@pytest.mark.parametrize('actor',[11,33])
@pytest.mark.parametrize('options',[{}, {'lifecycle':'all'}, {'lifecycle':'completed'},
    {'search':'visible-1'}, {'sources':['connect'],'channel':'connect:'+CA}, {'state':'no_agent'}])
def test_exact_pages_after_all_acl_lifecycle_filters_and_grouping(queue,monkeypatch,actor,options):
    profile={**PROFILE,'telegram_id':actor};options={**options,'page_size':20,'combine_history':True,'include_message_revision':True}
    expected=before(monkeypatch,profile,**options)
    first=dialogs.listing(profile,**options)
    assert first==expected
    if not options.get('search') and options.get('lifecycle')!='completed':
        assert len(first['dialogs'])==20
    seen=[];page=first
    while True:
        keys=[(r['provider'],r['channel_id'],r['conversation_id']) for r in page['dialogs']]
        assert not set(keys).intersection(seen)
        seen.extend(keys)
        if page['next_offset'] is None:break
        more={**options,'page_size':10,'offset':page['next_offset']}
        expected=before(monkeypatch,profile,**more)
        page=dialogs.listing(profile,**more)
        assert page==expected
    assert len(seen)==first['total_count']
    assert not any(conversation.startswith('owned-elsewhere-') for _,_,conversation in seen)
    if actor==33:assert all(channel==CA for _,channel,_ in seen)
    if options.get('lifecycle','active')=='active':assert not any(c.startswith('closed-') for _,_,c in seen)


def test_new_company_filter_and_source_revocation_before_twenty(queue,company_db,monkeypatch):
    from tenant_crm_native_companies import create_company
    from tenant_dialog_company_identity import route_subject
    from tenant_dialog_company_set import migrate
    monkeypatch.delenv('BEINSYSTEMS_OPERATOR_TENANT_ID',raising=False)
    today=queue.execute("SELECT CURRENT_DATE::text AS day")[0]['day']
    company=create_company(A,'Synthetic new company',work_started_on=today)
    with queue.cursor() as cur:migrate(cur)
    for n in range(1,26):
        subject=route_subject(('connect',1000+n,CA,'visible-'+str(n)))
        queue.execute("""INSERT INTO saas_dialog_company_memberships
          (tenant_id,subject,company_id,origin,linked,revision,updated_by)
          VALUES(%s::uuid,%s,%s::uuid,%s,TRUE,%s::uuid,11)""",(A,subject,company['id'],subject,str(uuid.uuid4())))
    queue.commit()
    options=dict(page_size=20,company_age='new',sources=['connect'])
    expected=before(monkeypatch,PROFILE,**options)
    result=dialogs.listing(PROFILE,**options)
    assert result==expected and len(result['dialogs'])==20 and result['total_count']==25
    assert all(row['conversation_id'].startswith('visible-') for row in result['dialogs'])
    staff={**PROFILE,'telegram_id':33}
    assert dialogs.listing(staff,page_size=20)['dialogs']
    queue.execute("DELETE FROM saas_dialog_source_members WHERE tenant_id=%s::uuid AND employee_id=33",(A,));queue.commit()
    revoked=dialogs.listing(staff,page_size=20,offset=20)
    assert revoked==before(monkeypatch,staff,page_size=20,offset=20)
    assert revoked['dialogs']==[] and revoked['next_offset'] is None


def test_conflict_identity_keys_remain_source_and_tenant_bound(queue,monkeypatch):
    queue.execute("INSERT INTO saas_ai_agent_settings(tenant_id,enabled) VALUES(%s::uuid,TRUE)",(A,))
    queue.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s::uuid,'connect','connected')",(A,))
    queue.execute("INSERT INTO saas_ai_agents(tenant_id,id,name,created_by,enabled,mode,scopes) VALUES(%s::uuid,%s::uuid,'Synthetic agent',11,TRUE,'manual',%s::jsonb)",
        (A,AGENT,json.dumps([{'provider':'connect','channel_id':CA}])))
    for index,key in enumerate(('conversationId','lid','jid'),1):
        raw={'conversationIdentityConflict':True}
        if key=='conversationId':raw[key]='visible-'+str(index)
        else:raw['directIdentity']={key:'visible-'+str(index)}
        queue.execute("UPDATE saas_crm_messages SET raw=%s::jsonb WHERE tenant_id=%s::uuid AND external_id=%s",(json.dumps(raw),A,'visible-'+str(index)))
    # Same literal on another source/tenant must not contaminate visible-4.
    for tenant,channel,external in ((A,CB,'private-source-1'),(B,CB,'m1')):
        queue.execute("UPDATE saas_crm_messages SET raw=%s::jsonb WHERE tenant_id=%s::uuid AND channel=%s AND external_id=%s",
            (json.dumps({'conversationIdentityConflict':True,'conversationId':'visible-4'}),tenant,'connect:'+channel,external))
    queue.commit()
    options=dict(search='visible-',page_size=50)
    result=dialogs.listing(PROFILE,**options)
    assert result==before(monkeypatch,PROFILE,**options)
    cards={r['conversation_id']:r for r in result['dialogs']}
    for n in range(1,4):assert cards['visible-'+str(n)]['agent_assignment']['reason']=='conversation_identity_conflict'
    assert cards['visible-4']['agent_assignment']['reason']!='conversation_identity_conflict'
