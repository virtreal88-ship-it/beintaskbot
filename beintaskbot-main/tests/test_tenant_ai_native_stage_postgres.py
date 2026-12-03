"""Stage instructions follow the exact native deal without granting source access."""
from uuid import uuid4

from test_connect_channel_multiprocess import database
from tenant_ai_agent_connect import scope_matches
from tenant_ai_agent_run_store import _native_stage_instructions
from tenant_ai_agents_policy import agent as validate_agent
from tenant_ai_agents_store import _scopes_overlap
from tenant_crm_native_schema import migrate_native_contacts


def test_native_stage_rule_uses_the_linked_deal_and_current_stage(database):
    tenant, other, source, other_source = [str(uuid4()) for _ in range(4)]
    dialog = '10000000000@s.whatsapp.net'
    pipeline = 'native:support'
    scopes = validate_agent({'scopes':[
        {'provider':'connect','channel_id':source},
        {'provider':'native_stage','pipeline_id':pipeline,'stage_id':'open','instructions':'Ask for the error.'},
        {'provider':'native_stage','pipeline_id':pipeline,'stage_id':'review','instructions':'Confirm the fix.'},
    ]}, creating=False)['scopes']
    db = database
    with db.cursor() as cur:
        migrate_native_contacts(cur)
        for tenant_id in (tenant, other):
            cur.execute("INSERT INTO saas_tenants(id,slug,name,status,owner_telegram_id) VALUES(%s,%s,'Test','active',900001)", (tenant_id,tenant_id))
            cur.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings)
                           VALUES(%s,%s,'{"provider":"beintaskbot"}')""",(tenant_id,pipeline))
            cur.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id)
                           VALUES(%s,%s,'open'),(%s,%s,'review')""",(tenant_id,pipeline,tenant_id,pipeline))
        cur.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,channel_id,conversation_id)
          VALUES(%s,%s,'Linked',%s,'open',%s,%s),(%s,%s,'Other company',%s,'review',%s,%s),
                (%s,%s,'Other source',%s,'review',%s,%s)""",
          (uuid4(),tenant,pipeline,source,dialog,uuid4(),other,pipeline,source,dialog,
           uuid4(),tenant,pipeline,other_source,dialog))
        job={'provider':'connect','channel_id':source,'conversation_id':dialog}
        assert _native_stage_instructions(cur,tenant,job,scopes)=='Ask for the error.'
        assert scope_matches(scopes,source)
        assert not scope_matches(scopes,other_source)
        assert not _scopes_overlap(scopes[1:],scopes[1:])
        assert _scopes_overlap(scopes,scopes)
        cur.execute("""UPDATE saas_crm_native_deals SET stage_id='review'
                       WHERE tenant_id=%s AND channel_id=%s AND conversation_id=%s""",(tenant,source,dialog))
        assert _native_stage_instructions(cur,tenant,job,scopes)=='Confirm the fix.'
        cur.execute("""UPDATE saas_crm_native_deals SET archived_at=now()
                       WHERE tenant_id=%s AND channel_id=%s AND conversation_id=%s""",(tenant,source,dialog))
        assert _native_stage_instructions(cur,tenant,job,scopes)==''
        assert scope_matches(scopes,source), 'a deal is optional for this same admitted channel'
    db.rollback()


def test_review_mode_migration_preserves_existing_agent_modes(database):
    import tenant_ai_agents_schema as schema
    db=database
    tenant=str(uuid4())
    with db.cursor() as cur:
        cur.execute("""INSERT INTO saas_tenants(id,slug,name,status,owner_telegram_id)
                       VALUES(%s,%s,'Test','active',900001)""",(tenant,tenant))
        cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name)
                       VALUES(%s,900001,'owner','Synthetic owner')""",(tenant,))
        cur.execute("ALTER TABLE saas_ai_agents DROP CONSTRAINT saas_ai_agents_mode_check")
        cur.execute("""ALTER TABLE saas_ai_agents ADD CONSTRAINT saas_ai_agents_mode_check
                       CHECK(mode IN ('manual','automatic'))""")
        for mode in ('manual','automatic'):
            cur.execute("""INSERT INTO saas_ai_agents(id,tenant_id,created_by,name,mode)
                           VALUES(%s,%s,900001,%s,%s)""",(uuid4(),tenant,mode,mode))
    db.commit()
    schema.ensure_schema(db)
    with db.cursor() as cur:
        cur.execute("""INSERT INTO saas_ai_agents(id,tenant_id,created_by,name,mode)
                       VALUES(%s,%s,900001,'review','review')""",(uuid4(),tenant))
        cur.execute("SELECT name,mode FROM saas_ai_agents WHERE tenant_id=%s ORDER BY name",(tenant,))
        assert [tuple(row.values()) for row in cur.fetchall()]==[
            ('automatic','automatic'),('manual','manual'),('review','review')]
    db.rollback()
