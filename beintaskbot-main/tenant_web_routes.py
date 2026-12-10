"""Compose modular SaaS APIs once, with explicit runtime dependencies.

No bot import, tenant lookup, database access or network call during mounting.
Authentication and resource policy remain in the existing API/store modules.
"""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from logging import Logger
from aiohttp import web
from tenant_notice_transport import TelegramBot
from tenant_finance_api import finance_handler
from tenant_beinsystems_operator_api import dialog_company_handler
from tenant_linear_api import linear_handler
from tenant_linear_tasks_api import tasks_handler
from tenant_proactive_risk_api import handler as proactive_risk_handler, alert_handler as proactive_risk_alert_handler
from tenant_news_api import news_handler
from tenant_news_telegram_api import handler as news_telegram_handler
from tenant_chat_ai_api import handler as chat_ai_handler
from tenant_chat_ai_api import model_management_handler as chat_ai_model_handler
from tenant_chat_ai_api import recorded_voice_access_handler as chat_ai_recorded_voice_access_handler
from tenant_chat_send_api import handler as chat_send_handler, receipt_handler as chat_receipt_handler, send_status_handler as chat_send_status_handler, close_unsubmitted_handler as chat_close_unsubmitted_handler
from tenant_whatsapp_reaction_api import handler as whatsapp_reaction_handler
from tenant_whatsapp_message_actions_api import handler as whatsapp_message_actions_handler
from tenant_chat_upload_api import handler as chat_upload_handler
from tenant_customer_media_api import handler as customer_media_handler, read_handler as customer_media_read_handler
from tenant_customer_voice_api import handler as customer_voice_handler, receipt_handler as customer_voice_receipt_handler, capability_handler as customer_voice_capability_handler, status_handler as customer_voice_status_handler, manual_confirmation_handler as customer_voice_manual_confirmation_handler
from tenant_chat_history_api import handler as chat_history_handler
from tenant_chat_attachment_api import handler as chat_attachment_handler
from tenant_call_recordings_api import handler as call_recordings_handler
from tenant_browser_calls_api import handler as browser_calls_handler
from tenant_whatsapp_native_api import handler as native_whatsapp_handler
from tenant_call_sources_api import handler as call_sources_handler
from tenant_whatsapp_integration_api import handler as whatsapp_integration_handler
from tenant_instagram_api import handler as instagram_handler, inbox_handler as instagram_inbox_handler
from tenant_instagram_attachments import handler as instagram_attachment_handler
from tenant_instagram_transcription import handler as instagram_transcription_handler
from tenant_instagram_webhook import webhook as instagram_webhook
from tenant_instagram_comments import handler as instagram_comments_handler
from tenant_external_dialog_documents_api import handler as external_documents_handler
from tenant_chat_review_api import handler as chat_review_handler
from tenant_diagnostics_api import handler as diagnostics_handler
from tenant_owner_asr_comparison_api import handler as owner_asr_comparison_handler
from tenant_dialog_audio_transcription_api import handler as dialog_audio_transcription_handler
from tenant_deal_completion_api import handler as deal_completion_handler
from tenant_deal_completion_provider import provider as deal_provider
from tenant_ai_agents_api import handler as ai_agents_handler
from tenant_knowledge_candidates_api import handler as knowledge_candidates_handler
from tenant_support_inbox_api import handler as support_handler
from tenant_ai_testing_api import handler as testing_handler
from tenant_ai_historical_replay_api import handler as historical_replay_handler
from tenant_ai_simulation_api import handler as simulation_handler
from tenant_ai_state_api import handler as ai_state_handler
from tenant_operator_api import GroupWorkUpdates, handler as operator_handler
from tenant_dialog_compose_api import handler as dialog_compose_handler
from tenant_employee_work_status_api import handler as employee_work_status_handler
from tenant_dialog_reply_templates_api import handler as reply_templates_handler
from tenant_personal_dialog_reminders_api import handler as reminders_handler
from tenant_operator_voice_api import handler as operator_voice_handler
from tenant_dialog_consultations_api import handler as dialog_consultations_handler
from tenant_instruction_library_api import handler as instruction_handler
from tenant_night_report_api import handler as night_report_handler
from tenant_agent_reports_api import handler as agent_reports_handler
from tenant_ai_instructor_api import handler as ai_instructor_handler
from tenant_ai_administrator_api import handler as administrator_handler
from tenant_ai_learning_mcp import routes as learning_mcp_routes
from tenant_ai_business_analytics_api import (handler as business_analytics_handler,
    analyst_handler as business_analyst_handler, preferences_handler as business_analyst_preferences_handler)
from tenant_ai_business_analytics_voice import handler as business_analytics_voice_handler
from tenant_tiktok_ad_stats import handler as tiktok_ad_stats_handler
from tenant_notification_center_api import handler as notification_center_handler

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
MemberReader = Callable[[web.Request], dict | None]
CrmRequest = Callable[..., Awaitable[dict]]


@dataclass(frozen=True)
class TenantWebContext:
    member: MemberReader
    origin: str
    logger: Logger
    crm_request: CrmRequest
    wait_slot: Callable[[str], None]
    bot: Callable[[], TelegramBot | None]


def feature_routes(context: TenantWebContext) -> list[tuple[str, str, Handler]]:
    """Build before mounting so a factory error cannot leave a partial group."""
    member, origin, logger = context.member, context.origin, context.logger
    from tenant_dialog_read_access import handler as dialog_read_access_handler
    from tenant_dialog_ai_journal import handler as dialog_ai_journal_handler
    message_updates = GroupWorkUpdates(timeout=15, reject_when_full=True)
    bindings = [
        ('/api/platform/operator/dialog-company',
         dialog_company_handler(member, origin, logger, message_updates=message_updates), ('GET','POST')),
        ('/api/platform/test-call-recordings', call_recordings_handler(member,origin,logger), ('GET','POST')),
        ('/api/platform/browser-calls', browser_calls_handler(member,origin,logger), ('GET','POST')),
        ('/api/platform/browser-calls/preferences', browser_calls_handler(member,origin,logger,'preferences'), ('GET','POST')),
        ('/api/platform/call-sources/{channel_id:[0-9a-fA-F-]{36}}', call_sources_handler(member,origin,logger), ('GET','POST')),
        ('/api/platform/integrations/whatsapp', whatsapp_integration_handler(member,origin,logger), ('GET','POST')),
        ('/api/platform/integrations/instagram/account', instagram_handler(member,origin), ('GET','POST')),
        ('/api/platform/integrations/instagram/dialogs', instagram_inbox_handler(member,origin), ('GET','POST')),
        ('/api/platform/integrations/instagram/attachment', instagram_attachment_handler(member,origin), ('GET','POST')),
        ('/api/platform/integrations/instagram/transcription', instagram_transcription_handler(member,origin), ('POST',)),
        ('/api/platform/integrations/instagram/message-action', instagram_attachment_handler(member,origin,actions=True), ('POST',)),
        ('/api/platform/integrations/instagram/webhook',instagram_webhook,('GET','POST')),
        ('/api/platform/integrations/instagram/comments', instagram_comments_handler(member,origin), ('GET','POST')),
        ('/api/platform/dialogs/read-access', dialog_read_access_handler(member,origin,logger), ('POST',)),
        ('/api/platform/dialogs/ai-journal', dialog_ai_journal_handler(member,origin,logger), ('POST',)),
        ('/api/platform/dialog-documents', external_documents_handler(member,origin,logger), ('POST',)),
        ('/api/platform/browser-calls/{call_id:[0-9a-fA-F-]{36}}/audio', call_sources_handler(member,origin,logger,'audio'), ('GET',)),
        ('/api/platform/call-gateway/sync', browser_calls_handler(member,origin,logger,'sync'), ('POST',)),
        ('/api/platform/call-gateway/recording', browser_calls_handler(member,origin,logger,'recording'), ('POST',)),
        ('/api/platform/call-gateway/messages', native_whatsapp_handler(member,origin,logger,message_updates=message_updates), ('POST',)),
        ('/api/platform/test-call-recordings/{record_id:[0-9a-fA-F-]{36}}', call_recordings_handler(member,origin,logger,'audio'), ('GET',)),
        ('/api/platform/instructions', instruction_handler(member,origin,logger), ('GET','POST')),
        ('/api/platform/instructions/{lesson_id}', instruction_handler(member,origin,logger), ('GET','POST')),
        ('/api/platform/instructions/{lesson_id}/assets/{asset_id}', instruction_handler(member,origin,logger), ('GET',)),
        ('/api/platform/instruction-catalog', instruction_handler(member,origin,logger,'catalog'), ('GET',)),
        ('/api/platform/instruction-catalog/{lesson_id}', instruction_handler(member,origin,logger,'catalog'), ('GET',)),
        ('/api/platform/instruction-catalog/{lesson_id}/assets/{asset_id}', instruction_handler(member,origin,logger,'catalog'), ('GET',)),
        ('/api/instructions/shared/{token}', instruction_handler(member,origin,logger,'public'), ('GET',)),
        ('/api/instructions/shared/{token}/assets/{asset_id}', instruction_handler(member,origin,logger,'public'), ('GET',)),

        ('/api/platform/notifications', notification_center_handler(member, origin, logger), ('GET',)),
        ('/api/platform/notifications/{notification_id}/read', notification_center_handler(member, origin, logger, 'read'), ('POST',)),
        ('/api/platform/finance', finance_handler(member, origin, logger), ('GET', 'POST')),
        ('/api/platform/linear/settings', linear_handler(member, origin, logger), ('GET', 'POST')),
        ('/api/platform/linear/tasks', tasks_handler(member, origin, logger), ('GET', 'POST')),
        ('/api/platform/risks/dry-run', proactive_risk_handler(member, logger), ('GET',)),
        ('/api/platform/risks/alerts/{alert_id}', proactive_risk_alert_handler(member, logger), ('GET',)),
        ('/api/platform/news', news_handler(member, origin, logger), ('GET', 'POST')),
        ('/api/platform/news/ai', news_handler(member, origin, logger, ai=True), ('GET', 'POST')),
        ('/api/platform/chat/ai/settings', chat_ai_handler(member, origin, logger, settings=True), ('GET', 'POST')),
        ('/api/platform/chat/ai/models', chat_ai_model_handler(member, origin, logger), ('GET',)),
        ('/api/platform/chat/ai/model-probe', chat_ai_model_handler(member, origin, logger, probe=True), ('POST',)),
        ('/api/platform/chat/ai/recorded-voice-access', chat_ai_recorded_voice_access_handler(member, origin, logger), ('POST',)),
        ('/api/platform/chat/ai', chat_ai_handler(member, origin, logger), ('POST',)),
        ('/api/platform/news/telegram/settings', news_telegram_handler(member, origin, context.bot, logger, configuration=True), ('GET', 'POST')),
        ('/api/platform/news/telegram', news_telegram_handler(member, origin, context.bot, logger), ('GET', 'POST')),
        ('/api/platform/news/public/{company}', news_handler(member, origin, logger, public=True), ('GET',)),
        ('/api/platform/crm/chat/quote-receipt', chat_receipt_handler(member,logger), ('GET',)),
        ('/api/platform/crm/chat/send-status', chat_send_status_handler(member, logger), ('GET',)),
        ('/api/platform/crm/chat/send-status/close-unsubmitted', chat_close_unsubmitted_handler(member, origin, logger), ('POST',)),
        ('/api/platform/crm/chat/send', chat_send_handler(member, origin, context.crm_request, context.wait_slot, logger), ('POST',)),
        ('/api/platform/crm/chat/reaction', whatsapp_reaction_handler(member, origin, logger), ('GET','POST')),
        ('/api/platform/crm/chat/edit-message', whatsapp_message_actions_handler(member, origin, logger, action='edit'), ('GET','POST')),
        ('/api/platform/crm/chat/delete-message', whatsapp_message_actions_handler(member, origin, logger, action='delete'), ('GET','POST')),
        ('/api/platform/crm/chat/send-media', customer_media_handler(member,origin,logger), ('POST',)),
        ('/api/platform/crm/chat/media-capability', customer_media_read_handler(member,logger), ('GET',)),
        ('/api/platform/crm/chat/media-receipt', customer_media_read_handler(member,logger,receipt=True), ('GET',)),
        ('/api/platform/crm/chat/send-file', chat_upload_handler(member, origin, context.crm_request, context.wait_slot, logger), ('POST',)),
        ('/api/platform/crm/chat/send-voice', customer_voice_handler(member, origin, logger), ('POST',)),
        ('/api/platform/crm/chat/voice-receipt', customer_voice_receipt_handler(member, logger), ('GET',)),
        ('/api/platform/crm/chat/voice-manual-confirmation', customer_voice_manual_confirmation_handler(member, origin, logger), ('POST',)),
        ('/api/platform/crm/chat/voice-capability', customer_voice_capability_handler(member, logger), ('GET',)),
        ('/api/platform/crm/chat/voice-status', customer_voice_status_handler(member, logger), ('GET',)),
        ('/api/platform/crm/chat/history', chat_history_handler(member, logger), ('GET',)),
        ('/api/platform/crm/chat/attachment', chat_attachment_handler(member, context.crm_request, logger), ('GET',)),
        ('/api/platform/crm/chat/receipts', chat_review_handler(member, origin, logger), ('GET', 'POST')),
        ('/api/platform/diagnostics', diagnostics_handler(member, logger), ('GET',)),
        ('/api/platform/crm/deals/complete', deal_completion_handler(member, origin, deal_provider(context.crm_request, context.wait_slot), logger), ('POST',)),
        ('/api/platform/crm/deal-approvals', deal_completion_handler(member, origin, deal_provider(context.crm_request, context.wait_slot), logger, review=True), ('GET', 'POST')),
    ]
    routes = [(method, path, handle) for path, handle, methods in bindings for method in methods]
    import os
    if os.getenv("ZERNIO_TIKTOK_WEBHOOK_ENABLED") == "1":
        from tenant_zernio_webhook import worker_route as zernio_worker_route
        zernio = zernio_worker_route()
        if zernio is not None:
            routes.append(zernio)
        if os.getenv("ZERNIO_TIKTOK_FRESH_READ_ENABLED") == "1":
            from tenant_zernio_dialog_api import worker_route as zernio_dialog_route
            zernio_dialogs = zernio_dialog_route(member=member, canonical_origin=origin)
            if zernio_dialogs is not None:
                routes.append(zernio_dialogs)
                from tenant_zernio_direct_work_api import worker_route as zernio_work_route
                zernio_work = zernio_work_route(member=member, canonical_origin=origin)
                if zernio_work is not None:
                    routes.append(zernio_work)
                if os.getenv("ZERNIO_TIKTOK_COMPANY_ENABLED")=="1":
                    from tenant_zernio_company import worker_routes as company_routes
                    routes.extend(company_routes(member=member,canonical_origin=origin))
                if os.getenv("ZERNIO_TIKTOK_CONTACT_ENABLED")=="1":
                    from tenant_zernio_contact import worker_route as contact_route
                    if (zernio_contact := contact_route(member=member,canonical_origin=origin)) is not None:
                        routes.append(zernio_contact)
                if os.getenv("ZERNIO_TIKTOK_STAFF_SEND_PILOT")=="1":
                    from tenant_zernio_staff_send_pilot import pilot_worker_route
                    zernio_send = pilot_worker_route(member=member, canonical_origin=origin)
                    if zernio_send is not None:
                        routes.append(zernio_send)
                if os.getenv("ZERNIO_TIKTOK_STAFF_READ_ENABLED")=="1":
                    from tenant_zernio_dialog_api import staff_worker_route as zernio_staff_route
                    if (zernio_staff := zernio_staff_route(member=member, canonical_origin=origin)) is not None:
                        routes.append(zernio_staff)
                if os.getenv("ZERNIO_TIKTOK_STAFF_REPLY_ENABLED")=="1":
                    from tenant_platform_core import _connect
                    from tenant_zernio_staff_reply import route as manual_reply_route
                    if (manual_reply := manual_reply_route(member=member,canonical_origin=origin,connection=_connect)) is not None:
                        routes.append(manual_reply)
                    if os.getenv("ZERNIO_TIKTOK_STAFF_DRAFT_ENABLED")=="1":
                        from tenant_zernio_staff_draft import route as staff_draft_route
                        if (staff_draft := staff_draft_route(member=member,canonical_origin=origin,connection=_connect)) is not None:
                            routes.append(staff_draft)
                    if os.getenv("ZERNIO_TIKTOK_REVIEW_DRAFTS_ENABLED")=="1":
                        from tenant_zernio_review_api import route as review_route
                        if (zernio_review := review_route(member=member,canonical_origin=origin,connection=_connect)) is not None:
                            routes.append(zernio_review)
                if os.getenv("ZERNIO_TIKTOK_STAFF_ROSTER_ENABLED")=="1":
                    from tenant_zernio_roster_api import worker_routes as zernio_roster_routes
                    routes.extend(zernio_roster_routes(member=member, canonical_origin=origin))
        if os.getenv("ZERNIO_TIKTOK_COMMENTS_READ_ENABLED") == "1":
            from tenant_zernio_comments_api import worker_route as zernio_comments_route
            zernio_comments = zernio_comments_route(member=member, canonical_origin=origin)
            if zernio_comments is not None:
                routes.append(zernio_comments)
            if os.getenv("ZERNIO_TIKTOK_PUBLIC_REPLY_ENABLED") == "1":
                from tenant_zernio_public_reply_api import production_route as zernio_public_reply
                if (public_reply := zernio_public_reply(member=member, canonical_origin=origin)) is not None:
                    routes.append(public_reply)
    routes.extend(ai_agent_routes(context,message_updates=message_updates))
    routes.extend(learning_mcp_routes(context.member))
    return routes


def ai_agent_routes(context: TenantWebContext, prefix: str = '/api/platform/ai/', *, message_updates=None) -> list[tuple[str, str, Handler]]:
    """AI Agents are a tenant product module, independent of message transports."""
    member, origin, logger = context.member, context.origin, context.logger
    group_work_updates = GroupWorkUpdates()
    routes = [
        ('testing/sessions', testing_handler(member, origin, logger, 'sessions'), ('GET','POST')),
        ('testing/historical-replay', historical_replay_handler(member,origin,logger), ('GET','POST')),
        ('testing/sessions/{session_id}', testing_handler(member, origin, logger, 'session'), ('GET',)),
        ('testing/sessions/{session_id}/turn', testing_handler(member, origin, logger, 'turn'), ('POST',)),
        ('testing/sessions/{session_id}/control', testing_handler(member, origin, logger, 'control'), ('POST',)),
        ('simulation/settings', simulation_handler(member, origin, logger, 'settings'), ('GET','PATCH')),
        ('simulation/runs', simulation_handler(member, origin, logger, 'runs'), ('GET',)),
        ('simulation/runs/{run_id}', simulation_handler(member, origin, logger, 'run'), ('GET',)),
        ('simulation/runs/{run_id}/recheck', simulation_handler(member, origin, logger, 'recheck'), ('POST',)),
        ('simulation/issues', simulation_handler(member, origin, logger, 'issues'), ('GET',)),
        ('simulation/issues/{run_id}/review', simulation_handler(member, origin, logger, 'issue_review'), ('POST',)),
        ('dashboard', simulation_handler(member, origin, logger, 'dashboard'), ('GET',)),
        ('dashboard/events', simulation_handler(member, origin, logger, 'events'), ('GET',)),
        ('agents/settings', ai_agents_handler(member, origin, logger, 'settings'), ('GET', 'PATCH')),
        ('agents/pilot-preflight', ai_agents_handler(member, origin, logger, 'pilot_preflight'), ('GET',)),
        ('agents/pilot/resume', ai_agents_handler(member, origin, logger, 'pilot_resume'), ('POST',)),
        ('agents/pilot/reset', ai_agents_handler(member, origin, logger, 'pilot_reset'), ('POST',)),
        ('agents/pilot/kwid-confirmation', ai_agents_handler(member, origin, logger, 'pilot_kwid_confirmation'), ('POST',)),
        ('agents/pilot/owner-approval', ai_agents_handler(member, origin, logger, 'pilot_owner_approval'), ('POST',)),
        ('administrator/approvals', administrator_handler(member, origin, logger), ('GET','POST')),
        ('agents', ai_agents_handler(member, origin, logger, 'agents'), ('GET', 'POST')),
        ('instructor', ai_instructor_handler(member, origin, logger), ('GET',)),
        ('instructor/connections', ai_instructor_handler(member, origin, logger, 'connections'), ('GET','POST')),
        ('instructor/jobs', ai_instructor_handler(member, origin, logger, 'jobs'), ('GET','POST')),
        ('instructor/jobs/{job_id:[0-9a-fA-F-]{36}}', ai_instructor_handler(member, origin, logger, 'job'), ('GET','POST')),
        ('instructor/jobs/{job_id:[0-9a-fA-F-]{36}}/artifacts/{artifact_id:[0-9a-fA-F-]{36}}', ai_instructor_handler(member, origin, logger, 'artifact'), ('GET',)),
        ('agents/options', ai_agents_handler(member, origin, logger, 'options', context.crm_request), ('GET',)),
        ('agents/{agent_id:[0-9a-fA-F-]{36}}/delete-preview', ai_agents_handler(member, origin, logger, 'agent_delete_preview'), ('GET',)),
        ('dialogs', operator_handler(member, origin, logger, 'dialogs'), ('GET',)),
        ('dialogs/updates', operator_handler(member, origin, logger, 'message_updates',message_updates=message_updates), ('GET',)),
        ('dialogs/for-deal', operator_handler(member, origin, logger, 'deal_dialogs'), ('GET',)),
        ('dialogs/crm-relations', operator_handler(member, origin, logger, 'crm_relations'), ('GET',)),
        ('dialogs/crm-contact', operator_handler(member, origin, logger, 'crm_contact'), ('POST',)),
        ('dialogs/deal-link', operator_handler(member, origin, logger, 'deal_dialog_link'), ('POST',)),
        ('dialogs/deal-history', operator_handler(member, origin, logger, 'deal_dialog_history'), ('GET',)),
        ('dialogs/deal-phone-candidates', operator_handler(member, origin, logger, 'deal_dialog_phone_candidates'), ('GET',)),
        ('dialogs/new', dialog_compose_handler(member, origin, context.crm_request, context.wait_slot, logger), ('GET','POST')),
        ('dialogs/company-panel/preferences', operator_handler(member, origin, logger, 'company_panel_preferences'), ('GET','POST')),
        ('dialogs/preferences', operator_handler(member, origin, logger, 'view_preferences'), ('GET','POST')),
        ('dialogs/presence', operator_handler(member, origin, logger, 'presence'), ('GET','POST')),
        ('profile/availability', employee_work_status_handler(member, origin, logger), ('GET','POST')),
        ('dialogs/sources', operator_handler(member, origin, logger, 'sources'), ('GET','POST')),
        ('dialogs/group-participants', operator_handler(member, origin, logger, 'group_participants'), ('GET',)),
        ('dialogs/transfer-candidates', operator_handler(member, origin, logger, 'transfer_candidates'), ('GET',)),
        ('dialogs/transfer-details', operator_handler(member, origin, logger, 'transfer_details'), ('GET',)),
        ('dialogs/avatar', operator_handler(member, origin, logger, 'avatar'), ('GET',)),
        ('dialogs/duplicates/preview', operator_handler(member, origin, logger, 'dialog_duplicate_preview'), ('POST',)),
        ('dialogs/contact-display-phone', operator_handler(member, origin, logger, 'contact_display_phone'), ('POST',)),
        ('dialogs/duplicates', operator_handler(member, origin, logger, 'dialog_duplicates'), ('POST',)),
        ('dialogs/history-merges', operator_handler(member, origin, logger, 'dialog_history_merges'), ('POST',)),
        ('dialogs/contact-phone', operator_handler(member, origin, logger, 'contact_phone'), ('GET',)),
        ('dialogs/history', operator_handler(member, origin, logger, 'history',group_work_updates=group_work_updates), ('GET',)),
        ('dialogs/reply-templates', reply_templates_handler(member, origin, logger), ('GET','POST')),
        ('dialogs/internal-comments', operator_handler(member, origin, logger, 'internal_comments'), ('POST',)),
        ('dialogs/quick-replies', operator_handler(member, origin, logger, 'quick_replies'), ('POST',)),
        ('dialogs/personal-reminders', reminders_handler(member, origin, logger), ('GET','POST')),
        ('dialogs/shared-reminders', reminders_handler(member, origin, logger, shared=True), ('GET','POST')),
        ('dialogs/read', operator_handler(member, origin, logger, 'dialogs_read'), ('POST',)),
        ('dialogs/delivery-statuses', operator_handler(member, origin, logger, 'dialogs_delivery_statuses'), ('POST',)),
        ('dialogs_lifecycle', operator_handler(member, origin, logger, 'dialogs_lifecycle',group_work_updates=group_work_updates), ('POST',)),
        ('dialogs/remove', operator_handler(member, origin, logger, 'dialogs_remove'), ('POST',)),
        ('dialogs/read-all', operator_handler(member, origin, logger, 'dialogs_read_all'), ('POST',)),
        ('dialogs/audio-transcription', dialog_audio_transcription_handler(member, origin, logger), ('GET', 'POST')),
        ('dialogs/asr-comparison', owner_asr_comparison_handler(member, origin, logger), ('GET', 'POST')),
        ('dialogs/copilot', operator_handler(member, origin, logger, 'copilot',crm_request=context.crm_request), ('GET', 'POST')),
        ('analytics/tools', business_analytics_handler(member, origin, logger), ('POST',)),
        ('analytics/ask', business_analyst_handler(member, origin, logger), ('POST',)),
        ('analytics/settings', business_analyst_preferences_handler(member, origin, logger), ('GET', 'PATCH')),
        ('analytics/ads', tiktok_ad_stats_handler(member, origin, logger), ('GET', 'POST')),
        ('analytics/voice/preflight', business_analytics_voice_handler(member, origin, logger, 'preflight'), ('POST',)),
        ('analytics/voice/ws', business_analytics_voice_handler(member, origin, logger, 'ws'), ('GET',)),
        ('dialogs/copilot-voice/preflight', operator_voice_handler(member, origin, logger, 'preflight'), ('POST',)),
        ('dialogs/copilot-voice/ws', operator_voice_handler(member, origin, logger, 'ws'), ('GET',)),
        ('dialogs/display-name', operator_handler(member, origin, logger, 'display_name'), ('POST',)),
        ('dialogs/agent-assignment', operator_handler(member, origin, logger, 'agent_assignment'), ('GET', 'POST')),
        ('dialogs/agent-assignment-bulk', operator_handler(member, origin, logger, 'agent_assignment_bulk'), ('GET', 'POST')),
        ('dialogs/legacy-continuation', operator_handler(member, origin, logger, 'legacy_continuation'), ('GET', 'POST')),
        ('dialogs/legacy-recovery', operator_handler(member, origin, logger, 'legacy_recovery'), ('GET', 'POST')),
        ('dialogs/group-legacy-resolution', operator_handler(member, origin, logger, 'group_legacy_resolution'), ('GET',)),
        ('dialogs/group-coordination', operator_handler(member, origin, logger, 'group_coordination'), ('POST',)),
        ('dialogs/group-staff', operator_handler(member, origin, logger, 'group_staff'), ('POST',)),
        ('night-report', night_report_handler(member, logger), ('GET',)),
        ('agent-reports', agent_reports_handler(member, logger), ('GET',)),
        ('night-report/dialog', night_report_handler(member, logger, 'dialog'), ('GET',)),
        ('night-report/tickets/{ticket_id}', night_report_handler(member, logger, 'ticket'), ('GET',)),
        ('support-preferences', support_handler(member, origin, logger, 'preferences'), ('GET', 'POST')),
        ('support-tickets', support_handler(member, origin, logger, 'tickets'), ('GET', 'POST')),
        ('support-tickets/description', support_handler(member, origin, logger, 'ticket_description'), ('POST',)),
        ('support-tickets/complete', support_handler(member, origin, logger, 'complete'), ('POST',)),
        ('support-tickets/{ticket_id}', support_handler(member, origin, logger, 'ticket'), ('GET', 'PATCH', 'DELETE')),
        ('support-tickets/{ticket_id}/description', support_handler(member, origin, logger, 'saved_ticket_description'), ('POST',)),
        ('support-tickets/{ticket_id}/developer-link', support_handler(member, origin, logger, 'ticket_developer_link'), ('GET', 'POST')),
        ('support-tickets/{ticket_id}/attachments', support_handler(member, origin, logger, 'ticket_attachments'), ('GET', 'POST')),
        ('support-tickets/{ticket_id}/messages', support_handler(member, origin, logger, 'ticket_messages'), ('GET', 'POST')),
        ('support-tickets/{ticket_id}/recommendations', support_handler(member, origin, logger, 'ticket_recommendations'), ('GET',)),
        ('support-tickets/{ticket_id}/summary', support_handler(member, origin, logger, 'summary'), ('POST',)),
        ('support-sla-policy', support_handler(member, origin, logger, 'sla_policy'), ('GET', 'PUT')),
        ('dialog-consultations/developer-marker', dialog_consultations_handler(member, origin, logger, 'developer_marker',message_updates=message_updates), ('POST',)),
        ('dialog-consultations/destinations', dialog_consultations_handler(member, origin, logger, 'destinations'), ('GET',)),
        ('dialog-consultations/preview', dialog_consultations_handler(member, origin, logger, 'preview'), ('POST',)),
        ('dialog-consultations/question-draft', dialog_consultations_handler(member, origin, logger, 'question_draft'), ('POST',)),
        ('dialog-consultations', dialog_consultations_handler(member, origin, logger, 'prepare'), ('POST',)),
        ('dialog-consultations/replies', dialog_consultations_handler(member, origin, logger, 'replies'), ('GET',)),
        ('dialog-consultations/{id}/messages', dialog_consultations_handler(member, origin, logger, 'messages'), ('GET','POST')),
        ('dialog-consultations/{id}/dispatch', dialog_consultations_handler(member, origin, logger, 'dispatch'), ('POST',)),
        ('dialog-consultations/{id}/revoke', dialog_consultations_handler(member, origin, logger, 'revoke'), ('POST',)),
        ('dialog-consultations/{id}/manual-reply', dialog_consultations_handler(member, origin, logger, 'manual_reply'), ('POST',)),
        ('dialog-consultations/replies/{id}/customer-replies', dialog_consultations_handler(member, origin, logger, 'customer_replies'), ('GET',)),
        ('dialog-consultations/replies/{id}/action', dialog_consultations_handler(member, origin, logger, 'action'), ('POST',)),
        ('dialog-consultations/replies/{id}/draft', dialog_consultations_handler(member, origin, logger, 'draft'), ('POST',)),
        ('internal-consultations', support_handler(member, origin, logger, 'consultation'), ('GET','POST')),
        ('internal-consultations/groups', support_handler(member, origin, logger, 'consultation_groups'), ('GET',)),
        ('internal-consultations/{consultation_id}/group', support_handler(member, origin, logger, 'consultation_group'), ('GET','POST')),
        ('internal-consultations/{consultation_id}/reply', support_handler(member, origin, logger, 'consultation_reply'), ('POST',)),
        ('handoffs', ai_agents_handler(member, origin, logger, 'handoffs'), ('GET',)),
        ('channels', ai_state_handler(member, logger, 'channels'), ('GET',)),
        ('state', ai_state_handler(member, logger), ('GET',)),
        ('state/technical', ai_state_handler(member, logger, 'technical'), ('GET',)),
        ('reliability', ai_agents_handler(member, origin, logger, 'reliability'), ('GET',)),
        ('diagnostics', ai_agents_handler(member, origin, logger, 'diagnostics'), ('GET',)),
        ('agents/{agent_id:[0-9a-fA-F-]{36}}/archive-unused', ai_agents_handler(member, origin, logger, 'agent_archive_unused'), ('POST',)),
        ('agents/{agent_id:[0-9a-fA-F-]{36}}', ai_agents_handler(member, origin, logger, 'agent'), ('PATCH', 'DELETE')),
        ('agents/{agent_id:[0-9a-fA-F-]{36}}/follow-ups', ai_agents_handler(member, origin, logger, 'follow_ups'), ('GET', 'POST')),
        ('agents/{agent_id:[0-9a-fA-F-]{36}}/tools', ai_agents_handler(member, origin, logger, 'tools'), ('GET', 'PATCH')),
        ('tool-operations/{operation_id:[0-9a-fA-F-]{36}}', ai_agents_handler(member, origin, logger, 'tool_operation'), ('POST',)),
        ('dialogs/follow-ups', ai_agents_handler(member, origin, logger, 'live_follow_ups'), ('POST',)),
        ('agents/{agent_id:[0-9a-fA-F-]{36}}/triggers', ai_agents_handler(member, origin, logger, 'triggers'), ('GET', 'POST')),
        ('agents/{agent_id:[0-9a-fA-F-]{36}}/triggers/{trigger_id:[0-9a-fA-F-]{36}}', ai_agents_handler(member, origin, logger, 'trigger'), ('PATCH', 'DELETE')),
        ('conversations/{conversation_id}/state', ai_agents_handler(member, origin, logger, 'conversation_state'), ('GET',)),
        ('conversations/for-lead/{lead_id}', ai_agents_handler(member, origin, logger, 'conversation_for_lead'), ('GET',)),
        ('conversations/{conversation_id}/handoff', ai_agents_handler(member, origin, logger, 'handoff'), ('POST',)),
        ('conversations/{conversation_id}/pause', ai_agents_handler(member, origin, logger, 'pause'), ('POST',)),
        ('conversations/{conversation_id}/resume', ai_agents_handler(member, origin, logger, 'resume'), ('POST',)),
        ('knowledge-candidates', knowledge_candidates_handler(member, origin, logger), ('GET','POST')),
        ('knowledge-candidates/operator-preview', knowledge_candidates_handler(member, origin, logger, 'operator_preview'), ('POST',)),
        ('knowledge-candidates/operator-submit', knowledge_candidates_handler(member, origin, logger, 'operator_submit'), ('POST',)),
        ('knowledge-candidates/campaigns', knowledge_candidates_handler(member, origin, logger, 'campaigns'), ('GET','POST')),
        ('knowledge-candidates/campaigns/preview', knowledge_candidates_handler(member, origin, logger, 'campaign_preview'), ('GET',)),
        ('knowledge-candidates/campaigns/{campaign_id}', knowledge_candidates_handler(member, origin, logger, 'campaign'), ('GET',)),
        ('knowledge-candidates/campaigns/{campaign_id}/start', knowledge_candidates_handler(member, origin, logger, 'campaign_start'), ('POST',)),
        ('knowledge-candidates/campaigns/{campaign_id}/control', knowledge_candidates_handler(member, origin, logger, 'campaign_control'), ('POST',)),
        ('knowledge-candidates/campaigns/{campaign_id}/case-continuation', knowledge_candidates_handler(member, origin, logger, 'campaign_case_continuation'), ('GET','POST')),
        ('knowledge-candidates/campaigns/{campaign_id}/current-media-check', knowledge_candidates_handler(member, origin, logger, 'campaign_current_media_check'), ('POST',)),
        ('knowledge-candidates/batches', knowledge_candidates_handler(member, origin, logger, 'batches'), ('POST',)),
        ('knowledge-candidates/batches/{batch_id}', knowledge_candidates_handler(member, origin, logger, 'batch'), ('GET',)),
        ('knowledge-candidates/{candidate_id}/improve', knowledge_candidates_handler(member, origin, logger, 'improve'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/boundaries', knowledge_candidates_handler(member, origin, logger, 'boundaries'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/source-review', knowledge_candidates_handler(member, origin, logger, 'source_review_preflight'), ('GET',)),
        ('knowledge-candidates/{candidate_id}/source-review', knowledge_candidates_handler(member, origin, logger, 'source_review'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/clarify', knowledge_candidates_handler(member, origin, logger, 'clarify'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/conversation', knowledge_candidates_handler(member, origin, logger, 'conversation'), ('GET',)),
        ('knowledge-candidates/requests/{request_id}', knowledge_candidates_handler(member, origin, logger, 'request'), ('GET',)),
        ('knowledge-candidates/{candidate_id}', knowledge_candidates_handler(member, origin, logger, 'candidate'), ('GET','PATCH')),
        ('knowledge-candidates/{candidate_id}/approve', knowledge_candidates_handler(member, origin, logger, 'approve'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/publish-guidance', knowledge_candidates_handler(member, origin, logger, 'publish_guidance'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/correct-published', knowledge_candidates_handler(member, origin, logger, 'correct_published'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/reject', knowledge_candidates_handler(member, origin, logger, 'reject'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/delete', knowledge_candidates_handler(member, origin, logger, 'delete'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/archive', knowledge_candidates_handler(member, origin, logger, 'archive'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/restore', knowledge_candidates_handler(member, origin, logger, 'restore'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/mark-knowledge-published', knowledge_candidates_handler(member, origin, logger, 'mark_knowledge_published'), ('POST',)),
        ('knowledge-candidates/{candidate_id}/reconcile-approved-publication', knowledge_candidates_handler(member, origin, logger, 'reconcile_approved_publication'), ('POST',)),
        ('knowledge', ai_agents_handler(member, origin, logger, 'knowledge'), ('GET', 'POST')),
        ('knowledge/deduplication', ai_agents_handler(member, origin, logger, 'knowledge_deduplication'), ('GET', 'POST')),
        ('knowledge/upload', ai_agents_handler(member, origin, logger, 'knowledge_upload'), ('POST',)),
        ('knowledge/{source_id}', ai_agents_handler(member, origin, logger, 'knowledge_item'), ('PATCH', 'DELETE')),
        ('knowledge/{source_id}/restore', ai_agents_handler(member, origin, logger, 'knowledge_restore'), ('POST',)),
    ]
    return [(method, prefix + path, handler) for path, handler, methods in routes for method in methods]


def register_feature_routes(app: web.Application, context: TenantWebContext) -> None:
    # Install before AppRunner freezes the application. A graceful Worker
    # shutdown must drain active voice sessions before Railway tears it down.
    from tenant_operator_voice_gateway import install_voice_shutdown
    install_voice_shutdown(app)
    from tenant_whatsapp_contact_refresh import install as install_contact_refresh
    install_contact_refresh(app, context.logger)
    from tenant_operator_widget_sync import install as install_widget_queue
    install_widget_queue(app, context.logger)
    import os
    if os.getenv("ZERNIO_TIKTOK_PROJECTION_ENABLED") == "1":
        from tenant_zernio_projection_worker import install as install_zernio_projection
        install_zernio_projection(app)
    for method, path, handle in feature_routes(context):
        # AI agent CRUD also needs PATCH and DELETE; register explicitly so
        # every module route is mounted instead of silently becoming POST-only.
        if method == 'GET':
            app.router.add_get(path, handle)
        else:
            app.router.add_route(method, path, handle)

