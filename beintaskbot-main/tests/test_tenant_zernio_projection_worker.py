import asyncio
from unittest.mock import patch

import pytest

from test_tenant_zernio_projection import ACCOUNT,A,CA,deliver as event_deliver,event,fixture,db
from test_tenant_support_inbox import database
from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import history
from tenant_zernio_inbox import set_active
from tenant_zernio_projection_worker import batch, deliver
from tenant_zernio_webhook import Receiver


def test_worker_projects_only_active_exact_binding_and_requeues_corruption(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        set_active(cur,A,CA,epoch,active=True)
        event_deliver(cur,epoch,event())
        event_deliver(cur,epoch,event(seq=2,native="conflict",thread="wrong"))
    db.commit()
    receiver=Receiver("opaque",b"fake",A,CA,epoch,ACCOUNT)
    # Ensure oldest known event is projected before its inconsistent alias.
    with db.cursor() as cur:
        cur.execute("UPDATE saas_zernio_tiktok_inbox SET ready_at=now()+interval '1 hour' WHERE event_id='e2'")
    db.commit()
    assert batch(lambda:db,receiver)=={"projected":1,"requeued":0,"failed":0}
    with db.cursor() as cur:
        cur.execute("UPDATE saas_zernio_tiktok_inbox SET ready_at=now() WHERE event_id='e2'")
    db.commit()
    assert batch(lambda:db,receiver)=={"projected":0,"requeued":1,"failed":0}
    with db.cursor() as cur:
        cur.execute("SELECT event_id,state FROM saas_zernio_tiktok_inbox ORDER BY event_id")
        assert cur.fetchall()==[{"event_id":"e1","state":"done"},{"event_id":"e2","state":"pending"}]
        owner={"tenant_id":A,"telegram_id":11,"role":"owner","active":True,"tenant_status":"active"}
        with patch("tenant_tiktok_source.source_for",return_value=None), patch(
            "tenant_scoped_access_store.read_access_profile",return_value=owner
        ):
            assert len(history(cur,owner,CA,ACCOUNT,epoch,"one",fresh_scope=receiver)["messages"])==1
            with pytest.raises(TenantLinearError):
                history(cur,owner,CA,ACCOUNT,epoch,"one")
        with patch("tenant_scoped_access_store.read_access_profile",return_value={**owner,"role":"employee"}):
            with pytest.raises(TenantLinearError):
                history(cur,owner,CA,ACCOUNT,epoch,"one",fresh_scope=receiver)


def test_worker_disabled_never_opens_database():
    def fail():
        raise AssertionError("must not connect")

    assert asyncio.run(deliver(env={},connection=fail)) is None
    assert asyncio.run(deliver(env={"ZERNIO_TIKTOK_PROJECTION_ENABLED":"1"},connection=fail)) is None
