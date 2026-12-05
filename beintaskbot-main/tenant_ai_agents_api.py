"""Same-origin tenant APIs for manual agent configuration and knowledge."""
import asyncio
import json
import os
from datetime import date, datetime
from uuid import UUID
from aiohttp import web
from tenant_ai_agents_store import (delete_knowledge, restore_knowledge, list_agents,
    list_knowledge, read_settings, save_agent, save_knowledge, save_settings, configuration_options, refresh_configuration_catalog,
    list_triggers, save_trigger, delete_trigger, set_conversation_state, read_conversation_state, read_conversation_for_lead, list_handoffs, list_connect_diagnostics,
    knowledge_deduplication, preview_agent_deletion, permanently_delete_agent)
from tenant_ai_knowledge_files import extract
from tenant_linear_policy import TenantLinearError
from tenant_ai_agent_runtime_flags import (configured as runtime_configured,
    enabled as runtime_flag, staging_mode as runtime_staging_mode)
from tenant_ai_expert_tools import registry_snapshot


def _json_default(value):
    """Encode database timestamps/UUIDs returned by tenant AI endpoints."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(f'Object of type {type(value).__name__} is not JSON serializable')


def _json_dumps(value):
    return json.dumps(value, ensure_ascii=False, default=_json_default)


def _expected(data, profile):
    if (str(data.get('expected_tenant_id') or '') != str(profile.get('tenant_id'))
            or str(data.get('expected_user_id') or '') != str(profile.get('telegram_id'))):
        raise TenantLinearError('Kabinet dəyişib. Yeniləyin.', 409)


def _origin(request, canonical_origin):
    if request.method not in {'POST', 'PATCH', 'DELETE'} or request.headers.get('Origin', '').rstrip('/') != canonical_origin.rstrip('/'):
        raise TenantLinearError('Sorğunun mənbəyi düzgün deyil.', 403)


def _json_body(request):
    return request.content_type == 'application/json'


def _attach_runtime_status(result):
    runtime = result.setdefault('runtime', {})
    runtime.update({
        'configured_ai_agents_enabled': runtime_configured('AI_AGENTS_ENABLED'),
        'configured_auto_send_enabled': runtime_configured('AI_AGENTS_AUTO_SEND_ENABLED'),
        'server_ai_agents_enabled': runtime_flag('AI_AGENTS_ENABLED'),
        'server_auto_send_enabled': runtime_flag('AI_AGENTS_AUTO_SEND_ENABLED'),
        'server_crm_actions_enabled': runtime_flag('AI_AGENTS_CRM_ENABLED'),
        'staging_mode': runtime_staging_mode(),
    })
    runtime.update({
        'service_name': str(os.environ.get('RAILWAY_SERVICE_NAME') or ''),
        'service_id': str(os.environ.get('RAILWAY_SERVICE_ID') or ''),
        'deployment_id': str(os.environ.get('RAILWAY_DEPLOYMENT_ID') or ''),
        'environment_name': str(os.environ.get('RAILWAY_ENVIRONMENT_NAME') or ''),
        'environment_id': str(os.environ.get('RAILWAY_ENVIRONMENT_ID') or ''),
    })
    # Keep the established fields for older clients.
    result['server_ai_agents_enabled'] = runtime['server_ai_agents_enabled']
    result['server_auto_send_enabled'] = runtime['server_auto_send_enabled']
    result['server_crm_actions_enabled'] = runtime['server_crm_actions_enabled']
    return result


def handler(member_from_request, canonical_origin, logger, resource, request_provider=None, wait_slot=None):
    async def handle(request):
        headers = {'Cache-Control': 'no-store'}

        def validation_field(message=''):
            """Return a safe field identifier; never reflect request data."""
            text = str(message or '').casefold()
            if any(value in text for value in ('agent adı', 'agent ayarları')):
                return 'name'
            if 'təlimat' in text:
                return 'instructions'
            if 'saat qurşağı' in text:
                return 'timezone'
            if any(value in text for value in ('iş günləri', 'iş saatları', 'iş cədvəli')):
                return 'schedule'
            if 'model' in text:
                return 'model'
            if any(value in text for value in ('connect', 'whatsapp kanalı', 'mənbə və ya kanal', 'əhatə dairəsi')):
                return 'channel'
            if any(value in text for value in ('açar ifadə', 'trigger')):
                return 'handoff'
            if any(value in text for value in ('bilik', 'fayl', 'mətn', 'mənbə adı')):
                return 'knowledge_file'
            if any(value in text for value in ('icazə', 'üzvlüy', 'şirkət')):
                return 'permissions'
            return {
                'agents': 'configuration', 'agent': 'activation',
                'triggers': 'handoff', 'trigger': 'handoff',
                'knowledge_upload': 'knowledge_file', 'knowledge': 'knowledge_file',
            }.get(resource, 'configuration')
        try:
            profile = member_from_request(request)
            if not profile:
                raise TenantLinearError('İcazə yoxdur.', 403)
            method = request.method
            if method == 'GET':
                # Optional identity binding; older clients retain their existing authorization.
                if 'X-Tenant-Id' in request.headers or 'X-User-Id' in request.headers:
                    _expected({'expected_tenant_id': request.headers.get('X-Tenant-Id'), 'expected_user_id': request.headers.get('X-User-Id')}, profile)
                if resource == 'settings':
                    result = await asyncio.to_thread(read_settings, profile)
                    result = _attach_runtime_status(result)
                elif resource == 'reliability':
                    from tenant_ai_reliability import snapshot
                    result = await asyncio.to_thread(snapshot, profile, request.query.get('limit', 50))
                elif resource == 'diagnostics':
                    # Keep diagnostics in the GET dispatch.  The generic GET
                    # fallback below returns the knowledge list, which used
                    # to look like a successful but empty diagnostics result
                    # to the browser (false flags, no tenant, zero channels).
                    result = await asyncio.to_thread(list_connect_diagnostics, profile, request.query.get('limit', 50))
                elif resource == 'pilot_preflight':
                    from tenant_ai_pilot import preflight
                    result = await asyncio.to_thread(preflight, profile)
                elif resource == 'agent_delete_preview':
                    result = await asyncio.to_thread(preview_agent_deletion, profile, request.match_info['agent_id'])
                elif resource == 'agents':
                    if request.query.get('view') == 'teams':
                        rows = await asyncio.to_thread(list_agents, profile)
                        teams=[]
                        for agent in rows:
                            triggers=await asyncio.to_thread(list_triggers,profile,agent['id'])
                            teams.append({
                                'id':agent['id'],'name':agent['name'],'role':agent.get('role') or 'primary',
                                'enabled':bool(agent.get('enabled')),'mode':agent.get('mode') or 'manual',
                                'expert_policy':agent.get('expert_policy') or {},'version':agent.get('version'),
                                'triggers':[{'id':item['id'],'name':item['name'],'trigger_type':item['trigger_type'],
                                    'enabled':bool(item.get('enabled')),'actions':item.get('actions') or [],
                                    'expert_agent_ids':(item.get('condition') or {}).get('expert_agent_ids') or [],
                                    'version':item.get('version')} for item in triggers],
                            })
                        result={'agents':teams,'tool_registry':registry_snapshot()}
                    else:
                        result = await asyncio.to_thread(list_agents, profile)
                elif resource == 'options':
                    # Use the tenant's existing Kommo adapter, not a browser
                    # supplied account.  This keeps the pick-list current and
                    # prevents saved agent scopes from narrowing it.
                    # Revalidate current management authority before making
                    # even a read-only provider request. A verified browser
                    # session alone is not an AI management grant.
                    result = await asyncio.to_thread(configuration_options, profile)
                    if request_provider is not None and not result.get('scoped') and request.query.get('cached') != '1':
                        try:
                            remote = await request_provider(profile['tenant_id'], 'GET', 'leads/pipelines')
                        except Exception:
                            # The transport is optional. Keep agent settings and
                            # the last tenant-owned catalog usable while Kommo
                            # is disconnected or temporarily unavailable.
                            logger.warning('AI Agents pipeline catalog unavailable; using cached tenant configuration')
                        else:
                            result = await asyncio.to_thread(
                                refresh_configuration_catalog, profile,
                                ((remote.get('_embedded') or {}).get('pipelines') or []),
                            )
                    from tenant_comment_ai_selection import collect_for_editor
                    comment_sources,_=await collect_for_editor(profile,result)
                    if comment_sources:
                        result['comment_sources']=comment_sources
                elif resource == 'handoffs':
                    result = await asyncio.to_thread(list_handoffs, profile, request.query.get('limit', 50))
                elif resource == 'follow_ups':
                    from tenant_ai_follow_up_store import execute
                    result = await asyncio.to_thread(execute, profile, request.match_info['agent_id'])
                elif resource == 'tools':
                    from tenant_ai_tool_grants import settings
                    result = await asyncio.to_thread(settings, profile, request.match_info['agent_id'])
                elif resource == 'triggers':
                    result = await asyncio.to_thread(list_triggers,profile,request.match_info['agent_id'])
                elif resource == 'conversation_state':
                    # Provider/channel originate from a same-origin request but
                    # are still verified against the authorized tenant in the
                    # store before any state is read.
                    result = await asyncio.to_thread(read_conversation_state, profile,
                        request.match_info['conversation_id'], request.query.get('provider', 'kommo'),
                        request.query.get('channel_id', ''))
                elif resource == 'conversation_for_lead':
                    result = await asyncio.to_thread(read_conversation_for_lead,profile,request.match_info['lead_id'])
                elif resource == 'knowledge_deduplication':
                    raw=request.query.get('duplicate_ids','')
                    result=await asyncio.to_thread(knowledge_deduplication,profile,{
                        'action':'preview','canonical_id':request.query.get('canonical_id',''),
                        'duplicate_ids':[item for item in raw.split(',') if item]})
                else:
                    if request.query.get('create_request_id'):
                        result = await asyncio.to_thread(list_knowledge, profile, request.query.get('id'),
                            create_request_id=request.query['create_request_id'])
                    else:
                        result = await asyncio.to_thread(list_knowledge, profile, request.query.get('id'))
                return web.json_response({'success': True, 'result': result}, headers=headers, dumps=_json_dumps)
            _origin(request, canonical_origin)
            if request.content_length is not None and request.content_length > 6 * 1024 * 1024:
                raise TenantLinearError('Sorğu həddən artıq böyükdür.', 413)
            if resource == 'knowledge_upload':
                if not request.content_type.startswith('multipart/form-data'):
                    raise TenantLinearError('Multipart fayl sorğusu tələb olunur.', 415)
                if request.content_length is not None and request.content_length > 6 * 1024 * 1024:
                    raise TenantLinearError('Sorğu həddən artıq böyükdür.', 413)
                reader = await request.multipart()
                fields, uploaded = {}, None
                total = 0
                while part := await reader.next():
                    if part.filename:
                        if uploaded is not None:
                            raise TenantLinearError('Bir sorğuda yalnız bir fayl yükləmək olar.')
                        pieces = bytearray()
                        while chunk := await part.read_chunk(64 * 1024):
                            total += len(chunk)
                            if total > 5 * 1024 * 1024:
                                raise TenantLinearError('Fayl ölçüsü 5 MB-dan çox ola bilməz.', 413)
                            pieces.extend(chunk)
                        uploaded = (part.filename, bytes(pieces))
                    else:
                        value_parts, value_size = [], 0
                        while chunk := await part.read_chunk(4096):
                            value_size += len(chunk)
                            if value_size > 20_000:
                                raise TenantLinearError('Form sahəsi həddən artıq böyükdür.')
                            value_parts.append(chunk)
                        value = b''.join(value_parts).decode('utf-8', errors='strict')
                        if len(value) > 20_000:
                            raise TenantLinearError('Form sahəsi həddən artıq böyükdür.')
                        fields[part.name] = value
                _expected(fields, profile)
                if not uploaded:
                    raise TenantLinearError('Yüklənəcək faylı seçin.')
                filename, raw = uploaded
                safe_name, kind, content = await asyncio.to_thread(extract, filename, raw)
                title = str(fields.get('title') or safe_name).strip()[:180]
                result = await asyncio.to_thread(save_knowledge, profile,
                    {'title': title, 'kind': kind, 'content': content, 'active': True,
                     **({'agent_id':fields['agent_id']} if fields.get('agent_id') else {}),
                     **({'setup_key':fields['setup_key']} if fields.get('setup_key') else {}),
                     **({'create_request_id':fields['create_request_id']} if fields.get('create_request_id') else {})})
            else:
                if not _json_body(request):
                    raise TenantLinearError('JSON sorğusu tələb olunur.', 415)
                data = await request.json()
                if not isinstance(data, dict):
                    raise TenantLinearError('Sorğu düzgün deyil.')
                _expected(data, profile)
                payload = {key: value for key, value in data.items()
                           if key not in {'expected_tenant_id', 'expected_user_id'}}
                if resource == 'settings':
                    # Return a fresh, tenant-scoped read after saving.  The
                    # old response omitted server flags, which made the UI
                    # show a just-saved auto-send switch as disabled.
                    await asyncio.to_thread(save_settings, profile, payload)
                    result = await asyncio.to_thread(read_settings, profile)
                elif resource == 'pilot_kwid_confirmation' and method == 'POST':
                    from tenant_ai_pilot import confirm_kwid_disabled
                    result = await asyncio.to_thread(confirm_kwid_disabled, profile, payload)
                elif resource == 'pilot_resume' and method == 'POST':
                    from tenant_ai_pilot import resume_pilot_dialog
                    result = await asyncio.to_thread(resume_pilot_dialog, profile, payload)
                elif resource == 'pilot_reset' and method == 'POST':
                    from tenant_ai_pilot import reset_pilot_test_dialog
                    result = await asyncio.to_thread(reset_pilot_test_dialog, profile, payload)
                elif resource == 'pilot_owner_approval' and method == 'POST':
                    from tenant_ai_pilot import approve_pilot
                    result = await asyncio.to_thread(approve_pilot, profile, payload)
                elif resource == 'agents' and method == 'POST':
                    from tenant_comment_ai_selection import verify_for_save
                    proof=await verify_for_save(profile,payload)
                    result = await asyncio.to_thread(save_agent, profile, payload,**({'comment_proof':proof} if proof else {}))
                elif resource == 'agent' and method == 'PATCH':
                    from tenant_comment_ai_selection import verify_for_save
                    proof=await verify_for_save(profile,payload)
                    result = await asyncio.to_thread(save_agent, profile, payload, agent_id=request.match_info['agent_id'],
                                                     **({'comment_proof':proof} if proof else {}))
                elif resource == 'agent_archive_unused' and method == 'POST':
                    from tenant_ai_unused_archive import archive_unused_agent
                    result = await asyncio.to_thread(archive_unused_agent, profile, request.match_info['agent_id'], expected_version=payload.get('expected_version'))
                elif resource == 'agent' and method == 'DELETE':
                    result = await asyncio.to_thread(
                        permanently_delete_agent, profile, request.match_info['agent_id'],
                        confirm_agent_id=payload.get('confirm_agent_id'),
                        expected_version=payload.get('expected_version'))
                elif resource == 'follow_ups' and method == 'POST':
                    from tenant_ai_follow_up_store import execute
                    result = await asyncio.to_thread(execute, profile, request.match_info['agent_id'], payload)
                elif resource == 'tools' and method == 'PATCH':
                    from tenant_ai_tool_grants import settings
                    result = await asyncio.to_thread(settings, profile, request.match_info['agent_id'], payload)
                elif resource == 'tool_operation' and method == 'POST':
                    from tenant_ai_crm_tool_runtime import resolve_request
                    result = await resolve_request(profile, request.match_info['operation_id'], payload)
                elif resource == 'live_follow_ups' and method == 'POST':
                    from tenant_ai_follow_up_live import execute_request
                    result = await execute_request(profile, payload)
                elif resource == 'triggers' and method == 'POST':
                    result = await asyncio.to_thread(save_trigger,profile,request.match_info['agent_id'],payload)
                elif resource == 'trigger' and method == 'PATCH':
                    result = await asyncio.to_thread(save_trigger,profile,request.match_info['agent_id'],payload,trigger_id=request.match_info['trigger_id'])
                elif resource == 'trigger' and method == 'DELETE':
                    result = await asyncio.to_thread(delete_trigger,profile,request.match_info['agent_id'],request.match_info['trigger_id'])
                elif resource == 'handoffs':
                    result = await asyncio.to_thread(list_handoffs,profile,request.query.get('limit',50))
                elif resource in {'handoff','resume','pause'} and method == 'POST':
                    result = await asyncio.to_thread(set_conversation_state,profile,request.match_info['conversation_id'],
                        {'handoff':'human','resume':'active','pause':'paused'}[resource],
                        str(payload.get('reason') or {'handoff':'manual_handoff','resume':'manager_resume','pause':'manager_pause'}[resource]),
                        str(payload.get('provider') or 'kommo'),str(payload.get('channel_id') or ''))
                elif resource == 'knowledge' and method == 'POST':
                    result = await asyncio.to_thread(save_knowledge, profile, payload)
                elif resource == 'knowledge_item' and method == 'PATCH':
                    result = await asyncio.to_thread(save_knowledge, profile, payload, source_id=request.match_info['source_id'])
                elif resource == 'knowledge_item' and method == 'DELETE':
                    result = await asyncio.to_thread(delete_knowledge, profile, request.match_info['source_id'])
                elif resource == 'knowledge_restore' and method == 'POST':
                    result = await asyncio.to_thread(restore_knowledge, profile, request.match_info['source_id'])
                elif resource == 'knowledge_deduplication' and method == 'POST':
                    result = await asyncio.to_thread(knowledge_deduplication, profile, payload)
                else:
                    raise TenantLinearError('Əməliyyat dəstəklənmir.', 405)
            if resource == 'settings':
                result = _attach_runtime_status(result)
            return web.json_response({'success': True, 'result': result}, headers=headers, dumps=_json_dumps)
        except TenantLinearError as error:
            field = validation_field(error)
            return web.json_response({'success': False, 'error': str(error),
                                      'code': f'invalid_{field}', 'field': field},
                                     status=error.status, headers=headers)
        except (ValueError, TypeError, KeyError) as error:
            # The previous broad response hid the failing wizard step and made
            # safe recovery impossible to explain.  Keep the implementation
            # detail in server logs only; the browser gets a stable field key.
            field = validation_field()
            logger.warning('Tenant AI Agents request validation failed for resource=%s type=%s',
                           resource, type(error).__name__, exc_info=True)
            return web.json_response({'success': False,
                                      'error': 'Sorğu emal edilə bilmədi.',
                                      'code': f'invalid_{field}', 'field': field},
                                     status=400, headers=headers)
        except Exception:
            logger.error('Tenant AI Agents request failed')
            return web.json_response({'success': False, 'error': 'AI Agents xidməti əlçatan deyil.'}, status=503, headers=headers)
    return handle
