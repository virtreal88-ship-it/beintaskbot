"""Read-only HTTP boundary for tenant CRM deals and sync status."""
from collections.abc import Callable
from dataclasses import dataclass
import re

from aiohttp import web
from worker_crm_capacity import CapacityUnavailable, record_read_io, session_io, with_capacity_response
from tenant_crm_request_context import require_expected_context, CRMContextError


@dataclass(frozen=True)
class DealApiContext:
    member: Callable[..., dict | None]
    policy: Callable[[dict], object]
    sync_crm: Callable[..., object]
    sync_status: Callable[[str, list[str]], list]
    list_deals: Callable[..., tuple[list, int]]
    get_deal: Callable[..., dict | None]
    platform_error: type[Exception]
    logger: object
    deal_details: Callable[..., object] | None = None
    linked_contacts: Callable[..., list] | None = None
    last_notes: Callable[..., list] | None = None


def _deal_access(context: DealApiContext, profile: dict | None) -> bool:
    if not profile:
        return False
    policy = context.policy(profile)
    return policy.kommo_access()


def handlers(context: DealApiContext) -> dict[str, Callable]:
    def context_error(request, profile):
        # member() resolves the current server session and fresh membership.
        # Intent is optional for legacy clients, but an incomplete/mismatched
        # pair must never enqueue a read for a newly switched account.
        try:
            require_expected_context(request, profile)
        except CRMContextError as exc:
            return web.json_response({'success': False, 'error': exc.code},
                                     status=exc.status, headers={'Cache-Control': 'no-store'})
        return None

    @with_capacity_response
    async def sync_status(request: web.Request) -> web.Response:
        profile = await session_io.run(context.member, request)
        policy = context.policy(profile or {})
        resources = []
        if policy.kommo_access() or policy.can_read_legacy_crm():
            resources.append("leads")
        if policy.allows("tasks"):
            resources.append("tasks")
        if not profile or not resources:
            return web.json_response({"success": False, "error": "İcazə yoxdur."}, status=403)
        denied = context_error(request, profile)
        if denied is not None:
            return denied
        try:
            jobs = await record_read_io.run(context.sync_status, str(profile["tenant_id"]), resources)
            return web.json_response({"success": True, "jobs": jobs})
        except CapacityUnavailable:
            raise
        except Exception:
            context.logger.error("Tenant CRM sync status unavailable")
            return web.json_response({"success": False, "error": "Sinxronizasiya vəziyyəti alınmadı."}, status=503)

    @with_capacity_response
    async def deals(request: web.Request) -> web.Response:
        profile = await session_io.run(context.member, request)
        if not _deal_access(context, profile):
            return web.json_response({"success": False, "error": "Sövdələşmələr üçün icazəniz yoxdur."}, status=403)
        denied = context_error(request, profile)
        if denied is not None:
            return denied
        internal_pipeline = request.rel_url.query.get('native_placement_pipeline')
        if internal_pipeline is not None and (not re.fullmatch(r'[a-zA-Z0-9_-]{1,120}',internal_pipeline)
                or not context.policy(profile).allows_action('deals','view')):
            return web.json_response({'success':False,'error':'invalid_native_pipeline'},status=400)
        should_refresh = internal_pipeline is None and str(request.rel_url.query.get("refresh") or "").lower() in {"1", "true", "yes"}
        sync_error = ""
        if should_refresh:
            try:
                await context.sync_crm(
                    profile, include_tasks=False,
                    force_full=str(request.rel_url.query.get("full") or "") == "1",
                )
            except context.platform_error as exc:
                sync_error = str(exc)
            except Exception:
                context.logger.exception("Tenant CRM deal sync failed: tenant=%s", profile["tenant_id"])
                sync_error = "Kommo məlumatları yenilənmədi. Son saxlanmış siyahı göstərilir."
        from tenant_new_company_priority import settings as company_priority_settings
        values = request.rel_url.query
        try:
            pipeline_ids = [int(value) for value in values.getall("pipeline_id", [])]
            status_ids = [int(value) for value in values.getall("status_id", [])]
            limit, offset = int(values.get("limit") or 100), int(values.get("offset") or 0)
        except ValueError:
            return web.json_response({"success": False, "error": "Filtr düzgün deyil."}, status=400)
        rows, total = await record_read_io.run(
            context.list_deals, tenant_id=profile["tenant_id"], search=str(values.get("search") or ""),
            pipeline_ids=pipeline_ids, status_ids=status_ids, limit=limit, offset=offset,
            scope=context.policy(profile).kommo_pipeline_scope(),
            creator_id=context.policy(profile).kommo_user_id(),
            **({'native_placement_pipeline':internal_pipeline} if internal_pipeline is not None else {}),
            **({'search_actor_id': profile.get('telegram_id')} if str(values.get('search') or '').strip() else {}),
            **({'priority_actor_id': profile['telegram_id']} if company_priority_settings(profile)['enabled'] else {}),
        )
        if context.linked_contacts and rows:
            rows=await record_read_io.run(context.linked_contacts,profile,rows)
        if context.last_notes and rows:
            try:
                rows=await record_read_io.run(context.last_notes,profile,rows)
            except CapacityUnavailable:
                pass  # The board remains available without optional previews.
            except Exception:
                context.logger.warning("Kommo deal note preview unavailable")
        from tenant_kommo_native_placement import for_profile
        rows=[for_profile(profile,row) for row in rows]
        return web.json_response({"success": True, "deals": rows, "total": total,
                                  "stale": bool(sync_error), "warning": sync_error}, headers={'Cache-Control': 'no-store'})

    @with_capacity_response
    async def deal(request: web.Request) -> web.Response:
        profile = await session_io.run(context.member, request)
        if not _deal_access(context, profile):
            return web.json_response({"success": False, "error": "Sövdələşmə üçün icazəniz yoxdur."}, status=403)
        denied = context_error(request, profile)
        if denied is not None:
            return denied
        try:
            lead_id = int(request.rel_url.query.get("lead_id") or 0)
        except ValueError:
            lead_id = 0
        if not 0 < lead_id < 2**63:
            return web.json_response({"success": False, "error": "Sövdələşmə seçilməyib."}, status=400)
        from tenant_new_company_priority import settings as company_priority_settings
        priority_enabled = company_priority_settings(profile)['enabled']
        if request.query.get('board_row') == '1':
            values = request.rel_url.query
            if not {'expected_tenant_id', 'expected_user_id'} <= values.keys():
                return web.json_response({'success': False, 'error': 'context_changed'}, status=409)
            pipeline = values.get('native_placement_pipeline')
            policy = context.policy(profile)
            if pipeline is not None and (not re.fullmatch(r'[a-zA-Z0-9_-]{1,120}',pipeline)
                    or not policy.allows_action('deals', 'view')):
                return web.json_response({'success': False, 'error': 'invalid_native_pipeline'}, status=400)
            search = str(values.get('search') or '')[:160]
            rows, _ = await record_read_io.run(context.list_deals, tenant_id=profile['tenant_id'], search=search,
                scope=policy.kommo_pipeline_scope(), creator_id=policy.kommo_user_id(),
                limit=1, lead_id=lead_id, native_placement_pipeline=pipeline,
                search_actor_id=profile.get('telegram_id') if search.strip() else None,
                **({'priority_actor_id': profile['telegram_id']} if priority_enabled else {}))
            if context.linked_contacts and rows:
                rows = await record_read_io.run(context.linked_contacts, profile, rows)
            if context.last_notes and rows:
                try:
                    rows = await record_read_io.run(context.last_notes, profile, rows)
                except CapacityUnavailable:
                    pass
                except Exception:
                    context.logger.warning('Kommo deal note preview unavailable')
            from tenant_kommo_native_placement import for_profile
            return web.json_response({'success': True, 'deal': for_profile(profile, rows[0]) if rows else None},
                                     headers={'Cache-Control': 'no-store'})
        row = await record_read_io.run(
            context.get_deal, tenant_id=profile["tenant_id"], kommo_lead_id=lead_id)
        if not context.policy(profile).can_access_kommo_deal(row):
            return web.json_response({"success": False, "error": "Sövdələşmə seçilmiş siyahıda deyil."}, status=404)
        if context.deal_details:
            if request.rel_url.query.get('details') == '1':
                details = await context.deal_details(profile, row)
                return web.json_response({'success': True, 'details': details}, headers={'Cache-Control': 'no-store'})
            from tenant_kommo_deal_details import snapshot_fields
            row = {**row, **snapshot_fields(row)}
        from tenant_kommo_local_state import enabled
        if enabled(profile['tenant_id']):
            from tenant_kommo_local_deal import deal_projection
            row = await record_read_io.run(deal_projection, profile, row,
                **({'include_events':True} if request.query.get('feed')=='1' else {}))
        if priority_enabled:
            from tenant_crm_store import read_kommo_deal_company_badges
            row['new_companies'] = await record_read_io.run(read_kommo_deal_company_badges, profile, lead_id)
        from tenant_kommo_native_placement import for_profile
        return web.json_response({"success": True, "deal": for_profile(profile,row)}, headers={'Cache-Control': 'no-store'})

    return {"sync_status": sync_status, "deals": deals, "deal": deal}
