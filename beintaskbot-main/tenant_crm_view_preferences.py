"""Shared personal CRM source storage. No grants or resource access are changed."""
from tenant_platform_core import _json, TenantPlatformError


def validate_source(value, message='Tapşırıq mənbəyi düzgün deyil.'):
    if not isinstance(value, str) or value not in ('native', 'kommo'):
        raise TenantPlatformError(message)
    return value


TASK_STATUSES = ('all', 'open', 'completed')
DEAL_MODES = ('kanban', 'table')


def source_preferences(*, kind, tenant_id, actor_id, policy, allowed, connect, source=None, status=None, mode=None,
                       invalid_message='Tapşırıq mənbəyi düzgün deyil.',
                       forbidden_message='Tapşırıq mənbəyi üçün icazə yoxdur.'):
    # Static allowlist: callers cannot choose an arbitrary member policy subkey.
    key = {'tasks': 'task_view', 'deals': 'deal_view'}[kind]
    if not allowed:
        raise TenantPlatformError(forbidden_message)
    existing = policy.member_settings.get(key)
    if not isinstance(existing, dict):
        existing = {}
    saved = existing.get('source')
    choices = ('native', 'kommo', 'all')
    if not isinstance(saved, str) or saved not in choices:
        saved = 'all' if kind == 'deals' else 'native'
    result = {'source': saved}
    updates = {}
    if source is not None:
        if source != 'all':
            source = validate_source(source, invalid_message)
        if source not in allowed:
            raise TenantPlatformError(forbidden_message)
        updates['source'] = source
    if kind == 'tasks':
        saved_status = existing.get('status')
        result['status'] = saved_status if saved_status in TASK_STATUSES else 'open'
        if status is not None:
            if status not in TASK_STATUSES:
                raise TenantPlatformError('Tapşırıq vəziyyəti düzgün deyil.')
            updates['status'] = status
    if kind == 'deals':
        saved_mode = existing.get('mode')
        result['mode'] = saved_mode if saved_mode in DEAL_MODES else 'kanban'
        if mode is not None:
            if mode not in DEAL_MODES:
                raise TenantPlatformError('Sövdələşmə görünüşü düzgün deyil.')
            updates['mode'] = mode
    if updates:
        actor_key = str(int(actor_id))
        value = _json(updates)
        with connect() as conn:
            with conn.cursor() as cur:
                # Atomic personal subkey update, preserving every grant and user.
                cur.execute('''INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
                    VALUES(%s::uuid,'members',jsonb_build_object(%s::text,jsonb_build_object(%s::text,%s::jsonb)),%s)
                    ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=jsonb_set(
                        jsonb_set(saas_tenant_workflow_policies.value,ARRAY[%s::text]::text[],
                            COALESCE(saas_tenant_workflow_policies.value->(%s::text),'{}'::jsonb),TRUE),
                        ARRAY[%s::text,%s::text]::text[],
                        CASE WHEN jsonb_typeof(saas_tenant_workflow_policies.value #> ARRAY[%s::text,%s::text]) = 'object'
                             THEN saas_tenant_workflow_policies.value #> ARRAY[%s::text,%s::text]
                             ELSE '{}'::jsonb END || %s::jsonb,TRUE),
                        updated_by=%s,updated_at=now()''',
                    (tenant_id, actor_key, key, value, int(actor_id), actor_key, actor_key,
                     actor_key, key, actor_key, key, actor_key, key, value, int(actor_id)))
            conn.commit()
    return {**result, **updates}
