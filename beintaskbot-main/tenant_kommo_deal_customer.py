"""Deal-local customer display fields. Never send this edit to Kommo."""
import asyncio
import hashlib
import logging
import json
import re
from dataclasses import asdict
from uuid import UUID, uuid4

from aiohttp import web
from psycopg.errors import DeadlockDetected, LockNotAvailable, SerializationFailure
from tenant_crm_relation_identity import lock_read_binding
from tenant_kommo_deal_details import snapshot_fields
from tenant_kommo_local_state import audit, enabled, write
from tenant_member_access import page_capabilities
from tenant_policy import TenantPolicy, positive_id
from tenant_task_flow import TaskFlowError, _attempt, _positive, query
from worker_crm_capacity import CapacityUnavailable, record_read_io, session_io, with_capacity_response


def can_edit(profile, original, effective):
    policy = TenantPolicy(profile)
    if (not policy.kommo_access() or not page_capabilities(profile).get('deals')
            or not policy.can_read_kommo_chat(original) or not policy.can_read_kommo_chat(effective)
            or policy.action_scope('deals','view') not in (None,'all')
            or not policy.allows_action('deals','update') or policy.action_scope('deals','update') not in (None,'all')):
        return False
    if profile.get('role') == 'owner':
        return True
    def in_scope(row):
        return any(positive_id(row.get('pipeline_id'))==entry['pipeline_id'] and
            (not entry['status_ids'] or positive_id(row.get('status_id')) in entry['status_ids'])
            for entry in policy.kommo_pipeline_scope())
    # Reading an own-created lead is not permission to edit.
    return in_scope(original) and in_scope(effective)


def can_edit_offline(profile, original, effective):
    return TenantPolicy(profile).allows_action('deals','view') and can_edit(profile,original,effective)


def _inherited(row):
    snapshot=snapshot_fields(row)
    return (snapshot.get('contact_name') or '', snapshot.get('contact_phone') or '')


def _parts(binding, ident, raw_proof, row, overlay):
    local=(overlay or {}).get('customer') or {}
    old_name,old_phone=_inherited(row)
    value=dict(contact_name=local['name'] if local.get('name') is not None else old_name,
               contact_phone=local['phone'] if local.get('phone') is not None else old_phone)
    revision=[asdict(binding),str(ident),raw_proof,str(local.get('revision') or ''),old_name,old_phone]
    if (overlay or {}).get('revision'):
        revision.append(overlay['revision'])
    value['customer_revision']=hashlib.sha256(json.dumps(revision,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    value['customer_local_fields']=[field for field in ('name','phone') if local.get(field) is not None]
    return value,local


def _editor_fields(row, overlay):
    saved=(overlay or {}).get('deal_fields') or {}
    return dict(title=saved.get('title',row.get('name') or (row.get('raw') or {}).get('name') or ''),
                description=saved.get('description',''), budget=saved.get('budget',str(row.get('price') or (row.get('raw') or {}).get('price') or 0)), contact_id=saved.get('contact_id'),
                company_id=saved.get('company_id'), responsible_id=saved.get('responsible_id'),
                pipeline_id=str(row.get('pipeline_id') or ''), stage_id=str(row.get('status_id') or ''))


def _edit_details(cur, profile, original, effective, overlay, patch):
    from tenant_crm_native_access import locked_resource
    from tenant_kommo_deal_move import stage_choices, positive
    from tenant_kommo_local_deal import stage_value
    tenant=profile['tenant_id']
    old=_editor_fields(effective,overlay)
    next_overlay=dict(overlay or {})
    details=dict(next_overlay.get('deal_fields') or {})
    changed=[]
    for key, limit in [('title',240),('description',12000)]:
        value=patch[key]
        if not isinstance(value,str) or len(value)>limit or any((ord(c)<32 and ord(c) not in (9,10,13)) or ord(c)==127 for c in value):
            raise TaskFlowError('deal_invalid_fields')
        value=value.strip()
        if key=='title' and not value:
            raise TaskFlowError('deal_invalid_fields')
        if value!=old[key]:
            details[key]=value
            changed.append(key)
    if 'budget' in patch:
        from tenant_crm_native_deals import normalize_budget
        try:
            budget = normalize_budget(patch['budget'])
        except ValueError:
            raise TaskFlowError('deal_invalid_fields') from None
        if budget != str(old['budget']):
            details['budget'] = budget
            changed.append('budget')
    for key,module,table in [('contact_id','customers','saas_crm_native_contacts'),('company_id','companies','saas_crm_native_companies')]:
        value=patch[key]
        if value is not None:
            try:
                value=str(UUID(value))
            except (ValueError,TypeError,AttributeError):
                raise TaskFlowError('deal_invalid_fields') from None
        if value==old[key]:
            continue
        if value and not locked_resource(cur,profile,module,'view',table,tenant,value):
            raise TaskFlowError('deal_related_record_unavailable',404)
        details[key]=value
        changed.append(key)
    actor=patch['responsible_id']
    if actor is not None:
        try:
            actor=positive(actor)
        except ValueError:
            raise TaskFlowError('deal_invalid_fields') from None
    actor=str(actor) if actor else None
    if actor!=old['responsible_id']:
        if actor:
            cur.execute("""SELECT 1 FROM saas_tenant_members WHERE tenant_id=%s::uuid
                        AND telegram_id=%s AND active=TRUE FOR SHARE""",(tenant,actor))
            if not cur.fetchone():
                raise TaskFlowError('deal_related_record_unavailable',404)
        details['responsible_id']=actor
        changed.append('responsible_id')
    try:
        pipeline,stage=positive(patch['pipeline_id']),positive(patch['stage_id'])
    except ValueError:
        raise TaskFlowError('deal_invalid_fields') from None
    current={'pipeline_id':effective['pipeline_id'],'stage_id':effective['status_id']}
    target={'pipeline_id':pipeline,'stage_id':stage}
    if current!=target:
        source={'pipeline_id':original['pipeline_id'],'stage_id':original['status_id']}
        readable=stage_choices(profile,target=False)
        if (source not in readable or current not in readable or target not in stage_choices(profile)
                or (pipeline!=current['pipeline_id'] and stage==142)):
            raise TaskFlowError('kommo_stage_forbidden',403)
        next_overlay.update(stage_value(profile,pipeline,stage))
        changed.extend(['pipeline_id','stage_id'])
    if details:
        next_overlay['deal_fields']=details
    return next_overlay,changed


def display(binding, ident, raw_proof, profile, original, effective, overlay):
    if not raw_proof or not TenantPolicy(profile).can_read_kommo_chat(effective):
        return effective
    fields,_ = _parts(binding,ident,raw_proof,original,overlay)
    effective={**effective,**fields,'can_edit_customer':can_edit(profile,original,effective)}
    saved_budget=((overlay or {}).get('deal_fields') or {}).get('budget')
    if saved_budget is not None:
        effective['budget']=saved_budget
    if effective['can_edit_customer']:
        effective['form_details']=_editor_fields(effective,overlay)
    elif TenantPolicy(profile).allows_action('customers','view'):
        effective['linked_contact_id']=((overlay or {}).get('deal_fields') or {}).get('contact_id')
    if 'phone' in fields['customer_local_fields']:
        effective['phone']=fields['contact_phone']
    return effective


def _text(value,limit):
    if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 or ord(c)==127 for c in value):
        raise TaskFlowError('deal_invalid_customer')
    return value.strip()


def _phone(value):
    value=_text(value,49)
    if value and (not re.fullmatch(r'[+0-9(). -]+',value)
        or value.count('+')>1 or ('+' in value and not value.startswith('+'))
        or not 5<=sum(c.isdigit() for c in value)<=18):
        raise TaskFlowError('deal_invalid_customer')
    return value


def update(profile,data):
    baseline={'lead_id','contact_name','contact_phone','expected_customer_revision'}
    keys={'title','description','pipeline_id','stage_id','contact_id','company_id','responsible_id'}
    if not isinstance(data,dict) or set(data) not in (baseline,baseline|{'fields'},baseline|{'relation'}):
        raise TaskFlowError('deal_invalid_customer')
    patch=data.get('fields')
    relation=data.get('relation')
    if 'relation' in data and (not isinstance(relation,dict) or set(relation)!={'field','id'} or relation['field']!='contact_id'):
        raise TaskFlowError('deal_invalid_fields')
    if 'fields' in data and (not isinstance(patch,dict) or set(patch) not in (keys, keys|{'budget'})):
        raise TaskFlowError('deal_invalid_fields')
    if not isinstance(data['lead_id'],str):
        raise TaskFlowError('deal_invalid_customer')
    ident=_positive(data['lead_id'])
    expected=data['expected_customer_revision']
    if not isinstance(expected,str) or not re.fullmatch('[0-9a-f]{64}',expected):
        raise TaskFlowError('deal_invalid_customer')
    raw_name,raw_phone=data['contact_name'],data['contact_phone']
    if any(not isinstance(value,str) or len(value)>512 for value in (raw_name,raw_phone)):
        raise TaskFlowError('deal_invalid_customer')

    def save(cur,current,_all):
        from tenant_kommo_local_deal import locked_snapshot, project
        tenant,actor=current['tenant_id'],current['telegram_id']
        if not enabled(tenant):
            raise TaskFlowError('kommo_deal_unavailable',404)
        binding=lock_read_binding(cur,tenant)
        if not binding:
            raise TaskFlowError('kommo_deal_unavailable',404)
        original,proof,overlay=locked_snapshot(cur,binding,ident)
        effective=project(original,overlay,proof)
        if not can_edit(current,original,effective):
            raise TaskFlowError('kommo_deal_unavailable',404)
        fields,local=_parts(binding,ident,proof,original,overlay)
        if fields['customer_revision']!=expected:
            raise TaskFlowError('deal_customer_changed',409)
        values=dict(name=raw_name if raw_name==fields['contact_name'] else _text(raw_name,180),
                    phone=raw_phone if raw_phone==fields['contact_phone'] else _phone(raw_phone))
        previous={key:local.get(key) for key in values}
        next_values={key:previous[key] if values[key]==fields['contact_'+key] else values[key] or None for key in values}
        if relation is not None:
            from tenant_crm_native_access import locked_resource
            field=relation['field']
            target=relation['id']
            if target is not None:
                try:
                    target=str(UUID(target))
                except (ValueError,TypeError,AttributeError):
                    raise TaskFlowError('deal_invalid_fields') from None
                module,table=('customers','saas_crm_native_contacts') if field=='contact_id' else ('companies','saas_crm_native_companies')
                if not locked_resource(cur,current,module,'view',table,tenant,target):
                    raise TaskFlowError('deal_related_record_unavailable',404)
            next_overlay=dict(overlay or {})
            local_fields=dict(next_overlay.get('deal_fields') or {})
            changed=[field] if local_fields.get(field)!=target else []
            if changed:
                local_fields[field]=target
                next_overlay['deal_fields']=local_fields
        else:
            next_overlay,changed=(_edit_details(cur,current,original,effective,overlay,patch)
                                  if patch is not None else (dict(overlay or {}),[]))
        changed.extend(key for key in values if next_values[key]!=previous[key])
        event_id=None
        if changed:
            next_overlay['customer']={**next_values,'revision':str(uuid4())}
            write(cur,binding,'leads',ident,next_overlay)
            audit_payload={'updated_fields':changed,'account_id':binding.account_id,
                           'connection_generation':binding.connection_generation}
            if {'stage_id','pipeline_id'}.intersection(changed):
                updated=project(original,next_overlay,proof)
                for label, item in (('from',effective),('to',updated)):
                    audit_payload[label]={'pipeline_id':item['pipeline_id'],'stage_id':item['status_id'],'name':item.get('stage_name') or ''}
            event_id=audit(cur,binding,actor,'kommo_deal_customer_local','kommo_lead',ident,audit_payload)
            fields,_=_parts(binding,ident,proof,original,next_overlay)
        result={**fields,'can_edit_customer':True}
        if event_id and {'stage_id','pipeline_id'}.intersection(changed):
            from tenant_sales_deal_events import feed_events
            result['feed_events']=feed_events(cur,tenant,'kommo_lead',ident,binding,event_id=event_id,stage_catalog=TenantPolicy(current).deal_board())
        if patch is not None or relation is not None:
            result['form_details']=_editor_fields(project(original,next_overlay,proof),next_overlay)
        return result
    return _attempt(profile,save)


def _retained_contact_account(cur, binding):
    # Normal disconnect clears credentials and account labels. Use a retained
    # label if available, otherwise require unanimous cached Kommo provenance.
    # Never choose an account from a lead ID or from the browser.
    cur.execute("""SELECT DISTINCT account_domain AS account FROM saas_tenant_integrations
      WHERE tenant_id=%s::uuid AND provider IN ('kommo','kommo_manual') AND account_domain<>''""",
      (binding.tenant_id,))
    hints = {row['account'] for row in cur.fetchall()}
    if hints:
        return hints == {binding.account_id}
    cur.execute("""SELECT EXISTS(SELECT 1 FROM saas_crm_board_provenance p
      JOIN saas_crm_deals d ON d.tenant_id=p.tenant_id AND d.kommo_lead_id=p.external_id
      WHERE p.tenant_id=%s::uuid AND p.resource='leads' AND p.account_id<>%s) AS ambiguous""",
      (binding.tenant_id,binding.account_id))
    return cur.fetchone()['ambiguous'] is False


def offline_people(cur, profile, row, binding, proof, overlay):
    """Verified retained deals may link a CRM client without changing placement."""
    from tenant_kommo_native_placement import native_placement
    policy = TenantPolicy(profile)
    from tenant_kommo_local_deal import project
    if not proof or not can_edit_offline(profile, row, project(row,overlay,proof)):
        return None
    fields = (overlay or {}).get('deal_fields') or {}
    contact = None
    assignable = bool(native_placement(overlay))
    linkable = policy.allows_action('customers', 'view') and _retained_contact_account(cur,binding)
    if fields.get('contact_id') and linkable:
        from tenant_crm_native_access import scoped_sql
        predicate, params = scoped_sql(profile, 'customers', 'view', 'c')
        cur.execute(f"""SELECT c.id::text,c.display_name,c.phone FROM saas_crm_native_contacts c
          WHERE c.tenant_id=%s::uuid AND c.id::text=%s AND c.archived_at IS NULL AND ({predicate})""",
                    [binding.tenant_id, str(fields['contact_id']), *params])
        contact = cur.fetchone()
        linkable = contact is not None
    if not assignable and not linkable:
        return None
    from tenant_kommo_board_provenance import digest
    return {'revision': digest(['offline_people', asdict(binding), str(row['kommo_lead_id']), proof,
                                fields.get('people_revision'), fields.get('contact_id'), fields.get('responsible_id'),
                                assignable, linkable]),
            'contact': contact, 'can_link_contact': linkable, 'can_assign_responsible': assignable,
            'responsible_id': fields.get('responsible_id') if assignable else None}


def update_offline_people(profile, data):
    from tenant_crm_native_access import CRMAccessError, current_access, locked_resource
    from tenant_crm_relation_contract import ProviderBinding
    from tenant_crm_relation_identity import current_binding, kommo_connected
    from tenant_kommo_board_provenance import revisions
    from tenant_kommo_local_state import read
    from tenant_kommo_native_placement import ready
    from tenant_platform_core import _connect

    if (set(data) != {'lead_id','expected_people_revision','offline_person'}
            or not isinstance(data['lead_id'], str)
            or not isinstance(data['expected_people_revision'], str)
            or not re.fullmatch(r'[a-f0-9]{64}', data['expected_people_revision'])
            or not isinstance(data['offline_person'], dict)
            or set(data['offline_person']) != {'field','id'}):
        raise TaskFlowError('deal_invalid_fields')
    ident = _positive(data['lead_id'])
    field, value = data['offline_person']['field'], data['offline_person']['id']
    if field not in ('contact_id','responsible_id'):
        raise TaskFlowError('deal_invalid_fields')
    if value is not None:
        try:
            if not isinstance(value, str):
                raise ValueError
            value = str(UUID(value)) if field == 'contact_id' else str(_positive(value))
        except (ValueError, TypeError):
            raise TaskFlowError('deal_invalid_fields') from None
    tenant, actor = str(profile['tenant_id']), int(profile['telegram_id'])
    if not enabled(tenant):
        raise TaskFlowError('kommo_deal_unavailable', 404)
    try:
        with _connect() as conn, conn.cursor() as cur:
            current_binding(cur, tenant)
            if kommo_connected(cur, tenant) or not ready(cur):
                raise TaskFlowError('kommo_deal_unavailable', 409)
            current = current_access(cur, tenant, actor, 'deals', 'update')
            if current.get('role') != profile.get('role'):
                raise TaskFlowError('kommo_deal_unavailable',404)
            cur.execute("""SELECT tenant_id,kommo_lead_id,pipeline_id,status_id,raw FROM saas_crm_deals
                WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL FOR UPDATE""", (tenant, ident))
            row = cur.fetchone()
            if not row or not isinstance(row['raw'],dict) or row['raw'].get('source')=='connect':
                raise TaskFlowError('kommo_deal_unavailable',404)
            cur.execute("""SELECT account_id,connection_generation FROM saas_crm_board_provenance
                WHERE tenant_id=%s::uuid AND resource='leads' AND external_id=%s FOR SHARE""",(tenant,ident))
            evidence = cur.fetchone()
            if not evidence:
                raise TaskFlowError('kommo_deal_unavailable',404)
            binding = ProviderBinding(tenant,'kommo',evidence['account_id'],evidence['connection_generation'])
            proof = revisions(cur, tenant, 'leads', [ident], binding, expected_raw={str(ident):row['raw']}).get(str(ident))
            overlay = read(cur,binding,'leads',ident) or {}
            visible = offline_people(cur,current,row,binding,proof,overlay)
            if not visible or not visible['can_link_contact' if field=='contact_id' else 'can_assign_responsible']:
                raise TaskFlowError('kommo_deal_unavailable',404)
            if visible['revision'] != data['expected_people_revision']:
                raise TaskFlowError('deal_customer_changed',409)
            if value is not None:
                if field=='contact_id':
                    if not locked_resource(cur,current,'customers','view','saas_crm_native_contacts',tenant,value):
                        raise TaskFlowError('deal_related_record_unavailable',404)
                else:
                    cur.execute("""SELECT 1 FROM saas_tenant_members WHERE tenant_id=%s::uuid
                        AND telegram_id=%s AND active=TRUE FOR SHARE""",(tenant,int(value)))
                    if not cur.fetchone():
                        raise TaskFlowError('deal_related_record_unavailable',404)
            fields = dict(overlay.get('deal_fields') or {})
            if fields.get(field) != value:
                fields.update({field:value,'people_revision':str(uuid4())})
                overlay = {**overlay,'deal_fields':fields}
                write(cur,binding,'leads',ident,overlay)
                audit(cur,binding,actor,'kommo_deal_customer_local','kommo_lead',ident,
                      {'updated_fields':[field],'account_id':binding.account_id,
                       'connection_generation':binding.connection_generation})
            result = offline_people(cur,current,row,binding,proof,overlay)
            conn.commit()
            return result
    except CRMAccessError as exc:
        raise TaskFlowError(exc.code,exc.status) from None


class _OfflineAssignmentAborted(Exception):
    """A database transaction rolled back before the assignment was confirmed."""


def _assign_offline_once(profile, data):
    try:
        return update_offline_people(profile, data)
    except (LockNotAvailable, DeadlockDetected, SerializationFailure) as exc:
        # Catch outside the transaction context. The CRM pool otherwise maps
        # these errors to the same response as capacity/transport failures.
        raise _OfflineAssignmentAborted(exc.sqlstate) from exc


async def _run_offline_assignment(profile, data):
    for attempt in range(2):
        try:
            # Keep the original revision and repeat all access, binding,
            # and assignee checks. Never retry unknown commit or pool timeout.
            return await record_read_io.run(_assign_offline_once, profile, data)
        except _OfflineAssignmentAborted as exc:
            logging.getLogger(__name__).info(
                'retained_deal_assignment_transaction_aborted sqlstate=%s retry=%s',
                exc.args[0], attempt == 0)
            if attempt:
                raise CapacityUnavailable() from exc
            await asyncio.sleep(.20)


def handler(*, member, origin, logger):
    def response(data,status=200):
        return web.json_response(data,status=status,headers={'Cache-Control':'no-store'})
    @with_capacity_response
    async def handle(request):
        try:
            profile=await session_io.run(member,request)
            if (not profile or request.method!='PUT' or request.content_type!='application/json'
                    or request.headers.get('Origin','').rstrip('/')!=origin.rstrip('/')):
                raise TaskFlowError('kommo_deal_unavailable',403)
            if set(query(request,profile,required=True))!={'expected_tenant_id','expected_user_id'}:
                raise TaskFlowError('deal_invalid_customer')
            try:
                data=await request.json()
            except (ValueError,TypeError):
                raise TaskFlowError('deal_invalid_customer') from None
            if isinstance(data,dict) and "offline_person" in data:
                person=data['offline_person']
                if isinstance(person,dict) and person.get('field')=='responsible_id':
                    people=await _run_offline_assignment(profile,data)
                else:
                    people=await record_read_io.run(update_offline_people,profile,data)
                return response({"success":True,"offline_people":people})
            result=await record_read_io.run(update,profile,data)
            return response({'success':True,'customer':result})
        except TaskFlowError as exc:
            return response({'success':False,'error':exc.code},exc.status)
        except CapacityUnavailable:
            raise
        except Exception:
            logger.exception('Kommo deal customer edit unavailable')
            return response({'success':False,'error':'deal_customer_unavailable'},503)
    return handle

