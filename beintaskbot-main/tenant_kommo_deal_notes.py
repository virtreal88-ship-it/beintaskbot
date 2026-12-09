"""Bounded read-only plain-text notes for a currently authorized Kommo lead."""
import asyncio
import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4
from aiohttp import web
from tenant_task_flow import TaskFlowError, _positive, _profiles, query
from tenant_platform_core import _connect
from tenant_policy import TenantPolicy
from tenant_crm_relation_identity import current_binding
from tenant_kommo_board_provenance import require as require_source


def sanitize_notes(payload, lead_id, *, include_events=False):
    rows = (payload.get('_embedded') or {}).get('notes') or []
    if not isinstance(rows, list):
        raise TaskFlowError('kommo_notes_unavailable', 503)
    result, calls = [], []
    for row in rows[:250]:
        if not isinstance(row, dict) or str(row.get('entity_id')) != str(lead_id):
            raise TaskFlowError('kommo_notes_identity_mismatch', 409)
        if include_events and row.get('note_type') in ('call_in', 'call_out'):
            calls.append({'id': str(row.get('id') or ''), 'type': row['note_type'],
                          'created_at': row.get('created_at')})
        if row.get('note_type') != 'common':
            continue  # calls, files and service events are not editable text notes
        params = row.get('params') or {}
        if not isinstance(params, dict) or not isinstance(params.get('text'), str):
            continue
        result.append({'id': str(row['id']), 'text': params['text'][:10000],
                       'created_at': row.get('created_at'), 'updated_at': row.get('updated_at')})
    response = {'notes': result, 'has_more': bool((payload.get('_links') or {}).get('next')) or len(rows)>250}
    if include_events:
        response['calls'] = calls
    return response


def sanitize_stage_events(payload, lead_id):
    rows = (payload.get('_embedded') or {}).get('events') or []
    if not isinstance(rows, list):
        raise TaskFlowError('kommo_deal_activity_unavailable', 503)
    result = []
    for row in rows[:100]:
        if (not isinstance(row, dict) or row.get('entity_type') != 'lead'
                or str(row.get('entity_id')) != lead_id or row.get('type') != 'lead_status_changed'):
            raise TaskFlowError('kommo_deal_activity_identity_mismatch', 409)
        changes = row.get('value_after') or []
        change = changes[0].get('lead_status') if isinstance(changes, list) and changes and isinstance(changes[0], dict) else None
        if isinstance(change, dict):
            result.append({'id': str(row.get('id') or ''), 'created_at': row.get('created_at'),
                           'stage_id': str(change.get('id') or ''), 'pipeline_id': str(change.get('pipeline_id') or '')})
    return result, bool((payload.get('_links') or {}).get('next'))


def read_sync(profile, lead_id, request, *, include_events=False):
    tenant, actor = str(profile['tenant_id']), int(profile['telegram_id'])
    with _connect() as conn:
        with conn.cursor() as cur:
            binding = current_binding(cur, tenant)
            if not binding:
                raise TaskFlowError('board_connection_unavailable', 409)
            current, _ = _profiles(cur, tenant, actor)
            from tenant_member_access import page_capabilities
            if not page_capabilities(current).get('deals', False):
                raise TaskFlowError('task_forbidden', 403)
            policy = TenantPolicy(current)
            cur.execute('SELECT * FROM saas_crm_deals WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL', (tenant, int(lead_id)))
            cached = cur.fetchone()
            if not policy.can_read_kommo_chat(cached):
                raise TaskFlowError('task_forbidden', 403)
            require_source(cur, binding, 'leads', lead_id, None, allow_latest=True)
            remote = request(binding, 'GET', 'leads/' + lead_id)
            if (str(remote.get('id')) != lead_id or remote.get('is_deleted') or not
                    policy.can_read_kommo_chat({**remote, 'tenant_id': tenant, 'raw': remote})):
                raise TaskFlowError('task_forbidden', 403)
            result = sanitize_notes(request(binding, 'GET', 'leads/' + lead_id + '/notes'), lead_id,
                                    include_events=include_events)
            if include_events:
                try:
                    payload = request(binding, 'GET', 'events', params={
                        'filter[entity]': 'lead', 'filter[entity_id]': lead_id,
                        'filter[type]': 'lead_status_changed', 'limit': 100})
                    result['stages'], result['stages_has_more'] = sanitize_stage_events(payload, lead_id)
                except Exception:
                    result['stages_unavailable'] = True
            from tenant_kommo_note_create import can_create
            result['can_create'] = can_create(current, cached) and can_create(current, {**remote, 'tenant_id': tenant, 'raw': remote})
            from tenant_kommo_deal_customer import can_edit
            from tenant_kommo_local_deal import project
            from tenant_kommo_local_state import read
            state=read(cur,binding,'leads',int(lead_id)) or {}
            editable=can_edit(current,cached,project(cached,state,None))
            overrides=state.get('crm_note_overrides') or {}
            resolved=[]
            for note in result['notes']:
                original=_note_revision(note)
                saved=overrides.get(note['id'])
                if saved and saved.get('source_revision')==original:
                    if saved.get('deleted'):
                        continue
                    note={**note,'text':saved['text'],'revision':saved['revision']}
                else:
                    note['revision']=original
                resolved.append(dict(note,editable=editable))
            result['notes']=resolved
            return result


def _note_revision(note):
    return hashlib.sha256(json.dumps([note['id'],note.get('updated_at'),note['text']],ensure_ascii=False).encode()).hexdigest()


def local_notes(profile, ident, command, provider, *, offline=False):
    from tenant_deal_feed_tasks import kommo_target
    from tenant_kommo_deal_customer import can_edit
    from tenant_kommo_local_deal import locked_snapshot
    from tenant_kommo_local_state import audit, read, write
    from tenant_task_flow import _uuid
    tenant,actor=str(profile['tenant_id']),int(profile['telegram_id'])
    with _connect() as conn,conn.cursor() as cur:
        binding=current_binding(cur,tenant,lock=bool(command))
        current,_=_profiles(cur,tenant,actor)
        if offline:
            from tenant_kommo_offline_deal_feed import offline_target, revision
            if binding:
                raise TaskFlowError('board_connection_changed',409)
            binding,effective,_=offline_target(cur,current,ident)
            offline_revision=revision(binding,ident)
        else:
            if not binding:
                raise TaskFlowError('board_connection_unavailable',409)
            binding,effective,_=kommo_target(cur,current,ident,binding=binding)
        base,_,_=locked_snapshot(cur,binding,int(ident))
        editable=can_edit(current,base,effective)
        state=read(cur,binding,'leads',int(ident)) or {}
        notes=dict(state.get('crm_notes') or {})
        def own_offline_note(row):
            return (isinstance(row,dict) and row.get('offline_created') is True
                    and row.get('actor')==str(actor) and not row.get('deleted'))

        def public_offline(row):
            return {key:row[key] for key in ('id','text','created_at','revision')} | {'editable':editable}
        if offline:
            if not command:
                # Never return imported/owner-only history from this endpoint.
                return {'notes':[public_offline(row) for row in notes.values()
                                 if own_offline_note(row)],
                        'can_create':editable, 'offline_revision':offline_revision}
            required={'add_note':{'action','request_id','text','offline_revision'},
                      'edit_note':{'action','id','revision','text','offline_revision'},
                      'delete_note':{'action','id','revision','offline_revision'}}
            if not isinstance(command.get('action'),str) or set(command)!=required.get(command['action']):
                raise TaskFlowError('board_invalid_request')
            if command['offline_revision']!=offline_revision:
                raise TaskFlowError('board_connection_changed',409)
            command={key:value for key,value in command.items() if key!='offline_revision'}
        if not command:
            from tenant_sales_deal_events import feed_events
            return {'notes':[{key:val for key,val in dict(row,editable=editable).items() if key not in {'actor','offline_created'}}
                             for row in notes.values() if not row.get('deleted')],'can_create':editable,
                    'events':feed_events(cur,tenant,'kommo_lead',ident,binding,stage_catalog=TenantPolicy(current).deal_board())}
        if not editable:
            raise TaskFlowError('task_forbidden',403)
        action=command.get('action')
        text=command.get('text')
        if action in ('add_note','edit_note') and (not isinstance(text,str) or not text.strip() or len(text)>10000 or chr(0) in text):
            raise TaskFlowError('note_invalid_text')
        if action=='add_note':
            if set(command)!={'action','request_id','text'}:
                raise TaskFlowError('board_invalid_request')
            ident_note=_uuid(command['request_id'])
            if ident_note in notes:
                old=notes[ident_note]
                if old.get('deleted') or old['text']!=text.strip() or old.get('actor')!=str(actor):
                    raise TaskFlowError('note_changed',409)
                if offline and not old.get('offline_created'):
                    raise TaskFlowError('note_changed',409)
                return {'note':public_offline(old) if offline else {k:v for k,v in dict(old,editable=True).items() if k not in {'actor','offline_created'}}}
            if len(notes)>=250:
                raise TaskFlowError('notes_capacity',409)
            value={'id':ident_note,'text':text.strip(),'created_at':datetime.now(timezone.utc).isoformat(),
                    'revision':ident_note,'actor':str(actor)}
            if offline:
                value['offline_created']=True
            notes[ident_note]=value
            state['crm_notes']=notes
        elif action in ('edit_note','delete_note'):
            if set(command)!={'action','id','revision'}|({'text'} if action=='edit_note' else set()):
                raise TaskFlowError('board_invalid_request')
            ident_note=command['id']
            if not isinstance(ident_note,str):
                raise TaskFlowError('board_invalid_request')
            old=notes.get(ident_note)
            table=notes
            # Detached notes must belong to this author and this proven CRM
            # deal. Never enter the connected provider-lookup branch.
            if offline and not own_offline_note(old):
                raise TaskFlowError('note_unavailable',404)
            if old is None:
                _positive(ident_note)
                remote=provider(binding,'GET','leads/'+ident+'/notes/'+ident_note)
                listed=sanitize_notes({'_embedded':{'notes':[remote]}},ident)['notes']
                if len(listed)!=1 or listed[0]['id']!=ident_note:
                    raise TaskFlowError('note_unavailable',404)
                provider_note=listed[0]
                original=_note_revision(provider_note)
                table=dict(state.get('crm_note_overrides') or {})
                old=table.get(ident_note) or {**provider_note,'source_revision':original,'revision':original}
                if old['source_revision']!=original:
                    raise TaskFlowError('note_changed',409)
                if ident_note not in table and len(table)>=250:
                    raise TaskFlowError('notes_capacity',409)
                state['crm_note_overrides']=table
            if old.get('deleted') or command.get('revision')!=old['revision']:
                raise TaskFlowError('note_changed',409)
            value={**old,'revision':str(uuid4())}
            if action=='delete_note':
                value['deleted']=True
                value.pop('text',None)
            else:
                value['text']=text.strip()
            table[ident_note]=value
            if table is notes:
                state['crm_notes']=notes
        else:
            raise TaskFlowError('board_invalid_request')
        write(cur,binding,'leads',int(ident),state)
        audit(cur,binding,actor,'crm_deal_'+action,'kommo_lead',ident,{'note_id':ident_note,
              'account_id':binding.account_id,'connection_generation':binding.connection_generation})
        conn.commit()
        return {'deleted':ident_note} if value.get('deleted') else {'note':public_offline(value) if offline else {k:v for k,v in dict(value,editable=True).items() if k not in {'actor','source_revision','offline_created'}}}


def handler(*, member, bound_request, logger, origin=None):
    async def handle(request):
        if request.rel_url.query.get('local')=='1':
            from tenant_crm_native_access import CRMAccessError
            try:
                profile=member(request)
                if not profile:
                    raise TaskFlowError('task_forbidden',403)
                query(request,profile,required=True)
                offline=request.rel_url.query.getall('offline', [])==['1']
                expected={'lead_id','local','expected_tenant_id','expected_user_id'}|({'offline'} if offline else set())
                if set(request.rel_url.query)!=expected or request.method not in ('GET','POST'):
                    raise TaskFlowError('board_invalid_request')
                command=None
                if request.method=='POST':
                    if not origin or request.content_type!='application/json' or request.headers.get('Origin','').rstrip('/')!=origin.rstrip('/'):
                        raise TaskFlowError('task_forbidden',403)
                    command=await request.json()
                    if not isinstance(command,dict) or not command:
                        raise TaskFlowError('board_invalid_request')
                loop=asyncio.get_running_loop()
                def provider(binding,method,path):
                    return asyncio.run_coroutine_threadsafe(bound_request(binding,method,path),loop).result()
                response=await asyncio.to_thread(local_notes,profile,_positive(request.query['lead_id']),command,provider,offline=offline)
                return web.json_response({'success':True,**response},headers={'Cache-Control':'no-store'})
            except (TaskFlowError,CRMAccessError) as exc:
                return web.json_response({'success':False,'code':exc.code},status=exc.status,headers={'Cache-Control':'no-store'})
            except (ValueError,TypeError):
                return web.json_response({'success':False,'code':'note_invalid_text'},status=400)
            except Exception:
                logger.exception('Local deal note operation unavailable')
                return web.json_response({'success':False,'code':'note_unavailable'},status=503)
        if request.method == 'POST' or 'request_id' in request.rel_url.query:
            from tenant_kommo_note_create import handler as create_handler
            if not origin:
                raise web.HTTPForbidden()
            return await create_handler(member=member, bound_request=bound_request, logger=logger, origin=origin)(request)
        try:
            profile = member(request)
            if not profile:
                raise TaskFlowError('task_forbidden', 403)
            query(request, profile, required=True)
            optional = {'include_events'} if request.rel_url.query.getall('include_events', []) == ['1'] else set()
            if set(request.rel_url.query) != {'lead_id', 'expected_tenant_id', 'expected_user_id'} | optional or len(request.rel_url.query.getall('lead_id', [])) != 1:
                raise TaskFlowError('task_invalid_query')
            lead_id = _positive(request.rel_url.query['lead_id'])
            loop = asyncio.get_running_loop()
            def provider(binding, method, path, **kwargs):
                return asyncio.run_coroutine_threadsafe(bound_request(binding, method, path, **kwargs), loop).result()
            result = await asyncio.to_thread(read_sync, profile, lead_id, provider, include_events=bool(optional))
            return web.json_response({'success': True, **result}, headers={'Cache-Control': 'no-store'})
        except TaskFlowError as exc:
            return web.json_response({'success': False, 'code': exc.code, 'error': exc.code}, status=exc.status, headers={'Cache-Control': 'no-store'})
        except Exception:
            logger.exception('Kommo notes read unavailable')
            return web.json_response({'success': False, 'code': 'kommo_notes_unavailable'}, status=503, headers={'Cache-Control': 'no-store'})
    return handle
