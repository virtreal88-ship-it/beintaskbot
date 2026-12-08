"""Shared personal CRM source storage. No grants or resource access are changed."""
import json
from tenant_platform_core import _json, TenantPlatformError


def validate_source(value, message='Tapşırıq mənbəyi düzgün deyil.'):
    if not isinstance(value, str) or value not in ('native', 'kommo'):
        raise TenantPlatformError(message)
    return value


TASK_STATUSES = ('all', 'open', 'completed')
DEAL_MODES = ('kanban', 'table')


def validate_native_stage_keys(value):
    if not isinstance(value, list) or len(value) > 500:
        raise TenantPlatformError('Mərhələ seçimi düzgün deyil.')
    result = []
    for key in value:
        if not isinstance(key, str) or len(key) > 512:
            raise TenantPlatformError('Mərhələ seçimi düzgün deyil.')
        try:
            pair = json.loads(key)
        except ValueError:
            raise TenantPlatformError('Mərhələ seçimi düzgün deyil.') from None
        if not isinstance(pair, list) or len(pair) != 2 or any(
                not isinstance(part, str) or not part or len(part) > 180 or not part.isprintable() for part in pair):
            raise TenantPlatformError('Mərhələ seçimi düzgün deyil.')
        result.append(json.dumps(pair, ensure_ascii=False, separators=(',', ':')))
    return list(dict.fromkeys(result))


def _deal_stage_key(value, allowed):
    message = 'Mərhələ seçimi düzgün deyil.'
    if value == '':
        return ''
    if not isinstance(value, str) or len(value) > 4096:
        raise TenantPlatformError(message)
    try:
        parts = json.loads(value)
    except (ValueError, RecursionError):
        raise TenantPlatformError(message) from None
    if not isinstance(parts, list) or len(parts) != 3:
        raise TenantPlatformError(message)
    source, pipeline_id, stage_id = parts
    if source not in ('native', 'kommo') or any(
            not isinstance(part, str) or not part or len(part) > 180 or not part.isprintable()
            for part in (pipeline_id, stage_id)):
        raise TenantPlatformError(message)
    if source not in allowed:
        raise TenantPlatformError('Sövdələşmə mənbəyi üçün icazə yoxdur.')
    if source == 'kommo' and any(
            len(part) > 18 or not part.isascii() or not part.isdecimal()
            for part in (pipeline_id, stage_id)):
        raise TenantPlatformError(message)
    return json.dumps(parts, ensure_ascii=False, separators=(',', ':'))


def _pipeline_source(value):
    if value == 'all':
        return 'all'
    if isinstance(value, str) and len(value) <= 190:
        source, separator, ident = value.partition('|')
        if separator and source in ('native', 'kommo') and ident and ident.isprintable():
            return source
    raise TenantPlatformError('Vərəq seçimi düzgün deyil.')


def source_preferences(*, kind, tenant_id, actor_id, policy, allowed, connect, source=None, status=None, mode=None,
                       hidden_native_stages=None, pipeline=None, stage_key=None,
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
        try:
            result['stage_key'] = _deal_stage_key(existing.get('stage_key', ''), allowed)
        except TenantPlatformError:
            result['stage_key'] = ''
        if stage_key is not None:
            updates['stage_key'] = _deal_stage_key(stage_key, allowed)
        if 'pipeline' in existing:
            try:
                selected = existing['pipeline']
                result['pipeline'] = selected if _pipeline_source(selected) in allowed else 'all'
            except TenantPlatformError:
                result['pipeline'] = 'all'
        if pipeline is not None:
            if _pipeline_source(pipeline) not in allowed:
                raise TenantPlatformError(forbidden_message)
            updates['pipeline'] = pipeline
        saved_mode = existing.get('mode')
        result['mode'] = saved_mode if saved_mode in DEAL_MODES else 'kanban'
        if mode is not None:
            if mode not in DEAL_MODES:
                raise TenantPlatformError('Sövdələşmə görünüşü düzgün deyil.')
            updates['mode'] = mode
        if 'native' in allowed:
            if 'hidden_native_stages' in existing:
                try:
                    result['hidden_native_stages'] = validate_native_stage_keys(existing['hidden_native_stages'])
                except TenantPlatformError:
                    result['hidden_native_stages'] = []
            if hidden_native_stages is not None:
                updates['hidden_native_stages'] = validate_native_stage_keys(hidden_native_stages)
        elif hidden_native_stages is not None:
            raise TenantPlatformError(forbidden_message)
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
