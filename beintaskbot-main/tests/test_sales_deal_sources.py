"""Synthetic, one-hop deal history links with current route evidence."""
import asyncio
from uuid import uuid4

import pytest

import tenant_sales_deal_sources as service
from tenant_linear_policy import TenantLinearError
from test_internal_ai_tools import A,B,CA,PROFILE,workspace,db,database
from test_sales_deal_candidates import deal,stage


def attach(workspace, deal_id, provider, account, thread, peer, revision, *, tenant=A):
    route=str(uuid4())
    workspace.execute("""INSERT INTO saas_external_dialog_routes(id,tenant_id,provider,account_id,thread_id,peer_id,source_revision)
      VALUES(%s,%s,%s,%s,%s,%s,%s)""",(route,tenant,provider,account,thread,peer,revision))
    workspace.execute("""INSERT INTO saas_external_dialog_documents(tenant_id,route_id,kind,id,created_by)
      VALUES(%s,%s,'deal',%s,%s)""",(tenant,route,deal_id,11 if tenant==A else 22))
    return route


def test_only_current_linked_channels_are_returned_no_peer_identifiers(workspace,monkeypatch):
    monkeypatch.setattr(service,'_connect',lambda:workspace)
    stage(workspace,A); stage(workspace,B)
    target=deal(workspace,'Fixture CRM history')
    other=deal(workspace,'Unrelated')
    foreign=deal(workspace,'External other tenant',tenant=B)
    attach(workspace,target,'instagram',CA,'insta-fixture','9988','ig-rev')
    attach(workspace,target,'tiktok',CA,'tiktok-fixture','1122','tik-rev')
    attach(workspace,target,'tiktok',CA,'stale-fixture','stale-peer','stale-rev')
    attach(workspace,other,'instagram',CA,'unrelated','not-needed','other-rev')
    attach(workspace,foreign,'instagram',CA,'foreign','not-needed','foreign-rev',tenant=B)
    workspace.commit()
    seen=[]
    def allowed(_profile,route):
        if route['conversation_id']=='stale-fixture':
            raise TenantLinearError('external_source_forbidden',403)
    async def verify(_profile,route,*,timeout):
        seen.append(route['conversation_id'])
        values={'insta-fixture':('9988','ig-rev'),'tiktok-fixture':('1122','tik-rev')}
        peer,rev=values[route['conversation_id']]
        return {**route,'peer_id':peer,'source_revision':rev}
    monkeypatch.setattr(service,'require_source',allowed)
    monkeypatch.setattr(service,'verify',verify)
    monkeypatch.setattr(service,'_principal',lambda *_:None)
    result=asyncio.run(service.read(PROFILE,target))
    assert sorted(seen)==['insta-fixture','tiktok-fixture']
    assert {item['provider'] for item in result['routes']}=={'instagram','tiktok'}
    assert all('peer_id' not in item and 'route_id' not in item for item in result['routes'])
    assert result['incomplete'] is False


def test_link_revoked_during_remote_proof_is_not_returned(workspace,monkeypatch):
    monkeypatch.setattr(service,'_connect',lambda:workspace)
    stage(workspace,A)
    target=deal(workspace,'Fixture disconnect')
    route_id=attach(workspace,target,'instagram',CA,'insta-fixture','9988','ig-rev')
    workspace.commit()
    monkeypatch.setattr(service,'require_source',lambda *_:None)
    monkeypatch.setattr(service,'_principal',lambda *_:None)
    async def verify(_,route,*,timeout):
        workspace.execute("DELETE FROM saas_external_dialog_documents WHERE tenant_id=%s AND route_id=%s",(A,route_id))
        workspace.commit()
        return {**route,'peer_id':'9988','source_revision':'ig-rev'}
    monkeypatch.setattr(service,'verify',verify)
    assert asyncio.run(service.read(PROFILE,target))['routes']==[]
