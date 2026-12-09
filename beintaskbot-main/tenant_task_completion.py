"""Tenant-scoped task completion, independent of deal stages and finances."""
import asyncio
import hashlib
import json
import logging
import re
import uuid
from datetime import datetime, timezone

from tenant_policy import TenantPolicy, positive_id
from tenant_platform import TenantPlatformError, get_crm_task, get_crm_deal, upsert_crm_tasks, append_audit_event
from tenant_task_commands import TaskCommandStore, TaskCommandPending
from tenant_tasks import in_scope, KommoRequest


def normalize_completion_input(data: dict) -> dict:
    try:
        request_id = str(uuid.UUID(str(data.get('request_id', ''))))
    except (ValueError, TypeError) as exc:
        raise TenantPlatformError('Sorğu kodu düzgün deyil.') from exc
    task_id = positive_id(data.get('task_id'))
    result = str(data.get('result_text') or '').strip()
    if not 0 < task_id < 2**63 or not result or len(result) > 3500:
        raise TenantPlatformError('Tapşırıq və nəticə mətni tələb olunur (maksimum 3500 simvol).')
    payload = {'operation': 'complete', 'request_id': request_id, 'task_id': task_id, 'result_text': result}
    if 'retained_revision' in data:
        revision = data['retained_revision']
        if not isinstance(revision, str) or not re.fullmatch('[a-f0-9]{64}', revision):
            raise TenantPlatformError('Tapşırığın cari versiyası düzgün deyil.')
        payload['retained_revision'] = revision
    if 'linked_deal_stage' in data:
        from tenant_task_deal_stage import normalize
        from tenant_task_flow import TaskFlowError
        if 'retained_revision' not in payload:
            raise TaskFlowError('board_source_sync_required',409)
        try:
            payload['linked_deal_stage']=normalize(data['linked_deal_stage'])
        except (ValueError,TypeError):
            raise TaskFlowError('board_invalid_request') from None
    return payload


async def authorize_task(profile: dict, task: dict, request: KommoRequest, *, live: bool) -> None:
    """Never use the shared Kommo responsible user as employee authority."""
    policy = TenantPolicy(profile)
    if not policy.allows('tasks'):
        raise TenantPlatformError('Tapşırıqlar üçün icazəniz yoxdur.')
    scope = policy.task_scope()
    if scope['kind'] == 'all':
        return
    if scope['kind'] == 'marker' and scope['marker'] in str(task.get('text') or ''):
        return
    if scope['kind'] == 'pipelines':
        lead_id = (positive_id(task.get('entity_id')) if task.get('entity_type') in ('leads', 2, '2') else 0) if live else positive_id(task.get('kommo_lead_id'))
        if lead_id:
            lead = (await request(str(profile['tenant_id']), 'GET', f'leads/{lead_id}') if live else
                    await asyncio.to_thread(get_crm_deal, tenant_id=str(profile['tenant_id']), kommo_lead_id=lead_id))
            if lead and in_scope(policy, lead) and (not live or positive_id(lead.get('id')) == lead_id):
                return
    raise TenantPlatformError('Bu tapşırıq üçün icazəniz yoxdur.')


async def complete_task(profile: dict, data: dict, request: KommoRequest, *, reviewer: dict | None = None) -> dict:
    policy = TenantPolicy(profile)
    retained = 'retained_revision' in data
    if not retained and not policy.allows('tasks'):
        raise TenantPlatformError('Tapşırıqlar üçün icazəniz yoxdur.')
    if reviewer is not None:
        authority = TenantPolicy(reviewer)
        if (str(reviewer.get('tenant_id')) != str(profile.get('tenant_id'))
                or not authority.privileged or not authority.allows('tasks')):
            raise TenantPlatformError('Təsdiq üçün icazəniz yoxdur.')
    payload = normalize_completion_input(data)
    tenant, actor_id = str(profile['tenant_id']), int(profile['telegram_id'])
    from tenant_kommo_local_state import enabled
    if retained:
        from tenant_task_flow import TaskFlowError
        from tenant_kommo_task_offline import _task_scope
        # The browser profile must be current, but this is only an early
        # deny: the transaction repeats authority on the exact cached task.
        if not policy.kommo_task_access() or any(not _task_scope(policy, action, tenant) for action in ('view', 'update')):
            raise TaskFlowError('task_forbidden', 403)
        if not enabled(tenant):
            raise TaskFlowError('board_source_sync_required', 409)
        return await asyncio.to_thread(complete_locally, profile, payload, reviewer)
    if enabled(tenant):
        return await asyncio.to_thread(complete_locally, profile, payload, reviewer)
    cached = await asyncio.to_thread(get_crm_task, tenant_id=tenant, kommo_task_id=payload['task_id'])
    if not cached or str(cached.get('tenant_id')) != tenant:
        raise TenantPlatformError('Tapşırıq tapılmadı. Siyahını yeniləyin.')
    await authorize_task(profile, cached, request, live=False)
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    store = await asyncio.to_thread(TaskCommandStore, tenant, actor_id, payload['request_id'], fingerprint)
    try:
        await asyncio.to_thread(store.lock_task, payload['task_id'])
        # The task may have been physically purged between the first cached
        # read and the task command lock. Do not use or replay that old row.
        fresh_cached = await asyncio.to_thread(get_crm_task, tenant_id=tenant, kommo_task_id=payload['task_id'])
        if not fresh_cached:
            raise TenantPlatformError('Tapşırıq tapılmadı. Siyahını yeniləyin.')
        cached = fresh_cached
        if store.state.get('step') == 'done':
            return store.state['result']
        if store.state.get('step') == 'rejected':
            raise TenantPlatformError('Tamamlama sorğusu administrator tərəfindən rədd edilib.')
        if store.state.get('step') == 'task_completing':
            raise TaskCommandPending('Kommo nəticəsini administrator yoxlamalıdır. Sorğu: ' + payload['request_id'])
        if (store.state.get('completion_input') or {}).get('local_kommo_binding'):
            raise TenantPlatformError('CRM-də yerli tamamlama hazırda əlçatan deyil.')
        if reviewer is not None and not store.state.get('completion_input'):
            raise TenantPlatformError('Tamamlama təsdiqi tapılmadı.')
        live_task = await request(tenant, 'GET', f"tasks/{payload['task_id']}")
        if positive_id(live_task.get('id')) != payload['task_id']:
            raise TenantPlatformError('Kommo tapşırığı tapılmadı.')
        if live_task.get('entity_type') in ('leads', 2, '2') and positive_id(live_task.get('entity_id')):
            await asyncio.to_thread(store.lock_deal, positive_id(live_task['entity_id']))
        await authorize_task(profile, live_task, request, live=True)
        if live_task.get('is_completed'):
            result = {'task_id': payload['task_id'], 'completed': True, 'already_completed': True}
        else:
            await asyncio.to_thread(store.check_task_completion, payload['task_id'])
            requires_review = not policy.privileged and policy.requires_task_approval(
                creator_id=actor_id, executor_id=actor_id, completion=True)
            if reviewer is None and (requires_review or store.state.get('step') == 'waiting_approval'):
                if not store.state:
                    await asyncio.to_thread(store.save, {'step': 'waiting_approval',
                        'approval': {'status': 'pending', 'kind': 'completion'},
                        'completion_input': {**payload, 'text': str(cached.get('text') or ''),
                                             'executor_id': actor_id, 'lead_id': positive_id(cached.get('kommo_lead_id'))}})
                return {'approval_pending': True, 'request_id': payload['request_id'],
                        'warning': 'Tamamlama administrator təsdiqinə göndərildi.'}
            state = {'step': 'task_completing', 'completion_input': {**payload,
                     'text': str(cached.get('text') or ''), 'executor_id': actor_id,
                     'lead_id': positive_id(cached.get('kommo_lead_id'))}}
            if reviewer is not None:
                state['approval'] = {'status': 'approved', 'kind': 'completion', 'reviewer_id': int(reviewer['telegram_id'])}
            else:
                # If the provider response is lost, administrators can inspect
                # this checkpoint in the same queue without blindly replaying it.
                state['approval'] = {'status': 'not_required', 'kind': 'completion'}
            await asyncio.to_thread(store.save, state)
            response = await request(tenant, 'PATCH', f"tasks/{payload['task_id']}",
                                     json_body={'is_completed': True, 'result': {'text': payload['result_text']}})
            if positive_id(response.get('id')) != payload['task_id']:
                raise TaskCommandPending('Kommo nəticəsini administrator yoxlamalıdır. Sorğu: ' + payload['request_id'])
            live_task = {**live_task, **response, 'is_completed': True, 'result': {'text': payload['result_text']}}
            result = {'task_id': payload['task_id'], 'completed': True}
        final_state = {'step': 'done', 'result': result}
        if reviewer is not None:
            final_state['approval'] = {'status': 'approved', 'kind': 'completion', 'reviewer_id': int(reviewer['telegram_id'])}
        await asyncio.to_thread(store.save, final_state)
        due = positive_id(live_task.get('complete_till'))
        await asyncio.to_thread(upsert_crm_tasks, tenant_id=tenant, tasks=[{
            'kommo_task_id': payload['task_id'],
            'kommo_lead_id': positive_id(live_task.get('entity_id')) if live_task.get('entity_type') in ('leads', 2, '2') else 0,
            'text': str(live_task.get('text') or ''), 'completed': True,
            'due_at': datetime.fromtimestamp(due, timezone.utc).isoformat() if due else None,
            'responsible_id': positive_id(live_task.get('responsible_user_id')), 'raw': live_task}])
        await asyncio.to_thread(append_audit_event, tenant_id=tenant, actor_telegram_id=actor_id,
            action='task_completed', entity_type='kommo_task', entity_id=str(payload['task_id']),
            payload={**result, 'request_id': payload['request_id'],
                     'reviewer_id': int(reviewer['telegram_id']) if reviewer else None})
        return result
    except Exception as exc:
        if store.state.get('step') == 'done':
            logging.getLogger(__name__).exception('Task completed but cache/audit failed: tenant=%s request=%s', tenant, payload['request_id'])
            return {**store.state['result'], 'warning': 'Tapşırıq tamamlandı. Siyahını yeniləyin.'}
        if store.state.get('step') == 'task_completing':
            raise TaskCommandPending('Kommo nəticəsini yoxlayın. Təkrar tamamlamayın. Sorğu: ' + payload['request_id']) from exc
        raise
    finally:
        await asyncio.to_thread(store.close)


def complete_locally(profile: dict, payload: dict, reviewer: dict | None = None) -> dict:
    """Complete an observed Kommo task in CRM only, without a provider request."""
    from tenant_crm_queries import task_filters
    from tenant_crm_relation_identity import current_binding, kommo_connected
    from tenant_kommo_board_provenance import require, revisions
    from tenant_kommo_retained_task_completion import authority as retained_authority, completion_revision
    from tenant_kommo_local_state import audit, enabled, read, write
    from tenant_task_flow import TaskFlowError, _profiles

    tenant, actor = str(profile['tenant_id']), int(profile['telegram_id'])
    task_id = payload['task_id']
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    store = TaskCommandStore(tenant, actor, payload['request_id'], fingerprint)
    try:
        store.lock_task(task_id)
        step = store.state.get('step')
        # A pre-existing remote attempt may already have acted. Do not turn it
        # into a local success or resubmit it to the provider.
        if step == 'task_completing':
            raise TaskCommandPending('Kommo nəticəsini administrator yoxlamalıdır. Sorğu: ' + payload['request_id'])
        if step == 'rejected':
            raise TenantPlatformError('Tamamlama sorğusu administrator tərəfindən rədd edilib.')
        saved_input = store.state.get('completion_input') or {}
        if step == 'waiting_approval' and not saved_input.get('local_kommo_binding'):
            raise TenantPlatformError('Əvvəlki Kommo təsdiq sorğusunu bağlayın və yeni sorğu göndərin.')
        if reviewer is not None and step not in ('waiting_approval', 'done'):
            raise TenantPlatformError('Tamamlama təsdiqi tapılmadı.')

        if reviewer is not None:
            # This migration can commit on first use. Run it before taking
            # authority locks or changing the overlay.
            from tenant_task_decision_schema import ensure_schema
            ensure_schema(store.conn)
            store.conn.commit()
        with store.conn.cursor() as cur:
            binding = current_binding(cur, tenant)
            retained = 'retained_revision' in payload
            if retained:
                if binding or kommo_connected(cur, tenant) or not enabled(tenant):
                    raise TaskFlowError('board_source_sync_required', 409)
            elif not binding:
                raise TaskFlowError('board_source_sync_required', 409)
            current, people = _profiles(cur, tenant, actor, everyone=reviewer is not None)
            policy = TenantPolicy(current)
            if not retained and not policy.allows('tasks'):
                raise TaskFlowError('task_forbidden', 403)
            if reviewer is not None:
                fresh_reviewer = people.get(int(reviewer['telegram_id']))
                authority = TenantPolicy(fresh_reviewer or {})
                if not fresh_reviewer or fresh_reviewer.get('active') is not True or not authority.privileged or not authority.allows('tasks'):
                    raise TaskFlowError('task_forbidden', 403)
            proof = cache_digest = None
            if retained:
                cached, (binding, proof, existing, _), cache_digest = retained_authority(cur, current, task_id)
            else:
                require(cur, binding, 'tasks', task_id, None, allow_latest=True)
                where, values = task_filters(tenant_id=tenant)
                cur.execute('SELECT kommo_task_id,kommo_lead_id,text,completed FROM saas_crm_tasks WHERE '
                            + where + ' AND kommo_task_id=%s', [*values, task_id])
                cached = cur.fetchone()
                if not cached:
                    raise TaskFlowError('task_not_found', 404)
                scope = policy.task_scope()
                allowed = scope['kind'] == 'all' or (scope['kind'] == 'marker' and scope['marker'] in str(cached['text'] or ''))
                lead_id = positive_id(cached['kommo_lead_id'])
                if scope['kind'] == 'pipelines' and lead_id:
                    cur.execute('''SELECT pipeline_id,status_id,raw FROM saas_crm_deals
                        WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL FOR SHARE''', (tenant, lead_id))
                    lead = cur.fetchone()
                    allowed = bool(lead and in_scope(policy, lead)
                        and str(lead_id) in revisions(cur, tenant, 'leads', [lead_id], binding, {str(lead_id): lead['raw']}, lock_proof=True))
                if not allowed:
                    raise TaskFlowError('task_forbidden', 403)
                existing = read(cur, binding, 'tasks', task_id) or {}
            identity = [binding.account_id, binding.connection_generation]
            if (saved_input.get('local_kommo_binding', identity) != identity or
                    retained and saved_input.get('retained_source_proof', proof) != proof):
                raise TaskFlowError('board_source_sync_required', 409)
            if retained:
                lead_id = positive_id(cached['kommo_lead_id'])
                if step != 'done' and completion_revision(current, cached, binding, proof, existing) != payload['retained_revision']:
                    raise TaskFlowError('board_conflict', 409)
            if step == 'done':
                return store.state['result']

            result = {'task_id': str(task_id) if task_id > 2**53 - 1 else task_id,
                      'completed': True, 'local_only': True}
            if existing.get('completed') is True or cached['completed']:
                if payload.get('linked_deal_stage'):
                    raise TaskFlowError('board_task_completed',409)
                result['already_completed'] = True
            pending = {**payload, 'text': str(cached['text'] or ''), 'executor_id': actor,
                       'lead_id': lead_id, 'local_kommo_binding': identity}
            if retained:
                pending['retained_source_proof'] = proof
            if not result.get('already_completed'):
                store.check_task_completion(task_id)
                review_required = not policy.privileged and policy.requires_task_approval(
                    creator_id=actor, executor_id=actor, completion=True)
                if reviewer is None and (review_required or step == 'waiting_approval'):
                    if step != 'waiting_approval':
                        store.save({'step': 'waiting_approval', 'completion_input': pending,
                                    'approval': {'status': 'pending', 'kind': 'completion'}})
                    return {'approval_pending': True, 'request_id': payload['request_id'], 'local_only': True}
                completion = {'completed': True, 'result_text': payload['result_text']}
                if retained:
                    completion.update(completion_cache_sha256=cache_digest, completion_source_revision=proof)
                write(cur, binding, 'tasks', task_id, {**existing, **completion} if retained else completion)
                if payload.get('linked_deal_stage'):
                    from tenant_task_deal_stage import apply_retained
                    result['deal_stage_change']=apply_retained(
                        cur,current,str(task_id),binding,cached['raw'],payload['linked_deal_stage'])
                audit(cur, binding, actor, 'task_completed_locally', 'kommo_task', task_id,
                      {**result, 'request_id': payload['request_id'],
                       'reviewer_id': int(reviewer['telegram_id']) if reviewer else None})
            final_state = {'step': 'done', 'result': result, 'completion_input': pending}
            if reviewer is not None:
                final_state['approval'] = {'status': 'approved', 'kind': 'completion',
                                           'reviewer_id': int(reviewer['telegram_id'])}
            # save() commits the local overlay, audit, receipt and any approval
            # decision notification together on this same dedicated connection.
            store.save(final_state, decision_schema_prepared=reviewer is not None)
            return result
    finally:
        store.close()
