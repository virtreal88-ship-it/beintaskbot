"""Authenticated HTTP boundary for tenant-native CRM contacts."""
import asyncio
import json
from datetime import date, datetime
from uuid import UUID
from aiohttp import web
from worker_crm_capacity import CapacityUnavailable, record_read_io, session_io, with_capacity_response
from tenant_crm_native_contacts import create_contact, get_contact, list_contacts, update_contact, archive_contact, set_contact_deal_link, set_contact_company_link, change_contact_company_membership
from tenant_request_origin import require_json_post
from tenant_linear_policy import TenantLinearError
from tenant_policy import TenantPolicy
from tenant_crm_native_access import CRMAccessError
from tenant_crm_contact_listing import directory, save_source_preference, ContactsDirectoryError
from tenant_crm_request_context import require_expected_context as _expected_identity, CRMContextError, native_policy_profile


def _listing_query(request):
    allowed = {'listing', 'source', 'search', 'limit', 'offset', 'row_key', 'legacy_deal_id',
               'expected_tenant_id', 'expected_user_id'}
    if set(request.query) - allowed or any(len(request.query.getall(key)) != 1
                                         for key in request.query if hasattr(request.query, 'getall')):
        raise ContactsDirectoryError('contacts_invalid_query')
    if request.query.get('listing') != '1':
        raise ContactsDirectoryError('contacts_invalid_query')
    if ('source' in request.query and request.query['source'] not in {'native', 'kommo', 'all'}
            or any(key in request.query and not request.query[key] for key in ('row_key', 'legacy_deal_id'))):
        raise ContactsDirectoryError('contacts_invalid_query')
    return {key: request.query[key] for key in ('source', 'search', 'limit', 'offset', 'row_key', 'legacy_deal_id')
            if key in request.query}


def _jsonable(value):
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def handler(member_from_request, origin, logger):
    @with_capacity_response
    async def handle(request):
        profile = await session_io.run(member_from_request, request)
        if not profile:
            return web.json_response({'success': False, 'error': 'forbidden', 'code': 'contacts_forbidden'}, status=403,
                                     headers={'Cache-Control': 'no-store'})
        profile = native_policy_profile(profile)
        policy=TenantPolicy(profile)
        tenant_id = str(profile['tenant_id'])
        actor = profile.get('telegram_id') or 0
        contact_id = request.match_info.get('id')
        if contact_id:
            try:
                UUID(contact_id)
            except (TypeError, ValueError):
                return web.json_response({'success': False, 'error': 'invalid_id'}, status=400)
        try:
            _expected_identity(request, profile)
            if 'operation_rights' in request.query:
                # Inline create needs an action check, not a contact listing.
                if (request.method != 'GET' or contact_id or request.query.get('operation_rights') != '1'
                        or set(request.query) != {'operation_rights', 'expected_tenant_id', 'expected_user_id'}
                        or any(len(request.query.getall(key)) != 1 for key in request.query)):
                    raise ContactsDirectoryError('contacts_invalid_query')
                actions = {name: policy.allows_action('customers', grant) for name, grant in
                           (('view', 'view'), ('create', 'create'), ('update', 'update'),
                            ('archive', 'delete'), ('assign', 'assign'))}
                if not actions['view'] and not actions['create']:
                    raise ContactsDirectoryError('contacts_forbidden', 403)
                from tenant_scoped_access import scoped_access_enabled
                actions.update(update_deals=policy.allows_action('deals', 'update'),
                               scoped_relations=scoped_access_enabled())
                return web.json_response({'success': True, 'actions': actions},
                                         headers={'Cache-Control': 'no-store', 'Vary': 'Cookie'})
            if 'listing' in request.query:
                if request.method != 'GET' or contact_id:
                    raise ContactsDirectoryError('contacts_invalid_query')
                query = _listing_query(request)
                result = await record_read_io.run(directory, profile, **query)
                return web.json_response({'success': True, **_jsonable(result)},
                                         headers={'Cache-Control': 'no-store', 'Vary': 'Cookie'})
            if request.method == 'GET':
                if not policy.allows_action('customers','view'):
                    return web.json_response({'success':False,'error':'forbidden'},status=403,headers={'Cache-Control':'no-store'})
                if contact_id:
                    section = request.query.get('section')
                    if section not in (None, 'main', 'dialogs', 'deals'):
                        raise ValueError('invalid contact section')
                    options = {'section': section} if section else {}
                    cursor = request.query.get('tiktok_before')
                    if cursor is not None:
                        if section != 'dialogs' or len(cursor) > 1024:
                            raise ValueError('invalid TikTok cursor')
                        before = json.loads(cursor)
                        if not isinstance(before, dict) or set(before) != {'revision','at','id'}:
                            raise ValueError('invalid TikTok cursor')
                        options['tiktok_before'] = before
                    result = await record_read_io.run(get_contact, tenant_id, contact_id, actor_id=actor, **options)
                    if result is not None and section == 'dialogs' and cursor is None:
                        from tenant_instagram_document_origins import origins
                        from tenant_instagram_source import allowed
                        if allowed(profile):
                            try:
                                instagram = await origins(profile, {'kind':'contact','id':contact_id})
                            except (TenantLinearError, CRMAccessError):
                                instagram = {'routes': []}
                            result['data'].extend({**route,'channel_name':'Instagram','relation':'contact'}
                                                  for route in instagram['routes'])
                    if result is not None and section in ('dialogs', 'deals'):
                        return web.json_response({'success': True, **_jsonable(result)},
                                                 headers={'Cache-Control': 'no-store', 'Vary': 'Cookie'})
                else:
                    result = await record_read_io.run(list_contacts, tenant_id,
                        request.query.get('search', ''), 50, actor_id=actor)
                if contact_id and result is None:
                    return web.json_response({'success': False, 'error': 'not_found'}, status=404)
            else:
                require_json_post(request, origin)
                body = await request.json()
                if not isinstance(body, dict):
                    raise ValueError('invalid body')
                if request.method == 'POST' and not contact_id and body.get('action') == 'set_source_preference':
                    if set(body) != {'action', 'source'} or not all(key in request.query for key in
                            ('expected_tenant_id', 'expected_user_id')):
                        raise ContactsDirectoryError('contacts_invalid_query')
                    result = await asyncio.to_thread(save_source_preference, profile, body['source'])
                    return web.json_response({'success': True, **result},
                                             headers={'Cache-Control': 'no-store', 'Vary': 'Cookie'})
                action='create' if not contact_id else ('delete' if body.get('action')=='archive' else 'update')
                if not policy.allows_action('customers',action):
                    return web.json_response({'success':False,'error':'forbidden'},status=403,headers={'Cache-Control':'no-store'})
                if request.method == 'POST' and not contact_id:
                    if set(body) - {'name', 'phone', 'email', 'id'}:
                        raise ValueError('unknown fields')
                    result = await asyncio.to_thread(create_contact, tenant_id,
                        body.get('name'), body.get('phone', ''), body.get('email', ''),
                        contact_id=body.get('id'), actor_id=actor)
                elif request.method == 'POST' and contact_id and body.get('action') == 'update':
                    if (set(body) - {'action', 'name', 'phone', 'email','require_empty_phone'} or 'name' not in body
                            or ('require_empty_phone' in body and body['require_empty_phone'] is not True)):
                        raise ValueError('invalid fields')
                    result = await asyncio.to_thread(update_contact, tenant_id, contact_id,
                        body['name'], body.get('phone', ''), body.get('email', ''), actor_id=actor,
                        **({'require_empty_phone':True} if body.get('require_empty_phone') else {}))
                elif request.method == 'POST' and contact_id and body.get('action') in {'link_deal', 'unlink_deal'}:
                    if set(body) != {'action', 'deal_id'}:
                        raise ValueError('invalid relation fields')
                    result = await asyncio.to_thread(set_contact_deal_link, tenant_id, contact_id,
                        body['deal_id'], unlink=body['action'] == 'unlink_deal', actor_id=actor)
                elif request.method == 'POST' and contact_id and body.get('action') in {'link_company', 'unlink_company'}:
                    if set(body) != {'action', 'company_id'}:
                        raise ValueError('invalid relation fields')
                    result = await asyncio.to_thread(set_contact_company_link, tenant_id, contact_id,
                        body['company_id'], unlink=body['action'] == 'unlink_company', actor_id=actor)
                elif request.method == 'POST' and contact_id and body.get('action') in {'attach_company', 'detach_company'}:
                    if set(body) != {'action', 'company_id'}:
                        raise ValueError('invalid relation fields')
                    result = await asyncio.to_thread(change_contact_company_membership, tenant_id, contact_id,
                        body['company_id'], unlink=body['action'] == 'detach_company', actor_id=actor)
                elif request.method == 'POST' and contact_id and body.get('action') == 'archive':
                    if body != {'action': 'archive'}:
                        raise ValueError('invalid archive action')
                    result = await asyncio.to_thread(archive_contact, tenant_id, contact_id, actor_id=actor)
                else:
                    return web.json_response({'success': False, 'error': 'method_not_allowed'}, status=405)
                if result is None or result is False:
                    return web.json_response({'success': False, 'error': 'not_found'}, status=404)
                if request.method=='POST' and (not contact_id or body.get('action') == 'update'):
                    try:
                        from tenant_crm_sync_outbox import enqueue_change
                        if (result.get('sync') or {}).get('mode') != 'scoped_scalar':
                            await asyncio.to_thread(enqueue_change,tenant_id,
                                'contact', str(result['id']))
                    except Exception:
                        logger.warning('CRM contact sync enqueue unavailable: tenant=%s',tenant_id)
            return web.json_response({'success': True, 'data': _jsonable(result)},
                                     headers={'Cache-Control': 'no-store'})
        except (ContactsDirectoryError, CRMContextError) as exc:
            return web.json_response({'success': False, 'error': exc.code, 'code': exc.code},
                                     status=exc.status, headers={'Cache-Control': 'no-store', 'Vary': 'Cookie'})
        except CRMAccessError as exc:
            return web.json_response({'success': False, 'error': exc.code}, status=exc.status,
                                     headers={'Cache-Control': 'no-store'})
        except TenantLinearError:
            return web.json_response({'success': False, 'error': 'invalid_origin'}, status=403,
                                     headers={'Cache-Control': 'no-store'})
        except ValueError:
            return web.json_response({'success': False, 'error': 'invalid_contact'}, status=400,
                                     headers={'Cache-Control': 'no-store'})
        except Exception as exc:
            if not isinstance(exc, CapacityUnavailable):
                logger.exception('Native CRM contact operation failed')
            if 'listing' in request.query:
                return web.json_response({'success':False,'error':'contacts_unavailable','code':'contacts_unavailable'},
                                         status=503,headers={'Cache-Control':'no-store','Vary':'Cookie'})
            return web.json_response({'success': False, 'error': 'contact_operation_failed'}, status=503,
                                     headers={'Cache-Control': 'no-store'})
    return handle
