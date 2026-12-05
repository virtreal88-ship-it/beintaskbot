"""Synthetic candidate discovery; writer and route proof are independently gated."""
from uuid import uuid4

from tenant_sales_deal_candidates import find
from test_internal_ai_tools import A, B, CA, PROFILE, workspace, db, database


def stage(workspace, tenant):
    workspace.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings)
        VALUES(%s,'native:sales','{"provider":"beintaskbot"}')""", (tenant,))
    workspace.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id)
        VALUES(%s,'native:sales','active')""", (tenant,))


def deal(workspace, title, *, tenant=A, contact=None, connect=None):
    ident = str(uuid4())
    channel, thread = connect if connect else (None, '')
    workspace.execute("""INSERT INTO saas_crm_native_deals
        (id,tenant_id,title,pipeline_id,stage_id,contact_id,channel_id,conversation_id)
        VALUES(%s,%s,%s,'native:sales','active',%s,%s,%s)""",
        (ident, tenant, title, contact, channel, thread))
    return ident


def test_ambiguous_confirmed_contact_returns_independent_choices_only(workspace):
    stage(workspace, A)
    stage(workspace, B)
    contact = str(uuid4())
    workspace.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name)
        VALUES(%s,%s,'Confirmed client')""", (contact,A))
    expected = {deal(workspace, "One", contact=contact), deal(workspace, "Two", contact=contact)}
    deal(workspace, "Same company not same customer")
    deal(workspace, "Other tenant", tenant=B, connect=(CA,'client'))
    with workspace.cursor() as cur:
        result = find(cur, {**PROFILE,'role':'owner'}, contact=contact, connect=(CA,'client'))
    assert {row["id"] for row in result["choices"]} == expected
    assert result["can_create"] is False


def test_exact_external_relationship_and_unreadable_deal_do_not_permit_duplicate(workspace, monkeypatch):
    stage(workspace,A)
    exact = str(uuid4())
    other = str(uuid4())
    for route,revision in [(exact,'1'*64),(other,'2'*64)]:
        workspace.execute("""INSERT INTO saas_external_dialog_routes
            (id,tenant_id,provider,account_id,thread_id,peer_id,source_revision)
            VALUES(%s,%s,'instagram',%s,'test-thread','test-peer',%s)""",
            (route, A, CA, revision))
    expected = deal(workspace, "Exact")
    different = deal(workspace, "Historical route")
    for route, ident in [(exact,expected),(other,different)]:
        workspace.execute("""INSERT INTO saas_external_dialog_documents(tenant_id,route_id,kind,id,created_by)
            VALUES(%s,%s,'deal',%s,11)""",(A,route,ident))
    with workspace.cursor() as cur:
        assert [row['id'] for row in find(cur,{**PROFILE,'role':'owner'},external_route=exact)['choices']] == [expected]
        monkeypatch.setattr('tenant_sales_deal_candidates.scoped_sql', lambda *_: ('FALSE',[]))
        assert find(cur,{**PROFILE,'role':'owner'},external_route=exact) == {'choices':[],'can_create':False}
        assert find(cur,{**PROFILE,'role':'owner'},external_route=str(uuid4())) == {'choices':[],'can_create':True}
        assert find(cur,{**PROFILE,'role':'owner'}) == {'choices':[],'can_create':False}
