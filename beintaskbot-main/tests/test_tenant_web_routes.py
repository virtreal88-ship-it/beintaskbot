"""HTTP catalogue and dependency wiring without a database or external writes."""
import ast
import unittest
from pathlib import Path
from unittest.mock import Mock, AsyncMock
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request
from test_tenant_hot_orders import load, ROOT
from tenant_notice_transport import TelegramBot
from tenant_web_assets import ASSETS, register_assets
from tenant_ai_learning_mcp import routes as learning_routes

MCP_API=(('POST','/mcp/ai-learning'),('GET','/mcp/ai-learning'),
 ('GET','/.well-known/oauth-protected-resource/mcp/ai-learning'),
 ('GET','/.well-known/oauth-authorization-server'),('GET','/oauth/authorize'),
 ('POST','/oauth/authorize'),('POST','/oauth/token'),('POST','/oauth/revoke'))

EXPECTED_API = (('GET','/api/platform/operator/dialog-company'),('POST','/api/platform/operator/dialog-company'),("POST","/api/platform/crm/deals/complete"),("GET","/api/platform/crm/deal-approvals"),("POST","/api/platform/crm/deal-approvals"),("POST","/api/platform/crm/chat/send"),("POST","/api/platform/crm/chat/send-file"),("GET","/api/platform/diagnostics"),("GET","/api/platform/crm/chat/history"),("GET","/api/platform/crm/chat/attachment"),("GET","/api/platform/crm/chat/receipts"),("POST","/api/platform/crm/chat/receipts"),("GET","/api/platform/finance"),("POST","/api/platform/finance"),("GET","/api/platform/linear/settings"),("POST","/api/platform/linear/settings"),("GET","/api/platform/linear/tasks"),("POST","/api/platform/linear/tasks"),("GET","/api/platform/risks/dry-run"),("GET","/api/platform/risks/alerts/{alert_id}"),("GET","/api/platform/news"),("POST","/api/platform/news"),("GET","/api/platform/news/ai"),("POST","/api/platform/news/ai"),("GET","/api/platform/chat/ai/settings"),("POST","/api/platform/chat/ai/settings"),("GET","/api/platform/chat/ai/models"),("POST","/api/platform/chat/ai/model-probe"),("POST","/api/platform/chat/ai/recorded-voice-access"),("POST","/api/platform/chat/ai"),("GET","/api/platform/news/telegram/settings"),("POST","/api/platform/news/telegram/settings"),("GET","/api/platform/news/telegram"),("POST","/api/platform/news/telegram"),("GET","/api/platform/news/public/{company}"))
EXPECTED_API += (("GET","/api/platform/crm/chat/quote-receipt"), ("GET","/api/platform/crm/chat/send-status"), ("POST","/api/platform/crm/chat/send-status/close-unsubmitted"))
EXPECTED_API += (("POST","/api/platform/ai/analytics/tools"),("POST","/api/platform/ai/analytics/ask"),
                 ("GET","/api/platform/ai/analytics/settings"),("PATCH","/api/platform/ai/analytics/settings"),
                 ("POST","/api/platform/ai/analytics/voice/preflight"),("GET","/api/platform/ai/analytics/voice/ws"))
EXPECTED_API += (("GET","/api/platform/ai/analytics/ads"),("POST","/api/platform/ai/analytics/ads"))
EXPECTED_API += (("GET","/api/platform/crm/chat/reaction"),("POST","/api/platform/crm/chat/reaction"))
EXPECTED_API += (("POST","/api/platform/crm/chat/send-media"),("GET","/api/platform/crm/chat/media-capability"),("GET","/api/platform/crm/chat/media-receipt"))
EXPECTED_API += (("POST","/api/platform/crm/chat/send-voice"),("GET","/api/platform/crm/chat/voice-receipt"),("POST","/api/platform/crm/chat/voice-manual-confirmation"),("GET","/api/platform/crm/chat/voice-capability"),("GET","/api/platform/crm/chat/voice-status"))
EXPECTED_API += (("GET","/api/platform/notifications"),("POST","/api/platform/notifications/{notification_id}/read"))
EXPECTED_API += (("POST","/api/platform/dialogs/read-access"),("POST","/api/platform/dialogs/ai-journal"))
EXPECTED_API += tuple((method,path) for path,methods in [
 ('/api/platform/instructions',('GET','POST')),
 ('/api/platform/instructions/{lesson_id}',('GET','POST')),
 ('/api/platform/instructions/{lesson_id}/assets/{asset_id}',('GET',)),
 ('/api/platform/instruction-catalog',('GET',)),
 ('/api/platform/instruction-catalog/{lesson_id}',('GET',)),
 ('/api/platform/instruction-catalog/{lesson_id}/assets/{asset_id}',('GET',)),
 ('/api/instructions/shared/{token}',('GET',)),
 ('/api/instructions/shared/{token}/assets/{asset_id}',('GET',))] for method in methods)
EXPECTED_ASSETS = ['/assets/tenant-search-inputs.js','/assets/tenant-deal-chat.js','/assets/tenant-deal-dialogue.js','/assets/tenant-agent-reports.js','/assets/tenant-kommo-deal-card.js','/assets/tenant-kommo-deal-note-create.js','/assets/tenant-mobile-crm-toolbar.js','/assets/tenant-horizontal-scroll.js',"/assets/tenant-knowledge-campaigns.js","/assets/tenant-knowledge-pilot-admin.js","/assets/tenant-ai-expert-editor.js","/assets/tenant-ai-state.js","/assets/tenant-ai-state.css","/assets/tenant-agent-catalog.js","/assets/tenant-agent-library.js","/assets/tenant-agent-library.css","/assets/tenant-ai-testing.js","/assets/tenant-ai-testing.css","/assets/tenant-night-l10n.js","/assets/tenant-night-integration.js","/app/night-report","/assets/tenant-night-report.js","/assets/tenant-night-report.css","/assets/tenant-ai-reliability.js","/app/push-sw.js","/assets/tenant-push.js","/assets/tenant-chat-import.js","/assets/tenant-chat-history.js","/assets/tenant-chat-attachments.js","/assets/tenant-chat-review.js","/assets/tenant-finance.js","/assets/tenant-chat-ai.js","/assets/tenant-chat-ai-settings.js","/assets/tenant-news-telegram-settings.js","/updates/{company}","/assets/tenant-news.js","/assets/tenant-news-ai-settings.js","/assets/tenant-linear-settings.js","/assets/tenant-linear-board.js","/assets/tenant-linear-rules.js","/assets/tenant-task-approvals.js","/assets/tenant-task-completion.js","/assets/tenant-deal-completion.js","/assets/tenant-diagnostics.js","/assets/tenant-chat-send.js","/assets/tenant-ai-agents.js","/assets/tenant-ai-teams.js","/assets/tenant-ai-teams.css","/assets/tenant-knowledge-center.js","/assets/tenant-knowledge-center.css","/assets/tenant-night-agent-template.js","/assets/tenant-support-inbox.js","/assets/tenant-operator-i18n.js","/assets/tenant-operator-dialogs.js","/assets/tenant-knowledge-candidates.js","/assets/tenant-workflow.js","/assets/tenant-chakra-ui.js","/assets/tenant-workspace.js","/assets/tenant-hot-order-settings.js","/assets/tenant-hot-orders.js","/assets/tenant-hot-order-card.js","/assets/tenant-hot-order-completion.js","/assets/tenant-crm-sync.js","/assets/tenant-tasks.js"]

EXPECTED_ASSETS += ['/assets/tenant-deal-bulk.js']
EXPECTED_ASSETS += ['/assets/tenant-kommo-settings.js', '/assets/tenant-shared-integration-settings.js']
EXPECTED_ASSETS += ['/assets/tenant-dialog-online-cache.js']
EXPECTED_ASSETS += ['/assets/tenant-dialog-read-access.js']
EXPECTED_ASSETS += ['/assets/tenant-instagram-dialogs.js']
EXPECTED_ASSETS += ['/assets/tenant-instagram-ai.js']
EXPECTED_ASSETS += ['/assets/tenant-beinsystems-operator-settings.js']
EXPECTED_ASSETS += ['/assets/tenant-operator-company-import.js']
EXPECTED_ASSETS += ['/assets/tenant-ai-business-analyst.js']
EXPECTED_ASSETS += ['/assets/tenant-ai-analytics.js','/assets/tenant-tiktok-ads.js']
EXPECTED_ASSETS += ['/assets/tenant-ai-business-analyst.css']
EXPECTED_ASSETS += ['/assets/tenant-ai-dashboard.css']

EXPECTED_ASSETS += ['/app/instructions','/app/ai-instructor','/assets/tenant-instructions.js','/assets/tenant-instruction-catalog.js','/assets/tenant-instructions.css','/assets/tenant-instructor-lesson.js','/assets/tenant-instructor-lesson.css','/assets/tenant-ai-instructor.js','/assets/tenant-ai-instructor.css']
EXPECTED_ASSETS += ['/assets/tenant-dialog-consultations.js','/assets/tenant-owner-asr-comparison.js']
EXPECTED_ASSETS += ['/assets/tenant-risk-alert-detail.js', '/assets/tenant-risk-alert-detail.css']
EXPECTED_ASSETS += ['/assets/tenant-case-chat-media.js','/assets/tenant-summary-language.js','/assets/tenant-support-consultations.js','/assets/tenant-saved-only-copilot.js']
EXPECTED_ASSETS += ['/assets/tenant-profile-work-status.js','/assets/tenant-dialog-source-members.js','/assets/tenant-members-ui.js','/assets/tenant-members-ui.css']
EXPECTED_ASSETS += ['/assets/tenant-contacts-directory.js','/assets/tenant-crm-save-receipt.js','/assets/tenant-crm-sync-history.js']
EXPECTED_ASSETS += ['/assets/tenant-task-flow.js', '/assets/tenant-task-dialog-tab.js', '/assets/tenant-telegram-binding.js']
EXPECTED_ASSETS += ['/assets/tenant-ai-administrator-approvals.js','/assets/tenant-request-coordinator.js','/assets/tenant-view-demand.js']
EXPECTED_ASSETS += ['/assets/tenant-microphone-lease.js','/assets/tenant-operator-copilot-voice.js']
EXPECTED_ASSETS += ['/assets/tenant-copilot-voice-audio.js','/assets/tenant-copilot-voice-controller.js','/assets/tenant-copilot-voice-channel.js']
EXPECTED_ASSETS += ['/app/manifest.webmanifest','/app/pwa-sw.js','/app/pwa-icon-192.png','/app/pwa-icon-512.png','/app/apple-touch-icon.png','/assets/tenant-pwa.js']
EXPECTED_ASSETS += ['/app/favicon.ico','/favicon.ico','/app/beinone-icon-192.png','/app/beinone-icon-512.png','/assets/beinone-wordmark.png']
EXPECTED_ASSETS += ['/assets/tenant-voice-recorder.js','/assets/tenant-customer-voice-store.js','/assets/tenant-customer-voice-ui.js','/assets/tenant-dialog-composer.js','/assets/tenant-dialog-reply-templates.js','/assets/tenant-customer-media-ui.js']
EXPECTED_ASSETS += ['/assets/tenant-dialog-quick-replies.js', '/assets/tenant-dialog-source-tabs.js']
EXPECTED_ASSETS += ['/assets/tenant-personal-dialog-reminders.js']
EXPECTED_ASSETS += ['/assets/tenant-shared-dialog-reminders.js']
EXPECTED_ASSETS += ['/assets/tenant-dialog-company.js']
EXPECTED_ASSETS += ['/assets/tenant-instagram-crm.js']
EXPECTED_ASSETS += ['/assets/tenant-dialogue-crm-panel.js','/assets/tenant-ai-follow-ups.js','/assets/tenant-ai-tools.js']

AI_API = tuple((method, '/api/platform/ai/' + path) for path, methods in [
    ('dialogs/updates', ('GET',)),
    ('dialogs/for-deal', ('GET',)),
    ('dialogs/crm-relations', ('GET',)),
    ('dialogs/crm-contact', ('POST',)),
    ('dialogs/deal-link', ('POST',)),
    ('dialogs/deal-history', ('GET',)),
    ('dialogs/deal-phone-candidates', ('GET',)),
    ('dialog-consultations/developer-marker', ('POST',)),
    ('dialog-consultations/destinations', ('GET',)),
    ('dialog-consultations/preview', ('POST',)),
    ('dialog-consultations/question-draft', ('POST',)),
    ('dialog-consultations', ('POST',)),
    ('dialog-consultations/replies', ('GET',)),
    ('dialog-consultations/{id}/messages', ('GET','POST')),
    ('dialog-consultations/{id}/dispatch', ('POST',)),
    ('dialog-consultations/{id}/revoke', ('POST',)),
    ('dialog-consultations/{id}/manual-reply', ('POST',)),
    ('dialog-consultations/replies/{id}/customer-replies', ('GET',)),
    ('dialog-consultations/replies/{id}/action', ('POST',)),
    ('dialog-consultations/replies/{id}/draft', ('POST',)),
    ('dialogs/asr-comparison', ('GET', 'POST')),
    ('analytics/tools', ('POST',)),
    ('analytics/ask', ('POST',)),
    ('analytics/settings', ('GET', 'PATCH')),
    ('analytics/ads', ('GET', 'POST')),
    ('analytics/voice/preflight', ('POST',)), ('analytics/voice/ws', ('GET',)),
    ('dialogs/audio-transcription', ('GET', 'POST')),
    ('dialogs/read', ('POST',)),
    ('dialogs/delivery-statuses', ('POST',)),
    ('dialogs/reply-templates', ('GET','POST')),
    ('dialogs/internal-comments', ('POST',)),
    ('dialogs/quick-replies', ('POST',)),
    ('dialogs/personal-reminders', ('GET','POST')),
    ('dialogs/shared-reminders', ('GET','POST')),
    ('dialogs/read-all', ('POST',)),
    ('testing/sessions', ('GET','POST')),
    ('testing/historical-replay', ('GET','POST')),
    ('testing/sessions/{session_id}', ('GET',)), ('testing/sessions/{session_id}/turn', ('POST',)),
    ('testing/sessions/{session_id}/control', ('POST',)),
    ('simulation/settings', ('GET','PATCH')), ('simulation/runs', ('GET',)),
    ('simulation/runs/{run_id}', ('GET',)), ('simulation/runs/{run_id}/recheck', ('POST',)),
    ('simulation/issues', ('GET',)), ('simulation/issues/{run_id}/review', ('POST',)),
    ('dashboard', ('GET',)), ('dashboard/events', ('GET',)),
    ('instructor', ('GET',)), ('instructor/connections', ('GET','POST')),
    ('instructor/jobs', ('GET','POST')), ('instructor/jobs/{job_id}', ('GET','POST')),
    ('instructor/jobs/{job_id}/artifacts/{artifact_id}', ('GET',)),
    ('agents/settings', ('GET','PATCH')),
    ('agents/pilot-preflight', ('GET',)), ('agents/pilot/resume', ('POST',)), ('agents/pilot/reset', ('POST',)), ('agents/pilot/kwid-confirmation', ('POST',)),
    ('agents/pilot/owner-approval', ('POST',)),
    ('knowledge/deduplication', ('GET','POST')),
    ('administrator/approvals', ('GET','POST')),
    ('agents', ('GET','POST')), ('agents/options', ('GET',)),
    ('dialogs/preferences', ('GET','POST')),
    ('dialogs/company-panel/preferences', ('GET','POST')),
    ('dialogs/transfer-candidates', ('GET',)),
    ('dialogs/presence', ('GET','POST')),
    ('profile/availability', ('GET','POST')),
    ('dialogs/sources', ('GET','POST')), ('dialogs', ('GET',)), ('dialogs/avatar', ('GET',)), ('dialogs/contact-phone', ('GET',)), ('dialogs/duplicates', ('POST',)), ('dialogs/duplicates/preview', ('POST',)), ('dialogs/contact-display-phone', ('POST',)), ('dialogs/history-merges', ('POST',)), ('dialogs/group-participants', ('GET',)), ('dialogs/transfer-details', ('GET',)), ('dialogs/history', ('GET',)), ('dialogs/copilot', ('GET','POST')), ('dialogs/display-name', ('POST',)),
    ('dialogs/copilot-voice/preflight', ('POST',)), ('dialogs/copilot-voice/ws', ('GET',)),
    ('dialogs/agent-assignment', ('GET','POST')),
    ('dialogs/agent-assignment-bulk', ('GET','POST')),
    ('dialogs_lifecycle', ('POST',)),
    ('dialogs/remove', ('POST',)),
    ('dialogs/legacy-continuation', ('GET','POST')),
    ('dialogs/legacy-recovery', ('GET','POST')),
    ('dialogs/group-legacy-resolution', ('GET',)),
    ('dialogs/group-coordination', ('POST',)), ('dialogs/group-staff', ('POST',)),
    ('agent-reports', ('GET',)), ('night-report', ('GET',)), ('night-report/dialog', ('GET',)),
    ('night-report/tickets/{ticket_id}', ('GET',)),
    ('support-preferences', ('GET','POST')), ('support-tickets', ('GET','POST')), ('support-tickets/complete', ('POST',)), ('support-tickets/{ticket_id}', ('GET','PATCH','DELETE')),
    ('support-tickets/{ticket_id}/description', ('POST',)),
    ('support-tickets/{ticket_id}/developer-link', ('GET','POST')),
    ('support-tickets/{ticket_id}/attachments', ('GET','POST')),
    ('support-tickets/{ticket_id}/messages', ('GET','POST')),
    ('support-tickets/{ticket_id}/recommendations', ('GET',)),
    ('support-tickets/{ticket_id}/summary', ('POST',)),
    ('support-sla-policy', ('GET','PUT')),
    ('internal-consultations', ('GET','POST')), ('internal-consultations/groups', ('GET',)),
    ('internal-consultations/{consultation_id}/group', ('GET','POST')), ('internal-consultations/{consultation_id}/reply', ('POST',)),
    ('channels', ('GET',)), ('state', ('GET',)), ('state/technical', ('GET',)),
    ('reliability', ('GET',)), ('handoffs', ('GET',)), ('diagnostics', ('GET',)), ('agents/{agent_id}', ('PATCH','DELETE')),
    ('agents/{agent_id}/delete-preview', ('GET',)),
    ('agents/{agent_id}/archive-unused', ('POST',)),
    ('agents/{agent_id}/follow-ups', ('GET','POST')),
    ('agents/{agent_id}/tools', ('GET','PATCH')),
    ('tool-operations/{operation_id}', ('POST',)),
    ('dialogs/follow-ups', ('POST',)),
    ('agents/{agent_id}/triggers', ('GET','POST')),
    ('agents/{agent_id}/triggers/{trigger_id}', ('PATCH','DELETE')),
    ('conversations/{conversation_id}/state', ('GET',)),
    ('conversations/for-lead/{lead_id}', ('GET',)),
    ('conversations/{conversation_id}/handoff', ('POST',)),
    ('conversations/{conversation_id}/pause', ('POST',)),
    ('conversations/{conversation_id}/resume', ('POST',)),
    ('knowledge-candidates', ('GET','POST')),
    ('knowledge-candidates/batches', ('POST',)),
    ('knowledge-candidates/batches/{batch_id}', ('GET',)),
    ('knowledge-candidates/{candidate_id}/boundaries', ('POST',)),
    ('knowledge-candidates/{candidate_id}/source-review', ('POST',)),
    ('knowledge-candidates/{candidate_id}/source-review', ('GET',)),
    ('knowledge-candidates/{candidate_id}/clarify', ('POST',)),
    ('knowledge-candidates/{candidate_id}/conversation', ('GET',)),
    ('knowledge-candidates/requests/{request_id}', ('GET',)),
    ('knowledge-candidates/{candidate_id}', ('GET','PATCH')),
    ('knowledge-candidates/{candidate_id}/approve', ('POST',)),
    ('knowledge-candidates/{candidate_id}/publish-guidance', ('POST',)),
    ('knowledge-candidates/{candidate_id}/correct-published', ('POST',)),
    ('knowledge-candidates/{candidate_id}/reject', ('POST',)),
    ('knowledge-candidates/{candidate_id}/delete', ('POST',)),
    ('knowledge-candidates/{candidate_id}/archive', ('POST',)),
    ('knowledge-candidates/{candidate_id}/restore', ('POST',)),
    ('knowledge-candidates/{candidate_id}/mark-knowledge-published', ('POST',)),
    ('knowledge-candidates/{candidate_id}/reconcile-approved-publication', ('POST',)),
    ('knowledge', ('GET','POST')), ('knowledge/upload', ('POST',)),
    ('knowledge/{source_id}', ('PATCH','DELETE')),
    ('knowledge/{source_id}/restore', ('POST',)),
    ('simulation/settings', ('GET','PATCH')), ('simulation/runs', ('GET',)),
    ('simulation/runs/{run_id}', ('GET',)), ('simulation/runs/{run_id}/recheck', ('POST',)),
    ('simulation/issues', ('GET',)), ('simulation/issues/{run_id}/review', ('POST',)),
    ('dashboard', ('GET',)), ('dashboard/events', ('GET',)),
] for method in methods)
FACTORIES = ('dialog_company_handler', 'notification_center_handler', 'instruction_handler', 'finance_handler', 'linear_handler', 'tasks_handler', 'proactive_risk_handler', 'proactive_risk_alert_handler', 'news_handler',
    'news_telegram_handler', 'chat_ai_handler', 'chat_ai_model_handler', 'chat_ai_recorded_voice_access_handler', 'chat_send_handler', 'chat_receipt_handler', 'chat_send_status_handler', 'chat_close_unsubmitted_handler', 'whatsapp_reaction_handler', 'chat_upload_handler',
    'customer_media_handler', 'customer_media_read_handler',
    'customer_voice_handler', 'customer_voice_receipt_handler', 'customer_voice_capability_handler', 'customer_voice_status_handler',
    'customer_voice_manual_confirmation_handler',
    'chat_history_handler', 'chat_attachment_handler', 'chat_review_handler', 'historical_replay_handler',
    'diagnostics_handler', 'deal_completion_handler', 'ai_agents_handler', 'administrator_handler', 'support_handler', 'knowledge_candidates_handler', 'operator_handler', 'reply_templates_handler', 'operator_voice_handler', 'dialog_consultations_handler', 'owner_asr_comparison_handler', 'dialog_audio_transcription_handler', 'business_analytics_handler', 'agent_reports_handler', 'night_report_handler', 'testing_handler', 'simulation_handler', 'ai_state_handler', 'ai_instructor_handler')
FACTORIES += ('business_analyst_handler','business_analyst_preferences_handler','business_analytics_voice_handler')
FACTORIES += ('tiktok_ad_stats_handler',)
FACTORIES += ('reminders_handler','employee_work_status_handler')
FACTORIES += ('call_recordings_handler','browser_calls_handler','call_sources_handler')
FACTORIES += ('whatsapp_integration_handler',)
FACTORIES += ('instagram_handler','instagram_inbox_handler','instagram_comments_handler')
FACTORIES += ('external_documents_handler',)
EXPECTED_API += (('POST','/api/platform/dialog-documents'),)
EXPECTED_API += (('GET','/api/platform/integrations/instagram/account'),('POST','/api/platform/integrations/instagram/account'))
EXPECTED_API += (('GET','/api/platform/integrations/instagram/dialogs'),('POST','/api/platform/integrations/instagram/dialogs'))
FACTORIES += ('instagram_attachment_handler','instagram_transcription_handler')
EXPECTED_API += (('POST','/api/platform/integrations/instagram/transcription'),)
EXPECTED_API += (('GET','/api/platform/integrations/instagram/webhook'),('POST','/api/platform/integrations/instagram/webhook'))
EXPECTED_API += (('GET','/api/platform/integrations/instagram/attachment'),('POST','/api/platform/integrations/instagram/attachment'),
                 ('POST','/api/platform/integrations/instagram/message-action'))
EXPECTED_ASSETS += ['/assets/tenant-instagram-media.js','/assets/tenant-instagram-choices.js']
EXPECTED_API += (('GET','/api/platform/integrations/instagram/comments'),('POST','/api/platform/integrations/instagram/comments'))
EXPECTED_API += (('GET','/api/platform/integrations/whatsapp'),('POST','/api/platform/integrations/whatsapp'))
FACTORIES += ('native_whatsapp_handler','dialog_compose_handler','whatsapp_message_actions_handler')
EXPECTED_ASSETS += ['/assets/tenant-zernio-trial.js']
EXPECTED_ASSETS += ['/assets/tenant-instagram-comments.js']
EXPECTED_ASSETS += ['/assets/tenant-comment-publications.js']
EXPECTED_ASSETS += ['/assets/tenant-dialog-new-chat.js','/assets/tenant-whatsapp-message-actions.js']
EXPECTED_API += tuple((method,path) for method in ('GET','POST') for path in (
    '/api/platform/ai/dialogs/new','/api/platform/crm/chat/edit-message','/api/platform/crm/chat/delete-message'))
EXPECTED_ASSETS += ['/assets/tenant-browser-calls.js','/assets/browser-call-audio.js','/assets/tenant-call-sources.js','/assets/tenant-connect-pairing.js']
EXPECTED_API += (('GET','/api/platform/call-sources/{channel_id}'),('POST','/api/platform/call-sources/{channel_id}'),('GET','/api/platform/browser-calls/{call_id}/audio'))
EXPECTED_API += (('GET','/api/platform/browser-calls/preferences'),('POST','/api/platform/browser-calls/preferences'),('GET','/api/platform/browser-calls'),('POST','/api/platform/browser-calls'),('POST','/api/platform/call-gateway/sync'),('POST','/api/platform/call-gateway/recording'))
EXPECTED_API += (('POST','/api/platform/call-gateway/messages'),)


class Routes(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.factories = {name: Mock(side_effect=lambda *args, **kwargs: AsyncMock(return_value=web.json_response({'success': True}))) for name in FACTORIES}
        imports = {node.module for node in ast.parse((ROOT/'tenant_web_routes.py').read_text()).body
                   if isinstance(node, ast.ImportFrom) and (node.module or '').startswith('tenant_')}
        self.provider = Mock(return_value=AsyncMock())
        self.group_work_updates = object()
        self.module = load('tenant_web_routes', {**self.factories, 'deal_provider': self.provider, 'learning_mcp_routes':learning_routes,
                           'GroupWorkUpdates': Mock(return_value=self.group_work_updates),
                           'TelegramBot': TelegramBot,'instagram_webhook':AsyncMock(return_value=web.Response(status=200))}, imports)
        self.context = self.module.TenantWebContext(member=Mock(), origin='https://crm.pro.az',
            logger=Mock(), crm_request=AsyncMock(), wait_slot=Mock(), bot=Mock())
        self.app = web.Application()
        self.module.register_feature_routes(self.app, self.context)

    async def resolve(self, method, path):
        path=path.replace('{notification_id}', '00000000-0000-0000-0000-000000000001').replace('{alert_id}', '00000000-0000-4000-8000-000000000001')
        request = make_mocked_request(method, path, app=self.app)
        match = await self.app.router.resolve(request)
        return request, match

    async def test_zernio_staff_route_only_mounts_get_after_exact_opt_in(self):
        import os
        from unittest.mock import patch
        from tenant_zernio_dialog_api import ENDPOINT, STAFF_ENABLED, STAFF_ENDPOINT
        from uuid import UUID

        env={"ZERNIO_TIKTOK_WEBHOOK_ENABLED":"1","ZERNIO_TIKTOK_FRESH_READ_ENABLED":"1",
             "ZERNIO_TIKTOK_DIRECT_WORK_ENABLED":"1","ZERNIO_TIKTOK_ACCOUNT_ID":"synthetic-account",
             "ZERNIO_TIKTOK_WEBHOOK_RECEIVER_ID":"a"*64,"ZERNIO_TIKTOK_WEBHOOK_SECRET":"b"*64}
        for name,num in (("TENANT_ID",101),("SOURCE_ID",201),("INCARNATION",301)):
            env["ZERNIO_TIKTOK_"+name]=str(UUID(int=num))
        for enabled in (False,True):
            with patch.dict(os.environ,{**env,STAFF_ENABLED:"1" if enabled else "0"}):
                local=web.Application()
                self.module.register_feature_routes(local,self.context)
                owned=await local.router.resolve(make_mocked_request("GET",ENDPOINT,app=local))
                staff=await local.router.resolve(make_mocked_request("GET",STAFF_ENDPOINT,app=local))
                write=await local.router.resolve(make_mocked_request("POST",STAFF_ENDPOINT,app=local))
                self.assertIsNone(owned.http_exception)
                self.assertEqual(staff.http_exception is None,enabled)
                self.assertIsNotNone(write.http_exception)

    async def test_zernio_roster_route_pair_is_independent_of_staff_flag(self):
        import os
        from unittest.mock import patch
        from tenant_zernio_dialog_api import STAFF_ENABLED, STAFF_ENDPOINT
        from tenant_zernio_roster_api import ENABLED, ENDPOINT
        from uuid import UUID

        env={"ZERNIO_TIKTOK_WEBHOOK_ENABLED":"1","ZERNIO_TIKTOK_FRESH_READ_ENABLED":"1",
             "ZERNIO_TIKTOK_DIRECT_WORK_ENABLED":"1","ZERNIO_TIKTOK_ACCOUNT_ID":"synthetic-account",
             "ZERNIO_TIKTOK_WEBHOOK_RECEIVER_ID":"a"*64,"ZERNIO_TIKTOK_WEBHOOK_SECRET":"b"*64,
             STAFF_ENABLED:"0"}
        for name,num in (("TENANT_ID",101),("SOURCE_ID",201),("INCARNATION",301)):
            env["ZERNIO_TIKTOK_"+name]=str(UUID(int=num))
        for enabled in (False,True):
            with patch.dict(os.environ,{**env,ENABLED:"1" if enabled else "0"}):
                local=web.Application()
                self.module.register_feature_routes(local,self.context)
                for method in ("GET","POST"):
                    roster=await local.router.resolve(make_mocked_request(method,ENDPOINT,app=local))
                    self.assertEqual(roster.http_exception is None,enabled)
                staff=await local.router.resolve(make_mocked_request("GET",STAFF_ENDPOINT,app=local))
                self.assertIsNotNone(staff.http_exception)

    async def test_exact_previous_api_methods_and_automatic_head(self):
        actual = {(route.method, route.resource.canonical) for route in self.app.router.routes()}
        expected = set(EXPECTED_API)
        expected |= {('GET','/api/platform/test-call-recordings'),('HEAD','/api/platform/test-call-recordings'),('POST','/api/platform/test-call-recordings'),('GET','/api/platform/test-call-recordings/{record_id}'),('HEAD','/api/platform/test-call-recordings/{record_id}')}
        base='/api/platform/ai/knowledge-candidates/campaigns'
        expected |= {(method,base+suffix) for suffix in ('','/preview','/{campaign_id}') for method in ('GET','HEAD')}
        expected |= {('POST',base+suffix) for suffix in ('','/{campaign_id}/start','/{campaign_id}/control')}
        expected |= {(method,base+'/{campaign_id}/case-continuation') for method in ('GET','HEAD','POST')}
        expected.add(('POST',base+'/{campaign_id}/current-media-check'))

        expected.add(('POST','/api/platform/ai/knowledge-candidates/{candidate_id}/improve'))
        expected |= {('POST','/api/platform/ai/knowledge-candidates/'+name) for name in ('operator-preview','operator-submit')}
        expected |= {('HEAD', path) for method, path in EXPECTED_API if method == 'GET'}
        expected |= set(AI_API)
        expected.add(('POST','/api/platform/ai/support-tickets/description'))
        expected |= set(MCP_API)
        expected |= {('HEAD',path) for method,path in MCP_API if method=='GET'}
        expected |= {('HEAD', path) for method, path in AI_API if method == 'GET'}
        self.assertEqual(actual, expected)
        for method, path in EXPECTED_API:
            request, match = await self.resolve(method, path.replace('{company}', 'demo').replace('{lesson_id}', '00000000-0000-0000-0000-000000000001').replace('{channel_id}', '00000000-0000-0000-0000-000000000002').replace('{call_id}', '00000000-0000-0000-0000-000000000003').replace('{alert_id}', '00000000-0000-4000-8000-000000000001').replace('{token}', 'testtoken').replace('{asset_id}', 'test.jpg'))
            self.assertIsNone(match.http_exception)
            self.assertEqual((await match.handler(request)).status, 403 if path in {'/api/platform/dialogs/read-access','/api/platform/dialogs/ai-journal'} else 200)

    async def test_retired_real_dialog_test_and_draft_apis_are_not_routed(self):
        for method, path in [
            ('GET', '/api/platform/ai/testing/kommo-context'),
            ('PATCH', '/api/platform/ai/agents/test-mode'),
            ('POST', '/api/platform/ai/agents/test-mode/verify'),
            ('POST', '/api/platform/ai/agents/test-mode/discover'),
            ('GET', '/api/platform/ai/agents/drafts'),
            ('POST', '/api/platform/ai/agents/drafts/id/send'),
        ]:
            _, match = await self.resolve(method, path)
            self.assertIsNotNone(match.http_exception)
            self.assertIn(match.http_exception.status, (404, 405))

    async def test_methods_not_widened(self):
        for method, path in [('GET', '/api/platform/crm/chat/send'),
                             ('POST', '/api/platform/diagnostics'),
                             ('DELETE', '/api/platform/news')]:
            _, match = await self.resolve(method, path)
            self.assertEqual(match.http_exception.status, 405)

    def test_identity_provider_and_origin_passed_unchanged(self):
        for name in FACTORIES:
            for call in self.factories[name].call_args_list:
                self.assertIs(call.args[0], self.context.member)
        self.factories['chat_send_handler'].assert_called_once_with(self.context.member,
            self.context.origin, self.context.crm_request, self.context.wait_slot, self.context.logger)
        self.factories['chat_upload_handler'].assert_called_once_with(self.context.member,
            self.context.origin, self.context.crm_request, self.context.wait_slot, self.context.logger)
        self.provider.assert_called_with(self.context.crm_request, self.context.wait_slot)
        self.assertEqual(self.provider.call_count, 2)
        self.context.member.assert_not_called()
        self.context.crm_request.assert_not_called()
        self.context.bot.assert_not_called()
        self.factories['historical_replay_handler'].assert_called_once_with(self.context.member,self.context.origin,self.context.logger)

    def test_special_modes_remain_explicit(self):
        for call in self.factories['operator_handler'].call_args_list:
            if call.args[3] in ('history','dialogs_lifecycle'):
                self.assertIs(call.kwargs.get('group_work_updates'), self.group_work_updates)
        self.assertEqual([call.kwargs for call in self.factories['news_handler'].call_args_list],
                         [{}, {'ai': True}, {'public': True}])
        self.assertEqual([call.kwargs for call in self.factories['chat_ai_handler'].call_args_list],
                         [{'settings': True}, {}])
        self.assertEqual([call.kwargs for call in self.factories['deal_completion_handler'].call_args_list],
                         [{}, {'review': True}])
        self.assertEqual([call.kwargs for call in self.factories['news_telegram_handler'].call_args_list],
                         [{'configuration': True}, {}])

    def test_factory_failure_does_not_mount_partial_group(self):
        app = web.Application()
        self.factories['diagnostics_handler'].side_effect = RuntimeError('unavailable')
        with self.assertRaises(RuntimeError):
            self.module.register_feature_routes(app, self.context)
        self.assertEqual(list(app.router.routes()), [])


class Assets(unittest.IsolatedAsyncioTestCase):
    async def test_exact_asset_catalogue_paths_files_headers_and_head(self):
        app = web.Application()
        register_assets(app)
        self.assertEqual({url for url, _, _ in ASSETS}, set(EXPECTED_ASSETS))
        self.assertEqual(len(ASSETS), len(EXPECTED_ASSETS))
        self.assertIn(("/assets/tenant-deal-bulk.js", "tenant-deal-bulk.js", "no-store"), ASSETS)
        expected = {(method, url) for url in EXPECTED_ASSETS for method in ('GET', 'HEAD')}
        self.assertEqual({(r.method, r.resource.canonical) for r in app.router.routes()}, expected)
        for url, filename, cache in ASSETS:
            self.assertTrue((ROOT/'docs'/filename).is_file())
            request = make_mocked_request('GET', url.replace('{company}', 'malicious-value'), app=app)
            match = await app.router.resolve(request)
            response = await match.handler(request)
            self.assertEqual(response._path, ROOT/'docs'/filename)
            self.assertEqual(response.headers.get('Cache-Control'), cache)
            expected_scope = '/app/' if url == '/app/push-sw.js' else '/app' if url == '/app/pwa-sw.js' else None
            self.assertEqual(response.headers.get('Service-Worker-Allowed'), expected_scope)

    def test_bot_composes_separate_legacy_and_tenant_route_groups(self):
        source = (ROOT/'bot.py').read_text(encoding='utf-8-sig')
        tree = ast.parse(source)
        start = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'start_webhook_server')
        functions = {
            node.name: node for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        text = ast.get_source_segment(source, start)
        tenant_text = ast.get_source_segment(source, functions['_register_tenant_web_routes'])
        legacy_text = ast.get_source_segment(source, functions['_register_legacy_web_routes'])
        self.assertIn('_register_legacy_web_routes(app_web)', text)
        self.assertIn('_register_tenant_web_routes(app_web)', text)
        self.assertEqual(tenant_text.count('register_feature_routes('), 1)
        self.assertEqual(tenant_text.count('register_assets('), 1)
        for method, url in EXPECTED_API:
            self.assertNotIn("'"+url+"'", tenant_text)
            self.assertNotIn('"'+url+'"', tenant_text)
        self.assertIn('"/webapp", serve_webapp', tenant_text)
        self.assertIn('"/app/", auth_api["app_page"]', tenant_text)
        self.assertIn('"/api/platform/integrations/kommo/callback"', tenant_text)
        self.assertIn('"/api/platform/register"', tenant_text)
        self.assertIn('"/api/action", handle_api_action', legacy_text)
        self.assertIn("handle_search_contacts", functions)


class PersonalTelegramAssetTests(unittest.IsolatedAsyncioTestCase):
    async def test_telegram_binding_asset_delivered_with_no_store(self):
        app = web.Application()
        register_assets(app)
        expected = (Path(__file__).resolve().parents[1] / 'docs' / 'tenant-telegram-binding.js').read_bytes()
        async with TestClient(TestServer(app)) as client:
            response = await client.get('/assets/tenant-telegram-binding.js')
            self.assertEqual(200, response.status)
            self.assertEqual('no-store', response.headers.get('Cache-Control'))
            self.assertIn('javascript', response.headers.get('Content-Type', ''))
            self.assertEqual(expected, await response.read())
