"""Tenant-scoped persistence for agent settings and knowledge sources."""
import hashlib
import json
import uuid
from datetime import datetime, timezone
from tenant_ai_dialog_scope import channel_scope, lock_dialog, assert_resolved

from tenant_ai_agents_policy import (MAX_AGENTS, MAX_SOURCES, agent as validate_agent,
    company_settings, knowledge as validate_knowledge, chunk_text, trigger as validate_trigger, safety_policy,
    setup_key as validate_setup_key)
from tenant_ai_agents_schema import ensure_schema
from tenant_linear_policy import TenantLinearError, identifier
from tenant_ai_agent_access import tenant_status_allows_ai, tenant_status_allows_management
from tenant_ai_agent_runtime_flags import enabled as runtime_flag
from tenant_ai_agent_key_policy import (platform_key_ready, platform_model,
    platform_model_choices, platform_model_allowed, platform_service_ready)
from tenant_platform import _connect, _json


def _support_case_extraction_runtime_enabled(tenant_id=None):
    # Tenant configuration never bypasses the global deployment guard.
    return runtime_flag('SUPPORT_CASES_LIVE_EXTRACTION_ENABLED')


def _authorize(cur, profile, *, action=None, agent_id=None):
    if not isinstance(profile, dict):
        raise TenantLinearError('İcazə yoxdur.', 403)
    tenant_id = identifier(profile.get('tenant_id'))
    try:
        actor = int(profile.get('telegram_id'))
    except (TypeError, ValueError):
        raise TenantLinearError('İcazə yoxdur.', 403) from None
    from tenant_ai_scoped_access import context, authorize
    if action is None:
        context(cur, profile)  # Unconverted shared operations stay closed.
    else:
        scoped = authorize(cur, profile, action, agent_id)
        if scoped is not None:
            return scoped
    cur.execute('''SELECT m.role,m.active,t.status,t.onboarding
      FROM saas_tenant_members m JOIN saas_tenants t ON t.id=m.tenant_id
      WHERE m.tenant_id=%s::uuid AND m.telegram_id=%s FOR SHARE OF m,t''', (tenant_id, actor))
    row = cur.fetchone()
    if not row:
        raise TenantLinearError('Bu hesabın seçilmiş şirkətdə aktiv üzvlüyü yoxdur. Şirkəti dəyişin və ya yenidən daxil olun.', 403)
    if not row.get('active'):
        raise TenantLinearError('Bu şirkətdəki üzvlüyünüz deaktiv edilib. Şirkət sahibindən girişinizi yoxlamağı xahiş edin.', 403)
    if not tenant_status_allows_management(row.get('status')):
        raise TenantLinearError('Bu şirkət arxivdədir və ya dayandırılıb. AI Agents yalnız aktiv şirkətdə idarə oluna bilər.', 403)
    if row.get('role') == 'owner':
        return tenant_id, actor
    if row.get('role') != 'admin':
        raise TenantLinearError('AI Agents idarəetmə icazəsi yoxdur.', 403)
    cur.execute('''SELECT value FROM saas_tenant_workflow_policies
      WHERE tenant_id=%s::uuid AND policy_key='members' ''', (tenant_id,))
    policies = cur.fetchone() or {}
    members = policies.get('value') or {}
    if (members.get(str(actor)) or {}).get('ai_agents_manage') is not True:
        raise TenantLinearError('AI Agents idarəetmə icazəsi yoxdur.', 403)
    return tenant_id, actor


def _audit(cur, tenant_id, actor, action, entity, entity_id, payload=None):
    cur.execute('''INSERT INTO saas_tenant_audit_events
      (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
      VALUES(%s,%s::uuid,%s,%s,%s,%s,%s::jsonb)''',
      (uuid.uuid4(), tenant_id, actor, action, entity, str(entity_id or ''), _json(payload or {})))


def _row(row):
    if not row:
        return None
    value = dict(row)
    for key in ('id', 'tenant_id', 'agent_id'):
        if key in value and value[key] is not None:
            value[key] = str(value[key])
    for key in ('created_at', 'updated_at'):
        if value.get(key):
            value[key] = value[key].isoformat()
    return value


def _scopes_overlap(left, right):
    for a in left if isinstance(left, list) else []:
        for b in right if isinstance(right, list) else []:
            if not isinstance(a,dict) or not isinstance(b,dict):
                continue
            if {a.get('provider'),b.get('provider')} & {'native_stage','kommo_stage'}:
                continue
            provider_a, provider_b = a.get('provider', 'kommo'), b.get('provider', 'kommo')
            from tenant_comment_ai_policy import COMMENT_SCOPES
            if (provider_a in COMMENT_SCOPES or provider_b in COMMENT_SCOPES) and provider_a!=provider_b:
                # An explicit public-comment scope never overlaps Direct or its wildcard.
                continue
            if 'all_channels' in {provider_a, provider_b}:
                return True
            if (provider_a == provider_b
                    and (not a.get('pipeline_id') or not b.get('pipeline_id')
                         or (str(a['pipeline_id'])==str(b['pipeline_id'])
                             and str(a.get('stage_id') or '')==str(b.get('stage_id') or '')))):
                channel_a=str(a.get('channel_id') or '').casefold()
                channel_b=str(b.get('channel_id') or '').casefold()
                if not channel_a or not channel_b or channel_a==channel_b:
                    return True
    return False


def _explicit_assignment_separates(cur,tenant,agent_id,other,selected_scopes):
    """Existing exact dialogue bindings/group coordinator can arbitrate shared scopes.

    Unbound private dialogues with multiple current candidates fail closed in admission.
    A group still needs its own coordinator; this does not grant any group authority.
    """
    if not agent_id: return False
    checked=False
    for left in selected_scopes:
        for right in other.get('scopes') or []:
            if not _scopes_overlap([left],[right]): continue
            if left.get('provider','kommo')!='connect' or not left.get('channel_id'): return False
            channel=left['channel_id'];checked=True
            cur.execute("""SELECT DISTINCT agent_id::text AS agent FROM saas_ai_conversation_state
              WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s AND agent_assignment_id IS NOT NULL
              AND agent_id IN (%s::uuid,%s::uuid)""",(tenant,channel,str(agent_id),str(other['id'])))
            if {r['agent'] for r in cur.fetchall()}=={str(agent_id),str(other['id'])}: continue
            if left.get('allow_group_messages') and right.get('allow_group_messages'):
                cur.execute("SELECT assignments FROM saas_ai_group_coordination WHERE tenant_id=%s::uuid AND provider='connect'",(tenant,))
                safe=False
                for row in cur.fetchall():
                    slots=[x for x in row['assignments'] if x.get('channel_id')==channel and x.get('agent_id') in {str(agent_id),str(other['id'])}]
                    if len(slots)==2 and len({x['agent_id'] for x in slots})==2 and slots[0]['priority']!=slots[1]['priority']: safe=True
                if safe: continue
            return False
    return checked


def _ensure_no_active_scope_overlap(cur, tenant, selected_scopes, exclude_agent=None, schedule=None):
    cur.execute('''SELECT id,scopes,schedule FROM saas_ai_agents WHERE tenant_id=%s::uuid AND enabled=TRUE AND role='primary'
      AND (%s::uuid IS NULL OR id<>%s::uuid)''', (tenant,exclude_agent,exclude_agent))
    from tenant_ai_agent_schedule import overlaps
    if any(_scopes_overlap(selected_scopes,row.get('scopes')) and overlaps(schedule or {},row.get('schedule') or {})
           and not _explicit_assignment_separates(cur,tenant,exclude_agent,row,selected_scopes) for row in list(cur.fetchall())):
        raise TenantLinearError('AI_PRIMARY_SCHEDULE_CONFLICT: overlapping active primary scopes and shifts.',409)


def read_settings(profile):
    from tenant_connect_transport import _schema as ensure_connect_schema
    with _connect() as conn:
        ensure_schema(conn)
        ensure_connect_schema(conn)
        with conn.cursor() as cur:
            tenant, _ = _authorize(cur, profile)
            # Older production schemas may still require operating_mode.
            # A newly materialized settings row must start in the safe Manual
            # mode; ON CONFLICT keeps every existing company setting intact.
            cur.execute('''INSERT INTO saas_ai_agent_settings(tenant_id,operating_mode) VALUES(%s::uuid,'manual')
              ON CONFLICT(tenant_id) DO NOTHING''', (tenant,))
            cur.execute('''SELECT company_instructions,enabled,emergency_stop,auto_send_enabled,crm_actions_enabled,native_crm_actions_enabled,
                operating_mode,support_case_extraction_enabled,support_case_extraction_mode,support_case_extraction_channels,support_case_extraction_started_at,max_replies_per_chat,updated_at
              FROM saas_ai_agent_settings WHERE tenant_id=%s::uuid''', (tenant,))
            result = _row(cur.fetchone())
            result['configured_operating_mode']=result.get('operating_mode')
            # NULL is the compatibility state for companies configured before
            # the company-level selector existed. Derive its current effective
            # behavior without rewriting any existing agent or company setting.
            if not result.get('operating_mode'):
                cur.execute("SELECT to_regclass('saas_ai_simulation_configs') IS NOT NULL AS available")
                sim_available=bool((cur.fetchone() or {}).get('available'))
                sim_row={}
                if sim_available:
                    cur.execute("SELECT EXISTS(SELECT 1 FROM saas_ai_simulation_configs WHERE tenant_id=%s::uuid AND enabled=TRUE AND state='running') AS running",(tenant,))
                    sim_row=cur.fetchone() or {}
                if sim_row.get('running') is True:
                    result['operating_mode']='simulation'
                else:
                    cur.execute("SELECT EXISTS(SELECT 1 FROM saas_ai_agents WHERE tenant_id=%s::uuid AND role='primary' AND enabled=TRUE AND mode='automatic') AS automatic",(tenant,))
                    automatic=(cur.fetchone() or {}).get('automatic') is True
                    active_ready=bool(result.get('enabled') and result.get('auto_send_enabled')
                                      and runtime_flag('AI_AGENTS_AUTO_SEND_ENABLED') and automatic)
                    result['operating_mode']='active' if active_ready else 'manual'
            result['server_native_crm_actions_enabled']=runtime_flag('AI_NATIVE_CRM_ACTIONS_ENABLED')
            # This summary is intentionally scoped by the already-authorized
            # tenant.  It lets the browser distinguish a saved company switch
            # from a missing Connect route without exposing other companies.
            cur.execute('''SELECT
                EXISTS(SELECT 1 FROM saas_tenant_integrations WHERE tenant_id=%s::uuid
                  AND provider='connect' AND status='connected') AS connect_connected,
                (SELECT count(*) FROM saas_connect_channels WHERE tenant_id=%s::uuid AND active=TRUE) AS active_connect_channels,
                (SELECT count(*) FROM saas_ai_agents WHERE tenant_id=%s::uuid AND enabled=TRUE) AS enabled_agents,
                (SELECT metadata->>'daily_limit' FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='chat_ai') AS daily_ai_limit''',
                (tenant, tenant, tenant, tenant))
            runtime = dict(cur.fetchone() or {})
            from tenant_ai_agent_key_policy import platform_token_limit
            runtime['platform_token_limit']=platform_token_limit(tenant)
            result['runtime'] = {
                'tenant_id': tenant,
                'daily_ai_limit':int(runtime.get('daily_ai_limit') or 50),
                'platform_token_limit':runtime['platform_token_limit'],
                'connect_connected': runtime.get('connect_connected') is True,
                'active_connect_channels': int(runtime.get('active_connect_channels') or 0),
                'enabled_agents': int(runtime.get('enabled_agents') or 0),
                'simulation_runtime_enabled': runtime_flag('AI_SIMULATION_ENABLED'),
                'simulation_runtime_block_reason': '' if runtime_flag('AI_SIMULATION_ENABLED') else 'global_feature_flag_disabled',
                'support_case_extraction_runtime_enabled': _support_case_extraction_runtime_enabled(tenant),
                # Preserve the API's established reason code for clients that
                # still render the former pilot control.  The configuration
                # remains tenant/channel scoped once the global gate is on.
                'support_case_extraction_block_reason': '' if _support_case_extraction_runtime_enabled(tenant) else 'server_or_pilot_scope_disabled',
            }
        conn.commit()
    return result


def save_settings(profile, data):
    patch = company_settings(data)
    if not patch:
        raise TenantLinearError('Dəyişdiriləcək ayar yoxdur.')
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor = _authorize(cur, profile)
            if (patch.get('response_policy') and
                    'auto_case_dispatch_owner_id' in patch['response_policy']):
                raise TenantLinearError('Automatic dispatch owner is server managed.',403)
            if any(patch.get(key) is True for key in ('auto_send_enabled','crm_actions_enabled','native_crm_actions_enabled')) and profile.get('role') != 'owner':
                raise TenantLinearError('Avtomatik göndərmə və CRM yazılarını yalnız şirkət sahibi aça bilər.',403)
            if patch.get('enabled') is True and not platform_service_ready():
                cur.execute("SELECT secrets,metadata FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='chat_ai'", (tenant,))
                integration = cur.fetchone() or {}
                metadata = integration.get('metadata') or {}
                if not integration.get('secrets') or metadata.get('enabled') is not True or metadata.get('consent') is not True:
                    raise TenantLinearError('Əvvəlcə mövcud Chat AI ayarlarını və razılığı tamamlayın.', 409)
            # Keep the compatibility insert safe for NOT NULL legacy schemas.
            # This only supplies a default for a missing row; existing mode and
            # auto-send state are protected by ON CONFLICT DO NOTHING.
            cur.execute('''INSERT INTO saas_ai_agent_settings(tenant_id,operating_mode) VALUES(%s::uuid,'manual')
              ON CONFLICT(tenant_id) DO NOTHING''', (tenant,))
            cur.execute('''SELECT company_instructions,enabled,emergency_stop,auto_send_enabled,crm_actions_enabled,native_crm_actions_enabled,
                operating_mode,support_case_extraction_enabled,support_case_extraction_mode,support_case_extraction_channels,support_case_extraction_started_at,max_replies_per_chat FROM saas_ai_agent_settings
              WHERE tenant_id=%s::uuid FOR UPDATE''', (tenant,))
            previous = cur.fetchone() or {}
            values = {'company_instructions': str(previous.get('company_instructions') or ''),
                      **{key: bool(previous.get(key, False)) for key in ('enabled','auto_send_enabled','crm_actions_enabled','native_crm_actions_enabled')},
                      'emergency_stop': bool(previous.get('emergency_stop',False)),
                      'operating_mode': previous.get('operating_mode'),
                      'support_case_extraction_enabled': bool(previous.get('support_case_extraction_enabled',False)),
                      'support_case_extraction_mode': str(previous.get('support_case_extraction_mode') or ('automatic' if previous.get('support_case_extraction_enabled') else 'off')),
                      'support_case_extraction_channels': list(previous.get('support_case_extraction_channels') or []),
                      'support_case_extraction_started_at': previous.get('support_case_extraction_started_at'),
                      'max_replies_per_chat': int(previous.get('max_replies_per_chat') or 20)}
            values.update(patch)
            # Compatibility with the former boolean-only API.  An existing
            # enabled legacy pilot keeps its exact environment scope while an
            # unrelated setting is saved; it is never promoted to automatic
            # tenant-wide analysis.  An explicit new-mode save owns the state.
            if 'support_case_extraction_enabled' in patch and 'support_case_extraction_mode' not in patch:
                values['support_case_extraction_mode']='manual' if patch['support_case_extraction_enabled'] else 'off'
            requested_channels=values.get('support_case_extraction_channels') or []
            if requested_channels:
                cur.execute('''SELECT connect_channel_id::text AS id FROM saas_connect_channels
                  WHERE tenant_id=%s::uuid AND active=TRUE AND connect_channel_id::text=ANY(%s::text[])''',
                    (tenant, requested_channels))
                if {str(row['id']) for row in cur.fetchall()} != set(requested_channels):
                    raise TenantLinearError('Seçilmiş analiz kanalı əlçatan deyil.',403)
            if values.get('operating_mode')=='simulation' and not runtime_flag('AI_SIMULATION_ENABLED'):
                raise TenantLinearError('Simulation hazırda serverdə söndürülüb; şirkət rejimi dəyişdirilmədi.',409)
            if values.get('support_case_extraction_mode')=='automatic' and not _support_case_extraction_runtime_enabled(tenant):
                raise TenantLinearError('Dəstək case-lərinin avtomatik təhlili serverdə söndürülüb; parametr aktivləşdirilmədi.',409)
            if values.get('support_case_extraction_mode')=='automatic' and not values.get('support_case_extraction_channels'):
                raise TenantLinearError('Avtomatik təhlil üçün ən azı bir kanal seçin.',409)
            was_case_extraction=bool(previous.get('support_case_extraction_enabled'))
            legacy_pilot_unchanged=(values.get('support_case_extraction_mode')=='manual'
                                   and bool(previous.get('support_case_extraction_enabled'))
                                   and not previous.get('support_case_extraction_channels')
                                   and 'support_case_extraction_mode' not in patch
                                   and 'support_case_extraction_channels' not in patch)
            values['support_case_extraction_enabled']=(values.get('support_case_extraction_mode')=='automatic'
                                                       or legacy_pilot_unchanged)
            if values['support_case_extraction_enabled'] and not was_case_extraction:
                values['support_case_extraction_started_at']=datetime.now(timezone.utc)
            elif not values['support_case_extraction_enabled']:
                values['support_case_extraction_started_at']=None
            cur.execute('''UPDATE saas_ai_agent_settings SET company_instructions=%s,enabled=%s,emergency_stop=%s,
              auto_send_enabled=%s,crm_actions_enabled=%s,native_crm_actions_enabled=%s,operating_mode=%s,
              support_case_extraction_enabled=%s,support_case_extraction_mode=%s,support_case_extraction_channels=%s::jsonb,support_case_extraction_started_at=%s,
              max_replies_per_chat=%s,updated_by=%s,updated_at=now() WHERE tenant_id=%s::uuid
              RETURNING company_instructions,enabled,emergency_stop,auto_send_enabled,crm_actions_enabled,native_crm_actions_enabled,
                operating_mode,support_case_extraction_enabled,support_case_extraction_mode,support_case_extraction_channels,support_case_extraction_started_at,max_replies_per_chat,updated_at''',
              (values['company_instructions'], values['enabled'], values['emergency_stop'], values['auto_send_enabled'], values['crm_actions_enabled'], values['native_crm_actions_enabled'],
               values['operating_mode'],values['support_case_extraction_enabled'],values['support_case_extraction_mode'],_json(values['support_case_extraction_channels']),values['support_case_extraction_started_at'],
               values['max_replies_per_chat'], actor, tenant))
            result = _row(cur.fetchone())
            cur.execute("SELECT to_regclass('saas_connect_conversations') IS NOT NULL AS available")
            if (cur.fetchone() or {}).get('available'):
                from tenant_ai_agent_connect import reconcile_tenant_connect_assignments
                reconcile_tenant_connect_assignments(cur, tenant)
            if (('operating_mode' in patch and values.get('operating_mode')!='active')
                    or values['emergency_stop'] or not values['enabled']):
                cur.execute("UPDATE saas_tenant_webhook_events SET state='skipped',completed_at=now(),error_code='company_mode_not_active' WHERE tenant_id=%s::uuid AND state IN ('queued','processing') AND fingerprint IN (SELECT event_fingerprint FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND state IN ('queued','processing'))",(tenant,tenant))
                cur.execute("UPDATE saas_ai_agent_jobs SET state='skipped',revision=revision+1,lease_token=NULL,lease_until=NULL,error_code='company_mode_not_active',updated_at=now() WHERE tenant_id=%s::uuid AND state IN ('queued','processing')",(tenant,))
            if 'operating_mode' in patch and values.get('operating_mode')!='simulation':
                cur.execute("SELECT to_regclass('saas_ai_simulation_queue') IS NOT NULL AS available")
                if (cur.fetchone() or {}).get('available'):
                    cur.execute("UPDATE saas_ai_simulation_queue SET state='skipped',error_code='company_mode_changed',completed_at=now(),lease_token=NULL,lease_until=NULL WHERE tenant_id=%s::uuid AND state='queued'",(tenant,))
                cur.execute("SELECT to_regclass('saas_ai_simulation_configs') IS NOT NULL AS available")
                if (cur.fetchone() or {}).get('available'):
                    cur.execute("UPDATE saas_ai_simulation_configs SET enabled=FALSE,state='stopped',updated_by=%s,updated_at=now(),version=version+1 WHERE tenant_id=%s::uuid AND enabled=TRUE",(actor,tenant))
            if was_case_extraction and not values.get('support_case_extraction_enabled'):
                cur.execute("SELECT to_regclass('saas_knowledge_live_queue') IS NOT NULL AS available")
                if (cur.fetchone() or {}).get('available'):
                    cur.execute("UPDATE saas_knowledge_live_queue SET state='blocked',lease_until=NULL,error_code='live_extraction_disabled',updated_at=now() WHERE tenant_id=%s::uuid AND state='pending'",(tenant,))
            # A company-wide stop revokes work already admitted by any agent mode.
            if values['emergency_stop'] or not values['enabled']:
                cur.execute("UPDATE saas_tenant_webhook_events SET state='skipped',completed_at=now(),error_code='ai_emergency_stop' WHERE tenant_id=%s::uuid AND state IN ('queued','processing') AND fingerprint IN (SELECT event_fingerprint FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND state IN ('queued','processing'))", (tenant, tenant))
                cur.execute("UPDATE saas_ai_agent_jobs SET state='skipped',revision=revision+1,lease_token=NULL,lease_until=NULL,error_code='ai_emergency_stop',updated_at=now() WHERE tenant_id=%s::uuid AND state IN ('queued','processing')", (tenant,))
            _audit(cur, tenant, actor, 'ai_agents_settings_updated', 'ai_agents', '', {
                'enabled': values['enabled'],'operating_mode':values['operating_mode'],
                'support_case_extraction_mode':values['support_case_extraction_mode'],'support_case_extraction_enabled':values['support_case_extraction_enabled']})
        conn.commit()
    # Return the same tenant-scoped effective state as GET, including runtime
    # gates used by the company-mode controls.
    return read_settings(profile)


def list_agents(profile):
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, _ = _authorize(cur, profile, action='view')
            from tenant_ai_scoped_access import context, allowed
            state = context(cur, profile, 'view')
            cur.execute('''SELECT a.id,a.tenant_id,a.access_responsible_id,a.name,a.instructions,a.enabled,a.mode,a.language,a.style,a.delay_seconds,
              a.schedule,a.scopes,a.model,a.safety,a.response_policy,a.role,a.expert_policy,a.version,a.created_at,a.updated_at,
              (SELECT count(*) FROM saas_ai_conversation_state cs WHERE cs.tenant_id=a.tenant_id AND cs.agent_id=a.id) AS assigned_dialog_count
              FROM saas_ai_agents a
              WHERE a.tenant_id=%s::uuid AND a.archived_at IS NULL ORDER BY a.created_at,a.id''' + (' FOR SHARE OF a' if state is not None else ''), (tenant,))
            candidates = cur.fetchall()
            rows = []
            for row in candidates:
                if state is not None and not allowed(cur, state, row):
                    continue
                from tenant_ai_scoped_access import project_document
                item = project_document(cur, profile, _row(row))
                item.pop('access_responsible_id', None)
                rows.append(item)
    return rows


def configuration_options(profile):
    """Tenant-scoped labels for the agent editor; never trusts browser IDs."""
    # Connect was introduced after the AI editor.  Ensure its additive tables
    # exist even for tenants that have never opened Connect, so the editor
    # remains available without a Kommo integration.
    from tenant_connect_transport import _schema as ensure_connect_schema
    with _connect() as conn:
        ensure_schema(conn)
        ensure_connect_schema(conn)
        with conn.cursor() as cur:
            from tenant_ai_scoped_access import document_profile, configuration_options as scoped_options
            current = document_profile(cur, profile)
            if current is not None:
                tenant = str(current['tenant_id'])
                options = scoped_options(cur, current)
            else:
                tenant, actor = _authorize(cur, profile)
                cur.execute('''SELECT pipeline_id,name,
                    CASE WHEN settings->>'provider'='beintaskbot'
                      OR (COALESCE(settings->>'provider','')='' AND pipeline_id !~ '^[1-9][0-9]*$')
                      THEN 'native_stage' ELSE 'kommo' END AS provider
                    FROM saas_tenant_pipelines WHERE tenant_id=%s::uuid AND active=TRUE
                    ORDER BY name,pipeline_id''', (tenant,))
                pipelines=[dict(r) for r in cur.fetchall()]
                cur.execute("SELECT pipeline_id,stage_id,name FROM saas_tenant_pipeline_stages WHERE tenant_id=%s::uuid ORDER BY pipeline_id,sort_order,stage_id",(tenant,))
                stages=[dict(r) for r in cur.fetchall()]
                # Kommo channel machine IDs are discovered from tenant-owned
                # inbound jobs only.  We never accept a browser-supplied channel.
                cur.execute('''SELECT DISTINCT channel_id AS id,channel_id AS name
                  FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND provider='kommo' AND channel_id<>''
                  ORDER BY channel_id''', (tenant,))
                channels=[dict(row) for row in cur.fetchall()]
                cur.execute('''SELECT connect_channel_id AS id,name FROM saas_connect_channels
                  WHERE tenant_id=%s::uuid AND active=TRUE ORDER BY name,connect_channel_id''', (tenant,))
                connect_channels=[{'id':str(row['id']),'name':str(row.get('name') or row['id'])} for row in cur.fetchall()]
                from tenant_tiktok_source import card_source
                tiktok = card_source({**profile, 'tenant_id':tenant})
                external = [{'id':tiktok['source_id'],'provider':'tiktok','name':tiktok['name']}] if tiktok else []
                from tenant_instagram_source import agent_channel
                if instagram := agent_channel(cur,tenant,actor):
                    external.append({'id':instagram,'provider':'instagram','name':'Instagram'})
                from tenant_operator_widget_queue import source as widget_source
                widget = widget_source(cur, {**profile,'tenant_id':tenant}, 'update')
                if widget:
                    external.append({'id':str(widget[0]),'provider':'operator_widget','name':'BeinSystems'})
                options = {'pipelines':pipelines,'stages':stages,'channels':channels,'connect_channels':connect_channels,
                           'external_channels':external}
            cur.execute("SELECT metadata,secrets FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='chat_ai'", (tenant,))
            chat = cur.fetchone() or {}
    from tenant_ai_agent_models import company_catalog, company_ready, legacy
    company = company_catalog(tenant, chat)
    platform = platform_service_ready()
    configured = [row for row in platform_model_choices() if row['id'] and not legacy(row['id'])] if platform else []
    models = {row['id']:row for row in company}
    for row in configured:
        models.setdefault(row['id'], row)
    from tenant_ai_spend_budget import limit_microusd, price, standard_response_fallback
    if limit_microusd(tenant):
        models = {key:{**row,'company_budget_supported':bool(price(key) or standard_response_fallback(key))}
                  for key,row in models.items()}
    return {**options, 'models':list(models.values()),
            'model_catalog':{'state':'ready' if models else 'unavailable',
              'source':'company' if company else ('platform' if platform else ''),
              'reason':'' if models else ('no_models_configured' if platform or company_ready(chat) else 'chat_ai_provider_not_ready')}}


def refresh_configuration_catalog(profile, remote_pipelines):
    """Mirror the tenant's complete live Kommo catalogue for agent scope picks.

    The previous editor read only the workflow selections, so an agent's
    already-saved scope could accidentally become the only visible catalogue.
    A live Kommo read is the source of truth; it never changes any agent scope.
    """
    normalized = []
    for pipeline in remote_pipelines if isinstance(remote_pipelines, list) else []:
        pipeline_id = str((pipeline or {}).get('id') or '').strip()
        if not pipeline_id:
            continue
        statuses = ((pipeline or {}).get('_embedded') or {}).get('statuses') or []
        normalized.append((pipeline_id, str((pipeline or {}).get('name') or pipeline_id)[:180], statuses))
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, _ = _authorize(cur, profile)
            current_ids = set()
            for pipeline_id, name, statuses in normalized:
                current_ids.add(pipeline_id)
                cur.execute('''INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,active,settings)
                  VALUES(%s::uuid,%s,%s,TRUE,'{}'::jsonb)
                  ON CONFLICT(tenant_id,pipeline_id) DO UPDATE SET name=EXCLUDED.name,active=TRUE,updated_at=now()''',
                            (tenant, pipeline_id, name))
                for position, stage in enumerate(statuses):
                    stage_id = str((stage or {}).get('id') or '').strip()
                    if not stage_id:
                        continue
                    cur.execute('''INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,sort_order,stage_type,settings)
                      VALUES(%s::uuid,%s,%s,%s,%s,%s,'{}'::jsonb)
                      ON CONFLICT(tenant_id,pipeline_id,stage_id) DO UPDATE SET name=EXCLUDED.name,sort_order=EXCLUDED.sort_order,updated_at=now()''',
                                (tenant, pipeline_id, stage_id, str((stage or {}).get('name') or stage_id)[:180],
                                 int((stage or {}).get('sort') or position), str((stage or {}).get('type') or 'open')[:40]))
            if current_ids:
                cur.execute('''UPDATE saas_tenant_pipelines SET active=FALSE,updated_at=now()
                  WHERE tenant_id=%s::uuid AND NOT (pipeline_id=ANY(%s))
                    AND COALESCE(settings->>'provider','')<>'beintaskbot'
                    AND pipeline_id ~ '^[1-9][0-9]*$' ''',
                            (tenant, list(current_ids)))
        conn.commit()
    return configuration_options(profile)


def save_agent(profile, data, *, agent_id=None, connection=None, comment_proof=None):
    creating = agent_id is None
    clean_data = {key: value for key, value in data.items() if key != 'expected_version'} if isinstance(data, dict) else data
    patch = validate_agent(clean_data, creating=creating)
    if not patch:
        raise TenantLinearError('Dəyişdiriləcək agent ayarı yoxdur.')
    if not creating and type(data.get('expected_version')) is not int:
        raise TenantLinearError('Agent versiyası yoxdur.', 409)
    # Refresh a new selection outside the mutation transaction. The write
    # rechecks membership and validates the catalogue for the still-current key.
    requested_model = patch.get('model')
    if connection is None and requested_model and not platform_model_allowed(requested_model):
        from tenant_ai_agent_models import company_catalog, legacy
        if not legacy(requested_model):
            with _connect() as catalog_conn:
                ensure_schema(catalog_conn)
                with catalog_conn.cursor() as catalog_cur:
                    tenant, _ = _authorize(catalog_cur, profile, action='create' if creating else 'update', agent_id=agent_id)
                    catalog_cur.execute("SELECT metadata,secrets FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='chat_ai'", (tenant,))
                    current_integration = catalog_cur.fetchone() or {}
            if requested_model not in (current_integration.get('metadata') or {}).get('models', []):
                company_catalog(tenant, current_integration)
    from contextlib import nullcontext
    with (nullcontext(connection) if connection is not None else _connect()) as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor = _authorize(cur, profile, action='create' if creating else 'update', agent_id=agent_id)
            from tenant_ai_scoped_access import require_references, require_runtime_source_boundary, mutation_receipt
            require_runtime_source_boundary(cur, profile, patch)
            require_references(cur, profile, patch)
            from tenant_ai_scoped_access import document_profile
            if creating and patch.get('enabled') and document_profile(cur, profile) is not None:
                raise TenantLinearError('ai_create_disabled_then_update', 403)
            if creating and patch.get('mode')!='automatic':
                patch['response_policy']['auto_case_dispatch_enabled']=False
            if creating and patch.get('response_policy') and (patch['response_policy'].get('auto_case_dispatch_enabled') or patch['response_policy'].get('developer_routing')=='primary_reserve'):
                _validate_case_developer_destinations(cur,profile,tenant,patch['response_policy'])
                if creating and patch['response_policy'].get('auto_case_dispatch_enabled'):patch['response_policy']['auto_case_dispatch_owner_id']=actor
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('ai-agent-config:'+tenant,))
            # A retry after a browser/network interruption must return the
            # original disabled agent.  The key is also employee-scoped so an
            # administrator cannot accidentally resume another employee's
            # unfinished wizard.
            if creating and patch.get('setup_key'):
                cur.execute('''SELECT id,tenant_id,name,instructions,enabled,mode,language,style,delay_seconds,
                  schedule,scopes,model,safety,response_policy,role,expert_policy,version,created_at,updated_at FROM saas_ai_agents
                  WHERE tenant_id=%s::uuid AND created_by=%s AND setup_key=%s FOR SHARE''',
                            (tenant, actor, patch['setup_key']))
                existing = _row(cur.fetchone())
                if existing:
                    from tenant_ai_scoped_access import authorize
                    authorize(cur, profile, 'create', existing['id'])
                    require_references(cur, profile, existing)
                    return mutation_receipt(cur, profile, existing)
                # The original version of the night-operator wizard did not
                # send a setup key.  Match only one *identical*, disabled,
                # employee-owned draft and attach the key to it.  This makes
                # the failed historical flow recoverable without deleting or
                # guessing at any existing agent.
                cur.execute('''SELECT id,tenant_id,name,instructions,enabled,mode,language,style,delay_seconds,
                  schedule,scopes,model,safety,response_policy,role,expert_policy,version,created_at,updated_at FROM saas_ai_agents
                  WHERE tenant_id=%s::uuid AND created_by=%s AND setup_key IS NULL
                    AND role='primary' AND expert_policy='{}'::jsonb AND %s='primary' AND %s::jsonb='{}'::jsonb
                    AND name=%s AND instructions=%s AND enabled=%s AND mode=%s AND language=%s AND style=%s
                    AND delay_seconds=%s AND schedule=%s::jsonb AND scopes=%s::jsonb AND model=%s AND safety=%s::jsonb
                  ORDER BY created_at DESC LIMIT 2 FOR UPDATE''',
                            (tenant, actor, patch['role'], _json(patch['expert_policy']), patch['name'], patch['instructions'], patch['enabled'], patch['mode'],
                             patch['language'], patch['style'], patch['delay_seconds'], _json(patch['schedule']),
                             _json(patch['scopes']), patch['model'], _json(patch['safety'])))
                legacy = cur.fetchall()
                if len(legacy) == 1:
                    from tenant_ai_scoped_access import authorize
                    authorize(cur, profile, 'create', legacy[0]['id'])
                    cur.execute('''UPDATE saas_ai_agents SET setup_key=%s
                      WHERE tenant_id=%s::uuid AND id=%s::uuid AND setup_key IS NULL
                      RETURNING id,tenant_id,name,instructions,enabled,mode,language,style,delay_seconds,
                        schedule,scopes,model,safety,response_policy,role,expert_policy,version,created_at,updated_at''',
                                (patch['setup_key'], tenant, legacy[0]['id']))
                    recovered = _row(cur.fetchone())
                    if recovered:
                        _audit(cur, tenant, actor, 'ai_agent_setup_recovered', 'ai_agent', recovered['id'])
                        receipt = mutation_receipt(cur, profile, recovered)
                        if connection is None: conn.commit()
                        return receipt
            if 'model' in patch:
                cur.execute("SELECT metadata,secrets FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='chat_ai'", (tenant,))
                integration = cur.fetchone() or {}
                config = integration.get('metadata') or {}
                allowed_models = [str(item).strip() for item in config.get('models', []) if isinstance(item, str) and item.strip()]
                configured = str(config.get('model') or '').strip()
                if configured and configured not in allowed_models:
                    allowed_models.append(configured)
                requested = str(patch.get('model') or '')
                platform_selected = platform_service_ready() and (not requested or platform_model_allowed(requested))
                from tenant_ai_agent_models import validate_cached
                company_selected = requested in allowed_models or validate_cached(tenant, integration, requested)
                if not creating:
                    cur.execute('SELECT model FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid', (tenant, identifier(agent_id)))
                    current_model = cur.fetchone()
                    if current_model and requested == current_model['model']:
                        company_selected = True
                        platform_selected = True
                if not platform_selected and (not integration.get('secrets') or config.get('enabled') is not True
                                              or config.get('consent') is not True or not company_selected):
                    raise TenantLinearError('Model yalnız aktiv mövcud Chat AI provayderindən seçilə bilər.', 409)
            for scope in patch.get('scopes', []):
                from tenant_comment_ai_policy import COMMENT_SCOPES
                if scope.get('provider') in COMMENT_SCOPES:
                    continue  # Authorized and pinned with exact capability below.
                if scope.get('provider') == 'all_channels':
                    cur.execute('''SELECT 1 FROM saas_tenant_members WHERE tenant_id=%s::uuid
                      AND telegram_id=%s AND active AND role='owner' FOR SHARE''', (tenant,actor))
                    if not cur.fetchone():
                        raise TenantLinearError('ai_all_channels_owner_required',403)
                    continue
                if scope.get('provider') == 'operator_widget':
                    from tenant_operator_widget_queue import source as widget_source
                    binding = widget_source(cur, {**profile,'tenant_id':tenant}, 'update')
                    if not binding or str(binding[0]) != scope['channel_id']:
                        raise TenantLinearError('Widget source is unavailable.',409)
                    continue
                if scope.get('provider') == 'instagram':
                    from tenant_instagram_source import agent_channel
                    if scope['channel_id'] != agent_channel(cur,tenant,actor):
                        raise TenantLinearError('instagram_source_unavailable',409)
                    continue
                if scope.get('provider') == 'tiktok':
                    from tenant_tiktok_source import source_for
                    if scope['channel_id'] != source_for(tenant):
                        raise TenantLinearError('TikTok source is unavailable.', 409)
                    continue
                if scope.get('provider') == 'native_stage':
                    cur.execute('''SELECT 1 FROM saas_tenant_pipelines p
                      JOIN saas_tenant_pipeline_stages s USING (tenant_id,pipeline_id)
                      WHERE p.tenant_id=%s::uuid AND p.pipeline_id=%s AND s.stage_id=%s AND p.active
                        AND (p.settings->>'provider'='beintaskbot'
                          OR (COALESCE(p.settings->>'provider','')='' AND p.pipeline_id !~ '^[1-9][0-9]*$'))''',
                      (tenant, scope['pipeline_id'], scope['stage_id']))
                elif scope.get('provider', 'kommo') == 'connect':
                    cur.execute('''SELECT 1 FROM saas_connect_channels
                      WHERE tenant_id=%s::uuid AND connect_channel_id=%s::uuid AND active=TRUE''',
                                (tenant, scope['channel_id']))
                elif not scope['pipeline_id']:
                    cur.execute('''SELECT 1 FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid
                      AND provider='kommo' AND channel_id=%s LIMIT 1''', (tenant,scope['channel_id']))
                else:
                    cur.execute('''SELECT 1 FROM saas_tenant_pipelines p
                      JOIN saas_tenant_pipeline_stages s ON s.tenant_id=p.tenant_id AND s.pipeline_id=p.pipeline_id
                      WHERE p.tenant_id=%s::uuid AND p.pipeline_id=%s AND s.stage_id=%s
                        AND p.active=TRUE''', (tenant, scope['pipeline_id'], scope['stage_id']))
                if not cur.fetchone():
                    raise TenantLinearError('Seçilmiş mənbə və ya kanal bu şirkətdə aktiv deyil.')
            if creating:
                from tenant_ai_expert_policy import validate_binding
                validate_binding(cur,tenant,None,patch)
                if patch['response_policy']['enabled']:
                    if patch['role']!='primary':
                        raise TenantLinearError('No-answer behavior is configured only on a Primary agent.',409)
                    if patch['response_policy']['action']=='call_expert':
                        from tenant_ai_expert_policy import helper_ids
                        if not helper_ids(patch.get('expert_policy') or {}):
                            raise TenantLinearError('Bind an allowed internal Expert before choosing the Expert no-answer action.',409)
                    if patch['response_policy']['action']=='consult_developer':
                        if patch['mode']!='manual': raise TenantLinearError('Developer consultation is available only in Manual mode.',409)
                        from tenant_internal_consultations import _recipient
                        _recipient(cur,tenant,patch['response_policy']['developer_id'])
                cur.execute('SELECT count(*) AS total FROM saas_ai_agents WHERE tenant_id=%s::uuid', (tenant,))
                if int((cur.fetchone() or {}).get('total') or 0) >= MAX_AGENTS:
                    raise TenantLinearError('Agent sayı həddə çatıb.')
                if patch['enabled']:
                    _ensure_no_active_scope_overlap(cur,tenant,patch['scopes'],schedule=patch['schedule'])
                    cur.execute('''SELECT s.enabled,i.secrets,i.metadata FROM saas_ai_agent_settings s
                      LEFT JOIN saas_tenant_integrations i ON i.tenant_id=s.tenant_id AND i.provider='chat_ai'
                      WHERE s.tenant_id=%s::uuid''', (tenant,))
                    readiness = cur.fetchone() or {}
                    metadata = readiness.get('metadata') or {}
                    platform_selected = platform_service_ready() and (not patch.get('model') or platform_model_allowed(patch.get('model')))
                    if readiness.get('enabled') is not True or (not platform_selected and (not readiness.get('secrets') or metadata.get('enabled') is not True or metadata.get('consent') is not True)):
                        raise TenantLinearError('Əvvəlcə AI Agents və mövcud Chat AI ayarlarını tamamlayın.', 409)
                from tenant_comment_ai_selection import bind
                patch['scopes']=bind(cur,tenant,actor,patch['scopes'],comment_proof)
                agent_uuid = uuid.uuid4()
                cur.execute('''INSERT INTO saas_ai_agents(id,tenant_id,name,instructions,enabled,mode,language,style,
                  delay_seconds,schedule,scopes,model,safety,response_policy,created_by,setup_key,role,expert_policy,access_responsible_id) VALUES(%s,%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s::jsonb,%s::jsonb,%s,%s,%s,%s::jsonb,%s)
                  RETURNING id,tenant_id,name,instructions,enabled,mode,language,style,delay_seconds,schedule,scopes,model,safety,response_policy,role,expert_policy,version,created_at,updated_at''',
                  (agent_uuid, tenant, patch['name'], patch['instructions'], patch['enabled'], patch['mode'], patch['language'], patch['style'],
                   patch['delay_seconds'], _json(patch['schedule']), _json(patch['scopes']), patch['model'], _json(patch['safety']), _json(patch['response_policy']), actor,
                   patch.get('setup_key'),patch['role'],_json(patch['expert_policy']),actor))
                result = _row(cur.fetchone())
                cur.execute('''INSERT INTO saas_ai_agent_history_identities(tenant_id,id,display_name)
                  VALUES(%s::uuid,%s::uuid,%s) ON CONFLICT(tenant_id,id) DO UPDATE SET display_name=EXCLUDED.display_name,
                    deleted_at=NULL,deleted_by=NULL''', (tenant,agent_uuid,patch['name']))
                _audit(cur, tenant, actor, 'ai_agent_created', 'ai_agent', agent_uuid, {'name': patch['name']})
            else:
                agent_uuid = identifier(agent_id)
                cur.execute('''SELECT * FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid
                  AND archived_at IS NULL FOR UPDATE''', (tenant, agent_uuid))
                previous = cur.fetchone()
                if not previous:
                    raise TenantLinearError('Agent tapılmadı.', 404)
                if previous['version'] != data['expected_version']:
                    raise TenantLinearError('Agent dəyişib. Səhifəni yeniləyin.', 409)
                require_runtime_source_boundary(cur, profile, previous)
                require_references(cur, profile, previous)
                merged = {key: previous.get(key) for key in ('name','instructions','enabled','mode','language','style','delay_seconds','schedule','scopes','model','safety','response_policy','role','expert_policy')}
                merged.update(patch)
                from tenant_comment_ai_selection import bind,reset_activation
                if 'scopes' in patch:
                    merged['scopes']=bind(cur,tenant,actor,merged['scopes'],comment_proof,previous=previous.get('scopes') or [])
                if merged['enabled'] and (not previous['enabled'] or merged['mode']!=previous['mode']):
                    merged['scopes']=reset_activation(merged['scopes'] or [])
                require_references(cur, profile, merged)
                require_runtime_source_boundary(cur, profile, merged)
                from tenant_ai_expert_policy import validate_binding
                validate_binding(cur,tenant,agent_uuid,merged,previous)
                # The recipient binding is server-owned; it lives in the
                # persisted JSON but is never accepted from a browser patch.
                (merged.get('response_policy') or {}).pop('auto_case_dispatch_owner_id',None)
                merged['safety'] = safety_policy(merged.get('safety'))
                from tenant_ai_agent_no_answer import validate_policy
                merged['response_policy'] = validate_policy(merged.get('response_policy'))
                if merged.get('mode')!='automatic':
                    merged['response_policy']['auto_case_dispatch_enabled']=False
                if _developer_routes_need_validation(merged['response_policy'],previous.get('response_policy')):
                    _validate_case_developer_destinations(cur,profile,tenant,merged['response_policy'])
                if merged['response_policy'].get('auto_case_dispatch_enabled'):
                    # Revalidation above requires the current company owner,
                    # including after an ownership transfer.
                    merged['response_policy']['auto_case_dispatch_owner_id']=actor
                else:
                    merged['response_policy'].pop('auto_case_dispatch_owner_id',None)
                if merged['response_policy']['enabled']:
                    if merged['role']!='primary':
                        raise TenantLinearError('No-answer behavior is configured only on a Primary agent.',409)
                    if merged['response_policy']['action']=='call_expert':
                        from tenant_ai_expert_policy import helper_ids
                        if not helper_ids(merged.get('expert_policy') or {}):
                            raise TenantLinearError('Bind an allowed internal Expert before choosing the Expert no-answer action.',409)
                    if merged['response_policy']['action']=='consult_developer':
                        if merged['mode']!='manual': raise TenantLinearError('Developer consultation is available only in Manual mode.',409)
                        from tenant_internal_consultations import _recipient
                        _recipient(cur,tenant,merged['response_policy']['developer_id'])
                if merged['enabled']:
                    _ensure_no_active_scope_overlap(cur,tenant,merged['scopes'],exclude_agent=agent_uuid,schedule=merged['schedule'])
                if merged['enabled'] and not previous['enabled']:
                    cur.execute('''SELECT s.enabled,i.secrets,i.metadata FROM saas_ai_agent_settings s
                      LEFT JOIN saas_tenant_integrations i ON i.tenant_id=s.tenant_id AND i.provider='chat_ai'
                      WHERE s.tenant_id=%s::uuid''', (tenant,))
                    readiness = cur.fetchone() or {}
                    metadata = readiness.get('metadata') or {}
                    platform_selected = platform_service_ready() and (not merged.get('model') or platform_model_allowed(merged.get('model')))
                    if readiness.get('enabled') is not True or (not platform_selected and (not readiness.get('secrets') or metadata.get('enabled') is not True or metadata.get('consent') is not True)):
                        raise TenantLinearError('Əvvəlcə AI Agents və mövcud Chat AI ayarlarını tamamlayın.', 409)
                cur.execute('''UPDATE saas_ai_agents SET name=%s,instructions=%s,enabled=%s,mode=%s,language=%s,
                  style=%s,delay_seconds=%s,schedule=%s::jsonb,scopes=%s::jsonb,model=%s,safety=%s::jsonb,response_policy=%s::jsonb,role=%s,expert_policy=%s::jsonb,version=version+1,updated_at=now()
                  WHERE tenant_id=%s::uuid AND id=%s::uuid
                  RETURNING id,tenant_id,name,instructions,enabled,mode,language,style,delay_seconds,schedule,scopes,model,safety,response_policy,role,expert_policy,version,created_at,updated_at''',
                  (merged['name'], merged['instructions'], merged['enabled'], merged['mode'], merged['language'], merged['style'], merged['delay_seconds'],
                  _json(merged['schedule']), _json(merged['scopes']), merged['model'], _json(merged['safety']), _json(merged['response_policy']), merged['role'],_json(merged['expert_policy']),tenant, agent_uuid))
                result = _row(cur.fetchone())
                cur.execute('''INSERT INTO saas_ai_agent_history_identities(tenant_id,id,display_name)
                  VALUES(%s::uuid,%s::uuid,%s) ON CONFLICT(tenant_id,id) DO UPDATE SET display_name=EXCLUDED.display_name
                  WHERE saas_ai_agent_history_identities.deleted_at IS NULL''', (tenant,agent_uuid,merged['name']))
                _audit(cur, tenant, actor, 'ai_agent_updated', 'ai_agent', agent_uuid, {'version': result['version']})
            cur.execute("SELECT to_regclass('saas_connect_conversations') IS NOT NULL AS available")
            if (cur.fetchone() or {}).get('available'):
                from tenant_ai_agent_connect import reconcile_tenant_connect_assignments
                from tenant_ai_scoped_access import document_profile
                if document_profile(cur, profile) is None:
                    reconcile_tenant_connect_assignments(cur, tenant)
                else:
                    scoped_config = patch if creating else merged
                    channels = [row['channel_id'] for row in scoped_config.get('scopes') or [] if row.get('provider') == 'connect']
                    reconcile_tenant_connect_assignments(cur, tenant, channel_ids=channels)
            result = mutation_receipt(cur, profile, result)
        if connection is None: conn.commit()
    return result


def _developer_routes_need_validation(current,previous=None):
    """Revoked routes cannot block a safe stop; new stored routes still need access."""
    if current.get('auto_case_dispatch_enabled'):return True
    if current.get('developer_routing')!='primary_reserve':return False
    previous=previous or {}
    return (current.get('developer_destinations') or [])!=(previous.get('developer_destinations') or []) or current.get('developer_reserve_destination')!=previous.get('developer_reserve_destination')


def _validate_case_developer_destinations(cur,profile,tenant,response_policy):
    """Bind auto-dispatch recipients to the same visible, active Developer targets as manual sends."""
    from tenant_dialog_consultations import access,developer_target
    if not response_policy.get('auto_case_dispatch_enabled') and not response_policy.get('developer_destinations') and not response_policy.get('developer_reserve_destination'):
        return
    access_tenant,_actor,dialogs_policy=access(cur,profile,'dialogs')
    if str(access_tenant)!=str(tenant):raise TenantLinearError('Developer recipients are outside this company.',403)
    if response_policy.get('auto_case_dispatch_enabled'):
        if dialogs_policy.profile.get('role')!='owner':
            raise TenantLinearError('Only the owner can enable automatic external developer dispatch.',403)
        cur.execute('SELECT owner_telegram_id FROM saas_tenants WHERE id=%s::uuid FOR SHARE',(tenant,))
        if (cur.fetchone() or {}).get('owner_telegram_id')!=_actor:
            raise TenantLinearError('Only the current company owner can enable automatic external developer dispatch.',403)
    routes=list(response_policy.get('developer_destinations') or [])
    if response_policy.get('developer_reserve_destination'):
        routes.append(response_policy['developer_reserve_destination'])
    for row in routes:
        developer_target(cur,tenant,dialogs_policy,row['channel_id'],row['conversation_id'])


def _require_owner(cur, tenant, actor):
    """Archiving changes dialogue ownership, so delegated AI management is insufficient."""
    cur.execute('''SELECT role FROM saas_tenant_members
      WHERE tenant_id=%s::uuid AND telegram_id=%s FOR SHARE''', (tenant, actor))
    if (cur.fetchone() or {}).get('role') != 'owner':
        raise TenantLinearError('Yalnız şirkət sahibi agenti köçürə və ya həmişəlik silə bilər.', 403)


def _recipient_covers_dialog(scopes, provider, channel_id, conversation_id):
    if provider == 'connect':
        from tenant_ai_agent_connect import scope_matches
        from tenant_ai_group_coordination import group_jid
        return scope_matches(scopes, str(channel_id or ''), is_group=bool(group_jid(conversation_id)))
    # Legacy Kommo rows retain a channel id.  An empty scoped channel means
    # the existing Kommo scope covers every channel in that pipeline binding.
    return any(isinstance(scope, dict) and str(scope.get('provider') or 'kommo') == 'kommo'
               and (not str(scope.get('channel_id') or '')
                    or str(scope.get('channel_id') or '') == str(channel_id or ''))
               for scope in (scopes or []))


def delete_agent(profile, agent_id, *, replacement_agent_id=None, expected_version=None):
    """Archive an agent and atomically move its dialogue bindings.

    Historical runs, drafts, knowledge and test sessions deliberately keep the
    original agent id.  Moved dialogues are paused, never implicitly resumed.
    """
    agent_uuid = identifier(agent_id)
    replacement_uuid = identifier(replacement_agent_id) if replacement_agent_id else None
    if not replacement_uuid:
        raise TenantLinearError('Dialoqların ötürüləcəyi agenti seçin.', 400)
    if replacement_uuid == agent_uuid:
        raise TenantLinearError('Qəbul edən agent silinən agentdən fərqli olmalıdır.', 409)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor = _authorize(cur, profile)
            _require_owner(cur, tenant, actor)
            cur.execute('''SELECT * FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid
              FOR UPDATE''', (tenant,agent_uuid))
            source = cur.fetchone()
            if not source or source.get('archived_at'):
                raise TenantLinearError('Agent tapılmadı.', 404)
            if expected_version is not None and int(source['version']) != int(expected_version):
                raise TenantLinearError('Agent dəyişib. Səhifəni yeniləyin.', 409)
            cur.execute('''SELECT * FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid
              AND archived_at IS NULL FOR UPDATE''', (tenant,replacement_uuid))
            replacement = cur.fetchone()
            if not replacement or replacement.get('role', 'primary') != 'primary':
                raise TenantLinearError('Qəbul edən aktiv əsas agent olmalıdır.', 409)
            cur.execute('''SELECT tenant_id,provider,channel_id,conversation_id,state,agent_assignment_id
              FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND agent_id=%s::uuid
              FOR UPDATE''', (tenant,agent_uuid))
            dialogs = cur.fetchall()
            uncovered = [row for row in dialogs if not _recipient_covers_dialog(
                replacement.get('scopes') or [], row['provider'], row.get('channel_id'), row['conversation_id'])]
            if uncovered:
                raise TenantLinearError('Qəbul edən agent bütün təyin edilmiş dialoq kanallarına icazəli deyil.', 409)
            # Fence pending source work before changing bindings. A terminal
            # result stays historical; no replacement job is created.
            cur.execute('''UPDATE saas_ai_agent_jobs SET state='skipped',revision=revision+1,
              lease_token=NULL,lease_until=NULL,error_code='agent_archived',updated_at=now()
              WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state IN ('queued','processing')''', (tenant,agent_uuid))
            cur.execute('''UPDATE saas_tenant_webhook_events SET state='skipped',completed_at=now(),error_code='agent_archived'
              WHERE tenant_id=%s::uuid AND state IN ('queued','processing') AND fingerprint IN
              (SELECT event_fingerprint FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND error_code='agent_archived')''',
              (tenant,tenant,agent_uuid))
            cur.execute("UPDATE saas_ai_agent_drafts SET state='rejected' WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='pending'", (tenant,agent_uuid))
            cur.execute('''UPDATE saas_ai_conversation_state SET agent_id=%s::uuid,
              state=CASE WHEN state='human' THEN 'human' ELSE 'paused' END,
              reason='agent_archived_transfer',assigned_to=NULL,revision=revision+1,updated_at=now()
              WHERE tenant_id=%s::uuid AND agent_id=%s::uuid''', (replacement_uuid,tenant,agent_uuid))
            # Group assignments are a separate authority registry. Preserve
            # its stopped state while moving only compatible source slots.
            cur.execute('''SELECT group_jid,assignments FROM saas_ai_group_coordination
              WHERE tenant_id=%s::uuid AND provider='connect' FOR UPDATE''', (tenant,))
            for group in cur.fetchall():
                slots = group.get('assignments') or []
                changed = False
                updated = []
                for slot in slots:
                    slot = dict(slot)
                    if str(slot.get('agent_id')) == str(agent_uuid):
                        if not _recipient_covers_dialog(replacement.get('scopes') or [], 'connect', slot.get('channel_id'), group['group_jid']):
                            raise TenantLinearError('Qəbul edən agent qrup kanalına icazəli deyil.', 409)
                        slot['agent_id'] = str(replacement_uuid); changed = True
                    updated.append(slot)
                if changed:
                    cur.execute("UPDATE saas_ai_group_coordination SET assignments=%s::jsonb,state=CASE WHEN state='human' THEN 'human' ELSE 'paused' END,reason='agent_archived_transfer',revision=revision+1,updated_at=now() WHERE tenant_id=%s::uuid AND provider='connect' AND group_jid=%s", (_json(updated),tenant,group['group_jid']))
            # Archived agents cannot remain executable through triggers or simulation.
            cur.execute("UPDATE saas_ai_agent_triggers SET enabled=FALSE,version=version+1,updated_at=now() WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND enabled=TRUE", (tenant,agent_uuid))
            cur.execute("SELECT to_regclass('saas_ai_simulation_configs') IS NOT NULL AS available")
            if (cur.fetchone() or {}).get('available'):
                cur.execute("UPDATE saas_ai_simulation_configs SET enabled=FALSE,state='stopped',agent_id=NULL,version=version+1,updated_by=%s,updated_at=now() WHERE tenant_id=%s::uuid AND agent_id=%s::uuid", (actor,tenant,agent_uuid))
            # Unlink an archived Expert from current Team policies and trigger
            # targets. Historical runs retain their original relationship.
            cur.execute('''SELECT id,expert_policy FROM saas_ai_agents WHERE tenant_id=%s::uuid
              AND id<>%s::uuid AND archived_at IS NULL FOR UPDATE''', (tenant,agent_uuid))
            for team in cur.fetchall():
                policy = dict(team.get('expert_policy') or {})
                ids = [str(value) for value in policy.get('expert_agent_ids') or [] if str(value) != str(agent_uuid)]
                if str(policy.get('expert_agent_id') or '') == str(agent_uuid):
                    policy.pop('expert_agent_id', None)
                if ids != [str(value) for value in policy.get('expert_agent_ids') or []]:
                    policy['expert_agent_ids'] = ids
                    cur.execute('''UPDATE saas_ai_agents SET expert_policy=%s::jsonb,version=version+1,updated_at=now()
                      WHERE tenant_id=%s::uuid AND id=%s::uuid''', (_json(policy),tenant,team['id']))
            cur.execute('''SELECT id,condition,actions FROM saas_ai_agent_triggers WHERE tenant_id=%s::uuid
              AND agent_id<>%s::uuid FOR UPDATE''', (tenant,agent_uuid))
            for trigger in cur.fetchall():
                condition = dict(trigger.get('condition') or {})
                ids = [str(value) for value in condition.get('expert_agent_ids') or [] if str(value) != str(agent_uuid)]
                if ids == [str(value) for value in condition.get('expert_agent_ids') or []]:
                    continue
                condition['expert_agent_ids'] = ids
                cur.execute('''UPDATE saas_ai_agent_triggers SET condition=%s::jsonb,
                  enabled=CASE WHEN %s THEN FALSE ELSE enabled END,version=version+1,updated_at=now()
                  WHERE tenant_id=%s::uuid AND id=%s::uuid''', (_json(condition),'call_expert' in (trigger.get('actions') or []),tenant,trigger['id']))
            cur.execute('''UPDATE saas_ai_agents SET enabled=FALSE,archived_at=now(),archived_by=%s,
              archived_replaced_by=%s::uuid,version=version+1,updated_at=now()
              WHERE tenant_id=%s::uuid AND id=%s::uuid''', (actor,replacement_uuid,tenant,agent_uuid))
            _audit(cur, tenant, actor, 'ai_agent_archived', 'ai_agent', agent_uuid,
                   {'replacement_agent_id': str(replacement_uuid), 'transferred_dialogs': len(dialogs)})
        conn.commit()
    return {'archived': True, 'replacement_agent_id': str(replacement_uuid), 'transferred_dialogs': len(dialogs)}


def preview_agent_deletion(profile, agent_id):
    """Show exact permanent-delete impact without exposing the agent prompt."""
    target = identifier(agent_id)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor = _authorize(cur, profile)
            _require_owner(cur, tenant, actor)
            cur.execute('''SELECT id,name,enabled,version,archived_at FROM saas_ai_agents
              WHERE tenant_id=%s::uuid AND id=%s::uuid''', (tenant,target))
            agent = cur.fetchone()
            if not agent:
                raise TenantLinearError('Agent tapılmadı.',404)
            counts = {}
            queries = {
                'assigned_dialogs': "SELECT count(*) AS n FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND agent_id=%s::uuid",
                'processing_jobs': "SELECT count(*) AS n FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='processing'",
                'queued_jobs': "SELECT count(*) AS n FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='queued'",
                'triggers': "SELECT count(*) AS n FROM saas_ai_agent_triggers WHERE tenant_id=%s::uuid AND agent_id=%s::uuid",
                'runs': "SELECT count(*) AS n FROM saas_ai_agent_runs WHERE tenant_id=%s::uuid AND agent_id=%s::uuid",
                'active_runs': "SELECT count(*) AS n FROM saas_ai_agent_runs WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='generating'",
                'drafts': "SELECT count(*) AS n FROM saas_ai_agent_drafts WHERE tenant_id=%s::uuid AND agent_id=%s::uuid",
                'pending_drafts': "SELECT count(*) AS n FROM saas_ai_agent_drafts WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='pending'",
                'sending_drafts': "SELECT count(*) AS n FROM saas_ai_agent_drafts WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='sending'",
                'active_test_turns': "SELECT count(*) AS n FROM saas_ai_test_turns t JOIN saas_ai_test_sessions s ON s.tenant_id=t.tenant_id AND s.id=t.session_id WHERE s.tenant_id=%s::uuid AND s.agent_id=%s::uuid AND t.state='generating'",
                'active_action_runs': "SELECT count(*) AS n FROM saas_ai_agent_action_runs WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='running'",
                'active_expert_tasks': "SELECT count(*) AS n FROM saas_ai_expert_tasks WHERE tenant_id=%s::uuid AND status='running' AND (principal_agent_id=%s::uuid OR expert_agent_id=%s::uuid)",
                'knowledge_sources': "SELECT count(*) AS n FROM saas_ai_knowledge_sources WHERE tenant_id=%s::uuid AND agent_id=%s::uuid",
                'published_case_links': "SELECT count(*) AS n FROM saas_knowledge_candidate_sources WHERE tenant_id=%s::uuid AND agent_id=%s::uuid",
                'analysis_campaigns': "SELECT count(*) AS n FROM saas_knowledge_campaigns WHERE tenant_id=%s::uuid AND analysis_agent_id=%s::uuid",
                'active_campaigns': "SELECT count(*) AS n FROM saas_knowledge_campaigns WHERE tenant_id=%s::uuid AND analysis_agent_id=%s::uuid AND status IN ('awaiting_budget','running','paused')",
            }
            for key, sql in queries.items():
                params=(tenant,target,target) if key=='active_expert_tasks' else (tenant,target)
                cur.execute(sql,params);counts[key]=int((cur.fetchone() or {}).get('n') or 0)
            counts['active_executions']=sum(counts.get(key,0) for key in (
                'processing_jobs','active_runs','active_test_turns','active_action_runs','active_expert_tasks'))
            _audit(cur,tenant,actor,'ai_agent_delete_preview','ai_agent',target,counts)
            return {'agent_id':str(agent['id']),'name':agent['name'],'version':int(agent['version']),
                'enabled':bool(agent['enabled']),'archived':bool(agent['archived_at']),
                'impact':counts,'confirmation_required':True,
                'irreversible':True,'provider_calls_started':False}


def permanently_delete_agent(profile, agent_id, *, expected_version, confirm_agent_id):
    """Delete live agent configuration while retaining minimal identity and history."""
    target=identifier(agent_id)
    if identifier(confirm_agent_id)!=target:
        raise TenantLinearError('Подтвердите удаление именно этого агента.',400)
    if type(expected_version) is not int or expected_version<1:
        raise TenantLinearError('Обновите карточку агента перед удалением.',409)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,actor=_authorize(cur,profile)
            _require_owner(cur,tenant,actor)
            # Use the same per-dialog lock order as assignment/Resume: dialog
            # locks first, then the agent row. Re-read assignments after the
            # agent lock so a completed concurrent assignment is also detached.
            cur.execute('SELECT id FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid',(tenant,target))
            exists=cur.fetchone()
            if not exists:
                cur.execute('SELECT display_name,deleted_at FROM saas_ai_agent_history_identities WHERE tenant_id=%s::uuid AND id=%s::uuid',(tenant,target))
                tombstone=cur.fetchone()
                if tombstone and tombstone.get('deleted_at'):
                    return {'deleted':True,'agent_id':str(target),'replayed':True}
                raise TenantLinearError('Agent tapılmadı.',404)
            cur.execute('''SELECT provider,channel_id,conversation_id FROM saas_ai_conversation_state
              WHERE tenant_id=%s::uuid AND agent_id=%s::uuid ORDER BY provider,channel_id,conversation_id''',(tenant,target))
            dialog_keys=cur.fetchall()
            from tenant_ai_dialog_scope import lock_dialog
            for key in dialog_keys:
                lock_dialog(cur,tenant,key['provider'],key.get('channel_id') or '',key['conversation_id'])
            cur.execute("SELECT group_jid,assignments FROM saas_ai_group_coordination WHERE tenant_id=%s::uuid AND provider='connect' ORDER BY group_jid",(tenant,))
            groups=cur.fetchall()
            from tenant_ai_group_coordination import lock_group
            for group in groups:
                if any(str((slot or {}).get('agent_id') or '')==str(target) for slot in (group.get('assignments') or [])):
                    lock_group(cur,tenant,group['group_jid'])
            cur.execute('SELECT * FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE',(tenant,target))
            agent=cur.fetchone()
            if not agent:
                cur.execute('SELECT display_name,deleted_at FROM saas_ai_agent_history_identities WHERE tenant_id=%s::uuid AND id=%s::uuid',(tenant,target))
                tombstone=cur.fetchone()
                if tombstone and tombstone.get('deleted_at'):
                    return {'deleted':True,'agent_id':str(target),'replayed':True}
                raise TenantLinearError('Agent tapılmadı.',404)
            if int(agent['version'])!=expected_version:
                raise TenantLinearError('Agent dəyişib. Обновите страницу перед удалением.',409)
            # Lock the queue rows before inspecting state. A worker that has
            # already claimed one makes deletion wait and then fail closed.
            cur.execute('''SELECT state,lease_until FROM saas_ai_agent_jobs
              WHERE tenant_id=%s::uuid AND agent_id=%s::uuid FOR UPDATE''',(tenant,target))
            jobs=cur.fetchall()
            if any(row['state']=='processing' for row in jobs):
                raise TenantLinearError('У агента выполняется задача. Дождитесь её завершения и повторите удаление.',409)
            cur.execute("SELECT id FROM saas_ai_agent_runs WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='generating' FOR UPDATE",(tenant,target))
            if cur.fetchone():
                raise TenantLinearError('У агента выполняется AI-анализ. Дождитесь завершения и повторите удаление.',409)
            cur.execute("SELECT id FROM saas_ai_agent_action_runs WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='running' FOR UPDATE",(tenant,target))
            if cur.fetchone():
                raise TenantLinearError('У агента выполняется действие. Дождитесь завершения и повторите удаление.',409)
            cur.execute("SELECT id FROM saas_ai_agent_drafts WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='sending' FOR UPDATE",(tenant,target))
            if cur.fetchone():
                raise TenantLinearError('Черновик сейчас отправляется. Дождитесь завершения и повторите удаление.',409)
            cur.execute("SELECT id FROM saas_ai_expert_tasks WHERE tenant_id=%s::uuid AND status='running' AND (principal_agent_id=%s::uuid OR expert_agent_id=%s::uuid) FOR UPDATE",(tenant,target,target))
            if cur.fetchone():
                raise TenantLinearError('Агент участвует в активной экспертной задаче. Дождитесь завершения.',409)
            cur.execute("SELECT t.id FROM saas_ai_test_turns t JOIN saas_ai_test_sessions s ON s.tenant_id=t.tenant_id AND s.id=t.session_id WHERE s.tenant_id=%s::uuid AND s.agent_id=%s::uuid AND t.state='generating' FOR UPDATE OF t",(tenant,target))
            if cur.fetchone():
                raise TenantLinearError('Выполняется тестовый запуск. Дождитесь завершения и повторите удаление.',409)
            cur.execute('''SELECT id FROM saas_knowledge_campaigns WHERE tenant_id=%s::uuid
              AND analysis_agent_id=%s::uuid AND status IN ('awaiting_budget','running','paused') FOR UPDATE''',(tenant,target))
            if cur.fetchone():
                raise TenantLinearError('Сначала остановите или отмените активный анализ, связанный с агентом.',409)
            cur.execute('''SELECT provider,conversation_id,state FROM saas_ai_conversation_state
              WHERE tenant_id=%s::uuid AND agent_id=%s::uuid FOR UPDATE''',(tenant,target))
            dialogs=cur.fetchall()
            cur.execute('''UPDATE saas_ai_conversation_state SET agent_id=NULL,
              state=CASE WHEN state='human' THEN 'human' ELSE 'paused' END,
              reason='agent_permanently_deleted',agent_assignment_id=NULL,
              revision=revision+1,updated_at=now()
              WHERE tenant_id=%s::uuid AND agent_id=%s::uuid''',(tenant,target))
            cur.execute('''UPDATE saas_ai_agent_jobs SET state='skipped',revision=revision+1,
              lease_token=NULL,lease_until=NULL,error_code='agent_permanently_deleted',updated_at=now()
              WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='queued' ''',(tenant,target))
            cur.execute("UPDATE saas_ai_agent_drafts SET state='rejected' WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND state='pending'",(tenant,target))
            cur.execute('''UPDATE saas_tenant_webhook_events SET state='skipped',completed_at=now(),error_code='agent_permanently_deleted'
              WHERE tenant_id=%s::uuid AND state IN ('queued','processing') AND fingerprint IN
                (SELECT event_fingerprint FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND error_code='agent_permanently_deleted')''',(tenant,tenant,target))
            cur.execute("DELETE FROM saas_ai_agent_triggers WHERE tenant_id=%s::uuid AND agent_id=%s::uuid",(tenant,target))
            cur.execute("DELETE FROM saas_ai_no_answer_state WHERE tenant_id=%s::uuid AND agent_id=%s::uuid",(tenant,target))
            cur.execute("SELECT to_regclass('saas_ai_simulation_configs') IS NOT NULL AS available")
            if (cur.fetchone() or {}).get('available'):
                cur.execute("UPDATE saas_ai_simulation_configs SET enabled=FALSE,state='stopped',agent_id=NULL,version=version+1,updated_by=%s,updated_at=now() WHERE tenant_id=%s::uuid AND agent_id=%s::uuid",(actor,tenant,target))
            cur.execute('''SELECT group_jid,assignments FROM saas_ai_group_coordination
              WHERE tenant_id=%s::uuid AND provider='connect' ORDER BY group_jid FOR UPDATE''',(tenant,))
            for group in cur.fetchall():
                slots=group.get('assignments') or []
                updated=[slot for slot in slots if str((slot or {}).get('agent_id') or '')!=str(target)]
                if len(updated)!=len(slots):
                    cur.execute('''UPDATE saas_ai_group_coordination SET assignments=%s::jsonb,
                      state=CASE WHEN state='human' THEN 'human' ELSE 'paused' END,
                      reason='agent_permanently_deleted',revision=revision+1,updated_at=now()
                      WHERE tenant_id=%s::uuid AND provider='connect' AND group_jid=%s''',(_json(updated),tenant,group['group_jid']))
            cur.execute('''SELECT id,expert_policy FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id<>%s::uuid FOR UPDATE''',(tenant,target))
            for other in cur.fetchall():
                policy=dict(other.get('expert_policy') or {})
                ids=[str(value) for value in policy.get('expert_agent_ids') or [] if str(value)!=str(target)]
                changed=ids != [str(value) for value in policy.get('expert_agent_ids') or []]
                if str(policy.get('expert_agent_id') or '')==str(target):policy.pop('expert_agent_id',None);changed=True
                if changed:
                    policy['expert_agent_ids']=ids
                    cur.execute('UPDATE saas_ai_agents SET expert_policy=%s::jsonb,version=version+1,updated_at=now() WHERE tenant_id=%s::uuid AND id=%s::uuid',(_json(policy),tenant,other['id']))
            cur.execute('''SELECT id,condition,actions FROM saas_ai_agent_triggers
              WHERE tenant_id=%s::uuid AND agent_id<>%s::uuid FOR UPDATE''',(tenant,target))
            for trigger in cur.fetchall():
                condition=dict(trigger.get('condition') or {})
                before=[str(value) for value in condition.get('expert_agent_ids') or []]
                ids=[value for value in before if value!=str(target)]
                if ids!=before:
                    condition['expert_agent_ids']=ids
                    actions=trigger.get('actions') or []
                    cur.execute('''UPDATE saas_ai_agent_triggers SET condition=%s::jsonb,
                      enabled=CASE WHEN %s THEN FALSE ELSE enabled END,
                      version=version+1,updated_at=now() WHERE tenant_id=%s::uuid AND id=%s::uuid''',(_json(condition),'call_expert' in actions,tenant,trigger['id']))
            cur.execute('''UPDATE saas_ai_agent_history_identities SET deleted_at=now(),deleted_by=%s
              WHERE tenant_id=%s::uuid AND id=%s::uuid AND deleted_at IS NULL RETURNING id''',(actor,tenant,target))
            if not cur.fetchone():
                raise TenantLinearError('История агента не подготовлена. Обновите страницу и повторите.',409)
            cur.execute('DELETE FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid RETURNING id',(tenant,target))
            if not cur.fetchone():raise TenantLinearError('Agent tapılmadı.',404)
            _audit(cur,tenant,actor,'ai_agent_permanently_deleted','ai_agent',target,{
                'paused_dialogs':len(dialogs),'skipped_queued_jobs':sum(row['state']=='queued' for row in jobs),
                'history_identity_retained':True})
        conn.commit()
    return {'deleted':True,'agent_id':str(target),'paused_dialogs':len(dialogs),'replayed':False}


def list_knowledge(profile, source_id=None, *, create_request_id=None):
    request_identity = identifier(create_request_id) if create_request_id is not None else None
    if request_identity and (not source_id or identifier(source_id)!=request_identity):
        raise TenantLinearError('Knowledge create receipt not found.',404)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor = _authorize(cur, profile)
            if source_id:
                source = identifier(source_id)
                cur.execute('''SELECT s.id,s.tenant_id,s.agent_id,COALESCE(a.name,hi.display_name) AS agent_name,s.title,s.kind,s.content,s.active,s.content_hash,s.created_by,s.provenance,
                    CASE WHEN s.provenance ? 'instruction_id' THEN 'instruction'
                         WHEN s.provenance ? 'candidate_id' THEN 'support_case' ELSE 'knowledge_source' END AS origin_type,
                    COALESCE(s.provenance->>'instruction_id',s.provenance->>'candidate_id') AS origin_id,
                    s.created_at,s.updated_at
                  FROM saas_ai_knowledge_sources s LEFT JOIN saas_ai_agents a ON a.tenant_id=s.tenant_id AND a.id=s.agent_id
                  LEFT JOIN saas_ai_agent_history_identities hi ON hi.tenant_id=s.tenant_id AND hi.id=s.agent_id
                  WHERE s.tenant_id=%s::uuid AND s.id=%s::uuid''', (tenant, source))
                row = _row(cur.fetchone())
                if not row:
                    raise TenantLinearError('Bilik mənbəyi tapılmadı.', 404)
                if request_identity:
                    provenance=row.get('provenance') or {}
                    if isinstance(provenance,str):provenance=json.loads(provenance)
                    receipt=provenance.get('manual_create_request') if isinstance(provenance,dict) else None
                    if not isinstance(receipt,dict) or receipt.get('id')!=request_identity or receipt.get('actor')!=str(actor) or str(row.get('created_by'))!=str(actor):
                        raise TenantLinearError('Knowledge create receipt not found.',404)
                return _enrich_knowledge_rows(cur,[row],tenant)[0]
            cur.execute('''SELECT s.id,s.tenant_id,s.agent_id,COALESCE(a.name,hi.display_name) AS agent_name,s.title,s.kind,s.active,s.content_hash,s.created_by,s.provenance,
              CASE WHEN s.provenance ? 'instruction_id' THEN 'instruction'
                   WHEN s.provenance ? 'candidate_id' THEN 'support_case' ELSE 'knowledge_source' END AS origin_type,
              COALESCE(s.provenance->>'instruction_id',s.provenance->>'candidate_id') AS origin_id,s.created_at,s.updated_at,
              (SELECT count(*) FROM saas_ai_knowledge_chunks c WHERE c.tenant_id=s.tenant_id AND c.source_id=s.id) AS chunks
              FROM saas_ai_knowledge_sources s LEFT JOIN saas_ai_agents a ON a.tenant_id=s.tenant_id AND a.id=s.agent_id
              LEFT JOIN saas_ai_agent_history_identities hi ON hi.tenant_id=s.tenant_id AND hi.id=s.agent_id
              WHERE s.tenant_id=%s::uuid ORDER BY s.created_at DESC,s.id''', (tenant,))
            rows=[_row(row) for row in cur.fetchall()]
            return _enrich_knowledge_rows(cur,rows,tenant)


def _enrich_knowledge_rows(cur,rows,tenant):
    parsed=[];candidate_ids=set();instruction_ids=set()
    for row in rows:
        provenance=row.get('provenance') or {}
        if isinstance(provenance,str):
            try: provenance=json.loads(provenance)
            except (TypeError,ValueError): provenance={}
        if not isinstance(provenance,dict): provenance={}
        if provenance.get('candidate_id'): candidate_ids.add(str(provenance['candidate_id']))
        if provenance.get('instruction_id'): instruction_ids.add(str(provenance['instruction_id']))
        parsed.append((row,provenance))
    candidates={}
    if candidate_ids:
        cur.execute("SELECT id::text AS id,status,reviewed_by FROM saas_knowledge_candidates WHERE tenant_id=%s::uuid AND id=ANY(%s::uuid[])",(tenant,list(candidate_ids)))
        candidates={str(item['id']):item for item in cur.fetchall()}
    instructions={};cur.execute("SELECT to_regclass('saas_instruction_lessons') IS NOT NULL AS available")
    if instruction_ids and bool((cur.fetchone() or {}).get('available')):
        cur.execute("SELECT id::text AS id,state,published_doc->>'review_status' AS review_status FROM saas_instruction_lessons WHERE tenant_id=%s::uuid AND id::text=ANY(%s::text[])",(tenant,list(instruction_ids)))
        instructions={str(item['id']):item for item in cur.fetchall()}
    for row,provenance in parsed:
        origin_id=str(provenance.get('instruction_id') or provenance.get('candidate_id') or '')
        approved_by=str(provenance.get('approved_by') or '')
        origin_type=row.get('origin_type')
        review='not_reviewed';published=False;ai_available=False
        if origin_type=='support_case':
            candidate=candidates.get(origin_id) or {};review=str(candidate.get('status') or 'missing')
            guidance=bool(candidate.get('reviewed_by') is not None and approved_by
              and str(candidate.get('reviewed_by'))==approved_by and review=='knowledge_published'
              and provenance.get('review_status')=='owner_reviewed_guidance')
            confirmed=bool(candidate.get('reviewed_by') is not None and approved_by and str(candidate.get('reviewed_by'))==approved_by and review=='approved')
            published=(confirmed or guidance) and row.get('active') is True
            ai_available=published
        elif origin_type=='instruction':
            lesson=instructions.get(origin_id) or {};review_status=str(provenance.get('review_status') or 'not_reviewed')
            review='approved' if review_status=='approved' and approved_by else review_status
            published=bool(lesson.get('state')=='published' and lesson.get('review_status')=='approved' and review=='approved' and row.get('active') is True)
            ai_available=published
        else:
            review='available' if row.get('active') is True else 'revoked'
            published=row.get('active') is True;ai_available=row.get('active') is True
        # The UI needs an explicit, non-sensitive marker to distinguish a
        # reversible user deletion from an ordinary disabled source.  Do not
        # expose the full provenance payload, which can contain workflow
        # implementation details.
        clean={key:provenance[key] for key in ('review_status','approved_by','instruction_id','candidate_id','archive') if key in provenance}
        manual_request=provenance.get('manual_create_request')
        if isinstance(manual_request,dict) and manual_request.get('id')==str(row['id']):
            row['create_request_id']=manual_request['id']
        row['provenance']=clean;row['review_status']=review;row['approved_by']=approved_by
        row['material_status']='revoked' if row.get('active') is not True else ('published' if published else review)
        row['ai_available']=bool(ai_available);row['access_scope']='agent' if row.get('agent_id') else 'company'
        row['origin_id']=origin_id
    return rows


def save_knowledge(profile, data, *, source_id=None, connection=None):
    creating = source_id is None
    if not isinstance(data, dict):
        raise TenantLinearError('Bilik mənbəyi düzgün deyil.')
    if not creating and 'agent_id' in data:
        raise TenantLinearError('Bilik mənbəyinin agenti dəyişdirilə bilməz.')
    if not creating and 'setup_key' in data:
        raise TenantLinearError('Yenidən cəhd açarı dəyişdirilə bilməz.')
    if 'create_request_id' in data and (not creating or data.get('setup_key') is not None):
        raise TenantLinearError('Knowledge create request cannot be changed or combined with setup_key.', 400)
    create_request = identifier(data['create_request_id']) if 'create_request_id' in data else None
    retry_key = validate_setup_key(data['setup_key']) if data.get('setup_key') is not None else None
    patch = validate_knowledge({k:v for k,v in data.items() if k not in {'agent_id','setup_key','create_request_id'}}, creating=creating)
    if not patch:
        raise TenantLinearError('Dəyişdiriləcək bilik ayarı yoxdur.')
    from contextlib import nullcontext
    with (nullcontext(connection) if connection is not None else _connect()) as conn:
        if connection is None:ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor = _authorize(cur, profile)
            if creating:
                bound_agent = identifier(data['agent_id']) if data.get('agent_id') else None
                if retry_key and not bound_agent:
                    raise TenantLinearError('Bilik bazasını yenidən yükləmək üçün agent seçilməlidir.')
                if bound_agent:
                    cur.execute('SELECT id FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid FOR SHARE', (tenant,bound_agent))
                    if not cur.fetchone(): raise TenantLinearError('Agent tapılmadı.',404)
                digest = hashlib.sha256(patch['content'].encode('utf-8')).hexdigest()
                request_receipt = None
                if create_request:
                    # Existing source PK is the atomic request identity; no request-path DDL.
                    request_hash = hashlib.sha256(json.dumps({'tenant':str(tenant),'actor':str(actor),
                        'agent':str(bound_agent or ''),**patch},sort_keys=True,ensure_ascii=False).encode('utf-8')).hexdigest()
                    request_receipt = {'id':str(create_request),'hash':request_hash,'actor':str(actor)}
                    def replay_request():
                        cur.execute('''SELECT id,tenant_id,agent_id,title,kind,content,active,content_hash,created_at,updated_at,provenance
                          FROM saas_ai_knowledge_sources WHERE tenant_id=%s::uuid AND id=%s::uuid''',(tenant,create_request))
                        old = _row(cur.fetchone())
                        if not old:
                            return None
                        provenance = old.pop('provenance',{}) or {}
                        if isinstance(provenance,str): provenance=json.loads(provenance)
                        if not isinstance(provenance,dict) or provenance.get('manual_create_request') != request_receipt:
                            raise TenantLinearError('Knowledge create request conflicts with an existing operation.',409)
                        return {**old,'create_request_id':str(create_request)}
                    replay = replay_request()
                    if replay:
                        return replay
                if retry_key:
                    cur.execute('''SELECT id,tenant_id,agent_id,title,kind,content,active,content_hash,created_at,updated_at
                      FROM saas_ai_knowledge_sources WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND setup_key=%s FOR SHARE''',
                                (tenant, bound_agent, retry_key))
                    existing = _row(cur.fetchone())
                    if existing:
                        if existing['content_hash'] != digest:
                            raise TenantLinearError('Eyni yenidən cəhd açarı ilə başqa bilik faylı yüklənə bilməz.', 409)
                        return existing
                    # Recover a source created by the pre-retry-key wizard,
                    # but only when it is an exact match owned by this user.
                    # More than one match is deliberately left untouched.
                    cur.execute('''SELECT id,tenant_id,agent_id,title,kind,content,active,content_hash,created_at,updated_at
                      FROM saas_ai_knowledge_sources
                      WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND created_by=%s AND setup_key IS NULL
                        AND title=%s AND kind=%s AND active=%s AND content_hash=%s
                      ORDER BY created_at DESC LIMIT 2 FOR UPDATE''',
                                (tenant, bound_agent, actor, patch['title'], patch['kind'], patch['active'], digest))
                    legacy = cur.fetchall()
                    if len(legacy) == 1:
                        cur.execute('''UPDATE saas_ai_knowledge_sources SET setup_key=%s
                          WHERE tenant_id=%s::uuid AND id=%s::uuid AND setup_key IS NULL
                          RETURNING id,tenant_id,agent_id,title,kind,content,active,content_hash,created_at,updated_at''',
                                    (retry_key, tenant, legacy[0]['id']))
                        recovered = _row(cur.fetchone())
                        if recovered:
                            _audit(cur, tenant, actor, 'ai_knowledge_setup_recovered', 'knowledge_source', recovered['id'])
                            if connection is None: conn.commit()
                            return recovered
                cur.execute('SELECT count(*) AS total FROM saas_ai_knowledge_sources WHERE tenant_id=%s::uuid', (tenant,))
                if int((cur.fetchone() or {}).get('total') or 0) >= MAX_SOURCES:
                    raise TenantLinearError('Bilik mənbələrinin sayı həddə çatıb.')
                source = create_request or uuid.uuid4()
                # Manual request UUIDs can race on BOTH id and (tenant_id,id).
                # Targeting only the PK leaves the second unique index able to
                # raise UniqueViolation. Ignore any unique collision, then use
                # the exact tenant/actor/payload receipt check below; never adopt
                # a conflicting row. Keep the legacy creation path unchanged.
                conflict = 'ON CONFLICT DO NOTHING' if create_request else 'ON CONFLICT (id) DO NOTHING'
                cur.execute('''INSERT INTO saas_ai_knowledge_sources(id,tenant_id,title,kind,content,active,content_hash,created_by,agent_id,setup_key,provenance)
                  VALUES(%s,%s::uuid,%s,%s,%s,%s,%s,%s,%s::uuid,%s,%s::jsonb)
                  '''+conflict+''' RETURNING id,tenant_id,agent_id,title,kind,content,active,content_hash,created_at,updated_at''',
                  (source, tenant, patch['title'], patch['kind'], patch['content'], patch['active'], digest, actor, bound_agent, retry_key,
                   _json({'manual_create_request':request_receipt} if request_receipt else {})))
                result = _row(cur.fetchone())
                if not result:
                    replay = replay_request() if create_request else None
                    if replay: return replay
                    raise TenantLinearError('Knowledge create request conflicts with an existing operation.',409)
                if create_request: result['create_request_id']=str(create_request)
            else:
                source = identifier(source_id)
                cur.execute('''SELECT * FROM saas_ai_knowledge_sources WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE''', (tenant, source))
                previous = cur.fetchone()
                if not previous:
                    raise TenantLinearError('Bilik mənbəyi tapılmadı.', 404)
                provenance = previous.get('provenance') or {}
                if isinstance(provenance, str):
                    try: provenance = json.loads(provenance)
                    except (TypeError, ValueError): provenance = {}
                if isinstance(provenance, dict) and provenance.get('instruction_id'):
                    raise TenantLinearError('Dərc edilmiş təlimat kitabxanasından idarə olunur. Dəyişiklik və deaktivasiya üçün Təlimatlar bölməsindən istifadə edin.', 409)
                merged = {key: previous[key] for key in ('title','kind','content','active')}
                merged.update(patch)
                digest = hashlib.sha256(merged['content'].encode('utf-8')).hexdigest()
                cur.execute('''UPDATE saas_ai_knowledge_sources SET title=%s,kind=%s,content=%s,active=%s,
                  content_hash=%s,updated_at=now() WHERE tenant_id=%s::uuid AND id=%s::uuid
                  RETURNING id,tenant_id,agent_id,title,kind,content,active,content_hash,created_at,updated_at''',
                  (merged['title'], merged['kind'], merged['content'], merged['active'], digest, tenant, source))
                result = _row(cur.fetchone())
            if creating or 'content' in patch or (not creating and result['content_hash'] != previous.get('content_hash')):
                cur.execute('DELETE FROM saas_ai_knowledge_chunks WHERE tenant_id=%s::uuid AND source_id=%s::uuid', (tenant, source))
                for index, chunk in enumerate(chunk_text(result['content'])):
                    cur.execute('INSERT INTO saas_ai_knowledge_chunks(tenant_id,source_id,chunk_no,content) VALUES(%s::uuid,%s::uuid,%s,%s)',
                                (tenant, source, index, chunk))
            _audit(cur, tenant, actor, 'ai_knowledge_created' if creating else 'ai_knowledge_updated', 'knowledge_source', source,
                   {'kind': result['kind'], 'content_hash': result['content_hash']})
        if connection is None: conn.commit()
    return result


def _knowledge_archive_role(cur, tenant, actor):
    cur.execute('SELECT role FROM saas_tenant_members WHERE tenant_id=%s::uuid AND telegram_id=%s FOR SHARE',(tenant,actor))
    if (cur.fetchone() or {}).get('role') not in {'owner','admin'}:
        raise TenantLinearError('Yalnız şirkət sahibi və ya administrator arxivləşdirə bilər.',403)


def delete_knowledge(profile, source_id):
    """Archive a standalone source, preserving chunks and historical citations."""
    source = identifier(source_id)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor = _authorize(cur, profile)
            _knowledge_archive_role(cur,tenant,actor)
            cur.execute('SELECT active,provenance FROM saas_ai_knowledge_sources WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE', (tenant, source))
            row = cur.fetchone()
            if not row:
                raise TenantLinearError('Bilik mənbəyi tapılmadı.', 404)
            provenance = row.get('provenance') or {}
            if isinstance(provenance, str):
                try: provenance = json.loads(provenance)
                except (TypeError, ValueError): provenance = {}
            if isinstance(provenance, dict) and (provenance.get('instruction_id') or provenance.get('candidate_id')):
                raise TenantLinearError('Bu material öz mənbəsindən arxivləşdirilir.',409)
            if row.get('active') is not True:
                return {'archived':True,'idempotent_replay':True}
            marker={'archived_by':actor,'kind':'manual'}
            cur.execute('''UPDATE saas_ai_knowledge_sources SET active=FALSE,
              provenance=COALESCE(provenance,'{}'::jsonb)||jsonb_build_object('archive',%s::jsonb),updated_at=now()
              WHERE tenant_id=%s::uuid AND id=%s::uuid AND active=TRUE RETURNING id''',(_json(marker),tenant,source))
            if not cur.fetchone(): raise TenantLinearError('Bilik mənbəyi dəyişib. Yenidən yoxlayın.',409)
            _audit(cur, tenant, actor, 'ai_knowledge_archived', 'knowledge_source', source)
        conn.commit()
    return {'archived': True}


def restore_knowledge(profile, source_id):
    source=identifier(source_id)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,actor=_authorize(cur,profile);_knowledge_archive_role(cur,tenant,actor)
            cur.execute('''UPDATE saas_ai_knowledge_sources SET active=TRUE,provenance=provenance-'archive',updated_at=now()
              WHERE tenant_id=%s::uuid AND id=%s::uuid AND active=FALSE AND provenance->'archive'->>'kind'='manual' RETURNING id''',(tenant,source))
            if not cur.fetchone(): raise TenantLinearError('Bərpa ediləcək arxiv mənbəsi tapılmadı.',404)
            _audit(cur,tenant,actor,'ai_knowledge_restored','knowledge_source',source)
        conn.commit()
    return {'restored':True}


def _knowledge_dedup_owner(cur, profile):
    tenant, actor = _authorize(cur, profile)
    cur.execute('SELECT role FROM saas_tenant_members WHERE tenant_id=%s::uuid AND telegram_id=%s FOR SHARE',
                (tenant, actor))
    if (cur.fetchone() or {}).get('role') != 'owner':
        raise TenantLinearError('Yalnız şirkət sahibi bilik mənbələrini birləşdirə bilər.', 403)
    return tenant, actor


def _relation_exists(cur, name):
    cur.execute('SELECT to_regclass(%s) AS relation', (name,))
    return bool((cur.fetchone() or {}).get('relation'))


def _knowledge_dedup_check(cur, tenant, canonical_id, duplicate_ids, *, lock=False):
    """Compare exact sources and their durable references without exposing text."""
    canonical=identifier(canonical_id)
    duplicates=[identifier(value) for value in duplicate_ids]
    if not duplicates or canonical in duplicates or len(set(duplicates)) != len(duplicates):
        raise TenantLinearError('Təkrarlanan mənbələr düzgün deyil.')
    ids=[canonical,*duplicates]
    suffix=' FOR UPDATE' if lock else ''
    cur.execute('''SELECT id::text AS id,agent_id::text AS agent_id,kind,active,content_hash,content,provenance,created_at,updated_at
      FROM saas_ai_knowledge_sources WHERE tenant_id=%s::uuid AND id=ANY(%s::uuid[]) ORDER BY created_at,id''' + suffix,
                (tenant,ids))
    rows=[dict(row) for row in cur.fetchall()]
    found={str(row['id']):row for row in rows}
    if set(found) != set(ids):
        raise TenantLinearError('Bilik mənbəyi tapılmadı.',404)
    base=found[canonical]
    checks=[];dependencies=[]
    for source in duplicates:
        row=found[source]
        equal=(row['kind']=='txt' and base['kind']=='txt' and base['active'] is True
               and row.get('agent_id')==base.get('agent_id') and row.get('content_hash')==base.get('content_hash')
               and str(row.get('content') or '').encode('utf-8')==str(base.get('content') or '').encode('utf-8'))
        checks.append({'source_id':source,'byte_equivalent':equal,'agent_binding_matches':row.get('agent_id')==base.get('agent_id')})
    cur.execute('''SELECT source_id::text AS source_id,chunk_no,content FROM saas_ai_knowledge_chunks
      WHERE tenant_id=%s::uuid AND source_id=ANY(%s::uuid[]) ORDER BY source_id,chunk_no''',(tenant,ids))
    chunks={value:[] for value in ids}
    for row in cur.fetchall(): chunks[str(row['source_id'])].append((int(row['chunk_no']),str(row['content'])))
    for item in checks:
        item['chunks_match']=chunks[item['source_id']]==chunks[canonical]
    for source in duplicates:
        refs={'source_id':source,'candidate_bindings':0,'quality_checks':0,'simulation_citations':0,'agent_run_citations':0}
        if _relation_exists(cur,'saas_knowledge_candidate_sources'):
            cur.execute('SELECT count(*) AS n FROM saas_knowledge_candidate_sources WHERE tenant_id=%s::uuid AND source_id=%s::uuid',(tenant,source));refs['candidate_bindings']=int(cur.fetchone()['n'])
        if _relation_exists(cur,'saas_knowledge_quality_checks'):
            cur.execute('SELECT count(*) AS n FROM saas_knowledge_quality_checks WHERE tenant_id=%s::uuid AND source_id=%s::uuid',(tenant,source));refs['quality_checks']=int(cur.fetchone()['n'])
        if _relation_exists(cur,'saas_ai_simulation_runs'):
            cur.execute("SELECT count(*) AS n FROM saas_ai_simulation_runs WHERE tenant_id=%s::uuid AND knowledge_refs @> %s::jsonb",(tenant,_json([{'source_id':source}])));refs['simulation_citations']=int(cur.fetchone()['n'])
        if _relation_exists(cur,'saas_ai_agent_runs'):
            cur.execute("SELECT count(*) AS n FROM saas_ai_agent_runs WHERE tenant_id=%s::uuid AND COALESCE(result::text,'') LIKE %s",(tenant,'%'+source+'%'));refs['agent_run_citations']=int(cur.fetchone()['n'])
        dependencies.append(refs)
    # The opaque precondition binds a subsequent archive/rollback to this
    # exact inspected source state.  It deliberately contains no source text
    # or private URLs, but includes every value whose change could make a
    # previous preview stale.
    snapshot=[{'id':source,'active':bool(found[source].get('active')),
               'agent_id':found[source].get('agent_id'),'kind':found[source].get('kind'),
               'content_hash':found[source].get('content_hash'),
               'updated_at':str(found[source].get('updated_at') or ''),
               'chunks':hashlib.sha256(json.dumps(chunks[source],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()}
              for source in ids]
    precondition=hashlib.sha256(json.dumps(snapshot,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return {'canonical_id':canonical,'duplicate_ids':duplicates,'checks':checks,'dependencies':dependencies,
            'precondition':precondition,
            # Simulation and Agent Runs cite immutable historical source ids.
            # Those citations do not make an exact duplicate active, and
            # archiving must preserve rather than rewrite them. Candidate and
            # quality tables remain a conservative guard until their own
            # lifecycle explicitly supports archival references.
            'eligible':all(item['byte_equivalent'] and item['agent_binding_matches'] and item['chunks_match'] for item in checks)
                       and not any(item['candidate_bindings'] or item['quality_checks'] for item in dependencies)}


def knowledge_deduplication(profile, data):
    """Preview, reversibly archive, or restore exact same-agent TXT duplicates.

    The source rows and chunks remain intact.  Archiving only removes duplicate
    sources from active retrieval; rollback restores exactly those rows after
    rechecking the canonical content and chunk structure.
    """
    if not isinstance(data,dict) or set(data)-{'action','canonical_id','duplicate_ids','expected_precondition','request_key'}:
        raise TenantLinearError('Bilik birləşdirmə sorğusu düzgün deyil.')
    action=str(data.get('action') or 'preview')
    if action not in {'preview','archive','rollback'} or not isinstance(data.get('duplicate_ids'),list):
        raise TenantLinearError('Bilik birləşdirmə sorğusu düzgün deyil.')
    request_key=data.get('request_key')
    if request_key is not None:
        try: request_key=str(uuid.UUID(str(request_key)))
        except (TypeError,ValueError): raise TenantLinearError('Bilik birləşdirmə sorğusu düzgün deyil.') from None
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,actor=_knowledge_dedup_owner(cur,profile)
            if request_key:
                cur.execute('''CREATE TABLE IF NOT EXISTS saas_ai_knowledge_dedup_requests(
                  tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
                  request_key UUID NOT NULL, action TEXT NOT NULL, canonical_id UUID NOT NULL,
                  duplicate_ids JSONB NOT NULL, expected_precondition TEXT NULL, result JSONB NOT NULL,
                  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                  PRIMARY KEY(tenant_id,request_key))''')
                cur.execute('''SELECT action,canonical_id::text AS canonical_id,duplicate_ids,expected_precondition,result
                  FROM saas_ai_knowledge_dedup_requests WHERE tenant_id=%s::uuid AND request_key=%s::uuid FOR UPDATE''',(tenant,request_key))
                prior=cur.fetchone()
                if prior:
                    prior_duplicates=prior['duplicate_ids']
                    prior_result=prior['result']
                    if isinstance(prior_duplicates,str): prior_duplicates=json.loads(prior_duplicates)
                    if isinstance(prior_result,str): prior_result=json.loads(prior_result)
                    same=(prior['action']==action and str(prior['canonical_id'])==str(data.get('canonical_id'))
                          and sorted(prior_duplicates or [])==sorted(str(value) for value in data['duplicate_ids'])
                          and prior.get('expected_precondition')==data.get('expected_precondition'))
                    if not same: raise TenantLinearError('Bilik birləşdirmə sorğusu təkrar istifadə edilə bilməz.',409)
                    result=prior_result or {}
                    result['idempotent_replay']=True
                    return result
            check=_knowledge_dedup_check(cur,tenant,data.get('canonical_id'),data['duplicate_ids'],lock=action!='preview')
            if action=='preview':
                return {**check,'action':'preview'}
            expected=data.get('expected_precondition')
            if expected is not None and (not isinstance(expected,str) or expected != check['precondition']):
                raise TenantLinearError('Bilik mənbələri dəyişib. Yenidən yoxlayın.',409)
            if not check['eligible']:
                raise TenantLinearError('Təkrarlanan mənbələr təhlükəsiz arxivləşdirmə üçün uyğun deyil.',409)
            if action=='archive':
                marker={'canonical_id':check['canonical_id'],'archived_by':actor}
                cur.execute('''UPDATE saas_ai_knowledge_sources SET active=FALSE,
                  provenance=COALESCE(provenance,'{}'::jsonb)||jsonb_build_object('deduplication',%s::jsonb),updated_at=now()
                  WHERE tenant_id=%s::uuid AND id=ANY(%s::uuid[]) AND active=TRUE RETURNING id''',(_json(marker),tenant,check['duplicate_ids']))
                if len(cur.fetchall())!=len(check['duplicate_ids']):
                    raise TenantLinearError('Bilik mənbələri dəyişib. Yenidən yoxlayın.',409)
                audit_action='ai_knowledge_duplicates_archived'
            else:
                cur.execute('''UPDATE saas_ai_knowledge_sources SET active=TRUE,
                  provenance=provenance-'deduplication',updated_at=now()
                  WHERE tenant_id=%s::uuid AND id=ANY(%s::uuid[]) AND active=FALSE
                    AND provenance->'deduplication'->>'canonical_id'=%s RETURNING id''',(tenant,check['duplicate_ids'],check['canonical_id']))
                if len(cur.fetchall())!=len(check['duplicate_ids']):
                    raise TenantLinearError('Arxiv qeydi geri qaytarmaq üçün uyğun deyil.',409)
                audit_action='ai_knowledge_duplicates_restored'
            _audit(cur,tenant,actor,audit_action,'knowledge_source',check['canonical_id'],{'duplicate_ids':check['duplicate_ids']})
            result={**check,'action':action,'changed_ids':check['duplicate_ids']}
            if request_key:
                cur.execute('''INSERT INTO saas_ai_knowledge_dedup_requests(tenant_id,request_key,action,canonical_id,duplicate_ids,expected_precondition,result)
                  VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s::jsonb,%s,%s::jsonb)''',
                  (tenant,request_key,action,check['canonical_id'],_json(check['duplicate_ids']),data.get('expected_precondition'),_json(result)))
        conn.commit()
    return result


def search_knowledge(profile, query, *, limit=6):
    """Bounded tenant-only retrieval for the later manual draft workflow."""
    query = str(query or '').strip()[:1000]
    if not query:
        return []
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, _ = _authorize(cur, profile)
            from tenant_knowledge_search import tsquery, patterns
            semantic_query=tsquery(query)
            semantic_patterns=patterns(query)
            cur.execute('''SELECT s.id AS source_id,s.title,s.updated_at AS source_updated_at,c.chunk_no,c.content,
              ts_rank(c.search_vector,to_tsquery('simple',%s)) AS rank
              FROM saas_ai_knowledge_chunks c JOIN saas_ai_knowledge_sources s
                ON s.tenant_id=c.tenant_id AND s.id=c.source_id
              WHERE c.tenant_id=%s::uuid AND s.active=TRUE
                AND (c.search_vector @@ to_tsquery('simple',%s) OR c.content ILIKE ANY(%s))
              ORDER BY rank DESC,s.updated_at DESC,c.chunk_no LIMIT %s''',
              (semantic_query, tenant, semantic_query, semantic_patterns, max(1, min(int(limit), 12))))
            return [{**dict(row), 'source_id': str(row['source_id'])} for row in cur.fetchall()]




def list_triggers(profile,agent_id):
    agent=identifier(agent_id)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,_=_authorize(cur,profile,action='view',agent_id=agent)
            cur.execute('''SELECT id,agent_id,name,trigger_type,condition,actions,enabled,version,created_at,updated_at
              FROM saas_ai_agent_triggers WHERE tenant_id=%s::uuid AND agent_id=%s::uuid ORDER BY created_at,id''',(tenant,agent))
            rows=cur.fetchall()
            from tenant_ai_scoped_access import context
            if context(cur, profile, 'view') is not None:
                rows = [{key: row[key] for key in ('id','agent_id','name','trigger_type','enabled','version','created_at','updated_at') if key in row} for row in rows]
    result=[]
    for row in rows:
        item=dict(row);item['id']=str(item['id']);item['agent_id']=str(item['agent_id'])
        for key in ('created_at','updated_at'):
            if item.get(key):item[key]=item[key].isoformat()
        result.append(item)
    return result


def save_trigger(profile,agent_id,data,*,trigger_id=None,connection=None):
    agent=identifier(agent_id);creating=trigger_id is None
    patch=validate_trigger({key:value for key,value in data.items() if key!='expected_version'} if isinstance(data,dict) else data,creating=creating)
    native_actions={'native_find_create_contact','native_find_create_company','native_find_create_deal','native_move_stage','native_assign_responsible','native_create_task','native_get_deal_status','native_get_task_status'}
    from contextlib import nullcontext
    with (nullcontext(connection) if connection is not None else _connect()) as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,actor=_authorize(cur,profile,action='update',agent_id=agent)
            from tenant_ai_scoped_access import require_trigger_write, mutation_receipt
            require_trigger_write(cur, profile, agent, patch)
            # Instagram sends hold the agent share lock while validating the
            # rule snapshot. Serialize rule changes, including new rows.
            cur.execute("SELECT role,expert_policy FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE",(tenant,agent))
            principal=cur.fetchone()
            if not principal:raise TenantLinearError('Agent tapılmadı.',404)
            if principal['role']!='primary':raise TenantLinearError('Internal agents cannot run client triggers.',409)
            from tenant_ai_expert_policy import helper_ids
            if not set((patch.get('condition') or {}).get('expert_agent_ids',[]))<=set(helper_ids(principal['expert_policy'] or {})):
                raise TenantLinearError('Select only this primary agent’s internal helpers.',409)
            existing = None
            if creating and patch.get('setup_key'):
                cur.execute('''SELECT id,agent_id,name,trigger_type,condition,actions,enabled,version,created_at,updated_at
                  FROM saas_ai_agent_triggers WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND setup_key=%s FOR SHARE''',
                            (tenant,agent,patch['setup_key']))
                existing = cur.fetchone()
                if not existing:
                    cur.execute('''SELECT id,agent_id,name,trigger_type,condition,actions,enabled,version,created_at,updated_at
                      FROM saas_ai_agent_triggers
                      WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND setup_key IS NULL
                        AND name=%s AND trigger_type=%s AND condition=%s::jsonb AND actions=%s::jsonb AND enabled=%s
                      ORDER BY created_at DESC LIMIT 2 FOR UPDATE''',
                                (tenant, agent, patch['name'], patch['trigger_type'], _json(patch['condition']),
                                 _json(patch['actions']), patch['enabled']))
                    legacy = cur.fetchall()
                    if len(legacy) == 1:
                        cur.execute('''UPDATE saas_ai_agent_triggers SET setup_key=%s
                          WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND id=%s::uuid AND setup_key IS NULL
                          RETURNING id,agent_id,name,trigger_type,condition,actions,enabled,version,created_at,updated_at''',
                                    (patch['setup_key'], tenant, agent, legacy[0]['id']))
                        existing = cur.fetchone()
                        if existing:
                            _audit(cur,tenant,actor,'ai_agent_trigger_setup_recovered','ai_agent_trigger',existing['id'])
            if existing:
                result=dict(existing)
            if not existing and any(action in patch.get('actions',[]) for action in ('create_task','update_phone','move_stage')):
                cur.execute('SELECT crm_actions_enabled FROM saas_ai_agent_settings WHERE tenant_id=%s::uuid FOR SHARE',(tenant,))
                settings=cur.fetchone() or {}
                if patch.get('enabled') and settings.get('crm_actions_enabled') is not True:
                    raise TenantLinearError('Əvvəlcə şirkət səviyyəsində AI CRM əməliyyatlarını aktiv edin.',409)
            if patch.get('enabled') and native_actions.intersection(patch.get('actions',[])):
                cur.execute('SELECT native_crm_actions_enabled FROM saas_ai_agent_settings WHERE tenant_id=%s::uuid FOR SHARE',(tenant,))
                if profile.get('role')!='owner' or (cur.fetchone() or {}).get('native_crm_actions_enabled') is not True:
                    raise TenantLinearError('Native CRM əməliyyatları yalnız sahib tərəfindən ayrıca aktivləşdirilə bilər.',403)
            if creating:
                if patch.get('enabled'):
                    from tenant_ai_tool_grants import require_trigger_grants
                    require_trigger_grants(cur,tenant,agent,patch.get('actions',[]),patch.get('condition'))
                if not existing:
                    trigger_uuid=uuid.uuid4()
                    cur.execute('''INSERT INTO saas_ai_agent_triggers(tenant_id,id,agent_id,name,trigger_type,condition,actions,enabled,setup_key)
                      VALUES(%s::uuid,%s,%s::uuid,%s,%s,%s::jsonb,%s::jsonb,%s,%s)
                      RETURNING id,agent_id,name,trigger_type,condition,actions,enabled,version,created_at,updated_at''',
                      (tenant,trigger_uuid,agent,patch['name'],patch['trigger_type'],_json(patch['condition']),_json(patch['actions']),patch['enabled'],patch.get('setup_key')))
                    result=dict(cur.fetchone())
                    _audit(cur,tenant,actor,'ai_agent_trigger_created','ai_agent_trigger',trigger_uuid,{'type':patch['trigger_type']})
            else:
                trigger_uuid=identifier(trigger_id)
                if type(data.get('expected_version')) is not int:raise TenantLinearError('Trigger versiyası yoxdur.',409)
                cur.execute('SELECT * FROM saas_ai_agent_triggers WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND id=%s::uuid FOR UPDATE',(tenant,agent,trigger_uuid))
                previous=cur.fetchone()
                if not previous:raise TenantLinearError('Trigger tapılmadı.',404)
                if previous['version']!=data['expected_version']:raise TenantLinearError('Trigger dəyişib. Səhifəni yeniləyin.',409)
                require_trigger_write(cur, profile, agent, previous)
                merged={key:previous[key] for key in ('name','trigger_type','condition','actions','enabled')};merged.update(patch)
                require_trigger_write(cur, profile, agent, merged)
                if (previous['condition'].get('semantic') or merged['condition'].get('semantic')):
                    validate_trigger(merged)
                if merged['enabled']:
                    from tenant_ai_tool_grants import require_trigger_grants
                    require_trigger_grants(cur,tenant,agent,merged['actions'],merged['condition'])
                if merged['enabled'] and any(action in merged['actions'] for action in ('create_task','update_phone','move_stage')):
                    cur.execute('SELECT crm_actions_enabled FROM saas_ai_agent_settings WHERE tenant_id=%s::uuid',(tenant,))
                    if (cur.fetchone() or {}).get('crm_actions_enabled') is not True:raise TenantLinearError('AI CRM əməliyyatları söndürülüb.',409)
                if merged['enabled'] and native_actions.intersection(merged['actions']):
                    cur.execute('SELECT native_crm_actions_enabled FROM saas_ai_agent_settings WHERE tenant_id=%s::uuid',(tenant,))
                    if profile.get('role')!='owner' or (cur.fetchone() or {}).get('native_crm_actions_enabled') is not True:
                        raise TenantLinearError('Native CRM əməliyyatları söndürülüb.',409)
                cur.execute('''UPDATE saas_ai_agent_triggers SET name=%s,trigger_type=%s,condition=%s::jsonb,actions=%s::jsonb,
                  enabled=%s,version=version+1,updated_at=now() WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND id=%s::uuid
                  RETURNING id,agent_id,name,trigger_type,condition,actions,enabled,version,created_at,updated_at''',
                  (merged['name'],merged['trigger_type'],_json(merged['condition']),_json(merged['actions']),merged['enabled'],tenant,agent,trigger_uuid))
                result=dict(cur.fetchone())
                _audit(cur,tenant,actor,'ai_agent_trigger_updated','ai_agent_trigger',trigger_uuid,{'version':previous['version']+1})
            result = mutation_receipt(cur, profile, result)
        if connection is None: conn.commit()
    if 'agent_id' not in result: return result
    result['id']=str(result['id']);result['agent_id']=str(result['agent_id'])
    for key in ('created_at','updated_at'):
        if result.get(key):result[key]=result[key].isoformat()
    return result


def delete_trigger(profile,agent_id,trigger_id):
    agent=identifier(agent_id);trigger=identifier(trigger_id)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,actor=_authorize(cur,profile,action='update',agent_id=agent)
            from tenant_ai_scoped_access import require_trigger_write, document_profile
            previous = {}
            if document_profile(cur, profile) is not None:
                # Parent-agent authorization alone does not authorize removing
                # a shared CRM/helper automation. Lock its persisted contract
                # through validation and deletion so a concurrent edit cannot
                # replace a safe handoff with a privileged action in between.
                cur.execute('''SELECT actions,condition FROM saas_ai_agent_triggers
                  WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND id=%s::uuid FOR UPDATE''',
                  (tenant,agent,trigger))
                previous = cur.fetchone()
                if not previous:raise TenantLinearError('Trigger tapılmadı.',404)
            require_trigger_write(cur, profile, agent, previous)
            cur.execute('DELETE FROM saas_ai_agent_triggers WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND id=%s::uuid RETURNING id',(tenant,agent,trigger))
            if not cur.fetchone():raise TenantLinearError('Trigger tapılmadı.',404)
            _audit(cur,tenant,actor,'ai_agent_trigger_deleted','ai_agent_trigger',trigger)
        conn.commit()
    return {'deleted':True}


def _conversation_provider_allowed(cur, tenant, provider, conversation, channel_id=''):
    """Verify the server-owned tenant/provider route before changing a chat."""
    if provider == 'connect':
        if channel_id:
            cur.execute('''SELECT c.connect_channel_id::text AS channel_id FROM saas_connect_conversations c
              JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id AND ch.active=TRUE
              WHERE c.tenant_id=%s::uuid AND c.conversation_id=%s AND c.connect_channel_id=%s::uuid''',
                        (tenant, conversation, channel_id))
        else:
            cur.execute('''SELECT c.connect_channel_id::text AS channel_id FROM saas_connect_conversations c
              JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id AND ch.active=TRUE
              WHERE c.tenant_id=%s::uuid AND c.conversation_id=%s ORDER BY c.connect_channel_id LIMIT 2''', (tenant, conversation))
        rows = cur.fetchall()
        if len(rows) != 1:
            raise TenantLinearError('Connect dialoqu bu şirkətə aid deyil və ya kanal seçilməyib.', 404)
        assert_resolved(cur, tenant, str(rows[0]['channel_id']), conversation)
        return str(rows[0]['channel_id'])
    if provider != 'kommo':
        raise TenantLinearError('Mesaj mənbəyi düzgün deyil.')
    cur.execute('''SELECT 1 FROM saas_ai_conversation_state cs
      JOIN saas_tenant_integrations i ON i.tenant_id=cs.tenant_id AND i.provider='kommo' AND i.status='connected'
      WHERE cs.tenant_id=%s::uuid AND cs.provider='kommo' AND cs.conversation_id=%s
        AND EXISTS (SELECT 1 FROM saas_ai_agent_jobs j WHERE j.tenant_id=cs.tenant_id
          AND j.provider='kommo' AND j.conversation_id=cs.conversation_id) LIMIT 1''',(tenant,conversation))
    if not cur.fetchone():
        raise TenantLinearError('Conversation is not connected to this company.',404)
    return ''


def _conversation_provider_read_allowed(cur, tenant, provider, conversation, channel_id=''):
    """Resolve a tenant-owned dialogue for read-only status display.

    Management actions deliberately use the stricter admission check above.
    A stopped company or disabled agent must nevertheless remain visible in the
    chat UI, otherwise a manager cannot learn why the agent is stopped.
    """
    if provider == 'connect':
        from tenant_connect_transport import _schema as connect_schema
        connect_schema(cur.connection)
        if channel_id:
            cur.execute('''SELECT c.connect_channel_id::text AS channel_id
              FROM saas_connect_conversations c
              WHERE c.tenant_id=%s::uuid AND c.conversation_id=%s
                AND c.connect_channel_id=%s::uuid''', (tenant, conversation, channel_id))
        else:
            cur.execute('''SELECT c.connect_channel_id::text AS channel_id
              FROM saas_connect_conversations c
              WHERE c.tenant_id=%s::uuid AND c.conversation_id=%s
              ORDER BY c.connect_channel_id LIMIT 2''', (tenant, conversation))
        rows = cur.fetchall()
        if len(rows) != 1:
            raise TenantLinearError('Connect dialoqu bu şirkətə aid deyil və ya kanal seçilməyib.', 404)
        return str(rows[0]['channel_id'])
    if provider != 'kommo':
        raise TenantLinearError('Mesaj mənbəyi düzgün deyil.')
    cur.execute('''SELECT 1 FROM saas_ai_conversation_state cs
      WHERE cs.tenant_id=%s::uuid AND cs.provider='kommo' AND cs.conversation_id=%s
        AND EXISTS (SELECT 1 FROM saas_ai_agent_jobs j WHERE j.tenant_id=cs.tenant_id
          AND j.provider='kommo' AND j.conversation_id=cs.conversation_id)''', (tenant, conversation))
    if not cur.fetchone():
        raise TenantLinearError('Conversation bu şirkətə aid deyil.', 404)
    return ''


def _resume_block_reason(row, provider):
    """Return a durable, safe reason why a stopped dialogue cannot resume."""
    if not runtime_flag('AI_AGENTS_ENABLED'):
        return 'server_ai_disabled'
    if row.get('company_enabled') is not True:
        return 'company_ai_disabled'
    if row.get('company_emergency_stop') is True:
        return 'emergency_stop'
    if not tenant_status_allows_ai(row.get('tenant_status'), provider):
        return 'tenant_ai_unavailable'
    if not row.get('agent_id'):
        return 'agent_not_found'
    if row.get('agent_enabled') is not True:
        return 'agent_disabled'
    if row.get('agent_mode') == 'automatic' and row.get('auto_send_enabled') is not True:
        return 'auto_send_disabled'
    return ''


def _decorate_conversation_state(item):
    """Expose a presentation-safe effective state without changing storage."""
    state = str(item.get('state') or 'active')
    provider = str(item.get('provider') or 'kommo')
    mandatory_block = _resume_block_reason(item, provider)
    transient_block = ''
    if state == 'active':
        if item.get('latest_job_error') and item.get('latest_job_state') in {'skipped', 'failed', 'unknown'}:
            transient_block = str(item['latest_job_error'])
        elif item.get('latest_event_error') and item.get('latest_event_state') in {'skipped', 'failed', 'unknown', 'superseded'}:
            transient_block = str(item['latest_event_error'])
    effective = 'blocked' if state == 'active' and (mandatory_block or transient_block) else state
    item['display_state'] = effective
    item['resume_allowed'] = state in {'human', 'paused'} and not mandatory_block
    item['resume_block_reason'] = mandatory_block
    # A Human Mode/Pause reason explains why the agent stopped; a separate
    # resume blocker explains why it cannot be started again yet.
    item['display_reason'] = (str(item.get('reason') or '') if state in {'human', 'paused'}
                              else mandatory_block or transient_block or str(item.get('reason') or ''))
    return item


def _assert_resume_allowed(cur, tenant, provider, conversation, channel_id):
    """Resume only a tracked, still-admissible dialogue; never revive old work."""
    cur.execute('''SELECT cs.state,COALESCE(cs.agent_id,j.agent_id)::text AS agent_id,
        a.enabled AS agent_enabled,a.mode AS agent_mode,a.scopes,s.enabled AS company_enabled,
        s.emergency_stop AS company_emergency_stop,s.auto_send_enabled,t.status AS tenant_status
      FROM saas_ai_conversation_state cs
      JOIN saas_ai_agent_settings s ON s.tenant_id=cs.tenant_id
      JOIN saas_tenants t ON t.id=cs.tenant_id
      LEFT JOIN LATERAL (SELECT j0.agent_id FROM saas_ai_agent_jobs j0
        WHERE j0.tenant_id=cs.tenant_id AND j0.provider=cs.provider
          AND j0.conversation_id=cs.conversation_id AND j0.scope_channel_id=cs.channel_id
        ORDER BY j0.updated_at DESC,j0.revision DESC LIMIT 1) j ON TRUE
      LEFT JOIN saas_ai_agents a ON a.tenant_id=cs.tenant_id AND a.id=COALESCE(cs.agent_id,j.agent_id)
      WHERE cs.tenant_id=%s::uuid AND cs.provider=%s AND cs.conversation_id=%s AND cs.channel_id=%s
      FOR SHARE OF cs,s,t''', (tenant, provider, conversation, channel_scope(provider, channel_id)))
    row = cur.fetchone()
    if not row or str(row.get('state') or '') not in {'human', 'paused'}:
        raise TenantLinearError('Bu dialoq Resume üçün dayandırılmış vəziyyətdə deyil.', 409)
    block = _resume_block_reason(row, provider)
    if block:
        messages = {
            'server_ai_disabled': 'AI Agents serverdə söndürülüb.',
            'company_ai_disabled': 'AI Agents bu şirkət üçün söndürülüb.',
            'emergency_stop': 'AI Agents üçün аварийная остановка включена.',
            'tenant_ai_unavailable': 'Bu şirkətdə AI Agents işləyə bilməz.',
            'agent_not_found': 'Bu dialoq üçün AI Agent tapılmadı.',
            'agent_disabled': 'Bu dialoqun AI Agent-i söndürülüb.',
        }
        raise TenantLinearError(messages.get(block, 'AI Resume hazırda əlçatan deyil.'), 409)
    if provider == 'connect':
        from tenant_ai_agent_connect import scope_matches
        if not scope_matches(row.get('scopes'), channel_id):
            raise TenantLinearError('Agent scope no longer includes this channel.', 409)
        cur.execute('''SELECT 1 FROM saas_tenant_integrations
          WHERE tenant_id=%s::uuid AND provider='connect' AND status='connected' ''', (tenant,))
        if not cur.fetchone():
            raise TenantLinearError('Connect inteqrasiyası qoşulu deyil.', 409)
    else:
        cur.execute('''SELECT 1 FROM saas_tenant_integrations
          WHERE tenant_id=%s::uuid AND provider='kommo' AND status='connected' ''', (tenant,))
        if not cur.fetchone():
            raise TenantLinearError('Kommo inteqrasiyası qoşulu deyil.', 409)
    return row


def can_resume_owned_connect(cur,tenant,policy,channel,conversation):
    """Expose only the action, never full agent management to a dialog operator."""
    from tenant_ai_group_coordination import group_jid
    from tenant_dialog_access import independent_ai_allowed
    from tenant_dialog_lifecycle import _row as workflow, enabled
    if (not channel or group_jid(conversation) or not enabled(cur,tenant)
            or not (independent_ai_allowed(policy) or policy.can_format_support_case_with_ai())
            or not policy.allows_action('dialogs','update')):
        return False
    row=workflow(cur,tenant,channel,conversation)
    if not row or row['state']!='accepted' or str(row['operator_id'])!=str(policy.profile.get('telegram_id')):
        return False
    cur.execute("""SELECT 1 FROM saas_ai_conversation_state s
        JOIN saas_ai_agents a ON a.tenant_id=s.tenant_id AND a.id=s.agent_id
        WHERE s.tenant_id=%s::uuid AND s.provider='connect' AND s.channel_id=%s AND s.conversation_id=%s
          AND s.state IN ('human','paused') AND a.enabled AND a.mode='automatic' AND a.archived_at IS NULL""",
        (tenant,channel,conversation))
    if not cur.fetchone():
        return False
    try:
        _assert_resume_allowed(cur,tenant,'connect',conversation,channel)
    except TenantLinearError:
        return False
    return True


def _conversation_authorize(cur, profile, provider, conversation, channel_id='', *, action='view', owned_resume=False):
    # AI configuration authority does not bypass an explicit dialog source scope.
    from tenant_operator_access import access, assert_route
    from tenant_scoped_access import scoped_access_enabled
    from tenant_dialog_access import require_independent_ai
    try:
        verified=_authorize(cur,profile)
    except TenantLinearError as error:
        if error.status != 403: raise
        verified=None
    if verified is not None:
        if scoped_access_enabled():
            from tenant_scoped_access_store import read_access_profile
            from tenant_policy import TenantPolicy
            policy=TenantPolicy(read_access_profile(cur,verified[0],verified[1],lock=True) or {})
            if policy.has_scoped_access('dialogs'):
                assert_route(cur,verified[0],policy,provider,conversation,str(channel_id or ''),action=action)
        return verified
    tenant,actor,policy=access(cur,profile,'dialogs',action=action)
    if owned_resume and provider=='connect' and channel_id:
        assert_route(cur,tenant,policy,provider,conversation,str(channel_id),action=action)
        lock_dialog(cur,tenant,provider,str(channel_id),conversation)
        if can_resume_owned_connect(cur,tenant,policy,str(channel_id),conversation):
            return tenant,actor
    require_independent_ai(policy,management=True)
    assert_route(cur,tenant,policy,provider,conversation,str(channel_id or ''),action=action)
    return tenant,actor


def set_conversation_state(profile,conversation_id,state,reason='',provider='kommo',channel_id=''):
    from tenant_support_inbox_store import create_in_transaction, summarize_created
    ticket = None
    conversation=str(conversation_id or '').strip()
    provider=str(provider or 'kommo').strip().lower()
    if not conversation or len(conversation)>160 or state not in {'human','active','paused'}:
        raise TenantLinearError('Söhbət vəziyyəti düzgün deyil.')
    with _connect() as conn:
        ensure_schema(conn)
        if provider=='connect':
            from tenant_connect_transport import _schema as connect_schema
            connect_schema(conn)
            conn.commit()  # Finish DDL before acquiring group/dialogue locks.
        with conn.cursor() as cur:
            tenant,actor=_conversation_authorize(cur,profile,provider,conversation,channel_id,action='update',owned_resume=state=='active')
            resolved_channel = _conversation_provider_allowed(cur,tenant,provider,conversation,str(channel_id or ''))
            lock_dialog(cur, tenant, provider, resolved_channel, conversation)
            if provider=='connect':
                assert_resolved(cur,tenant,resolved_channel,conversation)
            from tenant_ai_group_coordination import group_jid, transition, read as read_group
            if provider == 'connect' and group_jid(conversation):
                previous_group = read_group(cur,tenant,conversation)
                transition(cur,tenant,conversation,state,str(reason)[:240],actor)
                _audit(cur,tenant,actor,'ai_group_'+state,'conversation',conversation,{'channel_id':resolved_channel})
                result = read_group(cur,tenant,conversation)
                if state=='human' and previous_group.get('state')!='human':
                    ticket=create_in_transaction(cur,tenant,resolved_channel,conversation,reason,
                        'group-handoff:'+conversation+':'+str(result['revision']),actor=actor)
                conn.commit()
                summarize_created(tenant,ticket)
                return {'provider':provider,'channel_id':resolved_channel,'conversation_id':conversation,'state':result['state'],'reason':result['reason']}

            current={}
            if provider == 'connect':
                cur.execute("SELECT state FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='connect' AND conversation_id=%s AND channel_id=%s FOR UPDATE", (tenant,conversation,resolved_channel))
                current = cur.fetchone() or {}
                if state=='human' and current.get('state')=='human':
                    conn.commit()
                    return {'conversation_id':conversation,'provider':provider,'channel_id':resolved_channel,'state':state,'reason':str(reason)[:240]}
            if state == 'active':
                # Resume only changes the durable conversation gate.  It does
                # not queue a prior inbound event, so only a future customer
                # message can create fresh AI work after this transition.
                _assert_resume_allowed(cur, tenant, provider, conversation, resolved_channel)
            candidate_id = None
            if provider == 'connect' and state == 'human':
                from tenant_ai_agent_connect import unique_unassigned_direct_agent
                candidate_id = unique_unassigned_direct_agent(cur,tenant,resolved_channel,conversation,allow_human=True)
            cur.execute('''INSERT INTO saas_ai_conversation_state
              (tenant_id,provider,conversation_id,channel_id,agent_id,state,reason)
              VALUES(%s::uuid,%s,%s,%s,%s::uuid,%s,%s)
              ON CONFLICT(tenant_id,provider,channel_id,conversation_id) DO UPDATE
              SET agent_id=COALESCE(saas_ai_conversation_state.agent_id,
                    CASE WHEN saas_ai_conversation_state.agent_assignment_id IS NULL THEN EXCLUDED.agent_id ELSE NULL END),
                state=EXCLUDED.state,reason=EXCLUDED.reason,revision=saas_ai_conversation_state.revision+1,
                resumed_at=CASE WHEN EXCLUDED.state='active' THEN clock_timestamp() ELSE saas_ai_conversation_state.resumed_at END,
                updated_at=now()''',
              (tenant,provider,conversation,resolved_channel,candidate_id,state,str(reason)[:240]))
            # A manual Pause/Human action on the scoped live pilot revokes both
            # short-lived attestations. The pilot's own handoff/follow-up
            # transitions write conversation state internally and do not use
            # this manager action path.
            if provider == 'connect' and state in {'human','paused'}:
                from tenant_ai_pilot import (SCOPED_LIVE_CHANNEL,SCOPED_LIVE_CUSTOMER,
                    SCOPED_LIVE_TENANT)
                if (str(tenant)==SCOPED_LIVE_TENANT and str(resolved_channel)==SCOPED_LIVE_CHANNEL
                        and str(conversation)==SCOPED_LIVE_CUSTOMER):
                    cur.execute("SELECT to_regclass('saas_ai_pilot_confirmations') IS NOT NULL AS available")
                    if (cur.fetchone() or {}).get('available'):
                        cur.execute('''UPDATE saas_ai_pilot_confirmations SET
                          kwid_confirmed_by=NULL,kwid_confirmed_at=NULL,kwid_expires_at=NULL,
                          owner_approved_by=NULL,owner_approved_at=NULL,owner_expires_at=NULL,updated_at=now()
                          WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id=%s''',
                          (tenant,resolved_channel,conversation))
            if provider=='connect' and state=='active':
                from tenant_ai_legacy_permit import renew
                renew(cur,tenant,resolved_channel,conversation)
            if state in {'human','paused'}:
                stop_code = 'manager_pause' if state == 'paused' else 'human_handoff'
                cur.execute("UPDATE saas_tenant_webhook_events SET state='skipped',completed_at=now(),error_code=%s WHERE tenant_id=%s::uuid AND fingerprint IN (SELECT event_fingerprint FROM saas_ai_agent_jobs WHERE tenant_id=%s::uuid AND provider=%s AND conversation_id=%s AND scope_channel_id=%s AND state IN ('queued','processing'))",(stop_code,tenant,tenant,provider,conversation,resolved_channel))
                cur.execute('''UPDATE saas_ai_agent_jobs SET state='skipped',revision=revision+1,lease_token=NULL,lease_until=NULL,
                  error_code=%s,updated_at=now() WHERE tenant_id=%s::uuid AND provider=%s AND conversation_id=%s AND scope_channel_id=%s
                  AND state IN ('queued','processing')''',(stop_code,tenant,provider,conversation,resolved_channel))
            if state == 'human' and provider == 'connect':
                ticket = create_in_transaction(cur, tenant, resolved_channel, conversation, reason,
                    'manual-handoff:' + str(uuid.uuid4()), actor=actor)
            if provider=='connect' and current.get('state')!=state:
                if state=='active' or current.get('state')=='active':
                    from tenant_ai_dialog_activity import record
                    record(cur,tenant,'connect',resolved_channel,conversation,
                           'ai_agent_resumed' if state=='active' else 'ai_agent_paused',actor=actor)
            _audit(cur,tenant,actor,'ai_conversation_'+state,'conversation',conversation,{'reason':str(reason)[:240],'provider':provider,'channel_id':resolved_channel})
        conn.commit()
    summarize_created(tenant, ticket)
    return {'conversation_id':conversation,'provider':provider,'channel_id':resolved_channel,'state':state,'reason':str(reason)[:240]}


def _group_state_overlay(item,group):
    if not group:return item
    item=dict(item)
    item.update(state=group['state'],reason=group['reason'],agent_id=group['primary_agent_id'],
                group_coordination=group,group_revision=group['revision'])
    item['display_state']=group['state'] if group['state']!='active' or group['primary_agent_id'] else 'blocked'
    item['display_reason']=group['reason'];item['blocked_reason']=group['reason']
    item['resume_allowed']=bool(group['primary_agent_id']) and group['state']!='active' and item.get('resume_allowed',False)
    return item


def read_conversation_state(profile,conversation_id,provider='kommo',channel_id=''):
    conversation=str(conversation_id or '').strip()
    provider=str(provider or 'kommo').strip().lower()
    if not conversation or len(conversation)>160:raise TenantLinearError('Söhbət identifikatoru düzgün deyil.')
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,_=_conversation_authorize(cur,profile,provider,conversation,channel_id)
            resolved_channel = _conversation_provider_read_allowed(cur,tenant,provider,conversation,str(channel_id or ''))
            if provider == 'connect':
                try:
                    assert_resolved(cur, tenant, resolved_channel, conversation)
                except TenantLinearError as error:
                    if error.status != 409: raise
                    return {'conversation_id':conversation,'provider':provider,'channel_id':resolved_channel,
                        'state':'blocked','display_state':'blocked','reason':'legacy_channel_ambiguous',
                        'display_reason':'legacy_channel_ambiguous','blocked_reason':'legacy_channel_ambiguous',
                        'resume_allowed':False,'resume_block_reason':'legacy_channel_ambiguous','tracked':True}
            from tenant_ai_group_coordination import group_jid,view as group_view
            group_snapshot=group_view(cur,tenant,conversation) if provider=='connect' and group_jid(conversation) else None
            if group_snapshot:
                from tenant_scoped_access import scoped_access_enabled
                if scoped_access_enabled():
                    from tenant_scoped_access_store import read_access_profile
                    from tenant_policy import TenantPolicy
                    from tenant_dialog_access import filter_group
                    filter_group(cur,tenant,TenantPolicy(read_access_profile(cur,tenant,int(profile['telegram_id']),lock=True) or {}),group_snapshot)
            # The route was verified above against tenant-owned Connect data.
            # Diagnostics below intentionally expose only metadata and safe
            # state/error codes; message bodies and external secrets never
            # cross this boundary.
            cur.execute('''SELECT cs.conversation_id,cs.state,cs.reason,cs.assigned_to,
                COALESCE(cs.agent_id,j.agent_id)::text AS agent_id,COALESCE(a.name,hi.display_name) AS agent_name,a.enabled AS agent_enabled,
                s.enabled AS company_enabled,s.emergency_stop AS company_emergency_stop,t.status AS tenant_status,
                cs.last_inbound_message_id,cs.last_agent_message_id,
                cs.revision,cs.updated_at,m.happened_at AS last_inbound_at,
                j.state AS latest_job_state,j.error_code AS latest_job_error,j.updated_at AS latest_job_updated_at,
                r.state AS latest_run_state,r.updated_at AS latest_run_updated_at,
                e.state AS latest_event_state,e.error_code AS latest_event_error,e.received_at AS latest_event_received_at
              FROM saas_ai_conversation_state cs
              LEFT JOIN LATERAL (
                SELECT j0.agent_id,j0.event_fingerprint,j0.state,j0.error_code,j0.updated_at,j0.revision
                FROM saas_ai_agent_jobs j0
                WHERE j0.tenant_id=cs.tenant_id AND j0.provider=cs.provider
                  AND j0.conversation_id=cs.conversation_id AND j0.scope_channel_id=cs.channel_id
                  AND (cs.provider<>'connect' OR j0.channel_id=%s)
                ORDER BY j0.updated_at DESC,j0.revision DESC LIMIT 1
              ) j ON TRUE
              LEFT JOIN saas_ai_agents a ON a.tenant_id=cs.tenant_id AND a.id=COALESCE(cs.agent_id,j.agent_id)
              LEFT JOIN saas_ai_agent_history_identities hi ON hi.tenant_id=cs.tenant_id AND hi.id=COALESCE(cs.agent_id,j.agent_id)
              LEFT JOIN saas_ai_agent_settings s ON s.tenant_id=cs.tenant_id
              LEFT JOIN saas_tenants t ON t.id=cs.tenant_id
              LEFT JOIN LATERAL (
                SELECT r0.state,r0.updated_at FROM saas_ai_agent_runs r0
                WHERE r0.tenant_id=cs.tenant_id AND r0.agent_id=j.agent_id
                  AND r0.event_fingerprint=j.event_fingerprint
                ORDER BY r0.revision DESC LIMIT 1
              ) r ON TRUE
              LEFT JOIN saas_tenant_webhook_events e ON e.tenant_id=cs.tenant_id
                AND e.fingerprint=j.event_fingerprint
              LEFT JOIN LATERAL (
                SELECT m0.happened_at FROM saas_crm_messages m0
                WHERE m0.tenant_id=cs.tenant_id AND m0.direction='incoming'
                  AND (cs.provider<>'connect' OR m0.channel='connect:'||cs.channel_id)
                  AND m0.external_id=CASE WHEN cs.provider='connect'
                    THEN 'connect:' || cs.last_inbound_message_id ELSE cs.last_inbound_message_id END
                ORDER BY m0.happened_at DESC NULLS LAST,m0.created_at DESC LIMIT 1
              ) m ON TRUE
              WHERE cs.tenant_id=%s::uuid AND cs.provider=%s AND cs.conversation_id=%s AND cs.channel_id=%s''',
                        (resolved_channel,tenant,provider,conversation,resolved_channel))
            row=cur.fetchone()
            if not row:
                # It is possible to read a verified Connect conversation
                # before the first AI state row exists.  Return that fact
                # rather than silently reporting a made-up disabled agent.
                cur.execute('''SELECT e.state,e.error_code,e.received_at
                  FROM saas_tenant_webhook_events e
                  WHERE e.tenant_id=%s::uuid AND e.provider=%s
                    AND e.payload->>'conversation_id'=%s
                    AND (%s<>'connect' OR e.payload->>'channel_id'=%s)
                  ORDER BY e.received_at DESC LIMIT 1''',
                            (tenant,provider,conversation,provider,resolved_channel))
                event = cur.fetchone() or {}
                result = {'conversation_id':conversation,'provider':provider,'channel_id':resolved_channel,
                    'state':'active','reason':'','revision':0,'tracked':False,
                    'resume_allowed':False,'display_state':'blocked' if event.get('error_code') else 'active',
                    'latest_event_state':event.get('state') or '',
                    'latest_event_error':event.get('error_code') or ''}
                if event.get('received_at'):
                    result['latest_event_received_at']=event['received_at'].isoformat()
                if result['latest_event_error']:
                    result['blocked_reason']=result['latest_event_error']
                    result['display_reason']=result['latest_event_error']
                return _group_state_overlay(result,group_snapshot)
    item=dict(row)
    item['provider']=provider;item['channel_id']=resolved_channel;item['tracked']=True
    for key in ('updated_at','last_inbound_at','latest_job_updated_at','latest_run_updated_at','latest_event_received_at'):
        if item.get(key):item[key]=item[key].isoformat()
    # Only surface durable state and error codes; the browser maps them to a
    # clear operator-facing explanation without exposing message text.
    item = _decorate_conversation_state(item)
    item['blocked_reason'] = item['display_reason']
    return _group_state_overlay(item,group_snapshot)


def read_conversation_for_lead(profile, lead_id):
    """Resolve one tenant-owned transport route; ambiguous lead IDs fail closed."""
    try:
        lead = int(lead_id)
    except (TypeError, ValueError):
        raise TenantLinearError('Sövdələşmə identifikatoru düzgün deyil.') from None
    if lead <= 0:
        raise TenantLinearError('Sövdələşmə identifikatoru düzgün deyil.')
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, _ = _authorize(cur, profile)
            cur.execute("""SELECT DISTINCT ON (j.provider) j.provider,j.channel_id,j.conversation_id,
                cs.state,cs.reason,cs.revision,
                (j.provider='connect' AND ai_legacy_blocked(j.tenant_id,j.channel_id,j.conversation_id)) AS legacy_scope_unresolved
              FROM saas_ai_agent_jobs j
              LEFT JOIN saas_ai_conversation_state cs ON cs.tenant_id=j.tenant_id AND cs.provider=j.provider
                AND cs.conversation_id=j.conversation_id AND cs.channel_id=j.scope_channel_id
              WHERE j.tenant_id=%s::uuid AND j.lead_id=%s
                AND (j.provider='kommo' OR (j.provider='connect' AND EXISTS (
                  SELECT 1 FROM saas_connect_conversations c WHERE c.tenant_id=j.tenant_id
                    AND c.lead_id=j.lead_id AND c.conversation_id=j.conversation_id
                    AND c.connect_channel_id::text=j.channel_id)))
              ORDER BY j.provider,j.updated_at DESC LIMIT 2""", (tenant, lead))
            rows = cur.fetchall()
            if len(rows)==1:
                _conversation_authorize(cur,profile,rows[0]['provider'],rows[0]['conversation_id'],rows[0].get('channel_id') or '')
    if len(rows) != 1:
        return None
    row = rows[0]
    if row.get('legacy_scope_unresolved'):
        row = {**row, 'state':'blocked', 'reason':'legacy_channel_ambiguous'}
    return {'conversation_id': str(row['conversation_id']), 'state': row.get('state') or 'active',
            'provider': row['provider'], 'channel_id': row.get('channel_id') or '',
            'reason': row.get('reason') or '', 'revision': int(row.get('revision') or 0)}










def list_handoffs(profile,limit=50):
    """List tenant-owned dialogue state for the AI console.

    The historical endpoint name is retained for compatibility, but the
    console needs to see active chats as well as paused/human ones in order to
    explain why an agent is (or is not) responding.  Only transport metadata,
    durable state and error codes are returned; never message text or secrets.
    """
    with _connect() as conn:
        ensure_schema(conn)
        from tenant_connect_transport import _schema as ensure_connect_schema
        ensure_connect_schema(conn)
        with conn.cursor() as cur:
            from tenant_ai_management_access import require_unrestricted_dialog_read
            require_unrestricted_dialog_read(cur, profile)
            tenant,_=_authorize(cur,profile)
            cur.execute('''SELECT cs.provider,cs.conversation_id,cs.state,cs.reason,cs.updated_at,
                COALESCE(cs.agent_id,j.agent_id)::text AS agent_id,cs.last_inbound_message_id,cs.last_agent_message_id,
                COALESCE(a.name,hi.display_name) AS agent_name,a.enabled AS agent_enabled,
                COALESCE(NULLIF(c.contact_name,''),NULLIF(c.phone,''),NULLIF(d.contact_name,''),NULLIF(d.name,''),cs.conversation_id) AS customer_name,
                CASE WHEN cs.provider='connect' THEN COALESCE(NULLIF(ch.name,''),j.channel_id,'WhatsApp')
                  ELSE COALESCE(NULLIF(j.channel_id,''),'Kommo') END AS channel_name,
                s.enabled AS company_enabled,s.emergency_stop AS company_emergency_stop,t.status AS tenant_status,
                j.lead_id,j.talk_id,j.channel_id,j.state AS latest_job_state,
                j.error_code AS latest_job_error,j.updated_at AS latest_job_updated_at,
                inbound.happened_at AS last_inbound_at,agent_message.happened_at AS last_agent_at
              FROM saas_ai_conversation_state cs
              LEFT JOIN LATERAL (SELECT agent_id,lead_id,talk_id,channel_id,state,error_code,updated_at
                FROM saas_ai_agent_jobs j0 WHERE j0.tenant_id=cs.tenant_id
                  AND j0.provider=cs.provider AND j0.conversation_id=cs.conversation_id AND j0.scope_channel_id=cs.channel_id
                ORDER BY j0.updated_at DESC,j0.revision DESC LIMIT 1) j ON TRUE
              LEFT JOIN saas_ai_agents a ON a.tenant_id=cs.tenant_id AND a.id=COALESCE(cs.agent_id,j.agent_id)
              LEFT JOIN saas_ai_agent_history_identities hi ON hi.tenant_id=cs.tenant_id AND hi.id=COALESCE(cs.agent_id,j.agent_id)
              LEFT JOIN saas_ai_agent_settings s ON s.tenant_id=cs.tenant_id
              LEFT JOIN saas_tenants t ON t.id=cs.tenant_id
              LEFT JOIN saas_connect_conversations c ON c.tenant_id=cs.tenant_id
                AND c.conversation_id=cs.conversation_id AND c.connect_channel_id::text=j.channel_id
              LEFT JOIN saas_connect_channels ch ON ch.tenant_id=cs.tenant_id AND ch.connect_channel_id::text=j.channel_id
              LEFT JOIN saas_crm_deals d ON d.tenant_id=cs.tenant_id AND d.kommo_lead_id=j.lead_id
              LEFT JOIN LATERAL (SELECT m.happened_at FROM saas_crm_messages m
                WHERE m.tenant_id=cs.tenant_id AND m.direction='incoming'
                  AND m.external_id=CASE WHEN cs.provider='connect'
                    THEN 'connect:' || cs.last_inbound_message_id ELSE cs.last_inbound_message_id END
                ORDER BY m.happened_at DESC NULLS LAST,m.created_at DESC LIMIT 1) inbound ON TRUE
              LEFT JOIN LATERAL (SELECT m.happened_at FROM saas_crm_messages m
                WHERE m.tenant_id=cs.tenant_id AND m.direction='outgoing'
                  AND m.external_id=CASE WHEN cs.provider='connect'
                    THEN 'connect:' || cs.last_agent_message_id ELSE cs.last_agent_message_id END
                ORDER BY m.happened_at DESC NULLS LAST,m.created_at DESC LIMIT 1) agent_message ON TRUE
              WHERE cs.tenant_id=%s::uuid
              ORDER BY cs.updated_at DESC LIMIT %s''',(tenant,max(1,min(int(limit),100))))
            rows=cur.fetchall()
    result=[]
    for row in rows:
        item=_decorate_conversation_state(dict(row))
        for key in ('updated_at','last_inbound_at','last_agent_at','latest_job_updated_at'):
            if item.get(key):item[key]=item[key].isoformat()
        result.append(item)
    return result


def list_connect_diagnostics(profile, limit=50):
    """Return tenant-local Connect processing checkpoints, without message text."""
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            from tenant_ai_management_access import require_unrestricted_dialog_read
            require_unrestricted_dialog_read(cur, profile)
            tenant, _ = _authorize(cur, profile)
            return read_connect_diagnostics(cur, tenant, limit)


def read_connect_diagnostics(cur, tenant, limit=50):
    """Internal projection; caller must authorize and hold membership locks."""
    import os
    from tenant_ai_agent_runtime_flags import configured as runtime_configured, staging_mode
    cur.execute('''SELECT t.status AS tenant_status,s.tenant_id IS NOT NULL AS company_settings_configured,
        COALESCE(s.enabled,FALSE) AS company_ai_enabled,
        s.auto_send_enabled AS automatic_send_enabled,COALESCE(s.emergency_stop,FALSE) AS emergency_stop,
        COALESCE(s.auto_send_enabled,FALSE) AS auto_send_enabled,
        (SELECT count(*) FROM saas_tenant_integrations i WHERE i.tenant_id=t.id
          AND i.provider='connect' AND i.status='connected') AS connected_connect_accounts,
        (SELECT count(*) FROM saas_connect_channels c WHERE c.tenant_id=t.id AND c.active=TRUE) AS active_connect_channels
      FROM saas_tenants t LEFT JOIN saas_ai_agent_settings s ON s.tenant_id=t.id
      WHERE t.id=%s::uuid''', (tenant,))
    system = dict(cur.fetchone() or {})
    system['tenant_id'] = tenant
    cur.execute('''SELECT connect_channel_id::text AS channel_id,name,status,active
      FROM saas_connect_channels WHERE tenant_id=%s::uuid ORDER BY name,connect_channel_id''', (tenant,))
    channels = [dict(row) for row in cur.fetchall()]
    cur.execute('''SELECT id::text AS agent_id,name,enabled,mode,scopes
      FROM saas_ai_agents WHERE tenant_id=%s::uuid ORDER BY created_at,id''', (tenant,))
    agent_rows = cur.fetchall()
    agents = []
    for row in agent_rows:
        item = dict(row)
        scopes = item.get('scopes') if isinstance(item.get('scopes'), list) else []
        item['connect_scope_channel_ids'] = [str(scope.get('channel_id') or '')
            for scope in scopes if isinstance(scope, dict)
            and str(scope.get('provider') or '').casefold() == 'connect']
        item.pop('scopes', None)
        agents.append(item)
    cur.execute('''SELECT COALESCE(e.received_at,m.happened_at) AS received_at,
        CASE WHEN e.fingerprint IS NULL THEN 'stored_not_queued' ELSE e.state END AS event_state,
        e.error_code AS event_error,SUBSTRING(m.channel FROM 9) AS channel_id,
        COALESCE(a.name,hi.display_name) AS agent_name,a.enabled AS agent_enabled,a.mode AS agent_mode,
        s.enabled AS company_ai_enabled,s.auto_send_enabled,
        j.state AS job_state,j.error_code AS job_error,j.attempts,
        r.state AS run_state,r.updated_at AS run_updated_at
      FROM saas_crm_messages m
      LEFT JOIN saas_tenant_webhook_events e ON e.tenant_id=m.tenant_id AND e.provider='connect'
        AND e.external_id=SUBSTRING(m.external_id FROM 9)
      LEFT JOIN saas_ai_agent_jobs j ON j.tenant_id=e.tenant_id AND j.event_fingerprint=e.fingerprint
      LEFT JOIN saas_ai_agents a ON a.tenant_id=j.tenant_id AND a.id=j.agent_id
      LEFT JOIN saas_ai_agent_history_identities hi ON hi.tenant_id=j.tenant_id AND hi.id=j.agent_id
      LEFT JOIN saas_ai_agent_settings s ON s.tenant_id=m.tenant_id
      LEFT JOIN LATERAL (SELECT state,updated_at FROM saas_ai_agent_runs r0
        WHERE r0.tenant_id=e.tenant_id AND r0.agent_id=j.agent_id
          AND r0.event_fingerprint=e.fingerprint ORDER BY r0.revision DESC LIMIT 1) r ON TRUE
      WHERE m.tenant_id=%s::uuid AND m.direction='incoming' AND m.channel LIKE 'connect:%%'
      ORDER BY m.happened_at DESC LIMIT %s''',
                 (tenant, max(1, min(int(limit), 100))))
    rows = cur.fetchall()
    ai_enabled = runtime_flag('AI_AGENTS_ENABLED')
    auto_send_enabled = runtime_flag('AI_AGENTS_AUTO_SEND_ENABLED')
    system['enabled_agents'] = sum(1 for agent in agents if agent.get('enabled') is True)
    result = []
    for row in rows:
        item = dict(row)
        for key in ('received_at', 'run_updated_at'):
            if item.get(key):
                item[key] = item[key].isoformat()
        item['attempts'] = int(item.get('attempts') or 0)
        item['auto_send_block_reason'] = ''
        if item.get('job_state') in {'drafted', 'sent'}:
            if item.get('agent_mode') != 'automatic':
                item['auto_send_block_reason'] = 'manual_mode'
            elif item.get('auto_send_enabled') is not True:
                item['auto_send_block_reason'] = 'company_auto_send_disabled'
            elif not runtime_flag('AI_AGENTS_AUTO_SEND_ENABLED'):
                item['auto_send_block_reason'] = 'server_auto_send_flag_disabled'
        result.append(item)
    return {
        'system': system,
        'server_flags': {
            'ai_agents_enabled': ai_enabled,
            'auto_send_enabled': auto_send_enabled,
        },
        'runtime': {
            'service_name': str(os.environ.get('RAILWAY_SERVICE_NAME') or ''),
            'service_id': str(os.environ.get('RAILWAY_SERVICE_ID') or ''),
            'deployment_id': str(os.environ.get('RAILWAY_DEPLOYMENT_ID') or ''),
            'environment_name': str(os.environ.get('RAILWAY_ENVIRONMENT_NAME') or ''),
            'environment_id': str(os.environ.get('RAILWAY_ENVIRONMENT_ID') or ''),
            'staging_mode': staging_mode(),
            'configured_ai_agents_enabled': runtime_configured('AI_AGENTS_ENABLED'),
            'configured_auto_send_enabled': runtime_configured('AI_AGENTS_AUTO_SEND_ENABLED'),
            'ai_agents_enabled': ai_enabled,
            'auto_send_enabled': auto_send_enabled,
        },
        'channels': channels,
        'agents': agents,
        'events': result,
        'latest_event_found': bool(result),
    }
