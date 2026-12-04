"""Separate company chat key; never read the global or news AI credential."""
import json
import re
from tenant_platform import _connect, _fernet
from tenant_chat_ai_schema import ensure_schema
from tenant_chat_ai_policy import configuration
from tenant_chat_ai_provider import list_models as provider_models, probe_model as provider_probe_model, check_realtime_model, check_voice_consent_phrase_read_access as provider_voice_consent_read_access
from tenant_ai_agent_access import tenant_status_allows_management
from tenant_linear_policy import TenantLinearError, identifier
from tenant_shared_integration_access import operation, admitted, principal


def authorize(cur, session, *, owner_only=False):
    """Allow current scoped management or the unchanged legacy owner/admin path."""
    from tenant_shared_integration_access import admitted, principal, current_role
    if admitted(session, 'chat_ai'):
        if owner_only and current_role(session, 'chat_ai')!='owner':
            raise TenantLinearError('Company owner access required.',403)
        return principal(session)
    if not isinstance(session, dict):
        raise TenantLinearError('İcazə yoxdur.', 403)
    tenant = identifier(session.get('tenant_id'))
    try:
        user = int(session.get('telegram_id'))
    except (TypeError, ValueError):
        raise TenantLinearError('İcazə yoxdur.', 403) from None
    cur.execute('''SELECT m.role,m.active,t.status FROM saas_tenant_members m
      JOIN saas_tenants t ON t.id=m.tenant_id
      WHERE m.tenant_id=%s::uuid AND m.telegram_id=%s FOR SHARE OF m,t''', (tenant, user))
    person = cur.fetchone()
    if not person or person.get('active') is not True:
        raise TenantLinearError('Bu şirkətdə aktiv üzvlük tələb olunur.', 403)
    if not tenant_status_allows_management(person.get('status')):
        raise TenantLinearError('Bu şirkətdə Chat AI ayarlarını idarə etmək mümkün deyil.', 403)
    if person.get('role') not in {'owner', 'admin'}:
        raise TenantLinearError('Chat AI ayarlarını yalnız şirkət sahibi və ya admin dəyişə bilər.', 403)
    if owner_only and person.get('role')!='owner':
        raise TenantLinearError('Company owner access required.',403)
    return tenant, user


def public(row, tenant_id=None):
    row = row or {}
    metadata = row.get('metadata') or {}
    result = {'configured': bool(row.get('secrets')), 'updated_at': str(row.get('updated_at') or ''),
            **{k: metadata.get(k, v) for k, v in {
                'enabled': False, 'consent': False, 'audio_enabled': False, 'model': '',
                'transcription_model': '', 'daily_limit': 50, 'media_hosts': []}.items()}}
    result.update({
        'copilot_enabled': metadata.get('copilot_enabled', True),
        'copilot_model': metadata.get('copilot_model') or metadata.get('model') or '',
        'copilot_daily_limit': metadata.get('copilot_daily_limit', 50),
        'copilot_employee_permission': 'chat_ai',
        'provider': 'OpenAI',
        'photo_model': metadata.get('photo_model') or '',
        'video_enabled': metadata.get('video_enabled') is True,
        'video_model': metadata.get('video_model') or '',
    })
    from tenant_ai_photo_model import MODELS, tariff_status
    result['photo_model_tariffs'] = {model: tariff_status(model) for model in MODELS}
    from tenant_ai_video_model import MODELS as VIDEO_MODELS, tariff_status as video_tariff_status
    result['video_model_tariffs'] = ({model: video_tariff_status(model, str(tenant_id))
        for model in VIDEO_MODELS} if tenant_id else {})
    from tenant_ai_asr_model import MODELS as ASR_MODELS, tariff_status as asr_tariff_status
    result['asr_model_tariffs'] = {model: asr_tariff_status(model) for model in ASR_MODELS}
    from tenant_ai_asr_model import shared_asr_tenant, shared_audio_model
    if shared_asr_tenant(tenant_id):
        result['effective_shared_dialog_audio_model'] = shared_audio_model(
            result['transcription_model'], tenant=tenant_id, credential_source='company',
            context='manual_helper') if result['audio_enabled'] is True else result['transcription_model']
    return result


@operation('chat_ai', 'view')
def read(session):
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, _ = authorize(cur, session)
            cur.execute("SELECT secrets,metadata,updated_at FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='chat_ai'", (tenant,))
            result = public(cur.fetchone(), tenant)
            from tenant_ai_spend_budget import company_limit_status, ensure_schema as ensure_spend, limit_microusd
            if limit_microusd(tenant):
                ensure_spend(conn)
                result['company_spend_limit'] = company_limit_status(cur, tenant)
            return result


@operation('chat_ai', 'update', data_arg='data')
def save_company_limit(session, data):
    from tenant_ai_spend_budget import ensure_schema as ensure_spend, set_company_limit
    expected = {'action','cap_microusd','revision','expected_tenant_id','expected_user_id'}
    if set(data) != expected or not isinstance(data['revision'], str) or len(data['revision']) > 36:
        raise TenantLinearError('ai_spend_limit_invalid', 400)
    with _connect() as conn:
        ensure_spend(conn)
        with conn.cursor() as cur:
            tenant, actor = authorize(cur, session, owner_only=True)
            return {'company_spend_limit':set_company_limit(cur, tenant, actor, data['cap_microusd'], data['revision'])}


def _company_key(session, *, owner_only=False):
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, _ = authorize(cur, session, owner_only=True) if owner_only else authorize(cur, session)
            cur.execute("SELECT secrets,metadata FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='chat_ai'", (tenant,))
            row = cur.fetchone() or {}
    metadata = row.get('metadata') if isinstance(row.get('metadata'), dict) else {}
    if not row.get('secrets') or metadata.get('enabled') is not True or metadata.get('consent') is not True:
        raise TenantLinearError('Включите Chat AI и подтвердите обработку данных компании.', 409)
    try:
        secret = json.loads(_fernet().decrypt(bytes(row['secrets'])))
        if secret.get('tenant_id') != tenant or secret.get('provider') != 'chat_ai' or not secret.get('api_key'):
            raise ValueError()
    except Exception:
        raise TenantLinearError('Сохранённый ключ Chat AI компании недоступен.', 503) from None
    return tenant, metadata, secret['api_key']


@operation('chat_ai', 'view')
def available_models(session):
    """Explicit owner/admin check; only IDs are returned and no tokens are generated."""
    _tenant, _metadata, key = _company_key(session)
    return {'models': provider_models(key)}


@operation('chat_ai', 'view')
def realtime_model_availability(session,model):
    """Use only the authorized company's saved key; never return the key."""
    _tenant, _metadata, key = _company_key(session)
    return check_realtime_model(key,model)


def recorded_voice_read_access(session):
    """Read-only owner check using only the saved company Chat AI key."""
    _tenant,_metadata,key=_company_key(session,owner_only=True)
    return provider_voice_consent_read_access(key)


@operation('chat_ai', 'update', data_arg='authorization')
def test_model(session, model, *, authorization=None):
    """Explicit owner/admin, context-free minimal test of the selected Copilot model."""
    model = str(model or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', model):
        raise TenantLinearError('Укажите корректный ID модели Copilot.')
    _tenant, metadata, key = _company_key(session)
    if metadata.get('copilot_enabled', True) is not True:
        raise TenantLinearError('Сначала включите AI Copilot компании.', 409)
    provider_probe_model(key, model)
    return {'model': model, 'available': True}


@operation('chat_ai', lambda v: 'delete' if v['data'].get('remove_key') is True else 'connect' if v['data'].get('api_key') else 'update', data_arg='data')
def save(session, data):
    from tenant_scoped_access import scoped_access_enabled
    preserve_settings = data.get('preserve_settings') is True
    if scoped_access_enabled() and data.get('remove_key') is True:
        preserve_settings = True
    if preserve_settings:
        allowed_fields = {'preserve_settings','preserve_models','api_key','remove_key',
                          'expected_updated_at','expected_tenant_id','expected_user_id','confirm_company_impact'}
        if set(data) - allowed_fields or (data.get('remove_key') is True and data.get('api_key')):
            raise TenantLinearError('integration_key_only_request_invalid',400)
        if not data.get('api_key') and data.get('remove_key') is not True:
            raise TenantLinearError('integration_key_only_request_invalid',400)
    preserve_models = preserve_settings or data.get('preserve_models') is True
    model_fields = ('model','transcription_model','copilot_model','photo_model','video_model','video_enabled')
    if preserve_models and any(field in data for field in model_fields):
        raise TenantLinearError('Модели задаются у агента.',400)
    config = {} if preserve_settings else configuration(data, models_required=not preserve_models)
    key = data.get('api_key', '')
    if not isinstance(key, str) or (key and (not 20 <= len(key) <= 500 or any(c.isspace() for c in key))):
        raise TenantLinearError('API açarı düzgün deyil.')
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, _ = authorize(cur, session)
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('tenant-chat-ai:' + tenant,))
            cur.execute("SELECT secrets,metadata,updated_at FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='chat_ai' FOR UPDATE", (tenant,))
            previous = cur.fetchone() or {}
            if str(previous.get('updated_at') or '') != str(data.get('expected_updated_at') or ''):
                raise TenantLinearError('AI ayarları dəyişib. Yeniləyin.', 409)
            # Older settings clients do not submit the Copilot subsection.
            # Preserve its values so legacy Chat AI edits cannot couple models.
            old_metadata = previous.get('metadata') if isinstance(previous.get('metadata'), dict) else {}
            if preserve_settings:
                config = dict(old_metadata)
                if data.get('remove_key') is True:
                    config['enabled'] = False
            if preserve_models:
                for field in model_fields:
                    config[field] = old_metadata.get(field, False if field=='video_enabled' else '')
            # Photo selection is a separate owner setting, never the text-model
            # allowlist. Old clients preserve it and cannot add model grants.
            if 'photo_model' not in data and 'photo_model' in old_metadata:
                config['photo_model'] = old_metadata['photo_model']
            # Older settings clients never opt in to video; preserve the
            # separate owner-only selection without coupling it to photo/text.
            for field in ('video_model', 'video_enabled'):
                if field not in data and field in old_metadata:
                    config[field] = old_metadata[field]
            if 'models' in old_metadata:
                config['models'] = old_metadata['models']
            video_changed = (config.get('video_model', '') != old_metadata.get('video_model', '')
                or config.get('video_enabled') is not (old_metadata.get('video_enabled') is True))
            if video_changed:
                cur.execute('SELECT role FROM saas_tenant_members WHERE tenant_id=%s::uuid AND telegram_id=%s FOR SHARE',
                            (tenant, int(session['telegram_id'])))
                if (cur.fetchone() or {}).get('role') != 'owner':
                    raise TenantLinearError('Only the company owner can configure video analysis.', 403)
                if config.get('video_enabled') or config.get('video_model'):
                    if not previous.get('secrets') or not config['enabled'] or not config['consent']:
                        raise TenantLinearError('video_model_company_configuration_required', 409)
                    from tenant_ai_video_model import quote as video_quote
                    video_quote(config['video_model'], tenant)
            if config.get('photo_model', '') != old_metadata.get('photo_model', ''):
                cur.execute('SELECT role FROM saas_tenant_members WHERE tenant_id=%s::uuid AND telegram_id=%s FOR SHARE',
                            (tenant, int(session['telegram_id'])))
                if (cur.fetchone() or {}).get('role') != 'owner':
                    raise TenantLinearError('Company owner access required for photo model selection.', 403)
                if config.get('photo_model'):
                    from tenant_ai_photo_model import quote
                    quote(config['photo_model'])
                    if not previous.get('secrets') or not config['enabled'] or not config['consent']:
                        raise TenantLinearError('photo_model_company_configuration_required', 409)
            if 'copilot_model' not in data and not preserve_models:
                config['copilot_model'] = old_metadata.get('copilot_model') or old_metadata.get('model') or config['model']
            if 'copilot_enabled' not in data:
                config['copilot_enabled'] = old_metadata.get('copilot_enabled', True)
            if 'copilot_daily_limit' not in data:
                config['copilot_daily_limit'] = old_metadata.get('copilot_daily_limit', 50)
            encrypted = previous.get('secrets')
            if data.get('remove_key') is True:
                encrypted = None
            elif key:
                encrypted = _fernet().encrypt(json.dumps({'tenant_id': tenant, 'provider': 'chat_ai', 'api_key': key}).encode())
            if config.get('enabled') and not encrypted:
                raise TenantLinearError('Şirkətin API açarını daxil edin.')
            cur.execute('''INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets,metadata)
              VALUES(%s::uuid,'chat_ai','configured',%s,%s::jsonb) ON CONFLICT(tenant_id,provider) DO UPDATE
              SET secrets=EXCLUDED.secrets,metadata=EXCLUDED.metadata,status='configured',updated_at=now()
              RETURNING secrets,metadata,updated_at''', (tenant, encrypted, json.dumps(config)))
            result = public(cur.fetchone(), tenant)
            if config.get('photo_model', '') != old_metadata.get('photo_model', ''):
                from tenant_ai_agents_store import _audit
                _audit(cur,tenant,int(session['telegram_id']),'chat_ai_photo_model_changed','chat_ai',tenant,
                       {'previous_photo_model':old_metadata.get('photo_model') or '',
                        'photo_model':config.get('photo_model') or ''})
            if video_changed:
                from tenant_ai_agents_store import _audit
                _audit(cur,tenant,int(session['telegram_id']),'chat_ai_video_model_changed','chat_ai',tenant,
                       {'previous_video_model':old_metadata.get('video_model') or '',
                        'video_model':config.get('video_model') or '',
                        'video_enabled':config.get('video_enabled') is True})
        conn.commit()
    return result
