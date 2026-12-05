"""Synthetic signed requests against the actual Zernio parser and database."""
import asyncio
from hashlib import sha256
import hmac
import json

from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer

from test_tenant_support_inbox import A, B, CA, database, db
from tenant_zernio_inbox import migrate, prepare_binding
from tenant_zernio_webhook import configured_receiver, worker_route

RECEIVER='c'*64
SECRET='synthetic-key-x'*4
ACCOUNT='synthetic-authorized-account'
STAMP='2026-12-05T12:00:01.234Z'
PREFIX='ZERNIO_TIKTOK_'


def config(epoch):
    return {PREFIX+k:v for k,v in {'WEBHOOK_ENABLED':'1','WEBHOOK_RECEIVER_ID':RECEIVER,
        'WEBHOOK_SECRET':SECRET,'TENANT_ID':A,'SOURCE_ID':CA,'INCARNATION':epoch,'ACCOUNT_ID':ACCOUNT}.items()}


def event(account=ACCOUNT):
    return {'id':'event-fixture','event':'message.received','timestamp':STAMP,
        'account':{'accountId':account,'platform':'tiktok'},
        'conversation':{'id':'thread','participantId':'peer'},
        'message':{'id':'message','conversationId':'thread','platformMessageId':'native-message',
          'platform':'tiktok','direction':'incoming','sentAt':STAMP,'text':'Synthetic',
          'attachments':[],'sender':{'id':'peer'}}}


def pack(item):
    raw=json.dumps(item,separators=(',',':')).encode()
    signature=hmac.new(SECRET.encode(),raw,sha256).hexdigest()
    return raw,{'Content-Type':'application/json','X-Zernio-Signature':signature,
                'X-Zernio-Event-Id':item['id'],'X-Zernio-Event':item['event']}


def test_worker_route_absent_on_default_or_incomplete_settings():
    assert worker_route(env={}) is None
    cfg=config('f'*32)
    assert configured_receiver(cfg) is None
    cfg[PREFIX+'INCARNATION']='565ab10a-39da-4a69-8f27-ec7cab18eae4'
    receiver=configured_receiver(cfg)
    assert receiver and SECRET not in repr(receiver) and RECEIVER not in repr(receiver)
    for field in ('WEBHOOK_ENABLED','WEBHOOK_SECRET','WEBHOOK_RECEIVER_ID','TENANT_ID','SOURCE_ID','INCARNATION','ACCOUNT_ID'):
        assert worker_route(env={k:v for k,v in cfg.items() if k!=PREFIX+field}) is None
    assert worker_route(env={**cfg,PREFIX+'WEBHOOK_SECRET':RECEIVER}) is None


def test_worker_endpoint_real_verifier_and_exact_bound_scope(db):
    with db.cursor() as cur:
        migrate(cur)
        incarnation=prepare_binding(cur,A,CA,ACCOUNT)
    db.commit()
    app=web.Application()
    method,pattern,handler=worker_route(env=config(incarnation),connection=lambda:db)
    path=pattern.split('{receiver:')[0]+RECEIVER
    app.router.add_route(method,pattern,handler)

    async def check():
        async with TestClient(TestServer(app)) as client:
            raw,headers=pack(event())
            # Tokens and scopes cannot be supplied through query or event JSON.
            assert (await client.post(path[:-1]+'a',data=raw,headers=headers)).status==404
            assert (await client.post(path+'?tenant='+B,data=raw,headers=headers)).status==404
            assert (await client.post(path,data=raw+b' ',headers=headers)).status==403
            assert (await client.post(path,data=raw,headers={**headers,'X-Zernio-Event-Id':'forged'})).status==400
            foreign,foreign_headers=pack(event('another-account'))
            assert (await client.post(path,data=foreign,headers=foreign_headers)).status==403
            synthetic,signed_test=pack({**event('not-our-account'),'test':True})
            assert (await client.post(path,data=synthetic,headers=signed_test)).status==204
            assert db.query('SELECT event_id FROM saas_zernio_tiktok_inbox')==[]
            for _ in range(2):
                assert (await client.post(path,data=raw,headers=headers)).status==204
            rows=db.query('SELECT tenant_id::text,account_id,state,live_arrival FROM saas_zernio_tiktok_inbox')
            assert rows==[{'tenant_id':A,'account_id':ACCOUNT,'state':'pending','live_arrival':False}]
            db.execute("UPDATE saas_tenants SET status='suspended' WHERE id=%s::uuid",(A,))
            db.commit()
            assert (await client.post(path,data=raw,headers=headers)).status==404
            db.execute("UPDATE saas_tenants SET status='active' WHERE id=%s::uuid",(A,))
            db.commit()
            with db.cursor() as cur:
                prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=incarnation)
            db.commit()
            assert (await client.post(path,data=raw,headers=headers)).status==404
    asyncio.run(check())
