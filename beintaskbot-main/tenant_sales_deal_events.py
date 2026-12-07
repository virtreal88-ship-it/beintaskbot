"""Typed native deal lifecycle evidence in the existing tenant audit store."""
import json
from uuid import uuid4

from tenant_crm_native_access import CRMAccessError,current_access,scoped_sql
from tenant_linear_policy import identifier
from tenant_platform_core import _connect


ACTION='deal_lifecycle_recorded'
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
    for data in events:
        cur.execute("""INSERT INTO saas_tenant_audit_events
          (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload,created_at)
          VALUES(%s::uuid,%s::uuid,%s,%s,'native_deal',%s,%s::jsonb,clock_timestamp())""",
          (str(uuid4()),tenant,actor,ACTION,str(row['id']),json.dumps(data)))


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
        for field in ('pipeline','stage','pipeline_before','stage_before'):
            if isinstance(data.get(field),str):
                event[field]=data[field]
        # A deal read is not permission to enumerate old staff identities.
        entries.append(event)
    return {'events':entries,'next_before':rows[49]['id'] if len(rows)>50 else None}


def notes(tenant,actor,deal_id,*,request_id=None,text=None):
    """Local internal notes for an exact native deal; do not send them to its client."""
    ident=identifier(deal_id)
    writing=request_id is not None
    if writing:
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
        if writing:
            cur.execute("""INSERT INTO saas_tenant_audit_events
              (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload,created_at)
              VALUES(%s::uuid,%s::uuid,%s,'crm_deal_note','native_deal',%s,%s::jsonb,clock_timestamp())
              ON CONFLICT(id) DO NOTHING""",(request_id,tenant,actor,ident,json.dumps({'text':text})))
            cur.execute("""SELECT id::text AS id,created_at,payload->>'text' AS text FROM saas_tenant_audit_events
              WHERE id=%s::uuid AND tenant_id=%s::uuid AND actor_telegram_id=%s AND entity_id=%s
                AND entity_type='native_deal' AND action='crm_deal_note'""",(request_id,tenant,actor,ident))
            saved=cur.fetchone()
            if not saved or saved['text']!=text:raise CRMAccessError('deal_note_conflict',409)
            conn.commit()
            return {'note':saved}
        from tenant_policy import TenantPolicy
        can_create=False
        if TenantPolicy(profile).allows_action('deals','update'):
            update,update_args=scoped_sql(profile,'deals','update','d')
            cur.execute(f"SELECT 1 FROM saas_crm_native_deals d WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL AND ({update})",[tenant,ident,*update_args])
            can_create=bool(cur.fetchone())
        cur.execute("""SELECT id::text AS id,created_at,payload->>'text' AS text FROM saas_tenant_audit_events
          WHERE tenant_id=%s::uuid AND entity_id=%s AND entity_type='native_deal' AND action='crm_deal_note'
          ORDER BY created_at DESC,id DESC LIMIT 50""",(tenant,ident))
        return {'notes':cur.fetchall(),'can_create':can_create}
