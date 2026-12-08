"""Task-local customer fields; never modify a linked client or call Kommo."""
import hashlib
import json
import re
from uuid import uuid4

from aiohttp import web
from tenant_crm_relation_identity import current_binding
from tenant_kommo_board_provenance import revisions, require as require_proof
from tenant_linear_policy import TenantLinearError
from tenant_policy import TenantPolicy
from tenant_task_flow import TaskFlowError, _attempt, _positive, _rows, _sources, _uuid, query
from worker_crm_capacity import CapacityUnavailable, record_read_io, session_io, with_capacity_response

FIELDS = ('customer_name', 'customer_phone')


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_task_customer_overrides (
      tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
      source TEXT NOT NULL CHECK (source IN ('native','kommo')),
      task_ref TEXT NOT NULL, account_id TEXT NOT NULL DEFAULT '',
      connection_generation TEXT NOT NULL DEFAULT '', customer_name TEXT, customer_phone TEXT,
      edit_revision UUID NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id,source,task_ref,account_id,connection_generation),
      CHECK ((source='native' AND account_id='' AND connection_generation='')
          OR (source='kommo' AND account_id<>'' AND connection_generation<>'')))""")
    cur.execute('ALTER TABLE saas_crm_task_customer_overrides ADD COLUMN IF NOT EXISTS contact_selected BOOLEAN NOT NULL DEFAULT FALSE')
    cur.execute('ALTER TABLE saas_crm_task_customer_overrides ADD COLUMN IF NOT EXISTS linked_contact_id UUID')


def _inherited(cur, profile, row):
    name, phone = row.get('contact_name') or '', row.get('phone') or ''
    # Once the task has a readable linked contact, related documents
    # cannot substitute a different customer's name or phone in the detail.
    if row['source'] != 'native' or row.get('contact_card_id'):
        return name, phone
    tenant = profile['tenant_id']
    case = row.get('related_case_id')
    deal = row.get('related_deal_id')
    dialog = row.get('related_dialog') or {}
    if deal and row.get('ordinary_deal_read') is True and (not name or not phone):
        from tenant_crm_native_access import scoped_sql
        pred,args=scoped_sql(profile,'customers','view','c')
        cur.execute(f'''SELECT c.display_name,c.phone FROM saas_crm_native_deals d
          JOIN saas_crm_native_contacts c ON (c.tenant_id,c.id)=(d.tenant_id,d.contact_id)
          WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL
            AND c.archived_at IS NULL AND ({pred})''',[tenant,deal,*args])
        contact=cur.fetchone() or {}
        name, phone = name or contact.get('display_name',''), phone or contact.get('phone','')
    if case and row.get('ordinary_case_read') is True:
        cur.execute("""SELECT customer_display_name,customer_phone FROM saas_support_tickets
          WHERE tenant_id=%s::uuid AND id=%s::uuid AND deleted_at IS NULL""",(tenant,case))
        source = cur.fetchone() or {}
        name, phone = source.get('customer_display_name') or name, source.get('customer_phone') or phone
    if row.get('ordinary_dialog_read') is not True:
        return name, phone
    provider = dialog.get('provider')
    if provider=='connect':
        from tenant_support_customer_identity import snapshot
        dn, dp = snapshot(cur,tenant,dialog['channel_id'],dialog['conversation_id'])
        name, phone = name or dn, phone or dp
    elif provider=='kommo':
        # exact_dialog already required the current proven account/generation;
        # ordinary_dialog_read requires the source's own read rules as well.
        cur.execute("""SELECT contact_name,phone FROM saas_crm_deals
          WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL""",(tenant,dialog['lead_id']))
        source = cur.fetchone() or {}
        name, phone = name or source.get('contact_name',''), phone or source.get('phone','')
    elif provider=='operator_widget':
        from tenant_ai_tool_source import widget_authority
        try:
            widget, _, _ = widget_authority(cur,profile,dialog,write=False)
        except TenantLinearError as exc:
            if exc.status not in (403,404,409):
                raise
        else:
            name = name or widget.get('title','')
    elif provider=='tiktok' and dialog.get('zernio'):
        import os
        from tenant_zernio_webhook import configured_receiver
        scope = configured_receiver(os.environ)
        if scope and (str(tenant),dialog.get('channel_id'))==scope.scope[:2]:
            from tenant_zernio_direct_info import enrich_authorized_result, info_enabled
            from tenant_zernio_contact import enabled as contact_enabled, view
            thread = dialog['conversation_id']
            if not name and info_enabled(os.environ):
                card = enrich_authorized_result(cur,scope,{'thread':thread},detail=True)
                name = card.get('title') or ''
            if not phone and contact_enabled(os.environ):
                phone = (view(cur,scope,thread,can_edit=False) or {}).get('phone') or ''
    return name or '', phone or ''


def _identity(binding):
    return (binding.account_id,binding.connection_generation) if binding else ('','')


def _revision(row, scope, inherited, override):
    payload = [row['source'],row['id'],scope,row.get('source_revision') or '',
               str(override.get('edit_revision') or ''),*inherited]
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def _can_edit(profile, row, binding):
    if row['source']=='native':
        return row.get('capabilities',{}).get('update') is True
    return (bool(binding and row.get('source_revision')) and row.get('status')=='open'
        and _sources(TenantPolicy(profile))[1].get('edit_text') is True)


def _read_overrides(cur, tenant, source, ids, scope):
    if not ids:
        return {}
    cur.execute("""SELECT task_ref,customer_name,customer_phone,edit_revision,contact_selected,linked_contact_id::text
      FROM saas_crm_task_customer_overrides
      WHERE tenant_id=%s::uuid AND source=%s AND task_ref=ANY(%s::text[])
      AND account_id=%s AND connection_generation=%s""",(tenant,source,ids,*scope))
    return {r['task_ref']:dict(r) for r in cur.fetchall()}


def _row_values(row, inherited, override):
    return {key:override.get(key) if override.get(key) is not None else original
            for key,original in zip(FIELDS,inherited)}


def _local_contacts(cur, profile, ids, *, lock=False):
    if not ids or not TenantPolicy(profile).allows_action('customers','view'):
        return {}
    from tenant_crm_native_access import scoped_sql
    where,args=scoped_sql(profile,'customers','view','c')
    cur.execute(f'''SELECT c.id::text,c.display_name,COALESCE(c.phone,'') AS phone
        FROM saas_crm_native_contacts c
        WHERE c.tenant_id=%s::uuid AND c.id=ANY(%s::uuid[])
          AND c.archived_at IS NULL AND ({where})''' + (' FOR SHARE OF c' if lock else ''),[profile['tenant_id'],ids,*args])
    return {row['id']:row for row in cur.fetchall()}


def project(cur, profile, source, rows, *, detail, retained=None, raw_tasks=None):
    if not rows:
        return
    tenant = profile['tenant_id']
    binding = current_binding(cur,tenant,lock=False) if source=='kommo' else None
    scope = _identity(binding)
    cur.execute("SELECT to_regclass('saas_crm_task_customer_overrides') IS NOT NULL AS ready")
    ready = (cur.fetchone() or {}).get('ready') is True
    eligible = [row['id'] for row in rows if source=='native' or (binding and row.get('source_revision'))]
    overrides = _read_overrides(cur,tenant,source,eligible,scope) if ready else {}
    retained = retained or {}
    buckets = {}
    for ident, (historical, _proof, _overlay, _allow) in retained.items():
        buckets.setdefault(_identity(historical), []).append(ident)
    if ready:
        for historical_scope, ids in buckets.items():
            overrides.update(_read_overrides(cur,tenant,source,ids,historical_scope))
    if retained:
        from tenant_retained_task_customer import origins
        legacy = origins(cur,profile,rows,retained,raw_tasks or {},overrides)
    else:
        legacy = {}
    contact_ids = {o['linked_contact_id'] for o in overrides.values()
                   if source=='kommo' and o.get('contact_selected') and o.get('linked_contact_id')}
    contact_ids.update(ident for ident in legacy.values() if ident)
    contacts = _local_contacts(cur,profile,list(contact_ids))
    for row in rows:
        inherited = _inherited(cur,profile,row) if detail else (row.get('contact_name') or '',row.get('phone') or '')
        override = overrides.get(row['id'],{})
        explicit = source=='kommo' and override.get('contact_selected')
        legacy_known = row['id'] in legacy
        if explicit or legacy_known:
            row.pop('contact_card_id',None)
            row.pop('related_contact',None)
            target = override.get('linked_contact_id') if explicit else legacy[row['id']]
            linked=contacts.get(target) or {}
            info=dict(zip(FIELDS,(linked.get('display_name',''),linked.get('phone',''))))
            if linked:
                row['contact_card_id']=linked['id']
                row['contact_card_phone']=linked['phone']
                row['related_contact']={'id':linked['id'],'name':linked['display_name'],'ordinary_read':True}
            if detail and explicit:
                row['has_local_customer_link']=bool(target)
            if detail and legacy_known:
                row['_retained_inherited_contact'] = target
        else:
            info = _row_values(row,inherited,override)
        row.update(info,contact_name=info['customer_name'],phone=info['customer_phone'])
        if detail and ready and row['id'] in retained:
            row['_retained_contact_override'] = override
        if detail:
            editable=ready and _can_edit(profile,row,binding)
            if editable and source=='kommo':
                editable=_kommo_write_scope(cur,profile,binding,row['id'])
            row.update(can_edit_customer=editable,customer_revision=_revision(row,scope,inherited,override))
            if source=='kommo':
                row['can_link_customer']=editable and TenantPolicy(profile).allows_action('customers','view')


def _input(value, *, phone=False):
    maximum = 49 if phone else 180
    if not isinstance(value,str) or len(value)>maximum or any(ord(c)<32 or ord(c)==127 for c in value):
        raise TaskFlowError('task_invalid_customer')
    value = value.strip()
    if phone and value and (not re.fullmatch(r'[+0-9(). -]+',value)
        or value.count('+')>1 or ('+' in value and not value.startswith('+'))
        or not 5<=sum(c.isdigit() for c in value)<=18):
        raise TaskFlowError('task_invalid_customer')
    return value


def initial_values(name, phone):
    return (_input(name), _input(phone, phone=True))


def insert_native(cur, tenant, task_id, values):
    if not any(values):
        return
    cur.execute("""INSERT INTO saas_crm_task_customer_overrides
        (tenant_id, source, task_ref, customer_name, customer_phone, edit_revision)
        VALUES (%s::uuid,'native',%s,%s,%s,%s)""",
        (tenant, task_id, values[0] or None, values[1] or None, uuid4()))


def _kommo_write_scope(cur, profile, binding, ident, *, lock=False):
    policy=TenantPolicy(profile)
    scope=policy.kommo_task_scope()
    if scope['kind']=='all':
        return True
    cur.execute('''SELECT kommo_lead_id,text,raw FROM saas_crm_tasks
      WHERE tenant_id=%s::uuid AND kommo_task_id=%s''',(profile['tenant_id'],int(ident)))
    task=cur.fetchone() or {}
    raw=task.get('raw') or {}
    if ((scope.get('marker') and scope['marker'] in str(task.get('text') or ''))
        or (scope.get('kommo_user_id') and str(raw.get('created_by') or '')==str(scope['kommo_user_id']))):
        return True
    lead=task.get('kommo_lead_id')
    if lead:
        cur.execute('''SELECT tenant_id,pipeline_id,status_id,raw FROM saas_crm_deals
          WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL''',(profile['tenant_id'],lead))
        deal=cur.fetchone()
        if deal and policy.can_access_kommo_deal(deal) and revisions(cur,profile['tenant_id'],'leads',[lead],
            binding=binding,expected_raw={str(lead):deal['raw']},lock_proof=lock):
            return True
    return False


def update(profile,data):
    if not isinstance(data,dict) or set(data)!={'source','task_id','customer_name','customer_phone','expected_customer_revision'}:
        raise TaskFlowError('task_invalid_customer')
    source = data['source']
    if source not in ('native','kommo') or not isinstance(data['task_id'],str):
        raise TaskFlowError('task_invalid_customer')
    ident=(_uuid if source=='native' else _positive)(data['task_id'])
    revision=data['expected_customer_revision']
    if not isinstance(revision,str) or not re.fullmatch('[0-9a-f]{64}',revision):
        raise TaskFlowError('task_invalid_customer')
    requested=(_input(data['customer_name']), data['customer_phone'])
    if not isinstance(requested[1], str) or len(requested[1]) > 512:
        raise TaskFlowError('task_invalid_customer')

    def operation(cur,current,_all):
        tenant, actor=current['tenant_id'],current['telegram_id']
        binding=None
        if source=='native':
            cur.execute("""SELECT id FROM saas_crm_native_tasks
              WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL FOR UPDATE""",(tenant,ident))
            if not cur.fetchone():
                raise TaskFlowError('task_not_found',404)
        else:
            # Membership is already protected by _attempt's repeatable read.
            # Shared lock protects the existing binding; repeatable read prevents
            # a changed concurrent selection from relabelling the saved row.
            from tenant_crm_relation_identity import lock_read_binding
            binding=lock_read_binding(cur,tenant)
            if not binding:
                raise TaskFlowError('task_not_found',404)
            require_proof(cur,binding,'tasks',ident,None,allow_latest=True)
            if not _kommo_write_scope(cur,current,binding,ident,lock=True):
                raise TaskFlowError('task_forbidden',403)
        rows=_rows(cur,current,source,task_id=ident)
        if not rows or rows[0].get('can_edit_customer') is not True:
            raise TaskFlowError('task_forbidden',403)
        row=rows[0]
        if row['customer_revision']!=revision:
            raise TaskFlowError('task_customer_changed',409)
        values=(requested[0], row['customer_phone'] if requested[1]==row['customer_phone'] else _input(requested[1],phone=True))
        scope=_identity(binding)
        previous=_read_overrides(cur,tenant,source,[ident],scope).get(ident,{})
        # Unchanged inherited data stays inherited and is never copied into an
        # override. Only the user's changed fields become task-local.
        saved=[previous.get(key) if new==row[key] else new or None
               for key,new in zip(FIELDS,values)]
        if saved==[previous.get(key) for key in FIELDS]:
            return {key:row[key] for key in (*FIELDS,'customer_revision','can_edit_customer')}
        stamp=uuid4()
        cur.execute("""INSERT INTO saas_crm_task_customer_overrides
          (tenant_id,source,task_ref,account_id,connection_generation,customer_name,customer_phone,edit_revision)
          VALUES (%s::uuid,%s,%s,%s,%s,%s,%s,%s)
          ON CONFLICT (tenant_id,source,task_ref,account_id,connection_generation)
            DO UPDATE SET customer_name=EXCLUDED.customer_name,customer_phone=EXCLUDED.customer_phone,
            edit_revision=EXCLUDED.edit_revision,updated_at=now()""",(tenant,source,ident,*scope,*saved,stamp))
        cur.execute("""INSERT INTO saas_tenant_audit_events
          (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
          VALUES (%s,%s::uuid,%s,'task_customer_updated',%s,%s,%s::jsonb)""",
          (uuid4(),tenant,actor,source+'_task',ident,json.dumps({'updated_fields':[key for key,value in zip(FIELDS,saved) if value!=previous.get(key)]})))
        fresh=_rows(cur,current,source,task_id=ident)[0]
        return {key:fresh[key] for key in (*FIELDS,'customer_revision','can_edit_customer')}
    return _attempt(profile,operation)


def _kommo_link_task(cur, current, ident):
    from tenant_crm_relation_identity import lock_read_binding
    binding=lock_read_binding(cur,current['tenant_id'])
    if not binding:
        raise TaskFlowError('task_not_found',404)
    require_proof(cur,binding,'tasks',ident,None,allow_latest=True)
    if not _kommo_write_scope(cur,current,binding,ident,lock=True):
        raise TaskFlowError('task_forbidden',403)
    rows=_rows(cur,current,'kommo',task_id=ident)
    if not rows or rows[0].get('can_link_customer') is not True:
        raise TaskFlowError('task_forbidden',403)
    return binding,rows[0]


def link_contact(profile,data):
    if (not isinstance(data,dict)
        or set(data)!={'action','source','task_id','contact_id','expected_customer_revision'}
        or data['action']!='set_contact' or data['source']!='kommo'
        or not isinstance(data['task_id'],str)):
        raise TaskFlowError('task_invalid_customer')
    ident=_positive(data['task_id'])
    contact=_uuid(data['contact_id']) if data['contact_id'] is not None else None
    revision=data['expected_customer_revision']
    if not isinstance(revision,str) or not re.fullmatch('[0-9a-f]{64}',revision):
        raise TaskFlowError('task_invalid_customer')

    def operation(cur,current,_all):
        tenant,actor=current['tenant_id'],current['telegram_id']
        binding,row=_kommo_link_task(cur,current,ident)
        if row['customer_revision']!=revision:
            raise TaskFlowError('task_customer_changed',409)
        bound=_identity(binding)
        if contact and contact not in _local_contacts(cur,current,[contact]):
            raise TaskFlowError('task_contact_unavailable',404)
        previous=_read_overrides(cur,tenant,'kommo',[ident],bound).get(ident,{})
        if not previous.get('contact_selected') or previous.get('linked_contact_id')!=contact:
            cur.execute("""INSERT INTO saas_crm_task_customer_overrides
              (tenant_id,source,task_ref,account_id,connection_generation,contact_selected,linked_contact_id,edit_revision)
              VALUES (%s::uuid,'kommo',%s,%s,%s,TRUE,%s::uuid,%s)
              ON CONFLICT (tenant_id,source,task_ref,account_id,connection_generation)
                DO UPDATE SET contact_selected=TRUE,linked_contact_id=EXCLUDED.linked_contact_id,
                customer_name=NULL,customer_phone=NULL,edit_revision=EXCLUDED.edit_revision,updated_at=now()""",
                (tenant,ident,*bound,contact,uuid4()))
            cur.execute("""INSERT INTO saas_tenant_audit_events
              (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
              VALUES (%s,%s::uuid,%s,'task_contact_changed','kommo_task',%s,%s::jsonb)""",
              (uuid4(),tenant,actor,ident,json.dumps({'previous_contact_id':previous.get('linked_contact_id'),'contact_id':contact})))
        fresh=_rows(cur,current,'kommo',task_id=ident)[0]
        return {'id':ident,'contact_id':contact,'customer_revision':fresh['customer_revision'],
                'related_contact':fresh.get('related_contact'),'can_link_customer':fresh['can_link_customer'],
                'customer_name':fresh['customer_name'],'customer_phone':fresh['customer_phone']}
    return _attempt(profile,operation)


def _retained_revision(value):
    if not isinstance(value,str) or not re.fullmatch("[a-f0-9]{64}",value):
        raise TaskFlowError("task_invalid_customer")
    return value


def set_retained_contact(profile, data):
    if not isinstance(data,dict) or set(data)!={'action','source','task_id','contact_id','expected_customer_revision'}:
        raise TaskFlowError("task_invalid_customer")
    if data["action"]!="set_retained_contact" or data["source"]!="kommo" or not isinstance(data["task_id"],str):
        raise TaskFlowError("task_invalid_customer")
    from tenant_kommo_task_unlink import retained_task_authority, save_retained_contact
    from tenant_kommo_local_state import audit
    ident, contact = _positive(data["task_id"]), _uuid(data["contact_id"])
    expected = _retained_revision(data["expected_customer_revision"])

    def operation(cur,current,_all):
        binding,row = retained_task_authority(cur,current,ident,write=True,relation="contact")
        if row.get("offline_customer_revision") != expected:
            raise TaskFlowError("task_customer_changed",409)
        if contact not in _local_contacts(cur,current,[contact],lock=True):
            raise TaskFlowError("task_contact_unavailable",404)
        if (row.get("related_contact") or {}).get("id") != contact:
            save_retained_contact(cur,current,ident,binding,contact)
            audit(cur,binding,int(current["telegram_id"]),"kommo_task_offline_set_contact",
                  "kommo_task",int(ident),{"connection_generation":binding.connection_generation})
        fresh = _rows(cur,current,"kommo",task_id=ident)[0]
        if fresh.get("related_contact",{}).get("id") != contact:
            raise TaskFlowError("task_contact_unavailable",404)
        return fresh

    return _attempt(profile,operation,lock_binding=True)


def search_contacts(profile, ident, value, retained_revision=None):
    from tenant_crm_native_tasks import NativeTaskAccessError, _task_customer_search
    from tenant_crm_native_access import scoped_sql
    ident=_positive(ident)
    try:
        matches,params=_task_customer_search(value)
    except NativeTaskAccessError:
        raise TaskFlowError('task_invalid_customer') from None
    def operation(cur,current,_all):
        if retained_revision is None:
            _kommo_link_task(cur,current,ident)
        else:
            from tenant_kommo_task_unlink import retained_task_authority
            _,row = retained_task_authority(cur,current,ident,relation="contact")
            if row.get("offline_customer_revision") != _retained_revision(retained_revision):
                raise TaskFlowError("task_customer_changed",409)
        where,scope=scoped_sql(current,'customers','view','c')
        cur.execute(f'''SELECT c.id::text,c.display_name,COALESCE(c.phone,'') AS phone
            FROM saas_crm_native_contacts c WHERE c.tenant_id=%s::uuid
            AND c.archived_at IS NULL AND ({where}) AND ({matches})
            ORDER BY c.display_name,c.id LIMIT 8''',[current['tenant_id'],*scope,*params])
        return cur.fetchall()
    return _attempt(profile,operation,lock_binding=retained_revision is not None)


def handler(*, member, origin, logger):
    def response(data,status=200):
        return web.json_response(data,status=status,headers={'Cache-Control':'no-store'})
    @with_capacity_response
    async def handle(request):
        try:
            profile=await session_io.run(member,request)
            if not profile:
                raise TaskFlowError('task_forbidden',403)
            args=query(request,profile,required=True)
            expected={'expected_tenant_id','expected_user_id'}
            if request.method=='GET':
                terms=request.query.getall('customer_search',[])
                revisions=request.query.getall('retained_revision',[])
                optional={'retained_revision'} if revisions else set()
                if (set(request.query)!=expected|{'task_id','source','customer_search'}|optional
                    or set(args)!=expected|{'task_id','source'} or args['source']!='kommo'
                    or len(terms)!=1 or len(revisions)>1):
                    raise TaskFlowError('task_invalid_query')
                found=await record_read_io.run(search_contacts,profile,args['task_id'],terms[0],next(iter(revisions),None))
                return response({'success':True,'customers':found})
            if (request.method!='PUT' or request.content_type!='application/json'
                    or request.headers.get('Origin','').rstrip('/')!=origin.rstrip('/')):
                raise TaskFlowError('task_forbidden',403)
            if set(args)!=expected:
                raise TaskFlowError('task_invalid_customer')
            try:
                data=await request.json()
            except (ValueError,TypeError):
                raise TaskFlowError('task_invalid_customer') from None
            action=data.get('action') if isinstance(data,dict) else None
            operation=(set_retained_contact if action=='set_retained_contact' else
                       link_contact if action=='set_contact' else update)
            result=await record_read_io.run(operation,profile,data)
            return response({'success':True,'task':result})
        except TaskFlowError as exc:
            return response({'success':False,'error':exc.code},exc.status)
        except CapacityUnavailable:
            raise
        except Exception:
            logger.exception('Task customer operation unavailable')
            return response({'success':False,'error':'task_unavailable'},503)
    return handle

