from dataclasses import replace

import pytest
from tenant_linear_policy import TenantLinearError

from tenant_new_company_activity_store import TENANT_ENV
from tenant_new_company_bell import add_tiktok_incoming, migrate
from test_tenant_support_inbox import B, database, db
from test_tenant_zernio_projection import A, ACCOUNT
from test_tenant_zernio_staff_access import setup


def test_tiktok_receipt_requires_exact_live_current_inbound(setup, monkeypatch):
    from types import SimpleNamespace
    import tenant_notification_center as center

    db, receiver, _ = setup
    monkeypatch.setenv(TENANT_ENV,A)
    monkeypatch.setenv('ZERNIO_TIKTOK_FRESH_READ_ENABLED','1')
    for name,value in {'WEBHOOK_ENABLED':'1','WEBHOOK_RECEIVER_ID':'a'*64,'WEBHOOK_SECRET':'b'*64,
                       'TENANT_ID':receiver.tenant_id,'SOURCE_ID':receiver.source_id,
                       'INCARNATION':receiver.incarnation,'ACCOUNT_ID':receiver.account_id}.items():
        monkeypatch.setenv('ZERNIO_TIKTOK_'+name,value)
    monkeypatch.setattr(center,'_connect',lambda:db)
    with db.cursor() as cur:
        migrate(cur)
        proof=SimpleNamespace(live_observation=True)
        item=SimpleNamespace(direction='incoming',conversation_id='new',platform_message_id='native-1')
        event=SimpleNamespace(event_id='synthetic-event',kind='message.received',item=item)
        add_tiktok_incoming(cur,receiver,event,SimpleNamespace(live_observation=False))
        cur.execute("SELECT count(*) AS n FROM saas_tiktok_incoming_bell_receipts")
        assert cur.fetchone()['n']==0
        add_tiktok_incoming(cur,receiver,event,proof)
        add_tiktok_incoming(cur,receiver,event,proof)
        add_tiktok_incoming(cur,replace(receiver,account_id='other'),event,proof)
        cur.execute("SELECT count(*) AS n FROM saas_tiktok_incoming_bell_receipts")
        assert cur.fetchone()['n']==1
    db.commit()
    profile={'tenant_id':A,'telegram_id':11}
    items=center.listing(profile,'all')['notifications']
    assert len(items)==1 and items[0]['event_key'].startswith('tiktok_incoming:')
    key=items[0]['id']
    route=center.tiktok_dialog_target(profile,key)
    assert (route['provider'],route['channel_id'],route['conversation_id'])==('tiktok',receiver.source_id,'new')
    assert len(route['source_revision'])==64 and route['zernio'] is True
    assert not center.listing({'tenant_id':A,'telegram_id':31},'all')['notifications']
    with pytest.raises(TenantLinearError):
        center.tiktok_dialog_target({'tenant_id':A,'telegram_id':31},key)
    with pytest.raises(TenantLinearError):
        center.tiktok_dialog_target({'tenant_id':B,'telegram_id':22},key)
    with pytest.raises(TenantLinearError):
        center.tiktok_dialog_target(profile,'00000000-0000-4000-8000-000000000001')
    monkeypatch.setenv('ZERNIO_TIKTOK_ACCOUNT_ID','other')
    with pytest.raises(TenantLinearError):
        center.tiktok_dialog_target(profile,key)
    monkeypatch.setenv('ZERNIO_TIKTOK_ACCOUNT_ID',receiver.account_id)
    with db.cursor() as cur:
        cur.execute("UPDATE saas_zernio_tiktok_bindings SET state='disabled' WHERE tenant_id=%s AND account_id=%s",(A,ACCOUNT))
    db.commit()
    assert not center.listing(profile,'all')['notifications']
    with pytest.raises(TenantLinearError):
        center.tiktok_dialog_target(profile,key)
