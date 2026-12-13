import asyncio
import json
import logging

from test_deal_last_note_pglite import _request
from tenant_crm_native_deal_api import handler as native_handler
from uuid import uuid4
from test_tenant_support_inbox import A,B,CA,CB,db,database
from tenant_chat_history_schema import ensure_schema as history_schema
from tenant_deal_dialog_link_schema import migrate as links
from tenant_dialog_lifecycle import migrate as lifecycle
from tenant_dialog_access import migrate_dialog_access_schema as grants
import tenant_crm_native_deals as native


def test_native_message_preview_exact_and_batched(db,monkeypatch):
    history_schema(db)
    with db.cursor() as c:
        links(c); lifecycle(c); grants(c)
    monkeypatch.setenv('CRM_NATIVE_DEAL_MESSAGE_PREVIEW_TENANTS',A)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    monkeypatch.setattr(native,'_connect',lambda:db)
    actor=82
    contact,other,extra,shown,wrong,denied,missing,linked=map(str,(uuid4() for _ in range(8)))
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s::uuid,%s,'manager','Synthetic')",(A,actor))
    policy={str(actor):{'access_scopes':{'deals':{'view':'all'},'customers':{'view':'all'},'dialogs':{'view':'self'}},'pipeline_ids':['preview']}}
    db.execute("INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s::uuid,'members',%s::jsonb) ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value",(A,json.dumps(policy)))
    db.execute("INSERT INTO saas_dialog_source_members(tenant_id,source_id,employee_id,updated_by) VALUES(%s::uuid,%s::uuid,%s,11)",(A,CA,actor))
    db.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name) VALUES(%s::uuid,%s::uuid,'Neighbor')",(A,extra))
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s::uuid,'preview')",(A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s::uuid,'preview','new','New')",(A,))
    for x in (contact,other):
        db.execute("INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,phone) VALUES(%s::uuid,%s::uuid,'Same','+15550000123')",(A,x))
    for channel,jid,lead,client in ((CA,'preview',911,contact),(CA,'neighbor',912,other),(extra,'preview',913,contact)):
        db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,conversation_kind) VALUES(%s::uuid,%s::uuid,%s,%s,'contact')",(A,channel,jid,lead))
        db.execute("INSERT INTO saas_crm_native_contact_conversations(tenant_id,provider,channel_id,conversation_id,contact_id) VALUES(%s::uuid,'connect',%s::uuid,%s,%s::uuid)",(A,channel,jid,client))
    for ident,ch,jid in ((shown,CA,'preview'),(wrong,CA,'neighbor'),(denied,extra,'preview'),(missing,None,''),(linked,None,'')):
        db.execute("INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,contact_id,channel_id,conversation_id) VALUES(%s::uuid,%s::uuid,'Synthetic','preview','new',%s::uuid,%s::uuid,%s)",(ident,A,None if ident==missing else contact,ch,jid))
    for tenant,channel,lead,body,delta in ((A,'connect:'+CA,911,'older',0),(A,'connect:'+CA,911,'allowed',1),
          (A,'connect:'+extra,911,'cross-channel',5),(A,'kommo',911,'cross-provider',5),
          (B,'connect:'+CB,911,'cross-tenant',5),(A,'connect:'+CA,912,'cross-customer',5),
          (A,'connect:'+extra,913,'denied source',5)):
        db.execute("INSERT INTO saas_crm_messages(id,tenant_id,external_id,channel,kommo_lead_id,direction,message_type,body,happened_at) VALUES(%s::uuid,%s::uuid,%s,%s,%s,'incoming','text',%s,now()+%s*interval '1 second')",(str(uuid4()),tenant,str(uuid4()),channel,lead,body,delta))
    db.execute("""INSERT INTO saas_tenant_audit_events(id,tenant_id,action,entity_type,entity_id,payload)
      VALUES(%s::uuid,%s::uuid,'crm_deal_note','native_deal',%s,%s::jsonb)""",
      (str(uuid4()),A,shown,json.dumps({'text':'Separate saved note'})))
    db.commit()
    seen=[]
    with db.cursor() as cur:
        cursor_class = type(cur)
    execute=cursor_class.execute
    def trace(cur,sql,params=()):
        if 'WITH authorized AS MATERIALIZED' in sql: seen.append(params[1])
        return execute(cur,sql,params)
    monkeypatch.setattr(cursor_class,'execute',trace)
    def previews():
        return {str(row['id']):row['last_message'] for row in native.list_deals(A,actor_id=actor) if 'last_message' in row}
    assert previews()=={shown:'allowed',linked:'allowed'}
    assert len(seen)==1 and set(seen[0])=={shown,wrong,denied,linked}
    session={'tenant_id':A,'telegram_id':actor,'active':True,'role':'manager',
             'tenant_status':'active','permissions':[],'workflow':{'policies':{'members':policy}}}
    route=native_handler(lambda _:session,'https://synthetic-crm.test',logging.getLogger(__name__))
    def cards():
        payload=asyncio.run(_request(route,'/api/platform/crm/native/deals',{'pipeline_id':'preview'}))
        return {row['id']:row for row in payload['deals']}
    rows=cards()
    assert rows[shown]['last_message']=='allowed'
    assert rows[linked]['last_message']=='allowed'
    assert rows[shown]['last_note']=={'text':'Separate saved note'}
    point, = native.list_deals(A, search='Same', actor_id=actor, pipeline_id='preview', deal_id=shown, limit=1)
    assert str(point['id']) == shown and point['last_message'] == 'allowed'
    assert point['last_note'] == {'text':'Separate saved note'}
    assert native.list_deals(A, search='Not present', actor_id=actor, pipeline_id='preview', deal_id=shown, limit=1) == []
    assert native.list_deals(A, search='Same', actor_id=actor, pipeline_id='another', deal_id=shown, limit=1) == []
    assert all('last_message' not in rows[key] for key in (wrong,denied,missing))
    db.execute("""UPDATE saas_crm_native_deals SET contact_id=NULL,channel_id=NULL,conversation_id=''
       WHERE tenant_id=%s::uuid AND id=%s::uuid""",(A,shown))
    db.commit()
    detached=cards()[shown]
    assert 'last_message' not in detached
    assert detached['last_note']=={'text':'Separate saved note'}
    db.execute("""UPDATE saas_crm_native_deals SET contact_id=%s::uuid,channel_id=%s::uuid,conversation_id='preview'
       WHERE tenant_id=%s::uuid AND id=%s::uuid""",(contact,CA,A,shown))
    db.execute("DELETE FROM saas_dialog_source_members WHERE tenant_id=%s::uuid AND source_id=%s::uuid",(A,CA))
    db.commit()
    assert previews()=={}
    db.execute("INSERT INTO saas_dialog_source_members(tenant_id,source_id,employee_id,updated_by) VALUES(%s::uuid,%s::uuid,%s,11)",(A,CA,actor))
    db.execute("""INSERT INTO saas_dialog_episodes(tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id,closed_at)
        VALUES(%s::uuid,%s::uuid,%s::uuid,'preview',911,%s,%s,now())""",
        (A,str(uuid4()),CA,actor,actor))
    db.commit()
    assert previews()=={}  # Do not substitute the full chat for a historical episode.

    episode,msg,unmapped=map(str,(uuid4() for _ in range(3)))
    db.execute('''INSERT INTO saas_dialog_episodes
       (tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id,closed_at)
       VALUES(%s::uuid,%s::uuid,%s::uuid,'preview',911,%s,%s,now())''',(A,episode,CA,actor,actor))
    db.execute('''INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,closed_at)
       SELECT tenant_id,channel_id,conversation_id,id,'closed',operator_id,closed_at
       FROM saas_dialog_episodes WHERE tenant_id=%s::uuid AND id=%s::uuid''',(A,episode))
    for ident,kind,body,delta in ((msg,'audio','must not expose caption',10),(unmapped,'text','different episode',20)):
        db.execute('''INSERT INTO saas_crm_messages
          (id,tenant_id,external_id,channel,kommo_lead_id,direction,message_type,body,happened_at)
          VALUES(%s::uuid,%s::uuid,%s,%s,911,'incoming',%s,%s,now()+%s*interval '1 second')''',
          (ident,A,str(uuid4()),'connect:'+CA,kind,body,delta))
    db.execute('''INSERT INTO saas_dialog_episode_messages(tenant_id,episode_id,message_id)
       VALUES(%s::uuid,%s::uuid,%s::uuid)''',(A,episode,msg))
    db.commit()
    shown_card=cards()[shown]
    assert shown_card['last_message_kind']=='audio' and 'last_message' not in shown_card
    assert shown_card['last_note']=={'text':'Separate saved note'}
    assert cards()[linked]['last_message_kind']=='audio'
    assert 'last_message_kind' not in cards()[wrong]
    db.execute('''UPDATE saas_crm_messages SET raw='{"message_deleted":true}'::jsonb
       WHERE tenant_id=%s::uuid AND id=%s::uuid''',(A,msg))
    db.commit()
    assert all('last_message_kind' not in row and 'last_message' not in row for row in cards().values())
    db.execute("UPDATE saas_crm_messages SET raw='{}'::jsonb WHERE tenant_id=%s::uuid AND id=%s::uuid",(A,msg))
    db.execute("UPDATE saas_dialog_workflows SET operator_id=11 WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id='preview'",(A,CA))
    db.commit()
    assert all('last_message_kind' not in row and 'last_message' not in row for row in cards().values())
