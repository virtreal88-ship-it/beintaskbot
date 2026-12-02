"""Offline joint contract with Gateway v2; no real TikTok or customer data."""
import asyncio
import importlib
import logging
from pathlib import Path
import uuid

import pytest
from aiohttp.test_utils import TestClient, TestServer
from aiohttp import web
from test_external_dialog_documents import database, db, external, A, CA, ACCOUNT, PROFILE, ROUTE


def test_gateway_proof_to_document_lifecycle(external, monkeypatch, tmp_path):
    gateway = Path(__file__).resolve().parents[2] / 'services' / 'tiktok-gateway'
    monkeypatch.syspath_prepend(str(gateway))
    journal_module = importlib.import_module('journal')
    if not hasattr(journal_module.Journal, 'thread_proof'):
        pytest.skip('Joint test requires Gateway v2 PR #1190')
    from private_api import application
    import tenant_external_dialog_documents_api as api
    import tenant_tiktok_api

    journal = journal_module.Journal(tmp_path / 'synthetic.sqlite')
    journal.configure(A, ACCOUNT, 60)
    journal.page(A, ACCOUNT, ROUTE['conversation_id'], [
        {'id':'1', 'text':'Synthetic +994700000001', 'sender':'peer', 'outgoing':False}
    ], previous=None)
    journal.bind_peer(A, ACCOUNT, ROUTE['conversation_id'], 'synthetic-peer')
    connection, _ = external
    connection.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,conversation_kind) VALUES(%s::uuid,%s::uuid,%s,9901,'contact')",
                       (A, CA, '994700000001@s.whatsapp.net'))
    connection.commit()
    profile = {**PROFILE, 'role':'owner', 'active':True, 'tenant_status':'active'}
    token = 'synthetic-offline-token-only-1234567890'

    async def run():
        async with TestClient(TestServer(application(journal, A, ACCOUNT, token))) as gateway_client:
            # Keep real verify() and real Gateway HTTP handler; only destination
            # selection is redirected to this isolated loopback test server.
            headers = {'Authorization':'Bearer '+token, 'X-Tenant-Id':A,
                       'X-Account-Id':ACCOUNT, 'X-TikTok-Operator':'11'}
            url = str(gateway_client.make_url('/v1/dialogs'))
            monkeypatch.setattr(tenant_tiktok_api, 'gateway_target', lambda *_:(url, headers))
            app = web.Application()
            app.router.add_post('/documents', api.handler(lambda _:profile, 'https://crm.test', logging.getLogger(__name__)))
            async with TestClient(TestServer(app)) as client:
                async def request(**fields):
                    response = await client.post('/documents', json={
                        'expected_tenant_id':A, 'expected_user_id':11, 'route':ROUTE, **fields
                    }, headers={'Origin':'https://crm.test'})
                    return response.status, await response.json()
                status, value = await request(action='list')
                assert status == 200, value
                revision = value['result']['route_revision']
                assert not value['result']['whatsapp'] # Message text is not proof.
                payload = dict(action='create', kind='contact', fields={'name':'Synthetic'},
                               request_id=str(uuid.uuid4()), expected_route_revision=revision)
                status, created = await request(**payload)
                assert status == 200, created
                document_id = created['result']['id']
                status, replay = await request(**payload)
                assert status == 200 and replay['result']['id'] == document_id and not replay['result']['created']
                status, detail = await request(action='read', kind='contact', id=document_id)
                assert status == 200 and detail['result']['document']['phone'] == ''
                journal.update_verified_phone(A, ACCOUNT, ROUTE['conversation_id'], 'synthetic-peer', '+994700000001')
                status, verified = await request(action='list')
                assert status == 200 and verified['result']['route_revision'] == revision
                assert len(verified['result']['whatsapp']) == 1
                assert verified['result']['whatsapp'][0]['relation'] == 'verified_phone'
                journal.disconnect(A, ACCOUNT)
                journal.enable(A, ACCOUNT)
                status, stale = await request(**payload)
                assert status == 409 and stale['error'] == 'external_route_changed'
                status, hidden = await request(action='read', kind='contact', id=document_id)
                assert status == 404 and not hidden['success']
                assert not journal.history(A, ACCOUNT, 'unrelated')
    asyncio.run(run())
