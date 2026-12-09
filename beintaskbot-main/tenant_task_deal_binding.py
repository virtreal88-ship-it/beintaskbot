"""Task/deal association in this CRM only; upstream Kommo records are unchanged."""
import hashlib
import json
from uuid import uuid4

from tenant_crm_native_access import CRMAccessError, scoped_sql
from tenant_crm_relation_identity import current_binding, lock_read_binding
from tenant_deal_feed_tasks import kommo_target
from tenant_kommo_board_provenance import require as require_proof
from tenant_linear_policy import TenantLinearError
from tenant_task_flow import TaskFlowError, _attempt, _positive, _rows, _uuid


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_task_deal_bindings (
      tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
      task_source TEXT NOT NULL CHECK(task_source IN ('native','kommo')), task_ref TEXT NOT NULL,
      task_account TEXT NOT NULL, task_generation TEXT NOT NULL, revision UUID NOT NULL,
      deal_source TEXT CHECK(deal_source IN ('native','kommo')), deal_ref TEXT,
      deal_account TEXT, deal_generation TEXT, changed_by BIGINT NOT NULL,
      changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY(tenant_id,task_source,task_ref,task_account,task_generation),
      CHECK ((deal_source IS NULL)=(deal_ref IS NULL)))""")


def _scope(binding):
    return (binding.account_id,binding.connection_generation) if binding else ('','')


def _target(cur, profile, source, ident, binding=None):
    if source == 'native':
        pred,args=scoped_sql(profile,'deals','view','d')
        cur.execute(f"""SELECT d.id::text AS id,d.title AS name FROM saas_crm_native_deals d
          WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL AND ({pred})""",
          (profile['tenant_id'],_uuid(ident),*args))
        row=cur.fetchone()
        return {'source':'native',**row} if row else None
    try:
        _,row,_=kommo_target(cur,profile,ident,binding=binding)
    except (CRMAccessError,TaskFlowError,ValueError):
        return None
    return {'source':'kommo','id':str(ident),'name':row.get('name') or ''}


def _saved(cur, tenant, source, ident, scope):
    cur.execute("""SELECT revision::text,deal_source,deal_ref,deal_account,deal_generation
      FROM saas_crm_task_deal_bindings WHERE tenant_id=%s::uuid AND task_source=%s
      AND task_ref=%s AND task_account=%s AND task_generation=%s""",(tenant,source,ident,*scope))
    return cur.fetchone()


def feed_match(cur, task_source, target_source, deal_id, binding, legacy, legacy_args):
    """Match the saved relation first, including an explicit detach."""
    cur.execute("SELECT to_regclass('saas_crm_task_deal_bindings') IS NOT NULL AS ready")
    if not cur.fetchone()['ready']:
        return legacy, legacy_args
    if task_source == 'native':
        row = 't'
        ref = 't.id::text'
    else:
        row = 'saas_crm_tasks'
        ref = 'saas_crm_tasks.kommo_task_id::text'
    task_scope = _scope(binding if task_source == 'kommo' else None)
    deal_scope = _scope(binding if target_source == 'kommo' else None)
    key = f"link.tenant_id={row}.tenant_id AND link.task_source=%s AND link.task_account=%s AND link.task_generation=%s"
    # Candidate IDs for the exact destination; legacy rows only if no saved row exists.
    target = f"""{ref} IN (SELECT link.task_ref FROM saas_crm_task_deal_bindings link
        WHERE {key} AND link.deal_source=%s AND link.deal_ref=%s
        AND link.deal_account=%s AND link.deal_generation=%s)"""
    target_args = [task_source, *task_scope, target_source, str(deal_id), *deal_scope]
    if legacy == 'FALSE':
        return target, target_args
    saved = f"SELECT 1 FROM saas_crm_task_deal_bindings link WHERE {key} AND link.task_ref={ref}"
    return f"({target}) OR (({legacy}) AND NOT EXISTS ({saved}))", [
        *target_args, *legacy_args, task_source, *task_scope]


def project(cur, profile, row, binding=None):
    tenant,source=profile['tenant_id'],row['source']
    cur.execute("SELECT to_regclass('saas_crm_task_deal_bindings') IS NOT NULL AS ready")
    if not cur.fetchone()['ready']:
        return
    binding=binding or current_binding(cur,tenant,lock=False)
    if source=='kommo' and not binding:
        return
    saved=_saved(cur,tenant,source,str(row['id']),_scope(binding if source=='kommo' else None))
    legacy= ('kommo',row.get('kommo_lead_id')) if source=='kommo' else (
        ('native',row.get('related_deal_id')) if row.get('related_deal_id') else ('kommo',row.get('related_kommo_deal_id')))
    target= None
    if saved:
        kind,ref=saved['deal_source'],saved['deal_ref']
        if ref and (kind=='native' or _scope(binding)==(saved['deal_account'],saved['deal_generation'])):
            target=_target(cur,profile,kind,ref,binding)
    elif legacy[1]:
        target=_target(cur,profile,*legacy,binding)
    rev=hashlib.sha256(json.dumps([tenant,str(profile['telegram_id']),source,row['id'],_scope(binding),
        dict(saved) if saved else legacy,str(row.get('updated_at') or ''),str(row.get('source_revision') or '')],
        sort_keys=True,default=str).encode()).hexdigest()
    row['task_deal_binding']={'link':target,'linked':bool(saved['deal_ref'] if saved else legacy[1]),
        'editable':row.get('can_edit_customer') is True,'revision':rev}
    if saved:
        row.pop('related_deal_id',None);row.pop('related_kommo_deal_id',None)
        if target and target['source']=='native':
            row['related_deal_id']=target['id'];row['ordinary_deal_read']=True
        if target and target['source']=='kommo':
            row['related_kommo_deal_id']=target['id'];row['related_kommo_deal_title']=target['name']


def _task(cur, profile, source, ident, *, write=False):
    tenant=profile['tenant_id']
    binding=lock_read_binding(cur,tenant) if write else current_binding(cur,tenant,lock=False)
    if write and source=='native':
        cur.execute("SELECT id FROM saas_crm_native_tasks WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL FOR UPDATE",(tenant,ident))
        if not cur.fetchone():
            raise TaskFlowError('task_not_found',404)
    if source=='kommo':
        if not binding:
            raise TaskFlowError('task_not_found',404)
        if write:
            from tenant_task_customer import _kommo_write_scope
            require_proof(cur,binding,'tasks',ident,None,allow_latest=True)
            if not _kommo_write_scope(cur,profile,binding,ident,lock=True):
                raise TaskFlowError('task_forbidden',403)
    rows=_rows(cur,profile,source,task_id=ident)
    if not rows:
        raise TaskFlowError('task_not_found',404)
    task=rows[0]
    if (task.get('task_deal_binding') or {}).get('editable') is not True:
        raise TaskFlowError('task_forbidden',403)
    return task,binding


def search(profile, source, ident, term):
    from tenant_policy import TenantPolicy
    term=str(term or '').strip()[:100]
    def op(cur,current,_):
        task,binding=_task(cur,current,source,ident)
        pred,args=scoped_sql(current,'deals','view','d')
        cur.execute(f"""SELECT d.id::text AS id,d.title AS name FROM saas_crm_native_deals d
          WHERE d.tenant_id=%s::uuid AND d.archived_at IS NULL AND ({pred})
          AND (strpos(lower(coalesce(d.title,'')),lower(%s))>0 OR strpos(d.id::text,lower(%s))>0)
          ORDER BY d.created_at DESC,d.id LIMIT 15""",(current['tenant_id'],*args,term,term))
        items=[{'source':'native',**r} for r in cur.fetchall()]
        policy=TenantPolicy(current)
        if binding and policy.kommo_access() and policy.action_scope('deals','view') in (None,'all'):
            cur.execute("""SELECT kommo_lead_id::text AS id FROM saas_crm_deals
              WHERE tenant_id=%s::uuid AND deleted_at IS NULL
              AND (strpos(lower(coalesce(name,'')),lower(%s))>0 OR strpos(kommo_lead_id::text,%s)>0)
              ORDER BY kommo_lead_id DESC LIMIT 40""",(current['tenant_id'],term,term))
            ids=[row['id'] for row in cur.fetchall()]
            for deal in ids:
                if item:=_target(cur,current,'kommo',deal,binding):
                    items.append(item)
                if len(items)>=30:
                    break
        return items
    return _attempt(profile,op)


def _save_link(cur,current,source,ident,target,binding):
    tenant=current['tenant_id']
    scope=_scope(binding if source=='kommo' else None)
    target_scope=_scope(binding if target and target['source']=='kommo' else None)
    cur.execute("""INSERT INTO saas_crm_task_deal_bindings
      (tenant_id,task_source,task_ref,task_account,task_generation,revision,
       deal_source,deal_ref,deal_account,deal_generation,changed_by)
      VALUES (%s::uuid,%s,%s,%s,%s,%s::uuid,%s,%s,%s,%s,%s)
      ON CONFLICT (tenant_id,task_source,task_ref,task_account,task_generation) DO UPDATE
      SET revision=EXCLUDED.revision,deal_source=EXCLUDED.deal_source,deal_ref=EXCLUDED.deal_ref,
          deal_account=EXCLUDED.deal_account,deal_generation=EXCLUDED.deal_generation,
          changed_by=EXCLUDED.changed_by,changed_at=now()""",
      (tenant,source,ident,*scope,str(uuid4()),target and target['source'],target and target['id'],
       *target_scope,current['telegram_id']))
    if source=='native':
        cur.execute("""UPDATE saas_crm_native_tasks SET deal_id=%s::uuid,updated_at=now()
           WHERE tenant_id=%s::uuid AND id=%s::uuid""",
           (target['id'] if target and target['source']=='native' else None,tenant,ident))


def change(profile, source, ident, payload):
    if set(payload)!={'deal','revision'}:
        raise TaskFlowError('task_invalid_query')
    deal=payload['deal']
    if deal is not None and (not isinstance(deal,dict) or set(deal)!={'source','id'}
            or deal['source'] not in ('native','kommo') or not isinstance(deal['id'],str)):
        raise TaskFlowError('task_invalid_query')
    def op(cur,current,_):
        task,binding=_task(cur,current,source,ident,write=True)
        if payload['revision']!=task['task_deal_binding']['revision']:
            raise TaskFlowError('task_stale',409)
        target=_target(cur,current,deal['source'],deal['id'],binding) if deal else None
        if deal and not target:
            raise TaskFlowError('deal_unavailable',404)
        _save_link(cur,current,source,ident,target,binding)
        rows=_rows(cur,current,source,task_id=ident)
        if not rows:
            raise TaskFlowError('task_not_found',404)
        return rows[0]['task_deal_binding']
    return _attempt(profile,op)


def create_linked(profile,source,ident,payload):
    from tenant_crm_native_deals import create_deal, read_deal
    from tenant_policy import TenantPolicy
    if set(payload)!={'new_deal','revision'} or not isinstance(payload['new_deal'],dict):
        raise TaskFlowError('task_invalid_query')
    fields=payload['new_deal']
    required={'id','title','pipeline_id','stage_id','description','responsible_id'}
    if not required <= set(fields) or set(fields) - required - {'contact_id'}:
        raise TaskFlowError('task_invalid_query')
    explicit_contact='contact_id' in fields
    contact_id=_uuid(fields['contact_id']) if explicit_contact and fields['contact_id'] is not None else None
    deal_id=_uuid(fields['id'])

    def operation(cur,current,_):
        tenant,actor=current['tenant_id'],current['telegram_id']
        policy=TenantPolicy(current)
        if not policy.allows_action('deals','create') or not policy.allows_action('deals','view'):
            raise TaskFlowError('task_forbidden',403)
        task,binding=_task(cur,current,source,ident,write=True)
        model=task['task_deal_binding']
        deal_contact=contact_id if explicit_contact else task.get('contact_card_id')
        if model['linked']:
            link=model.get('link')
            if link and link['source']=='native' and link['id']==deal_id:
                row=read_deal(cur,tenant,deal_id,actor_id=actor)
                if row:
                    expected=(str(fields['title'] or '').strip(),str(fields['pipeline_id'] or '').strip(),
                              str(fields['stage_id'] or '').strip(),str(fields['description'] or '').strip(),
                              str(fields['responsible_id'] or actor))
                    received=tuple(str(row.get(k) or '') for k in ('title','pipeline_id','stage_id','description','responsible_id'))
                    if received==expected and (not explicit_contact or str(row.get('contact_id') or '')==str(contact_id or '')):
                        return {'deal':row,'binding':model}
            raise TaskFlowError('task_stale',409)
        if model['revision']!=payload['revision']:
            raise TaskFlowError('task_stale',409)
        cur.execute("SELECT 1 FROM saas_crm_native_deals WHERE tenant_id=%s::uuid AND id=%s::uuid",(tenant,deal_id))
        if cur.fetchone():
            raise TaskFlowError('task_stale',409)
        row=create_deal(tenant,fields['title'],fields['pipeline_id'],fields['stage_id'],
                        description=fields['description'],contact_id=deal_contact,standard_form=explicit_contact,
                        responsible_id=fields['responsible_id'],deal_id=deal_id,actor_id=actor,connection=cur.connection)
        target=_target(cur,current,'native',deal_id,binding)
        if not target:
            raise TaskFlowError('deal_unavailable',404)
        _save_link(cur,current,source,ident,target,binding)
        result=_rows(cur,current,source,task_id=ident)
        if not result:
            raise TaskFlowError('task_not_found',404)
        return {'deal':row,'binding':result[0]['task_deal_binding']}
    return _attempt(profile,operation,lock_tenant=True)


def handler(member, origin, logger):
    from aiohttp import web
    from tenant_task_flow import query
    from worker_crm_capacity import CapacityUnavailable, record_read_io, session_io, with_capacity_response

    @with_capacity_response
    async def handle(request):
        try:
            profile=await session_io.run(member,request)
            if not profile:
                raise TaskFlowError('task_forbidden',403)
            query(request,profile,required=True)
            source=request.query.get('source')
            if source not in ('native','kommo'):
                raise TaskFlowError('task_invalid_query')
            ident=(_uuid if source=='native' else _positive)(request.query.get('task_id'))
            if request.method=='GET':
                if request.query.get('linked_deal_stage')=='1':
                    from tenant_task_deal_stage import choices, retained_choices
                    from tenant_crm_native_task_api import _jsonable
                    reader=choices if source=='native' else retained_choices
                    data={'deal_stage':_jsonable(await record_read_io.run(reader,profile,ident))}
                else:
                    data={'items':await record_read_io.run(search,profile,source,ident,request.query.get('q',''))}
            else:
                if request.headers.get('Origin','').rstrip('/')!=origin.rstrip('/') or request.content_type!='application/json':
                    raise TaskFlowError('task_forbidden',403)
                if request.content_length is not None and request.content_length>60000:
                    raise TaskFlowError('task_invalid_query',413)
                raw=await request.read()
                if len(raw)>60000:
                    raise TaskFlowError('task_invalid_query',413)
                payload=json.loads(raw)
                if not isinstance(payload,dict):
                    raise TaskFlowError('task_invalid_query')
                if 'new_deal' not in payload and len(raw)>4096:
                    raise TaskFlowError('task_invalid_query',413)
                data=(await record_read_io.run(create_linked,profile,source,ident,payload) if 'new_deal' in payload
                      else {'binding':await record_read_io.run(change,profile,source,ident,payload)})
                if 'deal' in data:
                    from tenant_crm_native_deal_api import _jsonable
                    data=_jsonable(data)
            return web.json_response({'success':True,**data},headers={'Cache-Control':'no-store'})
        except CapacityUnavailable:
            raise
        except (TaskFlowError,TenantLinearError,CRMAccessError) as e:
            return web.json_response({'success':False,'error':getattr(e,'code','task_unavailable')},status=e.status,headers={'Cache-Control':'no-store'})
        except (ValueError,TypeError):
            return web.json_response({'success':False,'error':'task_invalid_query'},status=400,headers={'Cache-Control':'no-store'})
        except Exception:
            logger.exception('Task deal binding unavailable')
            return web.json_response({'success':False,'error':'task_unavailable'},status=503,headers={'Cache-Control':'no-store'})
    return handle
