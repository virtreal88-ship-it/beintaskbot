"""Small authorized list pages; isolated SQL and synthetic routes only."""
import asyncio
import json
from unittest.mock import Mock

from aiohttp.test_utils import make_mocked_request
import pytest

import tenant_operator_api as api
import tenant_operator_dialogs as dialogs
from tenant_linear_policy import TenantLinearError
from test_dialog_lifecycle_pglite import episodes
from test_tenant_operator_workspace import employee, operator_db
from test_tenant_support_inbox import A, CA, CB, PROFILE, database, db


def add_rows(db, count, *, channel=CA, prefix='page-', lead_base=1000):
    db.execute("""INSERT INTO saas_connect_conversations
      (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at)
      SELECT %s::uuid,%s::uuid,%s||n,%s+n,'Synthetic page '||n,
        '2026-10-01T00:00:00Z'::timestamptz+n*interval '1 minute'
      FROM generate_series(1,%s) n""", (A,channel,prefix,lead_base,count))
    db.commit()


def routes(result):
    return [(row['provider'],row['channel_id'],row['conversation_id'])
            for row in result['dialogs']]


def test_twenty_then_ten_row_pages_preserve_order_counts_group_fold_and_enrichment(operator_db, monkeypatch):
    add_rows(operator_db,64)
    operator_db.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name)
      VALUES(%s::uuid,%s::uuid,'Second source')""",(A,CB))
    for channel, lead in ((CA,2101),(CB,2102)):
        operator_db.execute("""INSERT INTO saas_connect_conversations
          (tenant_id,connect_channel_id,conversation_id,lead_id,conversation_kind,display_name,last_message_at)
          VALUES(%s::uuid,%s::uuid,'120363000001@g.us',%s,'group','Synthetic group',
            '2026-11-01T00:00:00Z')""",(A,channel,lead))
    operator_db.commit()

    legacy=dialogs.listing(PROFILE)
    assert len(legacy['dialogs'])==50 and legacy['next_offset']==50
    assert legacy['total_count']==66, 'two physical group routes remain one logical card'
    group=next(row for row in legacy['dialogs'] if row['customer_kind']=='group')
    assert {source['channel_id'] for source in group['group_sources']}=={CA,CB}

    import tenant_contact_phone as phones
    import tenant_dialog_company_binding as companies
    enriched={}
    for module, name in ((dialogs,'_attach_verified_phones'),
                         (phones,'attach_list_source_revisions'),
                         (companies,'attach_list_company_names')):
        original=getattr(module,name)
        def capture(cur,tenant,cards,*args,_original=original,_name=name,**kwargs):
            enriched.setdefault(_name,[]).append(len(cards))
            return _original(cur,tenant,cards,*args,**kwargs)
        monkeypatch.setattr(module,name,capture)

    first=dialogs.listing(PROFILE,page_size=20)
    assert first['dialogs']==legacy['dialogs'][:20]
    assert first['next_offset']==20
    assert all(counts==[20] for counts in enriched.values()), enriched
    for field in ('total_count','channels','agents','unread_count','attention_count'):
        assert first[field]==legacy[field], field

    seen=routes(first)
    page=first
    while page['next_offset'] is not None:
        offset=page['next_offset']
        page=dialogs.listing(PROFILE,page_size=10,offset=offset)
        assert page['total_count']==66
        assert len(page['dialogs'])==min(10,66-offset)
        assert not set(seen).intersection(routes(page))
        seen.extend(routes(page))
    assert len(seen)==66
    assert seen[:50]==routes(legacy)
    assert seen[50:]==routes(dialogs.listing(PROFILE,offset=50))
    assert dialogs.listing(PROFILE,page_size=10,offset=70)['dialogs']==[]


def test_page_ten_search_source_filter_and_revocation_are_checked_each_time(operator_db, monkeypatch):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    staff=employee(operator_db,['dialogs'],role='operator')
    settings={'33':{'access_scopes':{'dialogs':{'view':'self','update':'self'}}}}
    operator_db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key)
      DO UPDATE SET value=EXCLUDED.value""",(A,json.dumps(settings)))
    operator_db.execute("""INSERT INTO saas_dialog_source_members
      (tenant_id,provider,source_id,employee_id,updated_by)
      VALUES(%s::uuid,'connect',%s::uuid,33,11)""",(A,CA))
    operator_db.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name)
      VALUES(%s::uuid,%s::uuid,'Unassigned source')""",(A,CB))
    operator_db.commit()
    add_rows(operator_db,24)
    add_rows(operator_db,12,channel=CB,prefix='private-',lead_base=3000)

    options={'search':'Synthetic page','channel':'connect:'+CA,'page_size':10}
    first=dialogs.listing(staff,**options)
    second=dialogs.listing(staff,offset=first['next_offset'],**options)
    assert len(first['dialogs'])==len(second['dialogs'])==10
    assert first['total_count']==second['total_count']==24
    assert first['next_offset']==10 and second['next_offset']==20
    assert not set(routes(first)).intersection(routes(second))
    assert all(row['channel_id']==CA for row in first['dialogs']+second['dialogs'])
    assert dialogs.listing(staff,channel='connect:'+CB,page_size=10)['dialogs']==[]

    operator_db.execute("""DELETE FROM saas_dialog_source_members
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND employee_id=33""",(A,CA))
    operator_db.commit()
    revoked=dialogs.listing(staff,offset=second['next_offset'],**options)
    assert revoked['dialogs']==[] and revoked['next_offset'] is None
    assert revoked['total_count']==0


def test_colleague_page_size_keeps_target_readonly_scope_and_source_revocation(episodes, monkeypatch):
    monkeypatch.setattr(dialogs,'_connect',lambda:episodes)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    employee(episodes,['dialogs'],role='operator',actor=44)
    settings={str(actor):{'access_scopes':{'dialogs':{'view':'self','update':'self'}}}
              for actor in (33,44)}
    episodes.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key)
      DO UPDATE SET value=EXCLUDED.value""",(A,json.dumps(settings)))
    for actor in (33,44):
        episodes.execute("""INSERT INTO saas_dialog_source_members
          (tenant_id,provider,source_id,employee_id,updated_by)
          VALUES(%s::uuid,'connect',%s::uuid,%s,11)""",(A,CA,actor))
    episodes.commit()
    add_rows(episodes,55)
    episodes.execute("""INSERT INTO saas_dialog_workflows
      (tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
      SELECT %s::uuid,%s::uuid,'page-'||n,gen_random_uuid(),'accepted',44,1
      FROM generate_series(1,55) n""",(A,CA))
    episodes.commit()
    staff={'tenant_id':A,'telegram_id':33}
    options={'observed_operator_id':44,'channel':'connect:'+CA}
    old=dialogs.listing(staff,**options)
    first=dialogs.listing(staff,page_size=10,**options)
    second=dialogs.listing(staff,page_size=10,offset=first['next_offset'],**options)
    assert old['total_count']==first['total_count']==second['total_count']==55
    assert len(old['dialogs'])==50 and old['next_offset']==50
    assert first['dialogs']==old['dialogs'][:10]
    assert second['dialogs']==old['dialogs'][10:20]
    assert first['next_offset']==10 and second['next_offset']==20
    assert all(row['colleague_read_only'] and not row['can_send'] for row in first['dialogs']+second['dialogs'])
    assert dialogs.listing(staff,page_size=10,offset=50,**options)['next_offset'] is None
    episodes.execute("""DELETE FROM saas_dialog_source_members
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND employee_id=44""",(A,CA))
    episodes.commit()
    revoked=dialogs.listing(staff,page_size=10,offset=20,**options)
    assert revoked['dialogs']==[] and revoked['total_count']==0 and revoked['next_offset'] is None


@pytest.mark.parametrize('page_size',[None,'1','10','20','50','','0','-1','51','500','1.0','01','true'])
def test_api_page_size_contract_and_legacy_default(monkeypatch,page_size):
    read=Mock(return_value={'dialogs':[],'next_offset':None})
    monkeypatch.setattr(api,'listing',read)
    monkeypatch.setattr(api,'_dialog_list_observer',Mock())
    request=make_mocked_request('GET','/api/platform/ai/dialogs'+
                               ('' if page_size is None else '?page_size='+page_size))
    response=asyncio.run(api.handler(lambda _:PROFILE,'https://crm.test',Mock(),'dialogs')(request))
    valid=page_size in (None,'1','10','20','50')
    assert response.status==(200 if valid else 400)
    if valid:
        assert read.call_count==1
        assert read.call_args.kwargs==({} if page_size is None else {'page_size':int(page_size)})
    else:
        read.assert_not_called()


@pytest.mark.parametrize('size',[0,51,True,10.0,'10',None])
def test_internal_page_size_rejects_invalid_values_without_opening_database(monkeypatch,size):
    connect=Mock(side_effect=AssertionError('invalid size must not read a database'))
    monkeypatch.setattr(dialogs,'_connect',connect)
    with pytest.raises(TenantLinearError) as caught:
        dialogs.listing(PROFILE,page_size=size)
    assert caught.value.status==400
    connect.assert_not_called()
