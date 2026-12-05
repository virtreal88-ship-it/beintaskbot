"""Dark startup and current-owner visibility for the pilot capability."""
from test_tenant_support_inbox import database, db
from test_tenant_zernio_comments_api import config
from test_tenant_zernio_projection import A, B, CA, fixture
from tenant_zernio_trial_capability import COMMENTS_ENABLED, DIALOGS_ENABLED, candidate, configured_capability
import tenant_zernio_inbox as inbox


def test_inactive_staff_foreign_and_revoked_never_receive_preview_capability(db, monkeypatch):
    owner = {"tenant_id":A,"telegram_id":11,"role":"owner","active":True,"tenant_status":"active"}
    current = [owner]
    monkeypatch.setattr("tenant_scoped_access_store.read_access_profile",lambda *_,**__:current[0])
    with db.cursor() as cur:
        epoch=fixture(cur)
    db.commit()
    env=config(epoch)
    assert candidate(owner,env) is None
    env[COMMENTS_ENABLED]="1"
    assert candidate({**owner,"role":"operator"},env) is None
    assert candidate({**owner,"tenant_id":B},env) is None
    expose=lambda:configured_capability(owner,env=env,connection=lambda:db)
    assert expose() is None
    with db.cursor() as cur:
        inbox.set_active(cur,A,CA,epoch,active=True)
    db.commit()
    assert expose()=={"source_id":CA,"dialogs":False,"comments":True}
    env[DIALOGS_ENABLED]="1"
    assert expose()=={"source_id":CA,"dialogs":True,"comments":True}
    current[0]={**owner,"role":"operator"}
    assert expose() is None
    current[0]=owner
    with db.cursor() as cur:
        inbox.set_active(cur,A,CA,epoch,active=False)
    db.commit()
    assert expose() is None
