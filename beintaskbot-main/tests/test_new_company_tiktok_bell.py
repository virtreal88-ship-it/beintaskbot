from dataclasses import replace

from tenant_new_company_activity_store import TENANT_ENV
from tenant_new_company_bell import add_tiktok_incoming, migrate
from test_tenant_support_inbox import database, db
from test_tenant_zernio_projection import A, ACCOUNT
from test_tenant_zernio_staff_access import setup


def test_tiktok_receipt_requires_exact_live_current_inbound(setup, monkeypatch):
    from types import SimpleNamespace
    import tenant_notification_center as center

    db, receiver, _ = setup
    monkeypatch.setenv(TENANT_ENV,A)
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
    assert not center.listing({'tenant_id':A,'telegram_id':31},'all')['notifications']
    with db.cursor() as cur:
        cur.execute("UPDATE saas_zernio_tiktok_bindings SET state='disabled' WHERE tenant_id=%s AND account_id=%s",(A,ACCOUNT))
    db.commit()
    assert not center.listing(profile,'all')['notifications']
