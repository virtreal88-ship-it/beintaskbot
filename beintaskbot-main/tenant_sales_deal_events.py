"""Typed native deal lifecycle evidence in the existing tenant audit store."""
import json
from uuid import uuid4

from tenant_crm_native_access import CRMAccessError,current_access,scoped_sql
from tenant_linear_policy import identifier
from tenant_platform_core import _connect


ACTION='deal_lifecycle_recorded'
PLACEMENT_ACTION='kommo_deal_native_placement'
_PLACEMENT_NOT_REQUESTED=object()
KINDS=('created','stage_changed','responsible_changed')


def record(cur,tenant,actor,row,previous=None):
    if not row:
        return
    if previous is None:
        events=[{'kind':'created','stage':row['stage_id'],'pipeline':row['pipeline_id']}]
    else:
        events=[]
        if all(key in previous for key in ('pipeline_id','stage_id')) and (
                previous['pipeline_id'],previous['stage_id'])!=(row['pipeline_id'],row['stage_id']):
            events.append({'kind':'stage_changed','pipeline_before':previous['pipeline_id'],
                           'stage_before':previous['stage_id'],'pipeline':row['pipeline_id'],'stage':row['stage_id']})
        if 'responsible_id' in previous and previous['responsible_id']!=row['responsible_id']:
            events.append({'kind':'responsible_changed','before':previous['responsible_id'],'after':row['responsible_id']})
    if 'closure_outcome' in row:
        outcome=row['closure_outcome']
        closed=row.get('closed_at')
        prior=(previous or {}).get('closure_outcome')
        if outcome or prior:
            for event in events:
                if event['kind'] in ('created','stage_changed'):
                    event.update(closure_outcome=outcome,closure_outcome_before=prior,
                                 closed_at=closed.isoformat() if closed else None)
    ids=[]
    for data in events:
        event_id=str(uuid4())
        ids.append(event_id)
        cur.execute("""INSERT INTO saas_tenant_audit_events
          (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload,created_at)
          VALUES(%s::uuid,%s::uuid,%s,%s,'native_deal',%s,%s::jsonb,clock_timestamp())""",
          (event_id,tenant,actor,ACTION,str(row['id']),json.dumps(data)))
    return ids


def read(tenant,actor,deal_id,*,before=None):
    """Ordinary deal R grants only native transition evidence for that one deal."""
    ident=identifier(deal_id)
    cursor=identifier(before) if before else None
    with _connect() as conn,conn.cursor() as cur:
        profile=current_access(cur,tenant,actor,'deals','view')
        access,params=scoped_sql(profile,'deals','view','d')
        cur.execute(f"""SELECT 1 FROM saas_crm_native_deals d
          WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL AND ({access})
          FOR SHARE OF d""",[tenant,ident,*params])
        if not cur.fetchone():
            raise CRMAccessError('deal_unavailable',404)
        cur.execute("""SELECT a.id::text,a.created_at,a.payload FROM saas_tenant_audit_events a
          WHERE a.tenant_id=%s::uuid AND a.entity_type='native_deal' AND a.entity_id=%s AND a.action=%s
          AND (%s::uuid IS NULL OR (a.created_at,a.id) < (
            SELECT c.created_at,c.id FROM saas_tenant_audit_events c
            WHERE c.tenant_id=a.tenant_id AND c.entity_type=a.entity_type
              AND c.entity_id=a.entity_id AND c.action=a.action AND c.id=%s::uuid))
          ORDER BY a.created_at DESC,a.id DESC LIMIT 51""",(tenant,ident,ACTION,cursor,cursor))
        rows=cur.fetchall()
    entries=[]
    for row in rows[:50]:
        data=row.get('payload')
        if not isinstance(data,dict) or data.get('kind') not in KINDS:
            continue
        event={'id':row['id'],'at':row['created_at'].isoformat(),'kind':data['kind']}
        for field in ('pipeline','stage','pipeline_before','stage_before','closure_outcome','closure_outcome_before','closed_at'):
            if isinstance(data.get(field),str):
                event[field]=data[field]
        # A deal read is not permission to enumerate old staff identities.
        entries.append(event)
    return {'events':entries,'next_before':rows[49]['id'] if len(rows)>50 else None}


def feed_events(cur,tenant,entity_type,entity_id,binding=None,*,event_id=None,stage_catalog=(),placement_pipeline_ids=_PLACEMENT_NOT_REQUESTED):
    """Return only known event kinds after the caller proves access to this deal."""
    if entity_type not in ('native_deal','kommo_lead'):
        return []
    kinds={'crm_deal_note':'note_created','crm_deal_add_note':'note_created',
           'crm_deal_edit_note':'note_edited','crm_deal_delete_note':'note_deleted',
           'kommo_deal_stage_local':'stage_changed','kommo_deal_customer_local':None,ACTION:None}
    if entity_type == 'kommo_lead' and binding and placement_pipeline_ids is not _PLACEMENT_NOT_REQUESTED:
        kinds[PLACEMENT_ACTION] = 'stage_changed'
    params=[tenant,entity_type,str(entity_id),list(kinds)]
    scope=''
    if binding:
        scope=" AND e.payload->>'account_id'=%s AND e.payload->>'connection_generation'=%s"
        params += [binding.account_id,binding.connection_generation]
    if event_id:
        scope+=" AND e.id=%s::uuid"
        params.append(event_id)
    cur.execute("""SELECT e.id::text AS id,e.action,e.payload->>'kind' AS kind,e.payload->'updated_fields' AS fields, CASE WHEN e.action='crm_deal_note' THEN e.id::text ELSE e.payload->>'note_id' END AS note_id,e.created_at,m.display_name AS actor,assigned.display_name AS responsible,
          e.payload->'from' AS stage_from,e.payload->'to' AS stage_to,old_stage.name AS old_stage,new_stage.name AS new_stage
          FROM saas_tenant_audit_events e LEFT JOIN saas_tenant_members m
            ON m.tenant_id=e.tenant_id AND m.telegram_id=e.actor_telegram_id
          LEFT JOIN saas_tenant_members assigned ON assigned.tenant_id=e.tenant_id AND e.action='deal_lifecycle_recorded'
            AND e.payload->>'kind'='responsible_changed' AND assigned.telegram_id::text=e.payload->>'after'
          LEFT JOIN saas_tenant_pipeline_stages old_stage ON old_stage.tenant_id=e.tenant_id
            AND e.payload->>'kind'='stage_changed' AND old_stage.pipeline_id=e.payload->>'pipeline_before' AND old_stage.stage_id=e.payload->>'stage_before'
          LEFT JOIN saas_tenant_pipeline_stages new_stage ON new_stage.tenant_id=e.tenant_id
            AND e.payload->>'kind'='stage_changed' AND new_stage.pipeline_id=e.payload->>'pipeline' AND new_stage.stage_id=e.payload->>'stage'
          WHERE e.tenant_id=%s::uuid AND e.entity_type=%s AND e.entity_type IN ('native_deal','kommo_lead') AND e.entity_id=%s AND e.action=ANY(%s::text[])"""
          +scope+' ORDER BY e.created_at DESC,e.id DESC LIMIT 50',params)
    catalog={(str(p['pipeline_id']),str(s['stage_id'])):s.get('name')
             for p in stage_catalog for s in p.get('stages',())}
    def stage_label(ref):
        if not isinstance(ref,dict):
            return ''
        return ref.get('name') or catalog.get((str(ref.get('pipeline_id')),str(ref.get('stage_id')))) or ''
    rows=cur.fetchall()
    # Placement uses exact internal stage IDs, never the Kommo stage catalog.
    def internal_ref(ref):
        if not isinstance(ref,dict):
            return None
        pipeline,stage=ref.get('pipeline_id'),ref.get('stage_id')
        if not isinstance(pipeline,str) or not isinstance(stage,str) or not pipeline or not stage:
            return None
        return pipeline,stage
    moves={}
    for row in rows:
        if row['action']==PLACEMENT_ACTION:
            before,after=internal_ref(row.get('stage_from')),internal_ref(row.get('stage_to'))
            if before and after and before!=after:
                moves[row['id']]=(before,after)
    refs={ref for move in moves.values() for ref in move
          if placement_pipeline_ids is None or ref[0] in placement_pipeline_ids}
    internal={}
    if refs:
        pairs=sorted(refs)
        cur.execute("""SELECT s.pipeline_id,s.stage_id,s.name FROM
          unnest(%s::text[],%s::text[]) AS ref(ref_pipeline_id,ref_stage_id)
          JOIN saas_tenant_pipeline_stages s ON s.tenant_id=%s::uuid
            AND s.pipeline_id=ref.ref_pipeline_id AND s.stage_id=ref.ref_stage_id
          JOIN saas_tenant_pipelines p USING(tenant_id,pipeline_id)
          WHERE (p.settings->>'provider'='beintaskbot'
                 OR (COALESCE(p.settings->>'provider','')='' AND p.pipeline_id !~ '^[1-9][0-9]*$'))
            AND (%s OR s.settings->'visible' IS DISTINCT FROM 'false'::jsonb)""",
          ([x[0] for x in pairs],[x[1] for x in pairs],tenant,placement_pipeline_ids is None))
        internal={(row['pipeline_id'],row['stage_id']):row['name'] for row in cur.fetchall()}
    result=[]
    for row in rows:
        if row['action']==PLACEMENT_ACTION and row['id'] not in moves:
            continue   # first placement (or no-op) is not a stage change
        kind=kinds[row['action']] or row['kind']
        if row['action']=='kommo_deal_customer_local':
            fields=row['fields'] or []
            kind='stage_changed' if set(fields)&{'pipeline_id','stage_id'} else 'responsible_changed' if 'responsible_id' in fields else None
        if kind in {'note_created','note_edited','note_deleted','stage_changed','created','responsible_changed'}:
            event = {'id':row['id'],'kind':kind,'actor':row['actor'],'responsible':row['responsible'],'created_at':row['created_at'].isoformat()}
            if kind == 'note_created' and row.get('note_id'):
                event['note_id'] = row['note_id']
            if kind == 'stage_changed':
                if row['action']==PLACEMENT_ACTION:
                    old,new=moves[row['id']]
                    before,after=internal.get(old),internal.get(new)
                else:
                    before=row.get('old_stage') or stage_label(row.get('stage_from'))
                    after=row.get('new_stage') or stage_label(row.get('stage_to'))
                if before and after:
                    event.update(stage_from=before,stage_to=after)
            result.append(event)
    return result


def notes(tenant,actor,deal_id,*,request_id=None,text=None,action=None,note_id=None,revision=None):
    """Local internal notes for an exact native deal; do not send them to its client."""
    ident=identifier(deal_id)
    writing=request_id is not None or action is not None
    if writing and action is None:
        request_id=identifier(request_id)
        if not isinstance(text,str) or not text.strip() or len(text)>10000:
            raise ValueError('invalid note')
        text=text.strip()
    with _connect() as conn,conn.cursor() as cur:
        profile=current_access(cur,tenant,actor,'deals','update' if writing else 'view')
        access,params=scoped_sql(profile,'deals','update' if writing else 'view','d')
        cur.execute(f"""SELECT 1 FROM saas_crm_native_deals d
          WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL AND ({access}) FOR SHARE OF d""",[tenant,ident,*params])
        if not cur.fetchone():
            raise CRMAccessError('deal_unavailable',404)
        if action is not None:
            if action not in ('edit_note','delete_note') or not isinstance(revision,str):
                raise ValueError('invalid note action')
            note_id=identifier(note_id)
            if action=='edit_note' and (not isinstance(text,str) or not text.strip() or len(text)>10000 or '\x00' in text):
                raise ValueError('invalid note')
            cur.execute("""SELECT created_at,payload FROM saas_tenant_audit_events
              WHERE id=%s::uuid AND tenant_id=%s::uuid AND entity_id=%s
                AND entity_type='native_deal' AND action='crm_deal_note' FOR UPDATE""",(note_id,tenant,ident))
            row=cur.fetchone()
            value=(row or {}).get('payload') or {}
            if not row or value.get('deleted'):
                raise CRMAccessError('note_unavailable',404)
            if revision!=value.get('revision',note_id):
                raise CRMAccessError('note_changed',409)
            rev=str(uuid4())
            value.update(revision=rev)
            if action=='delete_note':
                value.pop('text',None)
                value['deleted']=True
            else:
                value['text']=text.strip()
            cur.execute("UPDATE saas_tenant_audit_events SET payload=%s::jsonb WHERE id=%s::uuid",(json.dumps(value),note_id))
            cur.execute("""INSERT INTO saas_tenant_audit_events
              (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload,created_at)
              VALUES(%s::uuid,%s::uuid,%s,%s,'native_deal',%s,%s::jsonb,clock_timestamp())""",
              (str(uuid4()),tenant,actor,'crm_deal_'+action,ident,json.dumps({'note_id':note_id})))
            conn.commit()
            return {'deleted':note_id} if value.get('deleted') else {'note':{'id':note_id,'text':value['text'],'created_at':row['created_at'],'revision':rev,'editable':True}}
        if writing:
            cur.execute("""INSERT INTO saas_tenant_audit_events
              (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload,created_at)
              VALUES(%s::uuid,%s::uuid,%s,'crm_deal_note','native_deal',%s,%s::jsonb,clock_timestamp())
              ON CONFLICT(id) DO NOTHING""",(request_id,tenant,actor,ident,json.dumps({'text':text})))
            cur.execute("""SELECT id::text AS id,created_at,payload->>'text' AS text,COALESCE(payload->>'revision',id::text) AS revision FROM saas_tenant_audit_events
              WHERE id=%s::uuid AND tenant_id=%s::uuid AND actor_telegram_id=%s AND entity_id=%s
                AND entity_type='native_deal' AND action='crm_deal_note'""",(request_id,tenant,actor,ident))
            saved=cur.fetchone()
            if not saved or saved['text']!=text:raise CRMAccessError('deal_note_conflict',409)
            conn.commit()
            return {'note':{**saved,'editable':True}}
        from tenant_policy import TenantPolicy
        can_create=False
        if TenantPolicy(profile).allows_action('deals','update'):
            update,update_args=scoped_sql(profile,'deals','update','d')
            cur.execute(f"SELECT 1 FROM saas_crm_native_deals d WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL AND ({update})",[tenant,ident,*update_args])
            can_create=bool(cur.fetchone())
        cur.execute("""SELECT id::text AS id,created_at,payload->>'text' AS text,
          COALESCE(payload->>'revision',id::text) AS revision FROM saas_tenant_audit_events
          WHERE tenant_id=%s::uuid AND entity_id=%s AND entity_type='native_deal' AND action='crm_deal_note'
          AND NOT (payload ? 'deleted') ORDER BY created_at DESC,id DESC LIMIT 50""",(tenant,ident))
        rows=[dict(row,editable=can_create) for row in cur.fetchall()]
        return {'notes':rows,'can_create':can_create,'events':feed_events(cur,tenant,'native_deal',ident)}
