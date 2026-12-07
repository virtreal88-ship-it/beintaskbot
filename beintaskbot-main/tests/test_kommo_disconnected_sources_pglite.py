"""Kommo disconnect only retires live list choices, never CRM history."""
from uuid import uuid4

import tenant_operator_dialogs as inbox
from test_tenant_support_inbox import A, B, PROFILE, database, db


def test_disconnected_kommo_hidden_from_live_inbox_and_filter_but_archive_untouched(db, monkeypatch):
    monkeypatch.setattr(inbox, '_connect', lambda: db)
    for tenant in (A, B):
        db.execute("""INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,name)
          VALUES(%s::uuid,108,'CRM item')""", (tenant,))
        db.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
          VALUES(%s::uuid,%s::uuid,108,'sample','instagram','incoming','Retained history')""",
          (str(uuid4()),tenant))
    db.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES
      (%s::uuid,'kommo_manual','connected'),(%s::uuid,'kommo','not_connected')""", (A,A))
    db.commit()

    providers=lambda page:{r['provider'] for r in page['dialogs']}
    channels=lambda page:{r['id'] for r in page['channels']}
    assert providers(inbox.listing(PROFILE)) == {'connect','kommo'}
    assert 'kommo:instagram' in channels(inbox.listing(PROFILE))
    db.execute("""UPDATE saas_tenant_integrations SET status='not_connected'
      WHERE tenant_id=%s::uuid AND provider='kommo_manual'""", (A,))
    db.commit()
    live=inbox.listing(PROFILE,channel='kommo:instagram')
    assert live['reset_channel'] and providers(live)=={'connect'}
    assert 'kommo:instagram' not in channels(live)
    archive=inbox.listing(PROFILE,lifecycle='all')
    assert providers(archive)=={'connect','kommo'}
    assert 'kommo:instagram' not in channels(archive)
    assert db.query("""SELECT body FROM saas_crm_messages WHERE tenant_id=%s::uuid
      AND kommo_lead_id=108""", (A,)) == [{'body':'Retained history'}]
    assert providers(inbox.listing({'tenant_id':B,'telegram_id':22})) == {'connect','kommo'}
    db.execute("""UPDATE saas_tenant_integrations SET status='connected'
      WHERE tenant_id=%s::uuid AND provider='kommo'""", (A,))
    db.commit()
    assert providers(inbox.listing(PROFILE)) == {'connect','kommo'}


def test_disconnected_catalog_and_save_keep_native_pipelines_without_outbox(db,monkeypatch):
    import json
    import tenant_crm_native_deals as deals
    import tenant_crm_scalar_store as scalar
    monkeypatch.setattr(deals,'_connect',lambda:db)
    monkeypatch.setattr(scalar,'managed',lambda profile,entity:True)
    for ident,provider in [('10',''),('20','beintaskbot'),('remote','kommo'),('custom','')]:
        db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings) VALUES(%s::uuid,%s,%s::jsonb)",(A,ident,json.dumps({'provider':provider})))
        db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s::uuid,%s,'stage')",(A,ident))
    db.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status) VALUES(%s::uuid,'kommo_manual','not_connected')",(A,))
    db.execute("""INSERT INTO saas_crm_provider_settings(tenant_id,entity_type,provider,mode,primary_provider,sync_direction,allowed_fields)
        VALUES(%s::uuid,'deal','kommo','selective','beintaskbot','to_external','["title"]'::jsonb)""",(A,))
    deal=str(uuid4())
    db.execute("INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id) VALUES(%s::uuid,%s::uuid,'CRM local','20','stage')",(A,deal))
    db.commit()
    assert {row['pipeline_id'] for row in deals.deal_options(A,actor_id=11)['workflows']}=={'20','custom'}
    with db.cursor() as cur:
        receipt=scalar.queue_edit(cur,A,11,PROFILE,'deal',{'id':deal},{'title':'Before'})
        assert receipt['state']=='local_only' and receipt['local_saved']
    assert not db.query("SELECT id FROM saas_crm_scalar_outbox WHERE tenant_id=%s::uuid",(A,))
