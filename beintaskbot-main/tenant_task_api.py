"""HTTP boundary for tenant-scoped CRM tasks and approval commands."""
import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from aiohttp import web
from worker_crm_capacity import CapacityUnavailable, record_read_io, session_io, with_capacity_response
from tenant_task_flow import (TaskFlowError, query as flow_query, read as read_flow,
    current_profile, external_options, execution_profiles, authority_key)
from tenant_task_commands import TaskCommandUnavailable
from tenant_policy import TenantPolicy
from tenant_task_titles import TaskTypeTitles


@dataclass(frozen=True)
class TaskApiContext:
    member: Callable[..., dict | None]
    policy: Callable[[dict], object]
    sync_crm: Callable[..., object]
    list_tasks: Callable[..., list]
    executor_profiles: Callable[[dict], list]
    list_deals: Callable[..., tuple[list, int]]
    create_task: Callable[..., object]
    complete_task: Callable[..., object]
    approval_page: Callable[..., dict]
    decide_approval: Callable[..., object]
    crm_request: Callable[..., object]
    origin: str
    platform_error: type[Exception]
    pending_error: type[Exception]
    logger: object


def _can_use_tasks(context: TaskApiContext, profile: dict | None) -> bool:
    return bool(profile and context.policy(profile).allows("tasks"))


def _valid_write(request: web.Request, origin: str) -> bool:
    request_origin = request.headers.get("Origin")
    return request.content_type == "application/json" and (
        not request_origin or request_origin.rstrip("/") == origin.rstrip("/"))


async def _object_body(request: web.Request) -> dict:
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError("Sorğu düzgün deyil.")
    return data


def handlers(context: TaskApiContext) -> dict[str, Callable]:
    titles = TaskTypeTitles(context.crm_request)
    def intent(request, profile):
        params = request.rel_url.query
        return flow_query(request, profile or {}, required=params.get('flow') == '1')

    def flow_error(exc):
        return web.json_response({'success': False, 'error': exc.code}, status=exc.status,
                                 headers={'Cache-Control': 'no-store'})

    async def fresh_external(request, profile):
        params = intent(request, profile)
        if params.get('flow') == '1' or 'expected_tenant_id' in params:
            profile = await record_read_io.run(current_profile, profile or {})
        return profile, params

    async def guarded_transport(profile, executor_id=None):
        actor, executor = await asyncio.to_thread(execution_profiles, profile, executor_id)
        keys = authority_key(actor), authority_key(executor)
        async def dispatch(*args, **kwargs):
            fresh_actor, fresh_executor = await asyncio.to_thread(execution_profiles, actor, executor['telegram_id'])
            if keys != (authority_key(fresh_actor), authority_key(fresh_executor)):
                raise TaskFlowError('task_forbidden', 403)
            return await context.crm_request(*args, **kwargs)
        return actor, dispatch

    @with_capacity_response
    async def tasks(request: web.Request) -> web.Response:
        profile = await session_io.run(context.member, request)
        if not profile:
            return flow_error(TaskFlowError('task_forbidden', 403))
        try:
            params = intent(request, profile)
            if params.get('flow') == '1':
                if not profile:
                    raise TaskFlowError('task_forbidden', 403)
                if 'refresh' in request.rel_url.query or 'full' in request.rel_url.query:
                    raise TaskFlowError('task_invalid_query')
                query = request.rel_url.query
                check_match = params.get('filter_match') == '1'
                search = str(query.get('match_search' if check_match else 'search') or '').strip()[:160]
                options = dict(source=params.get('source'), task_id=params.get('task_id'),
                               request_id=params.get('request_id'), search=search,
                               status=query.get('match_status' if check_match else 'status'),
                               offset=params.get('offset', 0), recent=params.get('order') == 'recent')
                if 'deal_filter' in params:
                    options['deal_filter'] = params['deal_filter']
                if check_match:
                    options['include_filter_match'] = True
                result = await record_read_io.run(read_flow, profile, **options)
                # A local-completion card and its post-save refresh remain usable
                # without the external catalog. Normal Kommo sync is unchanged.
                from tenant_kommo_local_state import enabled as local_actions_enabled
                use_catalog = not local_actions_enabled(profile['tenant_id'])
                if use_catalog and search and result.get('source') == 'kommo' and 'tasks' in result:
                    names = await titles.names(str(profile['tenant_id']))
                    matched = [key for key, name in names.items() if search.casefold() in name.casefold()]
                    if matched:
                        result = await record_read_io.run(read_flow, profile, type_ids=matched, **options)
                if use_catalog:
                    await titles.enrich(profile['tenant_id'], result)
                return web.json_response({'success': True, **result}, headers={'Cache-Control': 'no-store'})
            if 'expected_tenant_id' in params:
                profile = await record_read_io.run(current_profile, profile or {})
        except TaskFlowError as exc:
            return flow_error(exc)
        except CapacityUnavailable:
            raise
        except Exception:
            context.logger.exception('Task flow read unavailable')
            return flow_error(TaskFlowError('task_unavailable', 503))
        if not _can_use_tasks(context, profile):
            return web.json_response({"success": False, "error": "Tapşırıqlar üçün icazəniz yoxdur."}, status=403)
        should_refresh = str(request.rel_url.query.get("refresh") or "").lower() in {"1", "true", "yes"}
        sync_error = ""
        if should_refresh:
            try:
                await context.sync_crm(
                    profile, include_tasks=True,
                    force_full=str(request.rel_url.query.get("full") or "") == "1",
                )
            except context.platform_error as exc:
                sync_error = str(exc)
            except Exception:
                context.logger.exception("Tenant CRM task sync failed: tenant=%s", profile["tenant_id"])
                sync_error = "Kommo tapşırıqları yenilənmədi. Son saxlanmış siyahı göstərilir."
        rows = await record_read_io.run(
            context.list_tasks, tenant_id=profile["tenant_id"], limit=200,
            scope=context.policy(profile).kommo_task_scope(),
        )
        return web.json_response({"success": True, "tasks": rows, "stale": bool(sync_error), "warning": sync_error})

    @with_capacity_response
    async def options(request: web.Request) -> web.Response:
        profile = await session_io.run(context.member, request)
        if not profile:
            return flow_error(TaskFlowError('task_forbidden', 403))
        try:
            profile, params = await fresh_external(request, profile)
            if params.get('flow') == '1':
                if params.get('source') not in (None, 'kommo') or params.get('task_id') or params.get('request_id'):
                    raise TaskFlowError('task_invalid_query')
                result = await record_read_io.run(external_options, profile)
                return web.json_response({'success': True, **result}, headers={'Cache-Control': 'no-store'})
        except TaskFlowError as exc:
            return flow_error(exc)
        except Exception:
            context.logger.exception('Task flow options unavailable')
            return flow_error(TaskFlowError('task_unavailable', 503))
        if not _can_use_tasks(context, profile):
            return web.json_response({"success": False, "error": "İcazə yoxdur."}, status=403)
        try:
            profiles = await record_read_io.run(context.executor_profiles, profile)
            executors = []
            for person in profiles:
                if not context.policy(person).allows("tasks"):
                    continue
                personal = context.policy(person).kommo_pipeline_scope()
                names = {str(row["pipeline_id"]): row.get("name") or ""
                         for row in (person.get("workflow") or {}).get("pipelines", [])}
                personal = [{**row, "name": names.get(str(row["pipeline_id"]), "")} for row in personal]
                executors.append({
                    "id": person["telegram_id"], "name": person.get("display_name") or "Əməkdaş",
                    "role": person["role"],
                    "pipelines": personal if person["role"] in {"manager", "owner", "admin"} else [],
                })
            rows = []
            if not TenantPolicy(profile).legacy_crm_view_restricted():
                rows, _ = await record_read_io.run(
                    context.list_deals, tenant_id=profile["tenant_id"],
                scope=context.policy(profile).kommo_pipeline_scope(), limit=200,
                creator_id=context.policy(profile).kommo_user_id() or None,
                )
            deals = [{"id": row["kommo_lead_id"], "name": row["name"], "pipeline_id": row["pipeline_id"]}
                     for row in rows]
            return web.json_response({"success": True, "executors": executors, "deals": deals})
        except CapacityUnavailable:
            raise
        except Exception:
            context.logger.exception("Tenant task options failed: tenant=%s", profile["tenant_id"])
            return web.json_response({"success": False, "error": "Tapşırıq ayarları yüklənmədi."}, status=500)

    @with_capacity_response
    async def create(request: web.Request) -> web.Response:
        profile = await session_io.run(context.member, request)
        if not profile:
            return flow_error(TaskFlowError('task_forbidden', 403))
        try:
            profile, params = await fresh_external(request, profile)
        except TaskFlowError as exc:
            return flow_error(exc)
        except Exception:
            context.logger.exception('Task flow authority unavailable')
            return flow_error(TaskFlowError('task_unavailable', 503))
        if not _can_use_tasks(context, profile):
            return web.json_response({"success": False, "error": "İcazə yoxdur."}, status=403)
        if not _valid_write(request, context.origin):
            return web.json_response({"success": False, "error": "Sorğunun mənbəyi düzgün deyil."}, status=403)
        try:
            data = await _object_body(request)
            transport = context.crm_request
            if params.get('flow') == '1':
                if params.get('source') not in (None, 'kommo') or params.get('task_id') or params.get('request_id'):
                    raise TaskFlowError('task_invalid_query')
                profile, transport = await guarded_transport(profile, data.get('executor_id'))
            result = await context.create_task(profile, data, transport)
            if params.get('flow') == '1':
                # The service commits provider success before optional cache/audit.
                # A failed readback must never turn that receipt into a failed write.
                command = dict(source='kommo', request_id=str(data.get('request_id') or ''),
                    state='approval_pending' if result.get('approval_pending') is True else
                          'created' if result.get('task_id') else 'unknown',
                    task_id=str(result['task_id']) if result.get('task_id') else None,
                    task=None, cache_state='unavailable' if result.get('task_id') else 'not_applicable')
                try:
                    saved = await record_read_io.run(read_flow, profile, source='kommo', request_id=data.get('request_id'))
                    if saved['command']['state'] != 'not_confirmed':
                        command = saved['command']
                except Exception:
                    context.logger.warning('Task receipt readback unavailable: tenant=%s', profile['tenant_id'])
                result = {**result, 'command': command}
            return web.json_response({"success": True, **result})
        except TaskFlowError as exc:
            return flow_error(exc)
        except TaskCommandUnavailable:
            return flow_error(TaskFlowError('task_unavailable', 503))
        except context.pending_error as exc:
            return web.json_response({"success": False, "error": str(exc), "retry_same_request": True}, status=409)
        except (ValueError, context.platform_error) as exc:
            return web.json_response({"success": False, "error": str(exc)}, status=400)
        except Exception:
            context.logger.exception("Tenant task create failed: tenant=%s", profile["tenant_id"])
            return web.json_response({"success": False, "error": "Nəticə təsdiqlənmədi. Eyni sorğu ilə yenidən yoxlayın; yeni tapşırıq yaratmayın."}, status=500)

    @with_capacity_response
    async def complete(request: web.Request) -> web.Response:
        profile = await session_io.run(context.member, request)
        if not profile:
            return flow_error(TaskFlowError('task_forbidden', 403))
        try:
            profile, params = await fresh_external(request, profile)
        except TaskFlowError as exc:
            return flow_error(exc)
        except Exception:
            context.logger.exception('Task flow authority unavailable')
            return flow_error(TaskFlowError('task_unavailable', 503))
        if not _valid_write(request, context.origin):
            return web.json_response({"success": False, "error": "Sorğunun mənbəyi düzgün deyil."}, status=403)
        try:
            body = await _object_body(request)
            retained = 'retained_revision' in body
            if not retained and not _can_use_tasks(context, profile):
                return web.json_response({'success': False, 'error': 'İcazə yoxdur.'}, status=403)
            transport = context.crm_request
            if retained:
                if request.headers.get('Origin', '').rstrip('/') != context.origin.rstrip('/'):
                    raise TaskFlowError('task_forbidden', 403)
                # Deliberately route to code that cannot use the provider.
                if params.get('flow') != '1' or params.get('source') != 'kommo' or params.get('task_id') or params.get('request_id'):
                    raise TaskFlowError('task_invalid_query')
                async def deny_provider(*_args, **_kwargs):
                    raise TaskFlowError('task_forbidden', 403)
                transport = deny_provider
            elif params.get('flow') == '1':
                if params.get('source') not in (None, 'kommo') or params.get('task_id') or params.get('request_id'):
                    raise TaskFlowError('task_invalid_query')
                profile, transport = await guarded_transport(profile)
            result = await context.complete_task(profile, body, transport)
            return web.json_response({"success": True, **result})
        except TaskFlowError as exc:
            return flow_error(exc)
        except TaskCommandUnavailable:
            return flow_error(TaskFlowError('task_unavailable', 503))
        except context.pending_error as exc:
            return web.json_response({"success": False, "error": str(exc), "retry_same_request": True}, status=409)
        except (ValueError, context.platform_error) as exc:
            return web.json_response({"success": False, "error": str(exc)}, status=400)
        except Exception:
            context.logger.exception("Tenant task completion failed: tenant=%s", profile["tenant_id"])
            return web.json_response({"success": False, "error": "Nəticə yoxlanmalıdır. Eyni sorğu ilə yoxlayın; yeni sorğu yaratmayın."}, status=500)

    @with_capacity_response
    async def approvals(request: web.Request) -> web.Response:
        profile = await session_io.run(context.member, request)
        policy = context.policy(profile) if profile else None
        if not policy or not policy.privileged or not policy.allows("tasks"):
            return web.json_response({"success": False, "error": "Təsdiq üçün icazəniz yoxdur."}, status=403)
        try:
            if request.method == "GET":
                page = await asyncio.to_thread(
                    context.approval_page, profile, limit=request.rel_url.query.get("limit", 50),
                    cursor=request.rel_url.query.get("cursor", ""),
                )
                return web.json_response({"success": True, **page}, headers={"Cache-Control": "no-store"})
            if not _valid_write(request, context.origin):
                return web.json_response({"success": False, "error": "Sorğunun mənbəyi düzgün deyil."}, status=403)
            result = await context.decide_approval(profile, await _object_body(request), context.crm_request)
            return web.json_response({"success": True, **result})
        except TaskFlowError as exc:
            return flow_error(exc)
        except TaskCommandUnavailable:
            return flow_error(TaskFlowError('task_unavailable', 503))
        except context.pending_error as exc:
            return web.json_response({"success": False, "error": str(exc), "retry_same_request": True}, status=409)
        except (ValueError, context.platform_error) as exc:
            return web.json_response({"success": False, "error": str(exc)}, status=400)
        except Exception:
            context.logger.exception("Tenant task approval failed: tenant=%s", profile["tenant_id"])
            return web.json_response({"success": False, "error": "Nəticə yoxlanmalıdır. Yeni sorğu yaratmayın."}, status=500)

    return {"tasks": tasks, "options": options, "create": create, "complete": complete, "approvals": approvals}
